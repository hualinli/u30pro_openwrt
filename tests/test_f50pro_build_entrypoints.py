"""Retired product builders fail before downloading, deleting or assembling."""
from pathlib import Path
import subprocess
import tempfile
import unittest

TOP=Path(__file__).resolve().parents[1]


class Entrypoints(unittest.TestCase):
    def test_legacy_builders_fail_before_any_work(self):
        for name in ('openwrt/build-rootfs.sh','tools/make-release.sh','tools/build-openwrt-tf-magisk.sh'):
            with self.subTest(name=name),tempfile.TemporaryDirectory() as d:
                result=subprocess.run(['/bin/sh',str(TOP/name)],cwd=d,env={'PATH':'/nonexistent'},capture_output=True,text=True)
                self.assertEqual(result.returncode,2,result.stderr)
                self.assertIn('f50pro-6.12',result.stderr)
                self.assertEqual(list(Path(d).iterdir()),[])
