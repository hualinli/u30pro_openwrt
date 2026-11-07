"""Root selection corruption, transactional staging and rollback boundaries."""
import hashlib
import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

TOP=Path(__file__).resolve().parents[1]
api=runpy.run_path(str(TOP/'devices/f50pro/system/f50pro-system.py'))
Store=api['Store']; FORMAT=api['FORMAT']
RID='s-'+'a'*64; GID='d-'+'b'*32


class State(unittest.TestCase):
    def test_finds_same_filesystem_container_mount_and_unescapes_paths(self):
        with tempfile.TemporaryDirectory() as d:
            table=Path(d)/'mountinfo'
            table.write_text('20 1 179:84 /openwrt / rw - ext4 /dev/mmcblk0p84 rw\n'
                             '21 20 179:84 / /mnt/mu300-disk rw - ext4 /dev/mmcblk0p84 rw\n'
                             '22 20 179:84 / /mnt/test\\040disk rw - ext4 /dev/mmcblk0p84 rw\n')
            self.assertEqual(api['mount_record']('/mnt/mu300-disk',table),('179:84','ext4'))
            self.assertEqual(api['mount_record']('/mnt/test disk',table),('179:84','ext4'))
            self.assertIsNone(api['mount_record']('/not-mounted',table))
    def test_rejects_corrupt_and_path_traversing_selection(self):
        valid=[FORMAT,RID,GID,'legacy','legacy','1','0']
        self.assertEqual(api['state_parse']('\n'.join(valid)+'\n'),valid)
        for index,value in ((0,'unknown'),(1,'../../openwrt'),(2,'../data'),(3,'legacy\nextra'),(5,'true'),(6,'99')):
            invalid=valid.copy();invalid[index]=value
            with self.subTest(index=index),self.assertRaises(ValueError):api['state_parse']('\n'.join(invalid))

    def test_atomic_selection_keeps_previous_generation(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(d);s.base.mkdir();(s.base/'data').mkdir()
            s.save([FORMAT,'legacy','legacy','-','-','0','0'])
            with patch.dict(Store.activate.__globals__,trial_mount=lambda _:DummyMount()):s.activate(RID)
            selected=s.state()
            self.assertEqual(selected[1],RID);self.assertEqual(selected[3:5],['legacy','legacy'])
            self.assertTrue((s.base/'data'/selected[2]/'upper').is_dir())
            with self.assertRaises(ValueError):s.rollback()
            selected[5]='0';s.save(selected);s.rollback()
            self.assertEqual(s.state()[1:5],['legacy','legacy',RID,selected[2]])

    def test_failed_trial_does_not_change_selection_or_create_data(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(d);s.base.mkdir();(s.base/'data').mkdir()
            original=[FORMAT,'legacy','legacy','-','-','0','0'];s.save(original)
            with patch.dict(Store.activate.__globals__,trial_mount=lambda _:FailMount()),self.assertRaises(ValueError):s.activate(RID)
            self.assertEqual(s.state(),original);self.assertEqual(list((s.base/'data').iterdir()),[])

    def test_symlinked_store_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d)/'f50pro-system').symlink_to('/tmp')
            with self.assertRaises(ValueError):Store(d)

    def test_manifest_refuses_changed_image_and_unsafe_members(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);image=p/'system.squashfs';image.write_bytes(b'x'*8192);h=hashlib.sha256(image.read_bytes()).hexdigest()
            m={'format':1,'product':'f50pro','id':'s-'+h,'sha256':h,'bytes':8192,'kernel_release':'test','kernel_sha256':'b'*64,
               'files':{k:'c'*64 for k in ('etc/mu300/model','etc/mu300/platform','etc/f50pro-system-layout','usr/libexec/f50pro-system.py','bin/busybox','usr/sbin/u30-modemd','lib/modules/test/modem.ko')}}
            (p/'manifest.json').write_text(json.dumps(m));self.assertEqual(api['manifest'](p),m)
            m['files']['../../etc/passwd']='c'*64;(p/'manifest.json').write_text(json.dumps(m))
            with self.assertRaises(ValueError):api['manifest'](p)
            del m['files']['../../etc/passwd'];(p/'manifest.json').write_text(json.dumps(m));image.write_bytes(b'y'*8192)
            with self.assertRaises(ValueError):api['manifest'](p)


class DummyMount:
    def __enter__(self):return {}
    def __exit__(self,*_):pass


class FailMount(DummyMount):
    def __enter__(self):raise ValueError('corrupt mounted init')


if __name__=='__main__':unittest.main()
