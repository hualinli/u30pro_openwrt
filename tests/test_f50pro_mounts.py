"""Real Linux SquashFS/overlay/reset/fallback, in a private mount namespace.

Synthetic roots only. No router, networking, NV or boot-partition access.
Run via build-release.py run -- unshare -m --propagation private
env F50PRO_MOUNT_TEST=1 python3 -m unittest discover -s tests -p test_f50pro_mounts.py
"""
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import shlex
import stat
import subprocess
import tempfile
import unittest

TOP=Path(__file__).resolve().parents[1]
api=runpy.run_path(str(TOP/'devices/f50pro/system/f50pro-system.py'))
builder=runpy.run_path(str(TOP/'tools/f50pro-system-image.py'))


def run(*args):return subprocess.run(args,check=True,capture_output=True,text=True).stdout


@unittest.skipUnless(os.environ.get('F50PRO_MOUNT_TEST')=='1','requires isolated Linux mount namespace')
class MountedRoot(unittest.TestCase):
    def test_runtime_mount_permissions_from_production_bootstraps(self):
        with tempfile.TemporaryDirectory(prefix='f50pro-run-mount-') as temp:
            for name in ('platforms/ums9632/init','devices/f50pro/ram-init','boot/init'):
                with self.subTest(bootstrap=name):
                    source=(TOP/name).read_text()
                    line=next(line for line in source.splitlines()
                              if line.startswith('mount -t tmpfs ') and line.endswith(' /run'))
                    command=shlex.split(line);command[-1]=temp
                    run(*command)
                    try:
                        self.assertEqual(stat.S_IMODE(Path(temp).stat().st_mode),0o755)
                        flags=os.statvfs(temp).f_flag
                        self.assertTrue(flags & os.ST_NOSUID)
                        self.assertTrue(flags & os.ST_NODEV)
                    finally:run('umount',temp)

    def test_real_overlay_trial_reset_and_corrupt_candidate_fallback(self):
        with tempfile.TemporaryDirectory(prefix='f50pro-mount-') as temp:
            p=Path(temp);root=p/'loader';root.mkdir()
            for d in ('bin','etc','disk','newroot','run','proc','dev','tmp','hostbin','f50pro-rom'):(root/d).mkdir()
            # A tiny loader fixture: host BusyBox and its own shared libraries.
            busy=shutil.which('busybox');shutil.copy2(busy,root/'hostbin/busybox')
            for lib in re.findall(r'(/[A-Za-z0-9_./+-]+)',run('ldd',busy)):
                src=Path(lib)
                if src.is_file():
                    dst=root/src.relative_to('/');dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,dst)
            for name in ('sh','mount','umount','mkdir','cat','readlink','sha256sum','cut','wc','mv','rm','sync','uname','chmod','touch'):
                (root/'bin'/name).symlink_to('/hostbin/busybox')
            shutil.copy2(TOP/'devices/f50pro/system/root.sh',root/'root.sh')
            (root/'etc/f50pro-kernel-sha256').write_text('a'*64+'\n')
            ext4=p/'container.ext4'
            with ext4.open('wb') as f:f.truncate(96<<20)
            run('mkfs.ext4','-q','-F',str(ext4));run('mount','-o','loop',str(ext4),str(root/'disk'))
            run('mount','-t','proc','proc',str(root/'proc'))
            # Isolate /dev; expose only loop devices needed for regular images.
            run('mount','-t','tmpfs','tmpfs',str(root/'dev'))
            os.mknod(root/'dev/null',0o20666,os.makedev(1,3))
            os.mknod(root/'dev/loop-control',0o20600,os.makedev(10,237))
            for n in range(256):os.mknod(root/f'dev/loop{n}',0o60600,os.makedev(7,n))
            mounted=[]
            def loader():
                run('chroot',str(root),'/bin/sh','-ec','PATH=/bin; export PATH; . /root.sh; f50_root_start')
                mounted[:]=['newroot/opt/mu300/vendor/u30pro','newroot/overlay','newroot/rom','newroot']
            def unmount_root():
                for d in mounted:run('umount',str(root/d))
                mounted.clear()
            try:
                legacy=root/'disk/openwrt';(legacy/'etc/mu300').mkdir(parents=True);(legacy/'etc/mu300/model').write_text('f50pro\n')
                vendor=legacy/'opt/mu300/vendor/u30pro/modem';vendor.mkdir(parents=True);(vendor/'map.tsv').write_text('factory-runtime\n')
                (legacy/'sbin').mkdir();(legacy/'sbin/init').write_text('legacy');(legacy/'sbin/init').chmod(0o755)
                store=api['Store'](root/'disk');store.base.mkdir()
                for d in ('releases','data','device'):(store.base/d).mkdir()
                store.initialize()
                source=p/'source';source.mkdir()
                for path,data in {'etc/mu300/model':'f50pro\n','etc/mu300/platform':'u30pro\n',
                     'etc/config/test':'factory\n','etc/uci-defaults/90-mu300':'#!/bin/sh\nprintf overwritten > "$F50_TEST_ROOT/etc/config/test"\n','sbin/init':'#!/bin/sh\n',
                     'sbin/sysupgrade':'#!/bin/sh\nexit 0\n','bin/busybox':'fixture','usr/sbin/u30-modemd':'fixture','lib/modules/test/modem.ko':'fixture'}.items():
                    dest=source/path;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_text(data);dest.chmod(0o755)
                policies = ('96-mu300-wifi-ciphers', '97-unisoc-upgrade-policy',
                            '99-disable-channel-analysis', '99-unisoc-wifi-widths')
                (source/'www').mkdir()
                for name in policies:
                    (source/'www'/name).write_text('upstream view')
                    (source/'etc/uci-defaults'/name).write_text(
                        'printf patched > "$F50_TEST_ROOT/www/'+name+'"\n')
                builder['install_runtime'](source)
                first=p/'first';m=builder['build'](source,first,'test','a'*64)
                # Loader uses the running kernel release; production manifests
                # use the target release. This fixture runs on the host kernel.
                m['kernel_release']=os.uname().release
                m['files']={k.replace('lib/modules/test/','lib/modules/'+m['kernel_release']+'/'):v for k,v in m['files'].items()}
                # Rebuild using the matching synthetic module tree.
                shutil.rmtree(first);(source/'lib/modules/test').rename(source/'lib/modules'/os.uname().release)
                m=builder['build'](source,first,os.uname().release,'a'*64)
                rid=store.stage(first,(os.uname().release,'a'*64));store.activate(rid)
                loader()
                self.assertEqual(stat.S_IMODE((root/'newroot').stat().st_mode),0o755)
                self.assertEqual((root/'newroot/etc/config/test').read_text(),'factory\n')
                with self.assertRaises(OSError) as error:(root/'newroot/rom/etc/config/test').write_text('bad')
                self.assertEqual(error.exception.errno,errno.EROFS)
                (root/'newroot/etc/config/test').write_text('user\n')
                (root/'newroot/usr/plugin').write_text('user plugin')
                with self.assertRaises(OSError):(root/'newroot/opt/mu300/vendor/u30pro/modem/map.tsv').write_text('bad')
                unmount_root();s=store.state();s[5]='0';store.save(s)
                # An offline reset drops every user generation, preserving ROM.
                original_hash=api['sha'](store.base/'releases'/rid/'system.squashfs')
                api['publish'](store.base/'reset',rid+'\n');loader()
                self.assertEqual(stat.S_IMODE((root/'newroot').stat().st_mode),0o755)
                self.assertEqual((root/'newroot/etc/config/test').read_text(),'factory\n')
                self.assertFalse((root/'newroot/usr/plugin').exists())
                self.assertEqual(len(list((store.base/'data').iterdir())),1)
                self.assertEqual(api['sha'](store.base/'releases'/rid/'system.squashfs'),original_hash)
                unmount_root()
                # New releases retain the old root+data pair. Corrupt a staged
                # candidate after activation: early boot must choose the old one.
                (source/'etc/config/test').write_text('factory2\n');second=p/'second'
                m2=builder['build'](source,second,os.uname().release,'a'*64)
                rid2=store.stage(second,(os.uname().release,'a'*64));store.activate(rid2)
                (store.base/'releases'/rid2/'system.squashfs').write_bytes(b'corrupt')
                loader()
                self.assertEqual(store.state()[1],rid)
                self.assertEqual((root/'newroot/etc/config/test').read_text(),'factory\n')
                self.assertEqual((root/'newroot/opt/mu300/vendor/u30pro/modem/map.tsv').read_text(),'factory-runtime\n')
                unmount_root()
                # A valid image that never reaches management readiness gets
                # two attempts; a later boot restores its previous data too.
                shutil.copyfile(second/'system.squashfs',store.base/'releases'/rid2/'system.squashfs')
                store.activate(rid2)
                for count in (1,2):
                    loader();self.assertEqual(store.state()[5:],['1',str(count)])
                    self.assertEqual((root/'newroot/etc/config/test').read_text(),'factory2\n')
                    unmount_root()
                loader();self.assertEqual(store.state()[1],rid);unmount_root()
                # Interrupted reset after the data rename: resume the durable
                # reset journal instead of booting a half-cleared generation.
                api['publish'](store.base/'reset-in-progress',rid+'\n')
                (store.base/'data').rename(store.base/'reset-data')
                loader();self.assertEqual((root/'newroot/etc/config/test').read_text(),'factory\n')
                self.assertFalse((store.base/'reset-data').exists());unmount_root()
                # Real overlay preservation: executed defaults must not overwrite
                # retained settings; a new named migration must still execute.
                loader()
                (root/'newroot/etc/uci-defaults/90-mu300').unlink()
                for name in policies:
                    (root/'newroot/www'/name).write_text('old overlay policy')
                    (root/'newroot/etc/uci-defaults'/name).unlink()
                (root/'newroot/etc/config/test').write_text('retained custom config')
                (source/'etc/uci-defaults/95-new-migration').write_text('printf migrated > "$F50_TEST_ROOT/etc/config/migration"\n')
                builder['install_runtime'](source)
                third=p/'third';builder['build'](source,third,os.uname().release,'a'*64)
                rid3=store.stage(third,(os.uname().release,'a'*64))
                store.activate(rid3,True,root/'newroot');unmount_root();loader()
                for name in policies:
                    self.assertEqual((root/'newroot/www'/name).read_text(),'upstream view')
                for script in sorted((root/'newroot/etc/uci-defaults').iterdir()):
                    subprocess.run(['sh',str(script)],env={**os.environ,'F50_TEST_ROOT':str(root/'newroot')},check=True)
                    script.unlink()  # OpenWrt's boot hook creates the overlay whiteout.
                self.assertEqual((root/'newroot/etc/config/test').read_text(),'retained custom config')
                self.assertEqual((root/'newroot/etc/config/migration').read_text(),'migrated')
                for name in policies:
                    self.assertEqual((root/'newroot/www'/name).read_text(),'patched')
                unmount_root()
            finally:
                for d in mounted:subprocess.run(['umount',str(root/d)],capture_output=True)
                for d in ('dev','proc','disk'):subprocess.run(['umount',str(root/d)],check=True,capture_output=True)


if __name__=='__main__':unittest.main()
