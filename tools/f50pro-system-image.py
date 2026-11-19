#!/usr/bin/env python3
"""Build an F50 Pro root-only release from the existing, verified root staging."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import tarfile

TOP = Path(__file__).resolve().parents[1]
SOURCE = TOP/'devices/f50pro/system'
RUNTIME = {'f50pro-system.py':'usr/libexec/f50pro-system.py',
           'command':'usr/sbin/f50pro-system','service':'etc/init.d/f50pro-system',
           'firstboot':'sbin/firstboot','sysupgrade':'sbin/sysupgrade'}


def install_runtime(root):
    root = Path(root)
    path=root/'sbin/sysupgrade';saved=root/'usr/libexec/f50pro-legacy-sysupgrade'
    if path.exists() and not saved.exists():
        if path.read_bytes()==(SOURCE/'sysupgrade').read_bytes(): raise ValueError('Missing original backup helper')
        saved.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(path,saved);saved.chmod(0o755)
    inventory=root/'usr/share/f50pro-system/defaults.json'
    inventory.parent.mkdir(parents=True,exist_ok=True)
    inventory.write_text(json.dumps(sorted(p.name for p in (root/'etc/uci-defaults').glob('*') if p.is_file()))+'\n')
    for source, target in RUNTIME.items():
        dest = root/target;dest.parent.mkdir(parents=True,exist_ok=True)
        if dest.is_symlink(): dest.unlink()
        shutil.copyfile(SOURCE/source,dest);dest.chmod(0o755)
    # Both standard reset entry points must only schedule data-layer reset.
    reset=root/'sbin/jffs2reset'
    reset.unlink(missing_ok=True);reset.symlink_to('firstboot')
    for p in ('rom','overlay','mnt/mu300-disk'): (root/p).mkdir(parents=True,exist_ok=True)
    (root/'etc/f50pro-system-layout').write_text('F50PRO_ROOT_V1\n')
    (root/'etc/mu300').mkdir(parents=True,exist_ok=True)
    (root/'etc/mu300/default-boot').write_text('linux\n')
    # The shared installer stages this page with the legacy patch plugin.
    (root/'usr/share/luci/menu.d/unisoc-ota.json').unlink(missing_ok=True)
    # Both layouts reject the legacy file-patch OTA as well as disk flashing.
    rpc=root/'usr/libexec/rpcd/unisoc-ota'
    rpc.parent.mkdir(parents=True,exist_ok=True)
    rpc.write_text('''#!/bin/sh
case $1 in
    list) echo '{"status":{}}';;
    *) echo '{"error":"F50 Pro: use f50pro-system releases"}';;
esac
''');rpc.chmod(0o755)


def restore_runtime(root, baseline):
    """Restore owned entrypoints from the registered baseline on product switch."""
    root=Path(root)
    if not (root/'etc/f50pro-system-layout').exists():return
    needed={'sbin/firstboot','sbin/jffs2reset','sbin/sysupgrade'}
    with tarfile.open(baseline) as archive:
        found={m.name.removeprefix('./'):m for m in archive.getmembers() if m.name.removeprefix('./') in needed}
        if set(found)!=needed:raise ValueError('Registered baseline lacks reset/upgrade entrypoints')
        for name,member in found.items():
            dest=root/name;dest.unlink(missing_ok=True)
            if member.issym():dest.symlink_to(member.linkname)
            elif member.isfile():dest.write_bytes(archive.extractfile(member).read());dest.chmod(member.mode)
            else:raise ValueError('Unexpected baseline entry: '+name)
    for name in (*RUNTIME.values(),'etc/f50pro-system-layout','usr/libexec/f50pro-legacy-sysupgrade'):
        if name not in needed:(root/name).unlink(missing_ok=True)
    for link in (root/'etc/rc.d').glob('*f50pro-system'):
        if link.is_symlink() and str(link.readlink())=='../init.d/f50pro-system':link.unlink()


def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for b in iter(lambda:f.read(1<<20),b''):h.update(b)
    return h.hexdigest()


def build(root, destination, kernel_release, kernel_sha256):
    root,destination=Path(root),Path(destination)
    if (root/'etc/mu300/model').read_text().strip()!='f50pro':raise ValueError('F50 Pro root required')
    for source,target in RUNTIME.items():
        if (root/target).read_bytes()!=(SOURCE/source).read_bytes():raise ValueError('Stale immutable runtime: '+target)
    if destination.exists():raise ValueError('Release destination already exists')
    if not shutil.which('mksquashfs'):raise ValueError('Install squashfs-tools on build host')
    destination.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.f50pro-system-',dir=destination.parent) as temp:
        folder=Path(temp)
        excludes=folder/'exclude';excludes.write_text('tmp/*\nrun/*\nrom/*\noverlay/*\nmnt/*\n')
        subprocess.run(['mksquashfs',str(root),str(folder/'system.squashfs'),'-noappend','-comp','gzip',
                        '-no-progress','-processors','2','-wildcards','-ef',str(excludes)],check=True)
        excludes.unlink()
        files={}
        names=['etc/mu300/model','etc/mu300/platform','etc/f50pro-system-layout',
               'usr/libexec/f50pro-system.py','bin/busybox','usr/sbin/u30-modemd']
        names += [p.relative_to(root).as_posix() for p in (root/'lib/modules'/kernel_release).rglob('*.ko')]
        if len(names)==6:raise ValueError('Missing matching kernel modules')
        for p in names:files[p]=digest(root/p)
        image=folder/'system.squashfs';h=digest(image)
        m={'format':1,'product':'f50pro','id':'s-'+h,'sha256':h,'bytes':image.stat().st_size,
           'kernel_release':kernel_release,'kernel_sha256':kernel_sha256,'files':files}
        (folder/'manifest.json').write_text(json.dumps(m,indent=2)+'\n')
        # A real read-only mount is required before publishing the artifact.
        runtime=runpy.run_path(str(SOURCE/'f50pro-system.py'))
        with runtime['trial_mount'](folder):pass
        os.rename(folder,destination);Path(temp).mkdir()
    return m


def main():
    if os.environ.get('U30PRO_BUILD_LOCKED')!='1':raise ValueError('Use build-release.py run')
    package=runpy.run_path(str(TOP/'tools/u30pro-package.py'))
    package['owned']();root=package['ROOT'];stage=package['STAGE']
    if package['MODEL']['id']!='f50pro':raise ValueError('Select --profiles f50pro-6.12')
    if json.loads((stage/'state.json').read_text())['step'] not in ('root-ready','packaged'):
        raise ValueError('Finalize the current root first')
    package['require_dnsmasq_full']()
    report=package['verified_kernel']()
    config=(Path(package['KERNEL'])/'.config').read_text()
    for flag in ('CONFIG_SQUASHFS=y','CONFIG_SQUASHFS_ZLIB=y','CONFIG_OVERLAY_FS=y'):
        if flag not in config.splitlines():raise ValueError('Missing kernel capability: '+flag)
    package['canonical_boot']()
    identity=runpy.run_path(str(TOP/'tools/release-identity.py'))['identify'](TOP,'f50pro',report['version'])
    output=TOP/'release'/('f50pro-system-'+identity['image_version'])
    m=build(root,output,report['version'],digest(stage/'Image.wrapped'))
    shutil.copyfile(stage/'boot-linux.img',output/'transition-boot.img')
    (output/'README.txt').write_text('F50 Pro root-v1 release. Install the matching transition firmware/boot adapter first.\n'
        'Then: f50pro-system stage DIRECTORY; f50pro-system activate ID --confirm; reboot.\n'
        'The updater never writes boot partitions. Retain old releases and the legacy root.\n')
    print(json.dumps({'directory':str(output),'id':m['id'],'hardware_tested':False}))


if __name__=='__main__':main()
