"""Sign the complete ZIP's Android reinstall inputs and stage its ARM64 runtime."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile

TOP = Path(__file__).resolve().parents[1]
SOURCE = TOP/'android/f50pro-reinstall'


def runtime(root, destination):
    # Reuse the verified target Python and its exact OpenWrt shared libraries.
    # This tar contains an interpreter, not a second system or a device dump.
    version = '3.13'
    stdlib = root/f'usr/lib/python{version}'
    binary = root/f'usr/bin/python{version}'
    loader = root/'lib/ld-musl-aarch64.so.1'
    paths = {'bin/python3':binary, 'lib/ld-musl-aarch64.so.1':loader}
    paths.update({p.relative_to(root/'usr').as_posix():p for p in stdlib.rglob('*')
                  if p.is_file() and '__pycache__' not in p.parts and 'site-packages' not in p.parts})
    if not list((stdlib/'encodings').glob('__init__.py*')):
        raise ValueError('Staged ARM64 Python standard library is missing')
    pending = [p for p in paths.values() if p == binary or p.suffix == '.so']
    known = set()
    while pending:
        path = pending.pop()
        for name in re.findall(r'\(NEEDED\).*?\[([^]]+)\]',subprocess.check_output(
                ['readelf','-d',str(path)],text=True)):
            if name in known:
                continue
            known.add(name)
            matched = next((root/d/name for d in ('lib','usr/lib') if (root/d/name).is_file()),None)
            if not matched:
                raise ValueError('Missing local Android installer library '+name)
            paths['lib/'+name] = matched
            pending.append(matched)
    with tarfile.open(destination,'w:gz',compresslevel=6,dereference=True) as archive:
        for name,path in sorted(paths.items()):
            if not path.resolve().is_relative_to(root.resolve()):
                raise ValueError('ARM64 Python input escaped the prepared root')
            archive.add(path,arcname=name,recursive=False)


def sign(stage, root, release, key):
    destination = stage/'android'
    destination.mkdir()
    for name in ('install.py','launch.sh'):
        shutil.copyfile(SOURCE/name,destination/name)
    runtime(root,destination/'python.tar.gz')
    names = {
        'android/install.py','android/launch.sh','android/python.tar.gz',
        'desktop/boot_image.py','desktop/boot_control.py','desktop/native_u30pro.py','desktop/boot-runtime.py',
        'desktop/storage-lib.sh','desktop/android-bootchain.sh','desktop/android-loop.sh',
        'desktop/android-image.sh','desktop/f50pro-seed.sh','desktop/android-write-part.sh',
        'payload/busybox','payload/boot-linux.img','payload/mu300-openwrt.tar.gz',
        'payload/rootfs-critical.sha256','payload/mu300-vendor-from-device.sh','payload/u30pro-map.tsv',
    }
    boot = stage/'desktop/files/boot'
    names.update(p.relative_to(stage).as_posix() for p in boot.rglob('*') if p.is_file())
    files = {}
    for name in sorted(names):
        with (stage/name).open('rb') as stream:
            files[name] = hashlib.file_digest(stream,'sha256').hexdigest()
    manifest = destination/'reinstall.json'
    manifest.write_text(json.dumps({'format':1,'product':'f50pro','version':release['image_version'],
                                    'kernel':release['kernel_release'],'files':files},sort_keys=True)+'\n')
    subprocess.run(['openssl','pkeyutl','-sign','-rawin','-inkey',os.fspath(key),
                    '-in',str(manifest),'-out',str(destination/'reinstall.sig')],check=True)
    if (destination/'reinstall.sig').stat().st_size != 64:
        raise ValueError('Android reinstall signing requires an Ed25519 key')
