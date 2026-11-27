#!/usr/bin/env python3
"""Assemble the installed F50 Pro read-only root from verified root staging."""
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
           'firstboot':'sbin/firstboot','sysupgrade':'sbin/sysupgrade',
           'mount-root':'lib/preinit/80_mount_root'}
OTA_FILES = (
    'etc/init.d/unisoc-ota', 'usr/libexec/rpcd/unisoc-ota',
    'usr/share/luci/menu.d/unisoc-ota.json', 'usr/share/rpcd/acl.d/unisoc-ota.json',
    'www/luci-static/resources/view/system/unisoc-ota.js',
    'usr/lib/lua/luci/i18n/unisoc-ota.zh-cn.lmo', 'usr/lib/lua/luci/i18n/unisoc-ota.tr.lmo',
    'usr/libexec/f50pro-legacy-sysupgrade', 'www/luci-static/resources/view/system/flash.js',
    'usr/share/rpcd/acl.d/luci-mod-system-flash.json',
    'opt/mu300/bin/mu300-update', 'etc/init.d/mu300-accounts',
    'etc/profile.d/mu300-update.sh', 'etc/.mu300-accounts-from-image',
    'usr/libexec/mu300-sysupgrade', 'sbin/sysupgrade.openwrt', 'sbin/upgraded',
    'lib/preinit/79_move_config',
    'etc/sysupgrade.conf', 'etc/uci-defaults/97-unisoc-upgrade-policy',
    'usr/libexec/unisoc-modem/disable-stock-upgrade',
    'etc/config/attendedsysupgrade', 'etc/uci-defaults/50-attendedsysupgrade',
    'etc/uci-defaults/51-attendedsysupgrade-owut',
    'etc/uci-defaults/95-luci-app-attendedsysupgrade-housekeeping',
    'usr/share/luci/menu.d/luci-app-attendedsysupgrade.json',
    'usr/share/rpcd/acl.d/luci-app-attendedsysupgrade.json',
    'www/luci-static/resources/view/status/include/11_upgrades.js',
)
OTA_DIRS = ('etc/unisoc-ota', 'usr/lib/unisoc-ota', 'www/luci-static/resources/unisoc-ota',
            'www/luci-static/resources/view/attendedsysupgrade', 'lib/upgrade')
FLASH_MENU = 'admin/system/flash'
FLASH_ACL = 'luci-mod-system-flash'
BOOT_PROOF_MODULES = ('sipc-core.ko', 'sprd-cpufreq-v2-driver.ko', 'sipc_wwan.ko',
                      'sprd-cpufreq-v2.ko', 'u30pro-sprd-scufreq.ko')


def remove_upgrade(root):
    for relative in OTA_FILES:
        (root/relative).unlink(missing_ok=True)
    for relative in OTA_DIRS:
        path = root/relative
        if path.is_symlink():
            path.unlink()
        elif path.exists():
            shutil.rmtree(path)
    for pattern in ('[SK][0-9][0-9]unisoc-ota', '[SK][0-9][0-9]mu300-accounts'):
        for link in (root/'etc/rc.d').glob(pattern):
            link.unlink()
    for relative, key in (('usr/share/luci/menu.d/luci-mod-system.json', FLASH_MENU),
                          ('usr/share/rpcd/acl.d/luci-mod-system.json', FLASH_ACL)):
        path = root/relative
        if path.is_file():
            content = json.loads(path.read_text())
            if key in content:
                del content[key]
                path.write_text(json.dumps(content, indent=2)+'\n')


def verify_clean_root(root):
    forbidden = [p for p in (*OTA_FILES, *OTA_DIRS) if os.path.lexists(root/p)]
    forbidden += [str(p.relative_to(root)) for p in (root/'etc/rc.d').glob('*unisoc-ota')]
    for folder in ('usr/share/luci/menu.d', 'usr/share/rpcd/acl.d'):
        for path in (root/folder).glob('*.json'):
            if set(json.loads(path.read_text())) & {FLASH_MENU, FLASH_ACL}:
                forbidden.append(str(path.relative_to(root)))
    if forbidden:
        raise ValueError('Firmware upgrade entries in clean F50 Pro root: '+', '.join(forbidden))


def install_runtime(root):
    root = Path(root)
    remove_upgrade(root)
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
    (root/'etc/mu300/desktop-mode').write_text('part\n')
    verify_clean_root(root)


def restore_runtime(root, baseline):
    """Restore owned entrypoints from the registered baseline on product switch."""
    root=Path(root)
    if not (root/'etc/f50pro-system-layout').exists():return
    needed={'sbin/firstboot','sbin/jffs2reset','sbin/sysupgrade',
            'lib/preinit/79_move_config','lib/preinit/80_mount_root'}
    with tarfile.open(baseline) as archive:
        found={m.name.removeprefix('./'):m for m in archive.getmembers() if m.name.removeprefix('./') in needed}
        if set(found)!=needed:raise ValueError('Registered baseline lacks reset/upgrade/preinit entrypoints')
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


def build(root, destination, kernel_release, kernel_sha256, *, clean=False):
    root,destination=Path(root),Path(destination)
    if (root/'etc/mu300/model').read_text().strip()!='f50pro':raise ValueError('F50 Pro root required')
    for source,target in RUNTIME.items():
        if (root/target).read_bytes()!=(SOURCE/source).read_bytes():raise ValueError('Stale immutable runtime: '+target)
    if destination.exists():raise ValueError('Release destination already exists')
    if not shutil.which('mksquashfs'):raise ValueError('Install squashfs-tools on build host')
    destination.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.f50pro-system-',dir=destination.parent) as temp:
        folder=Path(temp)
        excludes=folder/'exclude'
        exclusions='tmp/*\nrun/*\nrom/*\noverlay/*\nmnt/*\n'
        if clean:
            verify_clean_root(root)
            exclusions+='opt/mu300/vendor/u30pro/*\nopt/mu300/android\n'
        excludes.write_text(exclusions)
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


def clean_payload(root, destination, kernel_release, kernel_sha256):
    # A single ROM and the small set of inputs needed to build the ext4
    # container on Android. No builder-owned vendor firmware enters the ROM.
    with tempfile.TemporaryDirectory(prefix='.f50pro-payload-', dir=destination.parent) as temp:
        stage = Path(temp)
        release = stage/'f50pro-clean'
        m = build(root, release, kernel_release, kernel_sha256, clean=True)
        (release/'boot').write_text(f'{kernel_release}\n{kernel_sha256}\n{m["sha256"]}\n')
        candidates = (f'lib/modules/{kernel_release}/{folder}{name}'
                      for folder in ('', 'extra/', 'modem/', 'modules/') for name in BOOT_PROOF_MODULES)
        module = next((name for name in candidates if name in m['files']), None)
        if module is None:
            raise ValueError('Missing verifiable boot recovery module')
        files = ('etc/mu300/model', 'etc/mu300/platform', 'etc/shadow',
                 'etc/openwrt_release', 'opt/mu300/lib/f50pro-card.sh', module)
        with tarfile.open(destination,'w:gz',compresslevel=3) as archive:
            archive.add(release, arcname=release.name)
            for name in files:
                archive.add(root/name, arcname=name, recursive=False)


if __name__=='__main__':
    raise SystemExit('Build the complete F50 Pro installer with tools/build-release.py')
