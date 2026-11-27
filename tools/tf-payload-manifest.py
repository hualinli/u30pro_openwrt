#!/usr/bin/env python3
"""Validate a TF payload at packaging time; emit size/inode and integrity data."""
import hashlib
import json
import posixpath
import sys
import tarfile
from pathlib import Path


def clean_critical(archive, members):
    fixed = ('f50pro-clean/system.squashfs', 'f50pro-clean/manifest.json', 'f50pro-clean/boot',
             'etc/mu300/model', 'etc/mu300/platform', 'etc/shadow', 'etc/openwrt_release',
             'opt/mu300/lib/f50pro-card.sh')
    modules = [name for name in members if name.startswith('lib/modules/') and name.endswith('.ko')]
    if len(modules) != 1:
        raise ValueError('Expected one clean F50 Pro boot proof module')
    names = (*fixed, *modules)
    if set(members) != set(names) | {'f50pro-clean'} or not members['f50pro-clean'].isdir():
        raise ValueError('Unexpected members in clean F50 Pro payload')
    checks = {}
    for name in names:
        member = members[name]
        if not member.isfile() or not member.size:
            raise ValueError('Missing clean F50 Pro payload file: '+name)
        digest = hashlib.sha256()
        with archive.extractfile(member) as stream:
            for block in iter(lambda:stream.read(1<<20), b''):
                digest.update(block)
        checks[name] = digest.hexdigest()
    m = json.load(archive.extractfile(members['f50pro-clean/manifest.json']))
    image = checks['f50pro-clean/system.squashfs']
    boot = archive.extractfile(members['f50pro-clean/boot']).read().decode().splitlines()
    model = archive.extractfile(members['etc/mu300/model']).read().strip()
    platform = archive.extractfile(members['etc/mu300/platform']).read().strip()
    if (model != b'f50pro' or platform != b'u30pro' or m['product'] != 'f50pro'
            or m['id'] != 's-'+image or m['sha256'] != image
            or m['bytes'] != members['f50pro-clean/system.squashfs'].size
            or checks[modules[0]] != m['files'].get(modules[0])
            or boot != [m['kernel_release'], m['kernel_sha256'], image]):
        raise ValueError('F50 Pro ROM manifest or kernel binding differs')
    return checks, m


def manifest(stage, *, clean=False):
    stage = Path(stage)
    members = {}
    kib = 0
    with tarfile.open(stage / 'mu300-openwrt.tar.gz', 'r:gz') as archive:
        for m in archive:
            name = posixpath.normpath(m.name)
            if name.startswith('/') or name == '..' or name.startswith('../'):
                raise ValueError(f'unsafe archive path: {m.name}')
            if clean and name in members:
                raise ValueError(f'duplicate clean payload entry: {name}')
            # Do not extract through a parent symlink, whatever archive order.
            members[name] = m
            kib += ((m.size + 4095) // 4096) * 4 if m.isfile() else 4
        for name in members:
            parent = posixpath.dirname(name)
            while parent and parent != '.':
                if parent in members and members[parent].issym():
                    raise ValueError(f'archive entry traverses symlink: {name}')
                parent = posixpath.dirname(parent)
        # network is generated on first boot; its defaults, not an already
        # materialized /etc/config/network, must exist in a fresh rootfs.
        if clean:
            critical, _ = clean_critical(archive, members)
        else:
            for name in ('bin/busybox', 'sbin/procd', 'etc/uci-defaults/90-mu300', 'etc/init.d/mu300-vendor'):
                if name not in members or not members[name].isfile() or not members[name].size:
                    raise ValueError(f'missing boot-critical file: {name}')
            if 'sbin/init' not in members:
                raise ValueError('missing sbin/init')
            critical = {name:hashlib.sha256(archive.extractfile(members[name]).read()).hexdigest()
                        for name in ('bin/busybox', 'sbin/procd', 'etc/init.d/mu300-vendor')}
        # Readback checks cover the boot-critical regular files, unaffected by
        # device-specific hotspot/password/fstab edits during installation.
        with (stage / 'rootfs-critical.sha256').open('w', newline='\n') as checks:
            for name, digest in critical.items():
                checks.write(f'{digest}  {name}\n')
    # Space for vendor runtime, metadata and configuration; inode count is
    # explicit at format time, so a small card need not be limited to 1 inode/MiB.
    (stage / 'rootfs.requirements').write_text(
        f'{kib + max(kib // 4, 262144)} {len(members) + 16384}\n', encoding='ascii', newline='\n')
    names = ['mu300-openwrt.tar.gz', 'boot-linux.img', 'rootfs.requirements', 'rootfs-critical.sha256',
             'android-bootchain.sh', 'bootchain.sh']
    if (stage/'u30pro-map.tsv').is_file():names.append('u30pro-map.tsv')
    with (stage / 'payload.sha256').open('w', newline='\n') as checks:
        for name in names:
            with (stage / name).open('rb') as stream:
                digest = hashlib.sha256()
                for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                    digest.update(chunk)
            checks.write(f'{digest.hexdigest()}  {name}\n')


if __name__ == '__main__':
    manifest(sys.argv[1])
