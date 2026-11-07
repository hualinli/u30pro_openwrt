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
    def test_f50_refresh_removes_old_screen_and_battery_but_preserves_platform(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for path in ('opt/u30pro/bin/u30pro-panel', 'usr/sbin/u30pro-battlog',
                         'usr/sbin/u30pro-usb', 'usr/sbin/u30pro-nfc',
                         'usr/sbin/u30-modemd', 'init', 'lib/modules/driver.ko'):
                dest = root/path; dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(path.encode())
            menu = root/payload['MENU']; menu.parent.mkdir(parents=True, exist_ok=True)
            menu.write_text(json.dumps({'admin/modem/battery': {}, 'admin/modem/sim': {}}))
            rc = root/'etc/rc.d'; rc.mkdir(parents=True)
            (rc/'S14u30pro-panel').symlink_to('../init.d/u30pro-panel')
            (rc/'S13mu300-vendor').symlink_to('../init.d/mu300-vendor')
            for _ in range(2): payload['prune'](root, profiles['selected']('f50pro'))
            self.assertFalse((root/'opt/u30pro/bin/u30pro-panel').exists())
            self.assertFalse((root/'usr/sbin/u30pro-battlog').exists())
            self.assertFalse((rc/'S14u30pro-panel').is_symlink())
            self.assertTrue((rc/'S13mu300-vendor').is_symlink())
            self.assertEqual(json.loads(menu.read_text()), {'admin/modem/sim': {}})
            for path in ('usr/sbin/u30pro-usb', 'usr/sbin/u30pro-nfc',
                         'usr/sbin/u30-modemd', 'init', 'lib/modules/driver.ko'):
                self.assertEqual((root/path).read_bytes(), path.encode())

    def test_u30_keeps_display_and_battery(self):
        model = profiles['selected']('u30pro')
        self.assertEqual(payload['excluded'](model), ())
        menu = {'admin/modem/battery': {}, 'admin/modem/sim': {}}
        self.assertEqual(payload['menu_for_product'](menu, model), menu)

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
