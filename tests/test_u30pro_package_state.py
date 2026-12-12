"""Retained roots can be rebuilt after archives/checkouts move; wrong roots cannot."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile
from unittest import mock


TOP = Path(__file__).resolve().parents[1]
package = None
if os.name == 'posix':
    spec = importlib.util.spec_from_file_location('u30pro_package', TOP/'tools/u30pro-package.py')
    package = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(package)


class SourceCopyReached(Exception):
    pass


@unittest.skipUnless(os.name == 'posix', 'firmware staging runs on Linux')
class ModemLogAssembly(unittest.TestCase):
    def test_f50pro_modem_log_readers(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        name = 'mu300-modem-log'
        for overlay in (TOP/'openwrt/overlay', package.F50PRO_OVERLAY):
            package.copy_tree(overlay/'etc/init.d', root/'etc/init.d')
        package.enable_service(root, name)
        service = root/'etc/init.d'/name
        for prefix in ('S92', 'K08'):
            self.assertEqual((root/'etc/rc.d'/(prefix+name)).resolve(), service)
        commands = subprocess.check_output(['sh', '-ec', """
            procd_open_instance() { echo "$1"; }
            procd_set_param() { echo "$*"; }
            procd_close_instance() { echo closed; }
            . "$1"
            start_service
        """, 'sh', str(service)], text=True)
        self.assertEqual(commands.splitlines(), [
            line for channel in ('slog_nr', 'slog_phy') for line in (
                channel, f'command /bin/dd if=/dev/{channel} of=/dev/null bs=4096',
                'respawn 3600 2 0', 'closed')])


@unittest.skipUnless(os.name == 'posix', 'firmware staging runs on Linux')
class RetainedRoot(unittest.TestCase):
    def setUp(self):
        dependency = mock.patch.object(package, 'install_lpac')
        dependency.start();self.addCleanup(dependency.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name).resolve()
        self.stage = self.work/'package-work/u30pro-release'
        self.root = self.stage/'root'
        (self.root/'etc/mu300').mkdir(parents=True)
        (self.root/'etc/mu300/platform').write_text('u30pro\n')
        self.apk_db = self.root/'lib/apk/db/installed'
        self.apk_db.parent.mkdir(parents=True)
        self.write_packages('dnsmasq-full', 'bluez-daemon', 'alsa-utils', *package.EASYTIER_DEPS)
        (self.stage/'.owner').write_text(package.OWNER+'\n')
        self.state = {'base': package.BASE_SHA, 'step': 'packaged',
                      'release': str(self.work/'deleted-checkout/old.zip'),
                      'sha256': '0'*64}
        self.save()
        for name, value in [('WORK', self.work), ('STAGE', self.stage), ('ROOT', self.root)]:
            patcher = mock.patch.object(package, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(package, 'copy_tree', side_effect=SourceCopyReached)
        self.copy = patcher.start()
        self.addCleanup(patcher.stop)

    def save(self):
        (self.stage/'state.json').write_text(json.dumps(self.state))

    def write_packages(self, *names):
        self.apk_db.write_text(''.join(f'P:{name}\n' for name in (*names, *package.PYTHON_RUNTIME, *package.LUCI_PACKAGES)))

    def test_early_regdb_uses_the_unmodified_wireless_regdb_package_file(self):
        regdb = self.root/package.REGDB
        regdb.parent.mkdir()
        data = b'RGDB\x00\x00\x00\x14database content'
        regdb.write_bytes(data)
        owner = f'/{package.REGDB} is owned by wireless-regdb-1-r1\n'
        with mock.patch.object(package, 'target', return_value=owner):
            self.assertEqual(package.regulatory_database(), data)
        for audit in (owner.replace('wireless-regdb', 'another-package'),
                      owner+f'U {package.REGDB}\n'):
            with self.subTest(audit=audit), mock.patch.object(package, 'target', return_value=audit):
                with self.assertRaisesRegex(ValueError, 'differs from the wireless-regdb APK'):
                    package.regulatory_database()
        regdb.unlink()
        with self.assertRaisesRegex(ValueError, 'Missing or invalid prepared root file'):
            package.regulatory_database()

    def test_epoch_dated_native_file_can_be_archived_without_changing_payload(self):
        source = self.work/'native.apk'
        source.write_bytes(b'verified native artifact')
        source.chmod(0o755)
        os.utime(source, (0, 0))
        staged = self.stage/'OpenWrt-Tools.apk'
        package.shutil.copy2(source, staged)
        package.normalize_zip_timestamp(staged)
        output = self.work/'package.zip'
        with zipfile.ZipFile(output, 'w') as archive:
            archive.write(staged, staged.name)
        with zipfile.ZipFile(output) as archive:
            self.assertEqual(archive.read(staged.name), source.read_bytes())
            self.assertEqual(archive.getinfo(staged.name).date_time, (1980, 1, 1, 0, 0, 0))
        self.assertEqual(source.stat().st_mtime, 0)
        self.assertEqual(staged.stat().st_mode, source.stat().st_mode)

    def test_valid_native_timestamp_is_preserved(self):
        staged = self.stage/'valid.exe'
        staged.write_bytes(b'fixture')
        stamp = 1700000000
        os.utime(staged, (stamp, stamp))
        package.normalize_zip_timestamp(staged)
        self.assertEqual(staged.stat().st_mtime, stamp)

    def test_missing_previous_archive_does_not_block_current_source_copy(self):
        self.assertFalse(Path(self.state['release']).exists())
        for refresh in (False, True):
            with self.subTest(refresh=refresh), self.assertRaises(SourceCopyReached):
                package.sources(refresh=refresh)
        self.assertEqual(json.loads((self.stage/'state.json').read_text()), self.state)

    def test_retained_root_replaces_dnsmasq_before_source_copy(self):
        self.write_packages('dnsmasq', 'bluez-daemon', 'alsa-utils', *package.EASYTIER_DEPS)

        def apk(args, *, check):
            if args[-1] == 'dnsmasq-full':
                self.write_packages('dnsmasq-full', 'bluez-daemon', 'alsa-utils', *package.EASYTIER_DEPS)

        with mock.patch.object(package.subprocess, 'run', side_effect=apk) as run:
            with self.assertRaises(SourceCopyReached):
                package.sources(refresh=True)
            self.assertEqual(run.call_count, 2)
            self.assertEqual(run.call_args.args[0][-4:],
                             ['add', '--scripts=no', '--commit-hooks=no', 'dnsmasq-full'])

    def test_retained_root_installs_easytier_dependencies_before_source_copy(self):
        self.write_packages('dnsmasq-full', 'bluez-daemon', 'alsa-utils')

        with mock.patch.object(package.subprocess, 'run') as run:
            with self.assertRaises(SourceCopyReached):
                package.sources(refresh=True)
            self.assertEqual(run.call_count, 2)
            self.assertEqual(run.call_args.args[0][-5:],
                             ['add', '--scripts=no', '--commit-hooks=no', 'luci-compat', 'luci-lua-runtime'])

    def test_retained_root_installs_alsa_for_default_build(self):
        self.write_packages('dnsmasq-full', 'bluez-daemon', *package.EASYTIER_DEPS)
        self.assertIn('alsa-utils', package.PACKAGES)
        with mock.patch.object(package.subprocess, 'run') as run:
            with self.assertRaises(SourceCopyReached):
                package.sources(refresh=True)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args.args[0][-4:],
                         ['add', '--scripts=no', '--commit-hooks=no', 'alsa-utils'])

    def test_retained_root_preserves_luci_and_https_before_retiring_themes(self):
        current = ('dnsmasq-full', 'bluez-daemon', 'alsa-utils', *package.EASYTIER_DEPS)
        retired = ('luci', 'luci-light', 'luci-ssl', 'luci-theme-aurora', 'luci-theme-bootstrap')
        self.write_packages(*current, *retired)

        def apk(args, *, check):
            if 'del' in args:
                self.write_packages(*current)

        with mock.patch.object(package.subprocess, 'run', side_effect=apk) as run:
            with self.assertRaises(SourceCopyReached):
                package.sources(refresh=True)
        offline = ['--no-network', '--scripts=no', '--commit-hooks=no']
        prefix = package.apk_command()
        self.assertEqual([call.args[0] for call in run.call_args_list], [
            prefix + ['add', *offline, *package.LUCI_PACKAGES],
            prefix + ['del', *offline, *retired],
        ])

    def test_require_full_rejects_two_dnsmasq_variants(self):
        self.apk_db.write_text('P:dnsmasq-full\nP:dnsmasq-dhcpv6\n')
        with self.assertRaisesRegex(ValueError, 'sole DNS/DHCP package'):
            package.require_dnsmasq_full()

    def test_wrong_base_stops_before_copy(self):
        self.state['base'] = 'other-base'
        self.save()
        with self.assertRaisesRegex(ValueError, 'different OpenWrt base'):
            package.sources()
        self.copy.assert_not_called()

    def test_wrong_platform_stops_before_copy(self):
        (self.root/'etc/mu300/platform').write_text('f50\n')
        with self.assertRaisesRegex(ValueError, 'U30 Pro profile'):
            package.sources()
        self.copy.assert_not_called()

    def test_unowned_root_stops_before_copy(self):
        (self.stage/'.owner').write_text('another-task\n')
        with self.assertRaisesRegex(ValueError, 'Unowned'):
            package.sources()
        self.copy.assert_not_called()

    def test_unfinished_dependency_install_stops_before_copy(self):
        self.state['step'] = 'base-extracted'
        self.save()
        with self.assertRaisesRegex(ValueError, 'dependency installation'):
            package.sources()
        self.copy.assert_not_called()

    def test_symlinked_root_stops_before_copy(self):
        outside = self.work/'outside'
        self.root.rename(outside)
        try:
            self.root.symlink_to(outside, target_is_directory=True)
        except OSError:
            outside.rename(self.root)
            self.skipTest('Host does not permit directory symlinks')
        with self.assertRaisesRegex(ValueError, 'escaped'):
            package.sources()
        self.copy.assert_not_called()

    def test_new_applet_replaces_only_its_legacy_generated_shim(self):
        aliases=self.root/'opt/mu300/busybox-bin'
        aliases.mkdir(parents=True)
        (aliases/'mountpoint').write_text('#!/bin/sh\nlegacy shim\n')
        (self.root/'bin').mkdir()
        real=self.root/'bin/mountpoint'
        real.write_bytes(b'package-owned executable')
        package.busybox_aliases(self.root,['mountpoint'])
        self.assertTrue((aliases/'mountpoint').is_symlink())
        self.assertEqual(os.readlink(aliases/'mountpoint'),'../bin/busybox')
        self.assertEqual(real.read_bytes(),b'package-owned executable')
        package.busybox_aliases(self.root,['mountpoint'])
        self.assertTrue((aliases/'mountpoint').is_symlink())

    def test_applet_path_cannot_escape_generated_aliases(self):
        with self.assertRaisesRegex(ValueError,'Invalid busybox applet'):
            package.busybox_aliases(self.root,['../outside'])
        self.assertFalse((self.root/'opt/mu300/outside').exists())

    def test_root_archive_keeps_mount_points_without_runtime_files(self):
        for name in ['tmp/failed-test/config', 'run/modem/state', 'tmp2/keep', 'etc/mu300/model']:
            path=self.root/name;path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text('fixture')
        output=self.work/'root.tar.gz'
        with package.tarfile.open(output,'w:gz') as archive:
            for path in self.root.iterdir():
                archive.add(path,arcname=path.name,filter=package.root_archive_member)
        with package.tarfile.open(output) as archive:
            names=set(archive.getnames())
            self.assertIn('tmp',names);self.assertIn('run',names)
            self.assertIn('tmp2/keep',names);self.assertIn('etc/mu300/model',names)
            self.assertFalse(any(n.startswith(('tmp/','run/')) for n in names))

    def test_boot_validation_uses_the_selected_layout(self):
        config = json.loads((TOP/'tools/build-layout.json').read_text())
        config['kernel_objects'] = '{workspace}/selected-objects'
        config['boot_templates'] = '{workspace}/selected-templates'
        selected = self.work/'selected.json'
        selected.write_text(json.dumps(config))
        original = package.runpy.run_path

        def inspect_inputs(paths):
            self.assertEqual(paths['kernel_objects'], self.work/'selected-objects')
            self.assertEqual(paths['boot_templates'], self.work/'selected-templates')
            raise SourceCopyReached

        def load(path, *args, **kwargs):
            result = original(path, *args, **kwargs)
            if Path(path) == TOP/'tools/u30pro-build.py':
                result['check_sources'] = mock.Mock()
                result['check_inputs'] = inspect_inputs
            return result

        with mock.patch.dict(os.environ, {'U30PRO_BUILD_CONFIG': str(selected)}), \
                mock.patch.object(package.runpy, 'run_path', side_effect=load), \
                self.assertRaises(SourceCopyReached):
            package.canonical_boot()


@unittest.skipUnless(os.name == 'posix', 'firmware staging runs on Linux')
class ThemeAssembly(unittest.TestCase):
    def test_dashboard_and_collector_are_installed_and_audited(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            target = mock.Mock(return_value="luci.themes=internal\nluci.themes.Maofan='/luci-static/maofan'\n/luci-static/maofan\n")
            package.THEME['install'](root, target, package.copy_tree)
            package.enable_service(root, 'maofan-collector')
            package.THEME['audit'](root, target)

            menu = root/'usr/share/luci/menu.d/zzz-luci-app-maofan.json'
            self.assertEqual(json.loads(menu.read_text())['admin/dashboard']['action']['path'], 'maofan/overview')
            self.assertIn("option collector '1'", (root/'etc/config/maofan').read_text())
            self.assertIn("option wan 'wan'", (root/'etc/config/maofan').read_text())

            (root/'etc/rc.d/S95maofan-collector').unlink()
            with self.assertRaisesRegex(ValueError, 'collector link'):
                package.THEME['audit'](root, target)
            package.enable_service(root, 'maofan-collector')
            (root/'www/luci-static/bootstrap').mkdir()
            with self.assertRaisesRegex(ValueError, 'alternate LuCI theme'):
                package.THEME['audit'](root, target)


if __name__ == '__main__':
    unittest.main()
