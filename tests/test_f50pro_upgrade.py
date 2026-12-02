"""Clean F50 Pro installation and retired firmware entry points."""
import hashlib
import json
from pathlib import Path
import runpy
import stat
import subprocess
import tempfile
import unittest

TOP = Path(__file__).resolve().parents[1]


class CleanInstall(unittest.TestCase):
    def test_sysupgrade_rejects_flashing_and_restoring(self):
        script = TOP/'devices/f50pro/system/sysupgrade'
        for args in ([], ['firmware.bin'], ['-F', 'firmware.bin'], ['-b', 'backup'], ['--restore-backup', '-']):
            result = subprocess.run(['sh', str(script), *args], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0, args)
            self.assertIn('clean reinstall', result.stderr)

    def test_root_removes_stale_upgrade_files_and_keeps_other_luci_routes(self):
        builder = runpy.run_path(str(TOP/'tools/f50pro-system-image.py'))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            migration_hook = 'lib/preinit/79_move_config'
            (root/migration_hook).parent.mkdir(parents=True)
            (root/migration_hook).write_text('stale configuration migration hook')
            with self.assertRaisesRegex(ValueError, migration_hook):
                builder['verify_clean_root'](root)
            paths = (*builder['OTA_FILES'], 'etc/unisoc-ota/current.json',
                     'usr/lib/unisoc-ota/engine.py', 'www/luci-static/resources/unisoc-ota/errors.js',
                     'etc/uci-defaults/90-mu300')
            for name in paths:
                path = root/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('stale build input')
            (root/'etc/rc.d').mkdir()
            (root/'etc/rc.d/S06unisoc-ota').symlink_to('../init.d/unisoc-ota')
            menu = root/'usr/share/luci/menu.d/luci-mod-system.json'
            menu.write_text(json.dumps({'admin/system/flash': {}, 'admin/system/system': {}}))
            acl = root/'usr/share/rpcd/acl.d/luci-mod-system.json'
            acl.write_text(json.dumps({'luci-mod-system-flash': {}, 'luci-mod-system-config': {}}))
            for _ in range(2):
                builder['install_runtime'](root)
                builder['verify_clean_root'](root)
            self.assertFalse((root/migration_hook).exists())
            self.assertEqual((root/'lib/preinit/80_mount_root').read_bytes(),
                             (TOP/'devices/f50pro/system/mount-root').read_bytes())
            self.assertEqual(json.loads(menu.read_text()), {'admin/system/system': {}})
            self.assertEqual(json.loads(acl.read_text()), {'luci-mod-system-config': {}})
            self.assertEqual((root/'sbin/sysupgrade').read_bytes(),
                             (TOP/'devices/f50pro/system/sysupgrade').read_bytes())
            self.assertIn('90-mu300', (root/'usr/share/f50pro-system/defaults.json').read_text())

    def test_seed_keeps_only_new_choices_and_boot_proof(self):
        with tempfile.TemporaryDirectory() as folder:
            disk = Path(folder)
            root = disk/'openwrt'
            rom = b'fixture ROM'
            digest = hashlib.sha256(rom).hexdigest()
            for name, data in {
                'f50pro-clean/boot': f'6.12-test\n{"0"*64}\n{digest}\n'.encode(),
                'f50pro-clean/manifest.json': b'{}',
                'f50pro-clean/system.squashfs': rom,
                'etc/shadow': b'fresh password',
                'etc/mu300/desktop-mode': b'part',
                'etc/mu300/hotspot.conf': b'explicit choice',
                'etc/openwrt_release': b'OpenWrt',
                'etc/uci-defaults/99-zz-f50pro-card': b'physical SIM map',
                'opt/mu300/lib/f50pro-card.sh': b'installer input',
                'opt/mu300/vendor/u30pro/modem/map.tsv': b'stock map',
                'opt/mu300/vendor/u30pro/modem/modem_cp_info.xml': b'stock XML',
                'opt/mu300/vendor/u30pro/firmware/aic8800/fw_patch_table_8800d80x2_u05.bin': b'stock Wi-Fi firmware',
            }.items():
                path = root/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            (root/'etc/mu300/hotspot.conf').chmod(0o600)
            vendor = root/'opt/mu300/vendor/u30pro'
            for directory in (vendor, vendor/'modem', vendor/'firmware', vendor/'firmware/aic8800'):
                directory.chmod(0o700)
            seed = TOP/'desktop/f50pro-seed.sh'
            # Match the installer's conditional call, which disables errexit inside the helper.
            command = ['sh', '-ec', 'umask 077; . "$1"; f50pro_seed "$2" "$3" "6.12-test" "" || exit 1',
                       'seed', str(seed), str(disk), str(root)]
            boot = root/'f50pro-clean/boot'
            valid = boot.read_text()
            kernel_sha = '0'*64
            for reason, contents in {
                'missing line': f'6.12-test\n{kernel_sha}\n',
                'extra line': valid+'extra\n',
                'extra unterminated line': valid+'extra',
                'wrong version': valid.replace('6.12-test', 'wrong-kernel'),
                'short kernel digest': valid.replace(kernel_sha, '0'),
                'invalid kernel digest': valid.replace(kernel_sha, 'z'*64),
                'short image digest': valid.replace(digest, '0'),
                'wrong image digest': valid.replace(digest, 'f'*64),
            }.items():
                with self.subTest(reason=reason):
                    boot.write_text(contents)
                    self.assertNotEqual(subprocess.run(command).returncode, 0)
                    self.assertFalse((disk/'f50pro-system').exists())
                    self.assertTrue((vendor/'modem/map.tsv').is_file())
            boot.write_text(valid)
            subprocess.run(command, check=True)
            system = disk/'f50pro-system'
            generation = 'd-'+'0'*32
            release = 's-'+digest
            self.assertEqual((system/'state').read_text().splitlines(),
                             ['F50PRO_ROOT_V1', release, generation, '-', '-', '0', '0'])
            upper = system/'data'/generation/'upper'
            for folder in ('etc', 'etc/mu300', 'etc/uci-defaults'):
                self.assertEqual(stat.S_IMODE((upper/folder).stat().st_mode), 0o755, folder)
            self.assertEqual((upper/'etc/mu300/hotspot.conf').read_bytes(), b'explicit choice')
            self.assertEqual(stat.S_IMODE((upper/'etc/mu300/hotspot.conf').stat().st_mode), 0o600)
            self.assertEqual((upper/'etc/uci-defaults/99-zz-f50pro-card').read_bytes(), b'physical SIM map')
            self.assertFalse((upper/'etc/shadow').exists())
            self.assertFalse((root/'sbin/init').exists())
            self.assertTrue((root/'etc/openwrt_release').is_file())
            self.assertEqual((system/'releases'/release/'system.squashfs').read_bytes(), rom)
            installed_vendor = system/'device/vendor'
            for directory in (installed_vendor, installed_vendor/'firmware', installed_vendor/'firmware/aic8800'):
                self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o755, directory)
            self.assertEqual(stat.S_IMODE((installed_vendor/'modem').stat().st_mode), 0o700)
            self.assertTrue((installed_vendor/'modem/map.tsv').is_file())


if __name__ == '__main__':
    unittest.main()
