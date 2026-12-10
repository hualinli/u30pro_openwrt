"""Scoped stored reception on modems that reject multi-argument CPMS."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

TOP=Path(__file__).resolve().parents[1]
SMS=TOP/'rootfs/overlay/opt/mu300/bin/mu300-sms'
DAEMON=SMS.with_name('mu300-smsd')
PDU='00040481214300006201702143650005E8329BFD06'


class ReceiveStore(unittest.TestCase):
    def test_setup_never_requires_multi_argument_cpms(self):
        text=DAEMON.read_text();body=text.split('setup_sms_mode() {',1)[1].split('\n# Subscribe',1)[0]
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);sms=p/'sms';sms.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$TRACE"\n');sms.chmod(0o755)
            code='''at_ok() { printf '%s\\n' "$1" >> "$TRACE"; case "$1" in *CPMS*) return 1;; esac; }
setup_sms_mode() {'''+body+'\nsms_mode_ready=0\nsetup_sms\n'
            env=dict(os.environ,TRACE=str(p/'trace'),DIRECT_FLAG=str(p/'direct'),SMS=str(sms))
            r=subprocess.run(['sh','-c',code],env=env,capture_output=True,text=True)
            self.assertEqual(r.returncode,0,r.stderr)
            self.assertIn('archive-received',(p/'trace').read_text())
            self.assertNotIn('CPMS',(p/'trace').read_text())

    def test_incoming_store_uses_exact_scoped_query_and_verified_pdu_archive(self):
        for store,action in (('SM','archive-received'),('ME','archive-received'),('ME','sync')):
            with self.subTest(store=store,action=action),tempfile.TemporaryDirectory() as d:
                p=Path(d);stub=p/'mu300-at';log=p/'at-log'
                # Test storage identity/order; avoid flushing the entire build
                # filesystem under ARM emulation. Production sync stays intact.
                sync=p/'sync';sync.write_text('#!/bin/sh\nexit 0\n');sync.chmod(0o755)
                stub.write_text('''#!/bin/sh
printf '%s\\n' "$3" >> "$AT_LOG"
command=${3#AT+SPACTCARD=1;}
case "$command" in
 '+CPMS?') printf '+CPMS: "SM",0,50,"SM",0,50,"%s",1,50\\nOK\\n' "$STORE";;
 '+CPMS="SM"'|'+CPMS="ME"') printf '+CPMS: 1,50,0,50,1,50\\nOK\\n';;
 '+CMGF=0') echo OK;;
 '+CMGL=4') printf '+CMGL: 7,0,,20\\n%s\\nOK\\n' "$PDU";;
 '+CMGR=7') printf '+CMGR: 0,,20\\n%s\\nOK\\n' "$PDU";;
 '+CMGD=7') echo OK;;
 *) echo ERROR; exit 1;;
esac
''');stub.chmod(0o755)
                env=dict(os.environ,PATH=d+':'+os.environ['PATH'],STORE=store,PDU=PDU,AT_LOG=str(log),
                         MU300_SIM_SLOT='1',MU300_SMS_POOL=str(p/'pool'),MU300_SMS_OP_LOCK=str(p/'lock'),
                         MU300_SMS_PDU_AWK=str(TOP/'rootfs/overlay/opt/mu300/lib/sms-pdu.awk'))
                r=subprocess.run(['sh',str(SMS),action],env=env,capture_output=True,text=True,timeout=15)
                self.assertEqual(r.returncode,0,r.stderr)
                commands=log.read_text().splitlines()
                self.assertTrue(all(c.startswith('AT+SPACTCARD=1;') for c in commands))
                self.assertIn('AT+SPACTCARD=1;+CPMS="'+store+'"',commands)
                if store=='ME':self.assertIn('AT+SPACTCARD=1;+CPMS="SM"',commands)
                self.assertIn('AT+SPACTCARD=1;+CMGD=7',commands)
                self.assertLess(commands.index('AT+SPACTCARD=1;+CMGR=7'),commands.index('AT+SPACTCARD=1;+CMGD=7'))
                self.assertEqual(len(list((p/'pool/msg').glob('[0-9]*'))),1)
                self.assertEqual(next((p/'pool/archive').glob('*.pdu')).read_text().strip(),PDU)

    def test_unknown_incoming_store_never_reads_or_deletes_sms(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);stub=p/'mu300-at'
            stub.write_text('''#!/bin/sh
printf '%s\\n' "$3" >> "$AT_LOG"
printf '+CPMS: "SM",0,50,"SM",0,50,"MT",1,50\\nOK\\n'
''');stub.chmod(0o755)
            env=dict(os.environ,PATH=d+':'+os.environ['PATH'],AT_LOG=str(p/'trace'),
                     MU300_SMS_POOL=str(p/'pool'),MU300_SMS_OP_LOCK=str(p/'lock'))
            r=subprocess.run(['sh',str(SMS),'archive-received'],env=env,capture_output=True,text=True)
            self.assertNotEqual(r.returncode,0)
            self.assertEqual((p/'trace').read_text().strip(),'AT+CPMS?')
