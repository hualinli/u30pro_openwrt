"""Offline Pro rail tests: actual ucode owner, private ubus and bridge protocol."""
import json
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from helpers import TOP, ucode, ucode_paths
from native_dashboard_fixture import Snapshot
from test_modemd import ModemdUbus, UBUS, wait_for


class StateTests(unittest.TestCase):
    def test_strict_events_and_no_replay(self):
        program = r'''
import { tracker } from 'mu300.high-rail';
let events=[],t=tracker(true,s=>push(events,s));
function check(known,active) {
    let s=t.snapshot();if(s.known!==known || s.active!==active)die(sprintf('%J',s));
}
check(false,false);
for(let channel in ['stty_nr3','stty_nr1'])t.ingest(channel,'+SPHIGHRAILINFO: 1');
for(let line in ['+SPHIGHRAILINFO: 2','+SPHIGHRAILINFO: -1','+SPHIGHRAILINFO: 1,0','x+SPHIGHRAILINFO: 1'])t.ingest('stty_nr0',line);
check(false,false);
t.ingest('stty_nr0','+SPHIGHRAILINFO: 1');check(true,true);
t.ingest('stty_nr0','+SPHIGHRAILINFO: 1');if(length(events)!=1)die('duplicate');
let copy=t.snapshot();copy.active=false;check(true,true);
t.ingest('stty_nr0','+SPHIGHRAILINFO: 0');check(true,false);
t.reset();check(false,false);
t=tracker(true,s=>{});check(false,false);
let unsupported=tracker(false,s=>die('unsupported event'));
unsupported.ingest('stty_nr0','+SPHIGHRAILINFO: 1');
if(unsupported.snapshot().supported || unsupported.snapshot().active)die('unsupported');
for(let i=0;i<20000;i++) {t.ingest('stty_nr0','+SPHIGHRAILINFO: 1');t.ingest('stty_nr0','+SPHIGHRAILINFO: 0');}
check(true,false);print('ok');
'''
        p=subprocess.run(ucode()+ucode_paths()+['-e',program],capture_output=True,text=True,timeout=30)
        self.assertEqual((p.returncode,p.stdout),(0,'ok'),p.stderr)

    def test_dashboard_whole_device_and_unavailable(self):
        with tempfile.TemporaryDirectory() as d:
            f=Snapshot(d);f.write('etc/mu300/platform','u30pro\n')
            f.write('etc/mu300/model','f50pro\n')
            for active in (True,False):
                state={'supported':True,'known':True,'active':active}
                f.responses['mu300.modem.high_rail']=state
                for slot in ('0','1'):
                    self.assertEqual(f.run(slot=slot)['modem']['high_rail'],state)
            for state in [None,{}, {'supported':True,'known':False,'active':True},
                          {'supported':True,'known':True,'active':'1'}]:
                f.responses['mu300.modem.high_rail']=state
                self.assertFalse(f.run()['modem']['high_rail']['active'])
            f.write('etc/mu300/model','u30pro\n')
            f.responses['mu300.modem.high_rail']={'supported':True,'known':True,'active':True}
            self.assertFalse(f.run()['modem']['high_rail']['supported'])


class OwnerTests(ModemdUbus):
    def rail_start(self):
        self.start(f'name=nr0,dev=/dev/stty_nr0,dir={self.run_root}/mu300-at2',
                   f'name=nr3,dev=/dev/stty_nr3,dir={self.run_root}/mu300-at5')
        self.ready('stty_nr0');self.wait_object()

    def state(self):
        return self.ubus('call','mu300.modem','high_rail')

    def active(self,value):
        self.bridge.rx('stty_nr0','+SPHIGHRAILINFO: '+str(int(value)))
        self.assertTrue(wait_for(lambda:self.state()==dict(supported=True,known=True,active=value)))

    def test_live_dispatch_and_commands(self):
        self.rail_start()
        self.assertEqual(self.state(),dict(supported=True,known=False,active=False))
        listen=subprocess.Popen([UBUS,'-s',str(self.ubus_sock),'listen','mu300.modem.high_rail'],stdout=subprocess.PIPE,text=True)
        try:
            time.sleep(.2)
            self.active(True)
            self.bridge.rx('stty_nr3','+SPHIGHRAILINFO: 0')
            self.bridge.send('DROPPED stty_nr3 1')
            time.sleep(.1);self.assertTrue(self.state()['active'])
            self.table['AT+CSQ']=['+SPHIGHRAILINFO: 0','+CSQ: 20,99','OK']
            reply=self.ubus('call','mu300.modem','at',json.dumps({'channel':'nr0','cmd':'AT+CSQ','timeout':2}))
            self.assertEqual(reply['ok'],1)
            self.assertIn('+CSQ: 20,99',reply['reply'])
            self.assertTrue(wait_for(lambda:not self.state()['active']))
            # The indication does not generate a query or change command selection.
            self.assertEqual(self.bridge.tx[-1],('stty_nr0','AT+CSQ\r'))
        finally:
            listen.terminate();out=listen.communicate(timeout=5)[0]
        events=[json.loads(l)['mu300.modem.high_rail'] for l in out.splitlines() if l.strip()]
        self.assertEqual([e['active'] for e in events],[True,False])

    def test_transport_faults_invalidate(self):
        self.rail_start()
        for record in ['EOF stty_nr0','OPENFAIL stty_nr0 5','DROPPED stty_nr0 1',
                       'STATE stty_nr0 /dev/stty_nr0 closed','HELLO 1 123']:
            self.active(True);self.bridge.send(record)
            self.assertTrue(wait_for(lambda:self.state()==dict(supported=True,known=False,active=False)),record)
        self.active(True)
        self.bridge.conn.shutdown(2)
        self.assertTrue(wait_for(lambda:self.bridge.connections>=2))
        self.assertTrue(wait_for(lambda:self.state()==dict(supported=True,known=False,active=False)))

    def test_sustained_events_without_commands(self):
        self.rail_start();self.bridge.tx.clear()
        for i in range(1000):
            self.bridge.rx('stty_nr0','+SPHIGHRAILINFO: '+str(i%2))
        self.assertTrue(wait_for(lambda:self.state()['active'] is True))
        self.active(False)
        self.assertEqual(self.bridge.tx,[])
