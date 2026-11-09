#!/usr/bin/env python3
"""Build the ABI-compatible AIC iwinfo APK with the pinned OpenWrt SDK."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile

TOP = Path(__file__).resolve().parents[1]
_, WORK, LAYOUT = runpy.run_path(str(TOP/'tools/build-settings.py'))['settings']()
OUT = WORK/'artifacts/u30pro-iwinfo'
SDK_NAME = 'openwrt-sdk-25.12.5-armsr-armv8_gcc-14.3.0_musl.Linux-x86_64'
SDK_SHA = '1b0316604a3e820b2b008a1baff3f9dac6716af942bef800930e58c7de98c98b'
REV = 'f5dd57a84cc31a403a1383dd14944fa2e2b5824a'
SOURCE_SHA = 'a9ed29ea9f222d222fc554238e9c79675e1784293685198f759785da9940571f'
PATCH = TOP/'openwrt/patches/iwinfo-aic-station.patch'


def sha(p):
    with Path(p).open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def identity():
    return {'sdk_sha256': SDK_SHA, 'revision': REV, 'source_sha256': SOURCE_SHA,
            'patch_sha256': sha(PATCH), 'builder_sha256': sha(Path(__file__))}


def verified_packages():
    receipt = json.loads((OUT/'build.json').read_text())
    if receipt['inputs'] != identity():
        raise ValueError('iwinfo sources changed; run tools/u30pro-iwinfo.py through the build runner')
    if set(receipt['files']) != {'libiwinfo-aic.apk', 'libiwinfo-original.apk', 'libiwinfo.so.20230701'}:
        raise ValueError('Unexpected iwinfo artifact manifest')
    for name, digest in receipt['files'].items():
        if (OUT/name).is_symlink() or not (OUT/name).is_file() or sha(OUT/name) != digest:
            raise ValueError('iwinfo artifact checksum mismatch: '+name)
    return [OUT/'libiwinfo-aic.apk']


def build():
    if os.environ.get('U30PRO_BUILD_LOCKED') != '1':
        raise ValueError('Use tools/build-release.py run -- tools/u30pro-iwinfo.py')
    if (OUT/'build.json').exists():
        try:
            verified_packages()
            print('AIC iwinfo: verified APK cache', flush=True)
            return
        except (ValueError, KeyError, FileNotFoundError):
            pass
    bootstrap = runpy.run_path(str(TOP/'tools/u30pro-bootstrap.py'))
    cache = WORK/'cache/openwrt-sdk-25.12.5'
    cache.mkdir(parents=True, exist_ok=True)
    archive = bootstrap['fetch']({'url': 'https://downloads.openwrt.org/releases/25.12.5/targets/armsr/armv8/'+SDK_NAME+'.tar.zst', 'sha256': SDK_SHA}, cache/'sdk.tar.zst')
    sdk = cache/SDK_NAME
    ready = cache/'sdk-extracted.sha256'
    if sdk.exists() and not ready.exists():
        raise ValueError('Incomplete SDK extraction retained; inspect '+str(sdk))
    if not sdk.exists():
        # The official SDK deliberately contains host-tool symlinks outside
        # its root; its archive is authenticated above, unlike generic inputs.
        subprocess.run(['tar', '--zstd', '-xf', str(archive), '-C', str(cache)], check=True)
        ready.write_text(SDK_SHA+'\n')
    if ready.read_text().strip() != SDK_SHA:
        raise ValueError('SDK extraction receipt differs from pinned archive')
    env = dict(os.environ, FORCE_UNSAFE_CONFIGURE='1', SOURCE_DATE_EPOCH='1768348800')
    def call(*args):
        subprocess.run([str(a) for a in args], cwd=sdk, env=env, check=True)
    recipe = sdk/'package/feeds/base/iwinfo'
    if not (recipe/'Makefile').exists():
        call('./scripts/feeds', 'update', 'base')
        call('./scripts/feeds', 'install', '-p', 'base', 'iwinfo')
    makefile = recipe/'Makefile'
    content = makefile.read_text()
    if 'PKG_SOURCE_VERSION:='+REV not in content or 'PKG_MIRROR_HASH:='+SOURCE_SHA not in content:
        raise ValueError('SDK iwinfo recipe differs from the reviewed installed version')
    import re
    original, count = re.subn(r'^PKG_RELEASE:=.*$', 'PKG_RELEASE:=1', content, flags=re.M)
    if count != 1:
        raise ValueError('Unknown iwinfo recipe release declaration')
    patches = recipe/'patches'
    patches.mkdir(exist_ok=True)
    owned_patch = patches/'900-aic-station-info.patch'
    owned_patch.unlink(missing_ok=True)
    makefile.write_text(original)
    (sdk/'.config').write_text('CONFIG_ALL=n\nCONFIG_ALL_NONSHARED=n\nCONFIG_ALL_KMODS=n\nCONFIG_BUILDBOT=n\nCONFIG_SIGNED_PACKAGES=n\nCONFIG_PACKAGE_libiwinfo=m\nCONFIG_PACKAGE_libiwinfo-data=m\nCONFIG_WIFI_SCRIPTS_UCODE=y\n')
    call('make', 'defconfig')
    # Retain an unmodified, source-built rollback APK as well as the fix.
    call('make', 'package/iwinfo/clean')
    call('make', '-j4', 'package/iwinfo/compile', 'V=s')
    rollback = list((sdk/'bin').rglob('libiwinfo20230701-*-r1.apk'))
    if len(rollback) != 1:
        raise ValueError('Expected one original iwinfo APK')
    OUT.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(rollback[0], OUT/'libiwinfo-original.apk')
    makefile.write_text(original.replace('PKG_RELEASE:=1\n', 'PKG_RELEASE:=101\n'))
    shutil.copyfile(PATCH, owned_patch)
    call('make', 'package/iwinfo/clean')
    call('make', '-j4', 'package/iwinfo/compile', 'V=s')
    packages = list((sdk/'bin').rglob('libiwinfo20230701-*-r101.apk'))
    if len(packages) != 1:
        raise ValueError('Expected one patched iwinfo library APK: '+str(packages))
    OUT.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(packages[0], OUT/'libiwinfo-aic.apk')
    # APK packaging strips the ELF. Verify/export the installed payload,
    # not staging_dir's larger unstripped development library.
    with tempfile.TemporaryDirectory(prefix='.inspect-', dir=OUT) as folder:
        call(sdk/'staging_dir/host/bin/apk', 'extract', '--allow-untrusted',
             '--destination', folder, OUT/'libiwinfo-aic.apk')
        library = Path(folder)/'usr/lib/libiwinfo.so.20230701'
        data = library.read_bytes()
        if data[:6] != b'\x7fELF\x02\x01' or int.from_bytes(data[18:20], 'little') != 183:
            raise ValueError('iwinfo output is not AArch64 ELF')
        shutil.copyfile(library, OUT/library.name)
    (OUT/'build.json').write_text(json.dumps({'inputs': identity(), 'files': {name: sha(OUT/name) for name in ('libiwinfo-aic.apk', 'libiwinfo-original.apk', library.name)}}, indent=2)+'\n')
    verified_packages()
    print('AIC iwinfo APK: '+str(OUT/'libiwinfo-aic.apk'), flush=True)


if __name__ == '__main__':
    build()
