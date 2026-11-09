"""Do not install stale or escaped binary artifacts after editing the patch."""
import json
import os
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

TOP = Path(__file__).resolve().parents[1]


class IwinfoArtifacts(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        with patch.dict(os.environ, U30PRO_WORKSPACE=self.temp.name):
            self.api = runpy.run_path(str(TOP/'tools/u30pro-iwinfo.py'))
        self.out = self.api['OUT']
        self.out.mkdir(parents=True)
        for name in ('libiwinfo-aic.apk', 'libiwinfo-original.apk', 'libiwinfo.so.20230701'):
            (self.out/name).write_bytes(name.encode())
        self.receipt = {'inputs': self.api['identity'](), 'files': {
            p.name: self.api['sha'](p) for p in self.out.iterdir()}}
        self.save()

    def save(self):
        (self.out/'build.json').write_text(json.dumps(self.receipt))

    def test_verified_manifest(self):
        self.assertEqual(self.api['verified_packages'](), [self.out/'libiwinfo-aic.apk'])

    def test_stale_patch(self):
        self.receipt['inputs']['patch_sha256'] = '0'*64
        self.save()
        with self.assertRaisesRegex(ValueError, 'sources changed'):
            self.api['verified_packages']()

    def test_changed_library(self):
        (self.out/'libiwinfo.so.20230701').write_bytes(b'other build')
        with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
            self.api['verified_packages']()

    def test_unexpected_manifest_path(self):
        self.receipt['files']['../outside'] = '0'*64
        self.save()
        with self.assertRaisesRegex(ValueError, 'Unexpected'):
            self.api['verified_packages']()

    def test_symlink_is_not_a_verified_output(self):
        library = self.out/'libiwinfo.so.20230701'
        library.unlink()
        library.symlink_to(self.out/'libiwinfo-aic.apk')
        with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
            self.api['verified_packages']()


if __name__ == '__main__':
    unittest.main()
