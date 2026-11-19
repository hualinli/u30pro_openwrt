"""Upgrade dispatch and runtime installation without executing a disk flasher."""
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

TOP=Path(__file__).resolve().parents[1]


class Upgrade(unittest.TestCase):
    def test_only_backup_list_and_restore_can_reach_original_command(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);helper=root/'stock';helper.write_text('#!/bin/sh\nprintf "backup:%s\\n" "$*"\n');helper.chmod(0o755)
            script=root/'sysupgrade'
            script.write_text((TOP/'devices/f50pro/system/sysupgrade').read_text().replace('/usr/libexec/f50pro-legacy-sysupgrade',str(helper)))
            for args in ([],['image.bin'],['-F','image.bin'],['-b','backup','image'],['-l','image'],['-r'],['--restore-backup',''],['-r','--force'],
                         ['-r','backup','image.bin'],['--restore-backup','backup','--force'],
                         ['-b','one','-r','two']):
                result=subprocess.run(['sh',str(script),*args],capture_output=True,text=True)
                self.assertNotEqual(result.returncode,0,args);self.assertNotIn('backup:',result.stdout)
            for args in (['-b','archive'],['-b','-'],['-l'],['--list-backup'],['--create-backup','archive'],
                         ['-r','archive'],['--restore-backup','/tmp/backup.tar.gz'],['-r','-'],['--restore-backup','-']):
                result=subprocess.run(['sh',str(script),*args],capture_output=True,text=True)
                self.assertEqual(result.returncode,0,result.stderr);self.assertEqual(result.stdout,'backup:'+' '.join(args)+'\n')

    def test_stdin_restore_preserves_the_archive_stream(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);helper=root/'stock'
            helper.write_text('#!/bin/sh\n[ "$1" = --restore-backup ] && [ "$2" = - ] || exit 9\ncat\n');helper.chmod(0o755)
            script=root/'sysupgrade'
            script.write_text((TOP/'devices/f50pro/system/sysupgrade').read_text().replace('/usr/libexec/f50pro-legacy-sysupgrade',str(helper)))
            archive=b'synthetic archive stream\x00with binary data'
            result=subprocess.run(['sh',str(script),'--restore-backup','-'],input=archive,capture_output=True)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(result.stdout,archive)

    def test_install_is_idempotent_and_preserves_stock_backup_helper(self):
        api=runpy.run_path(str(TOP/'tools/f50pro-system-image.py'))
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for name in ('sbin','etc/uci-defaults','usr/share/luci/menu.d'):
                (root/name).mkdir(parents=True)
            (root/'sbin/sysupgrade').write_text('stock command')
            (root/'etc/uci-defaults/90-mu300').write_text('defaults')
            menu=root/'usr/share/luci/menu.d'
            (menu/'unisoc-ota.json').write_text('{"admin/system/unisoc-ota":{}}')
            (menu/'system.json').write_text('{"admin/system/system":{}}')
            api['install_runtime'](root);api['install_runtime'](root)
            self.assertEqual((root/'usr/libexec/f50pro-legacy-sysupgrade').read_text(),'stock command')
            self.assertEqual((root/'sbin/sysupgrade').read_bytes(),(TOP/'devices/f50pro/system/sysupgrade').read_bytes())
            self.assertIn('90-mu300',(root/'usr/share/f50pro-system/defaults.json').read_text())
            self.assertNotIn('proxy.sh',(root/'usr/libexec/rpcd/unisoc-ota').read_text())
            self.assertFalse((menu/'unisoc-ota.json').exists())
            self.assertEqual((menu/'system.json').read_text(),'{"admin/system/system":{}}')


if __name__=='__main__':unittest.main()
