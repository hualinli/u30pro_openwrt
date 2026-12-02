"""A reused product root must lose unavailable UI without losing boot/USB."""
import json
from pathlib import Path
import runpy
import tempfile
import unittest

TOP = Path(__file__).resolve().parents[1]
payload = runpy.run_path(str(TOP/'tools/product-payload.py'))
profiles = runpy.run_path(str(TOP/'tools/ums9632-profile.py'))


class ProductPayload(unittest.TestCase):
    def test_f50_refresh_retires_screen_battery_and_nfc(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for path in ('opt/u30pro/bin/u30pro-panel', 'usr/sbin/u30pro-battlog',
                         'etc/init.d/unisoc-battery', 'opt/mu300/bin/mu300-charge-mode',
                         'usr/sbin/u30pro-usb',
                         'usr/sbin/u30-modemd', 'init', 'lib/modules/driver.ko'):
                dest = root/path; dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(path.encode())
            for path in payload['COMPONENTS']['nfc']['files']:
                dest = root/path; dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text('old NFC payload')
            menu = root/payload['MENU']; menu.parent.mkdir(parents=True, exist_ok=True)
            menu.write_text(json.dumps({'admin/modem/battery': {}, 'admin/modem/sim': {}}))
            rc = root/'etc/rc.d'; rc.mkdir(parents=True)
            (rc/'S14u30pro-panel').symlink_to('../init.d/u30pro-panel')
            (rc/'S95u30pro-nfc').symlink_to('../init.d/u30pro-nfc')
            (rc/'S13mu300-vendor').symlink_to('../init.d/mu300-vendor')
            for _ in range(2): payload['prune'](root, profiles['selected']('f50pro'))
            self.assertFalse((root/'opt/u30pro/bin/u30pro-panel').exists())
            self.assertFalse((root/'usr/sbin/u30pro-battlog').exists())
            self.assertFalse((root/'etc/init.d/unisoc-battery').exists())
            self.assertFalse((root/'opt/mu300/bin/mu300-charge-mode').exists())
            self.assertFalse((rc/'S14u30pro-panel').is_symlink())
            self.assertFalse((rc/'S95u30pro-nfc').is_symlink())
            for path in payload['COMPONENTS']['nfc']['files']:
                self.assertFalse((root/path).exists(),path)
            self.assertTrue((rc/'S13mu300-vendor').is_symlink())
            self.assertEqual(json.loads(menu.read_text()), {'admin/modem/sim': {}})
            for path in ('usr/sbin/u30pro-usb', 'usr/sbin/u30-modemd', 'init', 'lib/modules/driver.ko'):
                self.assertEqual((root/path).read_bytes(), path.encode())

    def test_csv_removal_cleans_files_and_rejects_dangling_interfaces(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);model=profiles['selected']('f50pro')
            menu=root/payload['MENU'];menu.parent.mkdir(parents=True);menu.write_text('{}')
            for name in payload['COMPONENTS']['traffic_csv']['files']:
                path=root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('old CSV component')
            payload['prune'](root,model)
            for name in payload['COMPONENTS']['traffic_csv']['files']:
                self.assertFalse((root/name).exists())
            for name,text in {
                'usr/libexec/rpcd/old-traffic':'#!/bin/sh\ncase "$1" in traffic_import) : ;; esac\n',
                'www/luci-static/resources/mu300/old-traffic.js':"'require mu300.traffic-csv';",
                'usr/share/rpcd/acl.d/old-traffic.json':'{"read":{"ubus":{"mu300dash":["traffic_export"]}}}',
            }.items():
                path=root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(text)
                with self.assertRaises(ValueError):payload['audit'](root,model)
                path.unlink()

    def test_f50_refresh_prunes_unused_startup_and_keeps_active_programs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model = profiles['selected']('f50pro')
            retired = ('legacy_startup', 'cpu_idle')
            removed = [path for item in retired for path in payload['COMPONENTS'][item]['files']]
            for relative in (payload['MENU'], *removed):
                path = root/relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('{}')
            rc = root/'etc/rc.d'
            rc.mkdir()
            for item in retired:
                for service in payload['COMPONENTS'][item]['services']:
                    for prefix in ('S99', 'K10'):
                        (rc/(prefix+service)).symlink_to('../init.d/'+service)

            cpu = 'www/luci-static/resources/view/mu300/cpu.js'
            lowlatency = 'opt/mu300/bin/mu300-lowlatency'
            keep = {
                'etc/init.d/f50pro-buttons': 'devices/f50pro/overlay/etc/init.d/f50pro-buttons',
                'opt/mu300/bin/mu300-sysd': 'rootfs/overlay/opt/mu300/bin/mu300-sysd',
                'opt/mu300/bin/mu300-toolkit': 'rootfs/overlay/opt/mu300/bin/mu300-toolkit',
                'opt/mu300/bin/wifi-client': 'devices/f50pro/overlay/opt/mu300/bin/wifi-client',
            }
            sources = {cpu: 'openwrt/luci-app-mu300/htdocs/'+cpu.removeprefix('www/'),
                       lowlatency: 'rootfs/overlay/'+lowlatency, **keep}
            for relative, source in sources.items():
                path = root/relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes((TOP/source).read_bytes())
            (rc/'S95f50pro-buttons').symlink_to('../init.d/f50pro-buttons')

            for _ in range(2):
                payload['prune'](root, model)
            for relative in removed:
                self.assertFalse((root/relative).exists(), relative)
            self.assertEqual([p.name for p in rc.iterdir()], ['S95f50pro-buttons'])
            for relative, source in keep.items():
                self.assertEqual((root/relative).read_bytes(), (TOP/source).read_bytes())
            self.assertIn('root.append(title,Cores.render());', (root/cpu).read_text())
            self.assertNotIn('Idle.render', (root/cpu).read_text())
            self.assertIn('/cpu0/cpuidle/state*/disable', (root/lowlatency).read_text())
            self.assertNotIn('/usr/libexec/unisoc-modem/cpu-idle', (root/lowlatency).read_text())
            (root/lowlatency).write_bytes((TOP/sources[lowlatency]).read_bytes())
            with self.assertRaisesRegex(ValueError, r'dangling reference .*cpu-idle'):
                payload['audit'](root, model)

    def test_only_f50_product_is_available(self):
        self.assertEqual(profiles['selected']()['id'],'f50pro')
        with self.assertRaises(ValueError):profiles['selected']('u30pro')

    def test_f50_sources_have_no_charge_rpc_or_screen_export(self):
        plugin=TOP/'openwrt/luci-app-mu300'
        for relative in payload['BATTERY']:
            self.assertFalse((plugin/'root'/relative).exists(),relative)
            self.assertFalse((TOP/'openwrt/overlay'/relative).exists(),relative)
            self.assertFalse((TOP/'rootfs/overlay'/relative).exists(),relative)
            if relative.startswith('www/'):
                self.assertFalse((plugin/'htdocs'/relative.removeprefix('www/')).exists(),relative)
        acl=json.loads((plugin/'root/usr/share/rpcd/acl.d/luci-app-mu300.json').read_text())
        for group in acl.values():
            for mode in ('read','write'):
                self.assertNotIn('mu300-charge',group.get(mode,{}).get('ubus',{}))
                self.assertNotIn('u30pro.battery',group.get(mode,{}).get('ubus',{}))
        self.assertNotIn('admin/modem/battery',json.loads((plugin/'root'/payload['MENU']).read_text()))
        self.assertFalse((TOP/'devices/u30pro').exists())

    def test_pruning_refuses_a_symlink_to_another_root(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)/'root'; root.mkdir()
            elsewhere = Path(directory)/'outside'; elsewhere.mkdir()
            (root/'etc').symlink_to(elsewhere, target_is_directory=True)
            with self.assertRaises(ValueError):
                payload['prune'](root, profiles['selected']('f50pro'))

    def test_removal_audit_catches_leftover_rpc_acl_startup_and_references(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for path,text in {
                'usr/libexec/rpcd/forgotten':'#!/bin/sh\nexec /usr/sbin/u30pro-panel-control status\n',
                'usr/share/rpcd/acl.d/forgotten.json':'{"read":{"ubus":{"u30pro-wallpaper":["get"]}}}',
                'etc/rc.d/S99u30pro-panel':'stale startup',
                'usr/share/luci/menu.d/forgotten.json':'{"admin/system/u30pro-wallpaper":{}}',
            }.items():
                p=root/path;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(text)
            with self.assertRaises(ValueError) as error:payload['audit'](root,profiles['selected']('f50pro'))
            message=str(error.exception)
            for kind in ('dangling reference','retained ACL','retained startup','retained menu'):self.assertIn(kind,message)


if __name__ == '__main__':
    unittest.main()
