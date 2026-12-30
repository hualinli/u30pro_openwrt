"""Offline Android upgrade fixtures. No adb, mounts or block devices."""
import io
import json
from pathlib import Path
import runpy
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import Mock

TOP = Path(__file__).resolve().parents[1]
kernel = runpy.run_path(str(TOP/'desktop/f50pro_kernel.py'))
installer = runpy.run_path(str(TOP/'desktop/installer.py'))
sha = kernel['sha']
version = '6.12.94-u30pro-p1'
module = f'lib/modules/{version}/extra/sipc-core.ko'
rom = b'hsqs' + b'X'*5000
new = sha(rom)
old = sha(b'old')
generation = 'd-'+'1'*32


class KernelUpgrade(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.disk = disk = Path(tmp.name)
        self.base = base = disk/'f50pro-system'
        self.upper = base/'data'/generation/'upper'
        self.proof = disk/'openwrt'/module
        release = base/'releases'/('s-'+old)
        for path in (release, self.upper/'etc/config', self.upper/'usr/bin',
                     self.upper.parent/'work', base/'device/vendor', self.proof.parent,
                     disk/'boot', disk/'.mu300', disk/'payload'):
            path.mkdir(parents=True)
        self.proof.write_bytes(b'prior')
        (disk/'.mu300/boot-os').write_text('openwrt')
        (disk/'boot/installed.kernel').write_text(version)
        (self.upper/'etc/config/network').write_bytes(b'private settings')
        (self.upper/'usr/bin/plugin').write_bytes(b'plugin')
        (release/'boot').write_text(f'{version}\n{sha(b"previous")}\n{old}\n')
        (release/'system.squashfs').write_bytes(b'old')
        self.state = base/'state'
        self.before = f'F50PRO_ROOT_V1\ns-{old}\n{generation}\n-\n-\n0\n0\n'
        self.state.write_text(self.before)
        self.archive = disk/'payload.tar.gz'
        meta = dict(product='f50pro', format=1, id='s-'+new, sha256=new,
                    kernel_release=version, kernel_sha256=sha(b'new'), bytes=len(rom),
                    files={module:sha(b'proof'), 'etc/f50pro-system-layout':sha(b'F50PRO_ROOT_V1\n')})
        with tarfile.open(self.archive, 'w:gz') as tar:
            for name, data in {
                'etc/mu300/model':b'f50pro', 'etc/mu300/platform':b'u30pro',
                'f50pro-clean/system.squashfs':rom, module:b'proof',
                'f50pro-clean/manifest.json':json.dumps(meta).encode(),
                'f50pro-clean/boot':f'{version}\n{sha(b"new")}\n{new}\n'.encode(),
            }.items():
                item = tarfile.TarInfo(name)
                item.size = len(data)
                tar.addfile(item, io.BytesIO(data))
        values = kernel['prepare'](self.archive, version, sha(b'new'), disk/'payload')
        for path in (disk/'payload').iterdir():
            path.rename(disk/('kernel-'+path.name))
        values.update(disk=disk, base=base, proof=self.proof, T=disk, P=disk,
                      new=base/'releases'/('s-'+new), journal=base/('kernel-'+new),
                      oldkernel=sha(b'previous'))
        self.setup = installer['env'](values)

    def phase(self, command, ok=True):
        result = subprocess.run(['sh','-ec',self.setup+'\n. "$1"\nsync() { :; }\n'+command,
                                 'test',str(TOP/'desktop/f50pro-kernel.sh')],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, ok, result.stderr+result.stdout)

    def test_switch_and_restore(self):
        inode = self.upper.stat().st_ino
        self.phase('k_stage')
        self.assertEqual(self.state.read_text(), self.before)
        self.phase('k_select')
        self.assertEqual(self.state.read_text(), self.before.replace(old,new))
        self.assertEqual(self.proof.read_bytes(), b'proof')
        self.assertEqual(self.upper.stat().st_ino, inode)
        self.assertEqual((self.upper/'etc/config/network').read_bytes(), b'private settings')
        self.assertEqual((self.upper/'usr/bin/plugin').read_bytes(), b'plugin')
        self.phase('k_restore')
        self.assertEqual(self.state.read_text(), self.before)
        self.assertEqual(self.proof.read_bytes(), b'prior')

    def test_partial_select(self):
        self.phase('k_stage; mv "$journal/replacement" "$proof"; k_restore')
        self.assertEqual(self.proof.read_bytes(), b'prior')
        self.assertEqual(self.state.read_text(), self.before)

    def test_bad_staged_rom(self):
        self.phase('k_stage')
        self.phase('echo bad > "$new/system.squashfs"; k_select', False)
        self.assertEqual(self.state.read_text(), self.before)
        self.assertEqual(self.proof.read_bytes(), b'prior')

    def test_conflicts(self):
        for target in (self.base/'reset', self.upper/'lib', self.upper/'usr/lib'):
            target.symlink_to('dangling')
            self.phase('k_stage', False)
            target.unlink()
        (self.upper/'lib/modules').mkdir(parents=True)
        self.phase('k_stage', False)
        self.assertEqual(self.state.read_text(), self.before)

    def test_wrong_kernel(self):
        with self.assertRaisesRegex(ValueError, 'mismatch'):
            kernel['prepare'](self.archive, version, old, self.disk)
        (self.disk/'boot/installed.kernel').write_text('older')
        self.phase('k_stage', False)

    def test_snapshot_requires_byte_identity(self):
        device = Mock(native_backup=self.disk)
        device.download.side_effect = lambda cmd, path, expected_size: path.write_bytes(b'x'*expected_size)
        device.shell.return_value = old
        with self.assertRaisesRegex(ValueError, 'verification failed'):
            kernel['snapshot'](device, 'sda21', 512, installer['digest'])
        self.assertFalse((self.disk/'mu300root.sha256').exists())

    def test_desktop_orders_staging_before_selection(self):
        device = Mock(native_backup=self.disk, slot='a', linux='b')
        (self.disk/'boot_b.bin').write_bytes(bytes(44)+b'loglevel=5\0')
        device.gpt.return_value = {'parts':[dict(name='mu300root', start=9, end=9)]}
        device.shell.side_effect = ['1', '9', sha(b'x'*512)]
        device.live.return_value = b'live'
        device.download.side_effect = lambda cmd, path, expected_size: path.write_bytes(b'x'*expected_size)
        native = Mock()
        native.codec.return_value.native_boot_parts.side_effect = [(b'previous', b''), (b'new', b'')]
        api = dict(installer, boot=Mock(return_value=b'canonical'),
                   payload_file=Mock(return_value=self.archive), confirm=Mock())

        def write(*args, **kwargs):
            self.assertTrue((self.disk/'mu300root.sha256').is_file())
            self.assertIn(sha(b'x'*512), kwargs['before_write'])
            self.assertTrue(kwargs['before_write'].endswith('kernel_phase stage'))
            self.assertEqual(kwargs['before_misc'], 'kernel_phase select\nkernel_phase verify')
            self.assertIn('kernel_phase restore', kwargs['on_failure'])
            self.assertTrue(device.run.call_args.args[0].endswith('kernel_phase check'))
            device.discard_payload.assert_not_called()

        native.flash.side_effect = write
        result = kernel['upgrade'](api, TOP, {'kernel':version}, device,
                                   dict(ROOT='sda21', CID='1'*32), Mock(), native)
        self.assertEqual(result.state, 'success')
        self.assertEqual((self.disk/'mu300root.ext4').read_bytes(), b'x'*512)
        device.discard_payload.assert_called_once()
        device.reboot.assert_not_called()
        native.flash.assert_called_once()

    def test_equal_kernel_writes_only_rom(self):
        device = Mock(native_backup=self.disk, slot='b', linux='a')
        (self.disk/'boot_a.bin').write_bytes(bytes(44)+b'loglevel=5\0')
        device.gpt.return_value = {'parts':[dict(name='mu300root', start=9, end=9)]}
        device.shell.side_effect = ['1', '9', sha(b'x'*512)]
        device.live.return_value = b'live'
        device.download.side_effect = lambda cmd, path, expected_size: path.write_bytes(b'x'*expected_size)
        device.run.side_effect = ['', 'F50PRO-ROM-VERIFIED\n']
        native = Mock()
        native.codec.return_value.native_boot_parts.return_value = (b'new', b'')
        api = dict(installer, boot=Mock(return_value=b'canonical'),
                   payload_file=Mock(return_value=self.archive), confirm=Mock())
        result = kernel['upgrade'](api, TOP, {'kernel':version}, device,
                                   dict(ROOT='sda21', CID='1'*32), Mock(), native)
        self.assertEqual(result.state, 'success')
        native.flash.assert_not_called()
        body = device.run.call_args.args[0]
        self.assertIn('kernel_phase stage', body)
        self.assertIn('kernel_phase select\nkernel_phase verify', body)
        self.assertIn('kernel_phase restore', body)
        self.assertNotIn('of=/dev/', body)
        subprocess.run(['sh', '-n'], input=body, text=True, check=True)

    def test_no_fallback_for_incompatible_packages(self):
        args = Mock(upgrade_kernel=True, format_userdata=False)
        with self.assertRaisesRegex(ValueError, 'complete F50 Pro'):
            installer['install'](args, TOP, dict(product='f50pro', platform='u30pro',
                                                 install_policy='clean-only'))
