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

    def test_retired_reset_probe_fails_before_kernel_tree_or_download_access(self):
        for stage in ('0','1','14','invalid'):
            with self.subTest(stage=stage),tempfile.TemporaryDirectory() as d:
                result=subprocess.run(['/bin/bash',str(TOP/'upstream/build.sh')],cwd=d,
                    env={'PATH':'/nonexistent','MU300_PROBE_STAGE':stage},capture_output=True,text=True)
                self.assertEqual(result.returncode,2,result.stderr)
                self.assertIn('Retired MU300 boot-reset probe',result.stderr)
                self.assertIn('f50pro-6.12',result.stderr)
                self.assertEqual(list(Path(d).iterdir()),[])

    def test_install_build_is_rejected_before_prompts_or_device_access(self):
        for args in (['--build'],['--check','--build'],['--prebuilt','--build']):
            with self.subTest(args=args),tempfile.TemporaryDirectory() as d:
                result=subprocess.run(['/bin/sh',str(TOP/'install.sh'),*args],cwd=d,env={'PATH':'/nonexistent'},capture_output=True,text=True)
                self.assertEqual(result.returncode,2,result.stderr)
                self.assertIn('f50pro-6.12',result.stderr)
                self.assertEqual(list(Path(d).iterdir()),[])
