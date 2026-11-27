"""Exercise retained-root Wi-Fi package replacement and interrupted recovery."""
import hashlib
import json
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch

TOP = Path(__file__).resolve().parents[1]
WIFI = runpy.run_path(str(TOP/'tools/f50pro-wifi.py'))


class Install(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.root = self.work/'root'
        self.shared = self.work/'shared-patches.json'
        self.journal = self.work/WIFI['INSTALL_JOURNAL']
        self.receipt = self.root/WIFI['RECEIPT']
        self.targets = {f'patch-{i}': name for i, name in enumerate(sorted(WIFI['COMPOSED']))}
        self.receipt.parent.mkdir(parents=True)
        self.receipt.write_text('{"old": true}\n')
        old = {}
        for patch_name, name in self.targets.items():
            target = self.root/name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text('previous composed output')
            old[patch_name] = {'patch': 'old source', 'result': WIFI['digest'](target)}
        self.shared.write_text(json.dumps({**old, 'unrelated': {'result': 'preserved'}}))
        self.old_shared = self.shared.read_bytes()
        self.old_receipt = self.receipt.read_bytes()
        self.info = {
            'inputs': {'revision': 'current'},
            'apks': {name: {'name': name+'-1.apk'} for name in WIFI['PACKAGES']},
            'files': {name: hashlib.sha256(b'new APK file').hexdigest()
                      for names in WIFI['PAYLOADS'].values() for name in names},
        }

    def install(self, apk):
        install = WIFI['install']
        with patch.dict(install.__globals__, {'inspect_artifacts': lambda output: self.info}):
            with patch.object(subprocess, 'run', side_effect=apk):
                install(self.root, self.work, 'image', self.shared, self.targets)

    def write_packages(self, *args, **kwargs):
        for name in self.info['files']:
            target = self.root/name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b'new APK file')
        db = self.root/'lib/apk/db/installed'
        db.parent.mkdir(parents=True)
        db.write_text(''.join(f'P:{name}\nV:1\n\n' for name in WIFI['PACKAGES']))

    def test_old_composed_result_checked_before_apk(self):
        (self.root/next(iter(self.targets.values()))).write_text('modified')
        with self.assertRaisesRegex(ValueError, 'Previous Wi-Fi patch result differs'):
            self.install(lambda *args, **kwargs: self.fail('called apk with unverified prior output'))
        self.assertEqual(self.shared.read_bytes(), self.old_shared)
        self.assertEqual(self.receipt.read_bytes(), self.old_receipt)
        self.assertFalse(self.journal.exists())

    def test_failure_preserves_receipts_and_known_partial_install_can_resume(self):
        def partial(*args, **kwargs):
            (self.root/next(iter(self.targets.values()))).write_bytes(b'new APK file')
            raise subprocess.CalledProcessError(1, 'apk')

        with self.assertRaises(subprocess.CalledProcessError):
            self.install(partial)
        self.assertEqual(self.shared.read_bytes(), self.old_shared)
        self.assertEqual(self.receipt.read_bytes(), self.old_receipt)
        self.assertTrue(self.journal.exists())
        self.install(self.write_packages)
        self.assertEqual(json.loads(self.receipt.read_text()), self.info)
        self.assertEqual(json.loads(self.shared.read_text()), {'unrelated': {'result': 'preserved'}})
        self.assertFalse(self.journal.exists())

    def test_missing_sdk_reports_registered_input(self):
        with self.assertRaisesRegex(ValueError, 'registered OpenWrt SDK'):
            WIFI['registered_sdk'](self.work)

    def test_active_feed_override_cannot_switch_to_branch_tip(self):
        config = self.work/'feeds.conf.default'
        config.write_text(''.join(
            f'src-git {feed} https://example.invalid/{feed}.git^{revision}\n'
            for feed, revision in WIFI['FEED_PINS'].items()))
        WIFI['verify_feeds'](self.work)
        (self.work/'feeds.conf').write_text(
            'src-git base https://example.invalid/base.git;openwrt-25.12\n')
        with self.assertRaisesRegex(ValueError, 'Unpinned SDK feed: base'):
            WIFI['verify_feeds'](self.work)
