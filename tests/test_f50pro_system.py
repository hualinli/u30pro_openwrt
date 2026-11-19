"""Root selection corruption, transactional staging and rollback boundaries."""
import hashlib
import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

TOP=Path(__file__).resolve().parents[1]
api=runpy.run_path(str(TOP/'devices/f50pro/system/f50pro-system.py'))
Store=api['Store']; FORMAT=api['FORMAT']
RID='s-'+'a'*64; GID='d-'+'b'*32


class State(unittest.TestCase):
    def test_finds_same_filesystem_container_mount_and_unescapes_paths(self):
        with tempfile.TemporaryDirectory() as d:
            table=Path(d)/'mountinfo'
            table.write_text('20 1 179:84 /openwrt / rw - ext4 /dev/mmcblk0p84 rw\n'
                             '21 20 179:84 / /mnt/mu300-disk rw - ext4 /dev/mmcblk0p84 rw\n'
                             '22 20 179:84 / /mnt/test\\040disk rw - ext4 /dev/mmcblk0p84 rw\n')
            self.assertEqual(api['mount_record']('/mnt/mu300-disk',table),('179:84','ext4'))
            self.assertEqual(api['mount_record']('/mnt/test disk',table),('179:84','ext4'))
            self.assertIsNone(api['mount_record']('/not-mounted',table))
    def test_rejects_corrupt_and_path_traversing_selection(self):
        valid=[FORMAT,RID,GID,'legacy','legacy','1','0']
        self.assertEqual(api['state_parse']('\n'.join(valid)+'\n'),valid)
        for index,value in ((0,'unknown'),(1,'../../openwrt'),(2,'../data'),(3,'legacy\nextra'),(5,'true'),(6,'99')):
            invalid=valid.copy();invalid[index]=value
            with self.subTest(index=index),self.assertRaises(ValueError):api['state_parse']('\n'.join(invalid))

    def test_atomic_selection_keeps_previous_generation(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(d);s.base.mkdir();(s.base/'data').mkdir()
            s.save([FORMAT,'legacy','legacy','-','-','0','0'])
            with patch.dict(Store.activate.__globals__,trial_mount=lambda _:DummyMount()):s.activate(RID)
            selected=s.state()
            self.assertEqual(selected[1],RID);self.assertEqual(selected[3:5],['legacy','legacy'])
            self.assertTrue((s.base/'data'/selected[2]/'upper').is_dir())
            with self.assertRaises(ValueError):s.rollback()
            selected[5]='0';s.save(selected);s.rollback()
            self.assertEqual(s.state()[1:5],['legacy','legacy',RID,selected[2]])

    def test_failed_trial_does_not_change_selection_or_create_data(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(d);s.base.mkdir();(s.base/'data').mkdir()
            original=[FORMAT,'legacy','legacy','-','-','0','0'];s.save(original)
            with patch.dict(Store.activate.__globals__,trial_mount=lambda _:FailMount()),self.assertRaises(ValueError):s.activate(RID)
            self.assertEqual(s.state(),original);self.assertEqual(list((s.base/'data').iterdir()),[])

    def test_symlinked_store_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d)/'f50pro-system').symlink_to('/tmp')
            with self.assertRaises(ValueError):Store(d)

    def test_manifest_refuses_changed_image_and_unsafe_members(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);image=p/'system.squashfs';image.write_bytes(b'x'*8192);h=hashlib.sha256(image.read_bytes()).hexdigest()
            m={'format':1,'product':'f50pro','id':'s-'+h,'sha256':h,'bytes':8192,'kernel_release':'test','kernel_sha256':'b'*64,
               'files':{k:'c'*64 for k in ('etc/mu300/model','etc/mu300/platform','etc/f50pro-system-layout','usr/libexec/f50pro-system.py','bin/busybox','usr/sbin/u30-modemd','lib/modules/test/modem.ko')}}
            (p/'manifest.json').write_text(json.dumps(m));self.assertEqual(api['manifest'](p),m)
            m['files']['../../etc/passwd']='c'*64;(p/'manifest.json').write_text(json.dumps(m))
            with self.assertRaises(ValueError):api['manifest'](p)
            del m['files']['../../etc/passwd'];(p/'manifest.json').write_text(json.dumps(m));image.write_bytes(b'y'*8192)
            with self.assertRaises(ValueError):api['manifest'](p)

    def test_reset_journal_blocks_all_selection_changes(self):
        for marker in ('reset','reset-in-progress','reset-data'):
            with tempfile.TemporaryDirectory() as d:
                store=Store(d);store.base.mkdir()
                store.save([FORMAT,RID,GID,'legacy','legacy','0','0'])
                (store.base/marker).touch();before=store.state()
                for operation in (store.rollback,lambda:store.activate(RID)):
                    with self.assertRaisesRegex(ValueError,'reset'): operation()
                    self.assertEqual(store.state(),before)

    def test_keep_config_skips_executed_defaults_and_allows_new_migrations(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'running';root.mkdir()
            dhcp = "config host\n\toption ip '192.168.77.42'\n"
            for path,body in {'etc/config/network':'custom LAN','etc/config/wireless':'custom AP',
                              'etc/config/dhcp':dhcp,
                              'etc/uci-defaults/still-pending':'exit 1',
                              'usr/share/f50pro-system/defaults.json':json.dumps(['90-mu300','99-u30pro','still-pending'])}.items():
                dest=root/path;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_text(body)
            store=Store(Path(d)/'disk');store.base.mkdir(parents=True);(store.base/'data').mkdir()
            store.save([FORMAT,'legacy','legacy','-','-','0','0'])
            with patch.dict(Store.activate.__globals__,trial_mount=lambda _:DummyMount()):store.activate(RID,True,root)
            upper=store.base/'data'/store.state()[2]/'upper'
            self.assertEqual((upper/'etc/config/wireless').read_text(),'custom AP')
            self.assertEqual((upper/'etc/config/dhcp').read_text(),dhcp)
            self.assertIn('exit 0',(upper/'etc/uci-defaults/99-u30pro').read_text())
            self.assertFalse((upper/'etc/uci-defaults/still-pending').exists())
            self.assertFalse((upper/'etc/uci-defaults/new-migration').exists())

    def test_keep_config_replays_rootfs_policies_and_unknown_defaults(self):
        policies = ('96-mu300-wifi-ciphers', '97-unisoc-upgrade-policy',
                    '99-disable-channel-analysis', '99-unisoc-wifi-widths',
                    '98-unisoc-ttl', '92-mu300-uhttpd-key', 'new-rootfs-policy')
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'running';lower=Path(d)/'new-root'
            inventory=root/'usr/share/f50pro-system/defaults.json'
            inventory.parent.mkdir(parents=True)
            inventory.write_text(json.dumps(['90-mu300','99-u30pro',*policies]))
            config=root/'etc/config/wireless';config.parent.mkdir(parents=True)
            config.write_text('user AP and STA')
            # These scripts succeeded and were removed in the old generation.
            # Their old rootfs changes are outside KEEP and must be recreated.
            for name in policies:
                script=lower/'etc/uci-defaults'/name
                script.parent.mkdir(parents=True,exist_ok=True)
                script.write_text('printf "%s\\n" "'+name+'" >> "$RECEIPT"\n')
            store=Store(Path(d)/'disk');store.base.mkdir(parents=True);(store.base/'data').mkdir()
            store.save([FORMAT,'legacy','legacy','-','-','0','0'])
            with patch.dict(Store.activate.__globals__,trial_mount=lambda _:DummyMount()):
                store.activate(RID,True,root)
            upper=store.base/'data'/store.state()[2]/'upper'
            self.assertEqual((upper/'etc/config/wireless').read_text(),'user AP and STA')
            self.assertTrue((upper/'etc/uci-defaults/90-mu300').is_file())
            import os, subprocess
            receipt=Path(d)/'replayed'
            for name in policies:
                script=upper/'etc/uci-defaults'/name
                self.assertFalse(script.exists(),name)
                subprocess.run(['sh',str(lower/'etc/uci-defaults'/name)],
                               env=dict(os.environ,RECEIPT=str(receipt)),check=True)
            self.assertEqual(receipt.read_text().splitlines(),list(policies))

    def test_health_accepts_bare_ports_and_uci_port_lists(self):
        cases = [('uhttpd', {'listen_http':'80'}, [('192.0.2.1',80)]),
                 ('uhttpd', {'listen_http':'http'}, [('192.0.2.1',80)]),
                 ('dropbear', {'Port':['ssh']}, [('192.0.2.1',22)]),
                 ('uhttpd', {'listen_https':['443','[::]:8443']}, [('192.0.2.1',443)]),
                 ('dropbear', {'Port':['22']}, [('192.0.2.1',22)]),
                 ('dropbear', {'Port':['2222','22']}, [('192.0.2.1',2222),('192.0.2.1',22)])]
        for service,config,expected in cases:
            with self.subTest(service=service,config=config),tempfile.TemporaryDirectory() as d:
                root=Path(d);(root/'etc/rc.d').mkdir(parents=True)
                (root/('etc/rc.d/S50'+service)).touch()
                def output(args,**kwargs):
                    if args[2]=='network.interface.lan':
                        return json.dumps({'up':True,'ipv4-address':[{'address':'192.0.2.1'}]})
                    return json.dumps({'values':{'main':{'.type':service,**config}}})
                from unittest.mock import MagicMock
                effects=[OSError('not listening'),MagicMock()] if len(expected)>1 else None
                with patch('subprocess.run'),patch('subprocess.check_output',side_effect=output),patch('socket.create_connection',side_effect=effects) as connect:
                    api['management_ready'](root)
                    self.assertEqual([c.args[0] for c in connect.call_args_list],expected)

    def test_management_service_names_use_tcp_and_fail_as_controlled_errors(self):
        with patch('socket.getservbyname',return_value=8443) as resolve:
            self.assertEqual(api['management_port']('https-alt'),8443)
            resolve.assert_called_once_with('https-alt','tcp')
        with patch('socket.getservbyname',side_effect=OSError('unknown service')):
            with self.assertRaises(ValueError):api['management_port']('missing-service')

    def test_bad_management_values_raise_controlled_errors(self):
        for value in (None,22,{},['22',None]):
            with self.subTest(value=value),self.assertRaises(ValueError):api['uci_list'](value)
        for value in ('0','65536','-1','abc',None,['22']):
            with self.subTest(value=value),self.assertRaises(ValueError):api['management_port'](value)

    def test_health_uses_configured_ports_and_https_only(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'etc/rc.d').mkdir(parents=True)
            for name in ('S50dropbear','S50uhttpd'):(root/'etc/rc.d'/name).touch()
            def output(args,**kwargs):
                if args[2]=='network.interface.lan':return json.dumps({'up':True,'ipv4-address':[{'address':'192.0.2.1'}]})
                name=json.loads(args[-1])['config']
                return json.dumps({'values':{'main':{'.type':name,**({'Port':'2222'} if name=='dropbear' else {'listen_https':['0.0.0.0:8443']})}}})
            with patch('subprocess.run'),patch('subprocess.check_output',side_effect=output),patch('socket.create_connection') as connect:
                api['management_ready'](root)
                self.assertEqual([c.args[0] for c in connect.call_args_list],[('192.0.2.1',2222),('192.0.2.1',8443)])
            # Intentionally disabled management daemons do not impose default ports.
            for path in (root/'etc/rc.d').iterdir():path.unlink()
            with patch('subprocess.run'),patch('subprocess.check_output',side_effect=output),patch('socket.create_connection') as connect:
                api['management_ready'](root);connect.assert_not_called()

    def test_ipv6_only_https_listener_and_failed_listener_health(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'etc/rc.d').mkdir(parents=True);(root/'etc/rc.d/S50uhttpd').touch()
            def output(args,**kwargs):
                if args[2]=='network.interface.lan':
                    return json.dumps({'up':True,'ipv4-address':[{'address':'192.0.2.1'}],'ipv6-prefix-assignment':[{'local-address':{'address':'fd00::1'}}]})
                return json.dumps({'values':{'main':{'.type':'uhttpd','listen_https':['[::]:8443']}}})
            with patch('subprocess.run'),patch('subprocess.check_output',side_effect=output),patch('socket.create_connection') as connect:
                api['management_ready'](root);self.assertEqual(connect.call_args.args[0],('fd00::1',8443))
            with patch('subprocess.run'),patch('subprocess.check_output',side_effect=output),patch('socket.create_connection',side_effect=OSError('not listening')),self.assertRaisesRegex(ValueError,'uhttpd'):
                api['management_ready'](root)

    def test_confirmation_retries_but_has_a_deadline(self):
        from unittest.mock import Mock
        store=Mock();store.commit.side_effect=[ValueError('LAN not ready'),OSError('not listening'),None]
        with patch('time.sleep') as sleep,patch('time.monotonic',side_effect=[0,1,1,2,2]):
            api['commit_with_retry'](store,10,1)
        self.assertEqual(store.commit.call_count,3);self.assertEqual(sleep.call_count,2)
        store.commit.side_effect=ValueError('not ready')
        with patch('time.monotonic',side_effect=[0,10]),self.assertRaises(ValueError):api['commit_with_retry'](store,10)

    def test_recovery_commands_do_not_read_boot_or_initialize_legacy(self):
        # Exercise CLI dispatch with inaccessible boot identity; no device needed.
        from contextlib import nullcontext
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as d:
            store=Mock();store.base=Path(d);(store.base/'state').touch();store.lock.return_value=nullcontext()
            store.state.return_value=[FORMAT,RID,GID,'legacy','legacy','0','0']
            for command in ('rollback','reset','commit'):
                with patch.dict(api['main'].__globals__,Store=lambda _:store,runtime_identity=Mock(side_effect=AssertionError('boot read')),commit_with_retry=Mock(),publish=Mock()),patch('os.geteuid',return_value=0),patch.object(Path,'exists',return_value=True),patch('sys.argv',['f50pro-system',command,'--confirm']):
                    api['main']()
                store.initialize.assert_not_called()
            (store.base/'state').unlink();store.reset_mock()
            with patch.dict(api['main'].__globals__,Store=lambda _:store),patch('os.geteuid',return_value=0),patch('sys.argv',['f50pro-system','reset','--confirm']),self.assertRaisesRegex(ValueError,'not installed'):
                api['main']()
            store.lock.assert_not_called();store.initialize.assert_not_called()

    def test_malformed_manifest_types_are_controlled_errors(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d);(folder/'system.squashfs').write_bytes(b'x'*8192)
            h=hashlib.sha256(b'x'*8192).hexdigest()
            valid={'format':1,'product':'f50pro','id':'s-'+h,'sha256':h,'bytes':8192,'kernel_release':'test','kernel_sha256':'b'*64,
                   'files':{k:'c'*64 for k in ('etc/mu300/model','etc/mu300/platform','etc/f50pro-system-layout','usr/libexec/f50pro-system.py','bin/busybox','usr/sbin/u30-modemd','lib/modules/test/a.ko')}}
            cases=[[],None,1]+[{**valid,k:v} for k in ('id','sha256','kernel_sha256','kernel_release','bytes','files','format') for v in (None,1,[],True) if not (k=='format' and type(v) is int and v==1)]
            cases += [{**valid,'files':{**valid['files'],'bad':1}}]
            for value in cases:
                (folder/'manifest.json').write_text(json.dumps(value))
                with self.subTest(value=value),self.assertRaises(ValueError):api['manifest'](folder)


class DummyMount:
    def __enter__(self):return {}
    def __exit__(self,*_):pass


class FailMount(DummyMount):
    def __enter__(self):raise ValueError('corrupt mounted init')


if __name__=='__main__':unittest.main()
