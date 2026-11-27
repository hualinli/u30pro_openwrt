#!/usr/bin/env python3
"""Build and install the matching AP/STA backport packages for F50 Pro."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile

TOP = Path(__file__).resolve().parents[1]
PATCH = TOP / 'openwrt/patch-f50pro-apsta.py'
C_PATCH = TOP / 'openwrt/patches/hostapd-f50pro-apsta.patch'
C_TEST = TOP / 'tests/f50pro_wifi_hostapd.py'
REVISION = 'ca266cc24d8705eb1a2a0857ad326e48b1408b20'
SOURCE_HASH = '59ac677093f524ff98588abd9f33805a336a6e929d6814222f0d784c854f2343'
FEED_PINS = {
    'base': 'f0a60eee2fe051741c643ea6118718aae1ef17fb',
    'packages': '5caa62e0bc9f7fb9b0c12a23267bceb7724214dd',
    'luci': '128a7812f4be233c5dd7f7466f534fd888785caf',
    'routing': '3d7d0dc7fa43d3eb09498417407e95a6552e5312',
    'telephony': '2618106d5846a4a542fdf5809f0d3ed228ce439b',
    'video': '094bf58da6682f895255a35a84349a79dab4bf95',
}
RELEASE = 1001
PACKAGES = ('wpad-basic-mbedtls', 'hostapd-common', 'wifi-scripts')
PAYLOADS = {
    'wpad-basic-mbedtls': ('usr/sbin/wpad', 'usr/share/hostap/hostapd.uc',
                           'usr/share/hostap/wpa_supplicant.uc'),
    'hostapd-common': ('etc/init.d/wpad',),
    'wifi-scripts': ('usr/share/hostap/common.uc', 'usr/share/ucode/wifi/ap.uc',
                     'usr/share/ucode/wifi/iface.uc', 'usr/share/ucode/wifi/hostapd.uc',
                     'usr/share/ucode/wifi/supplicant.uc'),
}
RECEIPT = 'usr/share/mu300/f50pro-wifi-build.json'
INSTALL_JOURNAL = 'wifi-apk-install.json'
COMPOSED = {'usr/share/hostap/common.uc', 'usr/share/ucode/wifi/hostapd.uc'}


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def sdk_pin():
    pins = runpy.run_path(str(TOP / 'tools/u30pro-iwinfo.py'))
    return {'name': pins['SDK_NAME'], 'sha256': pins['SDK_SHA']}


def fingerprint():
    return {'builder': digest(Path(__file__)), 'patch': digest(PATCH),
            'hostapd_patch': digest(C_PATCH), 'hostapd_test': digest(C_TEST),
            'sdk': sdk_pin(), 'feeds': FEED_PINS,
            'hostapd_revision': REVISION, 'hostapd_source_sha256': SOURCE_HASH}


def registered_sdk(work):
    pin = sdk_pin()
    cache = work / 'cache/openwrt-sdk-25.12.5'
    sdk = cache / pin['name']
    try:
        if sdk.is_dir() and (cache / 'sdk-extracted.sha256').read_text().strip() == pin['sha256']:
            return sdk
    except FileNotFoundError:
        pass
    raise ValueError('Wi-Fi build requires the registered OpenWrt SDK')


def verify_feeds(sdk):
    config = sdk / 'feeds.conf'
    if not config.exists():
        config = sdk / 'feeds.conf.default'
    # The registered SDK lets scripts/feeds pin exact refs with ^COMMIT.
    pins = {}
    for raw in config.read_text().splitlines():
        fields = raw.split('#', 1)[0].split()
        if not fields:
            continue
        feed, url = fields[-2:]
        if fields[0] != 'src-git' or feed in pins or '^' not in url:
            raise ValueError('Unpinned SDK feed: ' + feed)
        pins[feed] = url.rsplit('^', 1)[1]
    if pins != FEED_PINS:
        raise ValueError('SDK feed configuration differs from the pinned releases')
    for feed, revision in pins.items():
        path = sdk / 'feeds' / ('base_root' if feed == 'base' else feed)
        if path.exists():
            actual = subprocess.check_output(['git', '-C', str(path), 'rev-parse', 'HEAD'], text=True)
            if actual.strip() != revision:
                raise ValueError('SDK feed checkout differs from its pin: ' + feed)


def write_json(path, data):
    temporary = path.with_suffix('.json.new')
    temporary.write_text(json.dumps(data, indent=2) + '\n')
    temporary.replace(path)


def inspect_artifacts(directory):
    info = json.loads((directory / 'build.json').read_text())
    if info['inputs'] != fingerprint() or set(info['apks']) != set(PACKAGES):
        raise ValueError('Stale F50 Pro Wi-Fi APKs')
    if set(info['files']) != {name for files in PAYLOADS.values() for name in files}:
        raise ValueError('Incomplete F50 Pro Wi-Fi payload manifest')
    for pkg, artifact in info['apks'].items():
        name = artifact['name']
        if not re.fullmatch(re.escape(pkg) + rf'-[a-zA-Z0-9.~+-]+-r{RELEASE}\.apk', name):
            raise ValueError('Unexpected Wi-Fi APK: ' + name)
        path = directory / name
        if path.is_symlink() or digest(path) != artifact['sha256']:
            raise ValueError('Wi-Fi APK checksum mismatch: ' + name)
    return info


@contextmanager
def saved_sources(paths):
    originals = {path: path.read_bytes() if path.exists() else None for path in paths}
    try:
        yield
    finally:
        for path, data in originals.items():
            if data is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(data)


def build(work, output):
    if os.environ.get('U30PRO_BUILD_LOCKED') != '1':
        raise ValueError('Use tools/build-release.py run')
    sdk = registered_sdk(work)
    verify_feeds(sdk)
    env = dict(os.environ, FORCE_UNSAFE_CONFIGURE='1', SOURCE_DATE_EPOCH='1768348800')

    def call(*args):
        subprocess.run(list(map(str, args)), cwd=sdk, env=env, check=True)

    hostapd = sdk / 'feeds/base/network/services/hostapd'
    wifi = sdk / 'feeds/base/network/config/wifi-scripts'
    if not all((recipe / 'Makefile').is_file() for recipe in (hostapd, wifi)):
        call('./scripts/feeds', 'update', 'base')
        verify_feeds(sdk)
    changes = subprocess.check_output(
        ['git', '-C', str(sdk / 'feeds/base_root'), 'status', '--porcelain', '--untracked-files=all',
         '--', 'package/network/services/hostapd', 'package/network/config/wifi-scripts'], text=True)
    if changes:
        raise ValueError('SDK Wi-Fi recipes have local changes: ' + changes.strip())
    if (output / 'build.json').is_file():
        try:
            return inspect_artifacts(output)
        except (OSError, ValueError, KeyError):
            pass
    call('./scripts/feeds', 'install', '-p', 'base', 'hostapd', 'wifi-scripts')
    makefiles = [recipe / 'Makefile' for recipe in (hostapd, wifi)]
    recipe = makefiles[0].read_text()
    if f'PKG_SOURCE_VERSION:={REVISION}\n' not in recipe or f'PKG_MIRROR_HASH:={SOURCE_HASH}\n' not in recipe:
        raise ValueError('SDK hostapd recipe differs from the pinned OpenWrt source')
    config = sdk / '.config'
    patch = runpy.run_path(str(PATCH))
    hostapd_uc = hostapd / 'files/hostapd.uc'
    wifi_uc = wifi / 'files-ucode/usr/share/ucode/wifi'
    recipes = [hostapd_uc, wifi / 'files/usr/share/hostap/common.uc']
    recipes.extend(wifi_uc / name for name in ('ap.uc', 'hostapd.uc', 'iface.uc', 'supplicant.uc'))
    sdk_patch = hostapd / 'patches/950-f50pro-apsta.patch'
    hostapd_flags = ('CONFIG_DRIVER_11AC_SUPPORT=y', 'CONFIG_DRIVER_11AX_SUPPORT=y',
                     'CONFIG_DRIVER_11BE_SUPPORT=y', 'CONFIG_AUTOREMOVE=')
    output.mkdir(parents=True, exist_ok=True)
    with saved_sources([config, *makefiles, *recipes, sdk_patch]):
        for path in makefiles:
            text, count = re.subn(r'^PKG_RELEASE:=.*$', f'PKG_RELEASE:={RELEASE}', path.read_text(), flags=re.M)
            if count != 1:
                raise ValueError('Unexpected Wi-Fi package release declaration: ' + str(path))
            path.write_text(text)
        patch['patch_hostapd'](hostapd_uc)
        patch['patch_wifi'](wifi)
        shutil.copyfile(C_PATCH, sdk_patch)
        config.write_text(
            'CONFIG_ALL=n\nCONFIG_ALL_NONSHARED=n\nCONFIG_ALL_KMODS=n\n'
            'CONFIG_BUILDBOT=n\nCONFIG_SIGNED_PACKAGES=n\nCONFIG_WIFI_SCRIPTS_UCODE=y\n'
            + ''.join(f'CONFIG_PACKAGE_{name}=m\n' for name in PACKAGES))
        call('make', 'defconfig')
        call('make', *hostapd_flags, 'package/hostapd/clean')
        call('make', '-j4', *hostapd_flags, 'package/hostapd/compile', 'V=s')
        sources = list((sdk / 'build_dir').glob('target-*/hostapd-wpad-basic-mbedtls/hostapd-*'))
        if len(sources) != 1:
            raise ValueError('Expected one prepared wpad-basic-mbedtls source')
        call('patch', '-d', sources[0], '-p1', '--reverse', '--force', '--dry-run', '--fuzz=0', '-i', C_PATCH)
        call(sys.executable, C_TEST, sources[0] / 'src/ap/ucode.c')
        call('make', 'package/wifi-scripts/clean')
        call('make', '-j4', 'package/wifi-scripts/compile', 'V=s')

        info = {'inputs': fingerprint(), 'apks': {}, 'files': {}}
        apk = sdk / 'staging_dir/host/bin/apk'
        with tempfile.TemporaryDirectory(prefix='.wifi-', dir=output) as temp:
            for name in PACKAGES:
                paths = list((sdk / 'bin').rglob(f'{name}-*-r{RELEASE}.apk'))
                if len(paths) != 1:
                    raise ValueError('Expected one matching F50 Pro Wi-Fi APK: ' + name)
                package = paths[0]
                directory = Path(temp) / name
                directory.mkdir()
                call(apk, 'extract', '--allow-untrusted', '--destination', directory, package)
                if name == 'wpad-basic-mbedtls' and b'AP+STA: restarting a stopped BSS' not in (
                        directory / 'usr/sbin/wpad').read_bytes():
                    raise ValueError('AP/STA recovery code missing from the packaged wpad')
                for relative in PAYLOADS[name]:
                    info['files'][relative] = digest(directory / relative)
                shutil.copyfile(package, output / package.name)
                info['apks'][name] = {'name': package.name, 'sha256': digest(package)}
        write_json(output / 'build.json', info)
    return inspect_artifacts(output)


def verify_payload(root, info, composed):
    for name, sha in info['files'].items():
        if composed and name in COMPOSED:
            continue
        if digest(root / name) != sha:
            raise ValueError('Prepared F50 Pro Wi-Fi file differs: ' + name)
    db = (root / 'lib/apk/db/installed').read_text()
    for name, artifact in info['apks'].items():
        version = artifact['name'][len(name) + 1:-4]
        if not any({f'P:{name}', f'V:{version}'} <= set(record.splitlines())
                   for record in db.split('\n\n')):
            raise ValueError('Missing prepared F50 Pro Wi-Fi package: ' + name)


def audit(root):
    saved = json.loads((root / RECEIPT).read_text())
    if saved['inputs'] != fingerprint():
        raise ValueError('Prepared F50 Pro Wi-Fi packages are stale; run finish')
    names = {name for files in PAYLOADS.values() for name in files}
    if set(saved['files']) != names or set(saved['apks']) != set(PACKAGES):
        raise ValueError('Incomplete F50 Pro Wi-Fi installation receipt')
    verify_payload(root, saved, composed=True)
    return saved


def install(root, work, image, shared_receipt, patch_targets):
    output = work / 'artifacts/f50pro-wifi'
    try:
        info = inspect_artifacts(output)
    except (OSError, ValueError, KeyError) as cause:
        raise ValueError('Build the matching Wi-Fi APKs with tools/f50pro-wifi.py before finish') from cause
    receipt = root / RECEIPT
    journal = shared_receipt.with_name(INSTALL_JOURNAL)
    if not journal.exists() and receipt.is_file() and json.loads(receipt.read_text()) == info:
        audit(root)
        return
    patches = json.loads(shared_receipt.read_text()) if shared_receipt.is_file() else {}
    current = {path: digest(root / path) for path in COMPOSED}
    if journal.exists():
        pending = json.loads(journal.read_text())
        if pending['inputs'] != info['inputs'] or pending['apks'] != info['apks']:
            raise ValueError('An interrupted Wi-Fi installation requires its original APKs')
        for path in COMPOSED:
            if current[path] not in (pending['before'][path], info['files'][path]):
                raise ValueError('Unexpected file during Wi-Fi installation recovery: ' + path)
    else:
        for name, path in patch_targets.items():
            if name in patches and patches[name]['result'] != current[path]:
                raise ValueError('Previous Wi-Fi patch result differs: ' + name)
        # Preserve the old receipts through failure. On retry the only allowed
        # composed files are the verified old output or the new raw APK bytes.
        write_json(journal, {'inputs': info['inputs'], 'apks': info['apks'], 'before': current})
    subprocess.run(
        ['docker', 'run', '--rm', '--platform', 'linux/arm64',
         '-v', str(root) + ':/target', '-v', str(output) + ':/wifi:ro',
         '--entrypoint', '/usr/bin/apk', image,
         '--root', '/target', '--no-network', 'add', '--force-reinstall',
         '--scripts=no', '--commit-hooks=no', '--allow-untrusted',
         *('/wifi/' + info['apks'][name]['name'] for name in PACKAGES)],
        check=True)
    verify_payload(root, info, composed=False)
    for name in patch_targets:
        patches.pop(name, None)
    if shared_receipt.is_file():
        write_json(shared_receipt, patches)
    receipt.parent.mkdir(parents=True, exist_ok=True)
    write_json(receipt, info)
    journal.unlink()


if __name__ == '__main__':
    _, workspace, _ = runpy.run_path(str(TOP / 'tools/build-settings.py'))['settings']()
    build(workspace, workspace / 'artifacts/f50pro-wifi')
