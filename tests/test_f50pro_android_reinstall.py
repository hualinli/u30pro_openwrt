"""Local Android orchestration against a synthetic MU3356 transport."""
import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

TOP = Path(__file__).resolve().parents[1]
install = runpy.run_path(str(TOP/'android/f50pro-reinstall/install.py'))
codec = runpy.run_path(str(TOP/'installer/runtime/luci-app-unisoc-ota/root/usr/lib/unisoc-ota/boot.py'))


class Device:
    slot = 'b'

    def __init__(self, work, *, bad_root=False, slot_change=False):
        self.t = work
        self.bad_root = bad_root
        self.slot_change = slot_change
        self.events = []
        self.calls = 0

    def install_inputs(self):
        self.events.append('inputs')

    def preflight(self):
        self.events.append('preflight')
        return '/dev/block/mmcblk0p98', 'f'*32, '4194304'

    def live(self):
        self.calls += 1
        return b'changed' if self.slot_change and self.calls == 2 else b'original'

    def put(self, text, filename):
        assert filename == 'desktop-settings.env'
        assert 'DESKTOP_MODE=part' in text

    def run(self, command):
        if 'android-image.sh' in command:
            self.events.append('image')
            (self.t/'openwrt.ext4.new').write_bytes(b'synthesized ext4')
            return 'IMAGE-INSTALLED partition-write\n'
        assert 'android-write-part.sh' in command
        self.events.append('root-write')
        return '' if self.bad_root else 'ROOT-VERIFIED\n'


class Reinstall(unittest.TestCase):
    def execute(self, fixture, *, inspection=False, **flags):
        package = fixture/'package'
        (package/'android').mkdir(parents=True)
        (package/'android/reinstall.json').write_text(json.dumps({'kernel':'6.12.94-f50'}))
        (package/'payload').mkdir()
        (package/'payload/boot-linux.img').write_bytes(b'boot')
        device = Device(fixture, **flags)

        def native(android,boot,bcb,root,gui,*,dry_run=False,before_write='',disk_images=False):
            self.assertEqual(bcb,b'new-bcb')
            self.assertTrue(disk_images)
            if not dry_run:
                self.assertIn('dd if=/dev/block/by-name/misc',before_write)
                self.assertNotIn('misc-before.bin',before_write)
            android.events.append('native-probe' if dry_run else 'boot-write')

        def load(path):
            return {
                'boot_control.py': {'trial_control':lambda *_: None},
                'boot_image.py': {'build':lambda *_,**kw:b'new-boot','boot_control':lambda *_:b'new-bcb'},
                'native_u30pro.py': {'flash':native},
            }[path.name]

        error = None
        try:
            with patch.dict(install['reinstall'].__globals__,load=load,say=lambda _:None):
                install['reinstall'](device,package,inspection=inspection)
        except ValueError as exc:
            error = str(exc)
        return device.events, error

    def test_commit_follows_root_readback(self):
        with tempfile.TemporaryDirectory() as temp:
            events,error = self.execute(Path(temp))
            self.assertIsNone(error)
            self.assertEqual(events, ['inputs','preflight','native-probe','image','preflight','root-write','boot-write'])

    def test_probe_and_failed_root_cannot_commit_boot(self):
        for flags in ({'inspection':True},{'bad_root':True},{'slot_change':True}):
            with self.subTest(flags=flags),tempfile.TemporaryDirectory() as temp:
                events,error = self.execute(Path(temp),**flags)
                self.assertNotIn('boot-write',events)
                if flags.get('inspection') or flags.get('slot_change'):
                    self.assertNotIn('root-write',events)
                self.assertEqual(error is None, bool(flags.get('inspection')))

    def test_literal_lz4_is_decoded_by_native_codec(self):
        data = b'ARM64 boot initramfs\0'*910
        frame = install['lz4_literals'](data)
        self.assertEqual(frame[:4],codec['MAGIC'])
        self.assertEqual(codec['block_decode_python'](frame[8:]),data)


if __name__ == '__main__':
    unittest.main()
