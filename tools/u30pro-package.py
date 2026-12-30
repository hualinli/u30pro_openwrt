#!/usr/bin/env python3
"""Source-built U30 Pro release stages. No hardware access or device dumps.

Storage/install policy is the maintained MU300 container layout. Only hardware
and the native panel come from the U30 Pro reference. One owned root staging.
"""
import argparse
import hashlib
import importlib.util
import json
import os
import re
import runpy
import gzip
import struct
import time
import zipfile
from pathlib import Path, PurePosixPath
import shutil
import stat
import subprocess
import sys
import tarfile

TOP = Path(__file__).resolve().parents[1]
NATIVE = TOP / 'platforms/ums9632/native'
MODEL = runpy.run_path(str(TOP/'tools/ums9632-profile.py'))['selected']()
PAYLOAD = runpy.run_path(str(TOP/'tools/product-payload.py'))
THEME = runpy.run_path(str(TOP/'tools/f50pro-luci-theme.py'))
_, WORK, LAYOUT = runpy.run_path(str(TOP/'tools/build-settings.py'))['settings']()
STAGE = WORK / 'package-work/u30pro-release'
ROOT = STAGE / 'root'
OWNER = 'u30pro-mu300-release-v1'
BASE = WORK / 'cache/u30pro-root/openwrt-25.12.5-armsr-armv8-rootfs.tar.gz'
BASE_SHA = '493336e176fdc1d6a377763e87a58c5854c24f51e83e586b209783e4bb648d42'
BOARD = Path(LAYOUT['board_bundle'])
RUNTIME = WORK / 'artifacts/u30pro-runtime'
KERNEL = Path(LAYOUT['kernel_objects'])
ROOT_IMAGE = LAYOUT['rootfs_image']
REGDB = 'lib/firmware/regulatory.db'
AUDIO_RUNTIME = Path('usr/libexec/f50pro-audio')
AUDIO_MODULES = {
    'sprd-dma.ko', 'virt-dma.ko', 'snd.ko', 'snd-timer.ko', 'snd-pcm.ko',
    'snd-compress.ko', 'snd-soc-core.ko', 'audio-misc.ko', 'audio-card.ko',
    'audio-codec.ko', 'audio-dai.ko', 'audio-platform.ko',
}
F50PRO_VIF_PATCH = 'wifi-scripts-f50pro-vif.patch'
EASYTIER_DEPS = ('luci-compat', 'luci-lua-runtime') if MODEL['id'] == 'f50pro' else ()
PYTHON_RUNTIME = ('python3-light', 'python3-asyncio', 'python3-codecs', 'python3-ctypes',
                  'python3-logging', 'python3-openssl', 'python3-urllib', 'python3-uuid', 'python3-xml')
RETIRED_APKS = ('python3', 'kmod-fs-vfat')
# Expand the default LuCI collections and retain uHTTPd's TLS implementation.
LUCI_PACKAGES = ('luci-mod-admin-full', 'luci-app-firewall', 'luci-app-package-manager',
                 'luci-proto-ipv6', 'luci-proto-ppp', 'rpcd-mod-rrdns', 'uhttpd', 'uhttpd-mod-ubus',
                 'libustream-mbedtls20201210', 'px5g-mbedtls')
PACKAGES = ('dnsmasq-full', 'bluez-daemon', *LUCI_PACKAGES, 'luci-i18n-base-zh-cn', 'luci-i18n-firewall-zh-cn',
            'luci-i18n-package-manager-zh-cn', 'bash', 'ip-full', 'iw-full',
            'iwinfo', 'wireless-regdb', 'wifi-scripts', 'wpad-basic-mbedtls', 'openssl-util',
            'curl', 'ca-bundle', 'msmtp', 'flock', 'ttyd', 'luci-app-ttyd',
            'luci-i18n-ttyd-zh-cn', *PYTHON_RUNTIME,
            'rpcd-mod-ucode', 'ucode-mod-fs', 'ucode-mod-uci', 'ucode-mod-ubus',
            'ucode-mod-uloop', 'ucode-mod-socket', 'ucode-mod-rtnl',
            'ucode-mod-nl80211', 'e2fsprogs', 'resize2fs', 'f2fs-tools',
            'f2fsck', 'losetup', 'blkid', 'i2c-tools', 'gpiod-tools', 'alsa-utils')
F50PRO_OVERLAY = TOP/'devices/f50pro/overlay'
DBUS_WHEEL = 'dbus_next-0.2.3-py3-none-any.whl'
DBUS_WHEEL_SHA = '58948f9aff9db08316734c0be2a120f6dc502124d9642f55e90ac82ffb16a18b'
BLUETOOTH_DISTRO_AUTOLOAD = (
    'bluetooth', '09-crypto-aead', '09-crypto-cmac', '09-crypto-ecb',
    '09-crypto-hmac', '09-crypto-kpp', '09-crypto-manager', '09-crypto-null',
    '09-crypto-rng', '09-crypto-sha3', '09-crypto-sha512', '10-crypto-ecdh',
    '20-lib-crc16', '60-input-evdev', '61-hid',
)
AUDIO_DISTRO_AUTOLOAD = '30-sound-core'


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for part in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(part)
    return h.hexdigest()


def normalize_zip_timestamp(path):
    """Clamp archive-inherited dates in owned package staging, not input caches."""
    saved = path.stat()
    if not 1980 <= time.localtime(saved.st_mtime).tm_year <= 2107:
        stamp = time.mktime((1980, 1, 1, 0, 0, 0, 0, 1, -1))
        os.utime(path, (saved.st_atime, stamp))


def verified_kernel():
    report = json.loads((KERNEL/'u30pro-build.json').read_text())
    overlay = NATIVE/'kernel/ums9632/overlay'
    current = {str(p.relative_to(overlay)): digest(p) for p in overlay.rglob('*') if p.is_file()}
    if (digest(KERNEL/'arch/arm64/boot/Image') != report['image_sha256'] or
            digest(KERNEL/'.config') != report['config_sha256'] or
            current != report.get('source_overlay')):
        raise ValueError('Kernel/Image/config/source receipt mismatch; rebuild current native drivers')
    config = (KERNEL/'.config').read_text().splitlines()
    port_config = NATIVE.parent/'port.config'
    if report.get('config_fragments', {}).get(port_config.name) != digest(port_config):
        raise ValueError('F50 Pro kernel configuration changed; rebuild the kernel')
    if 'CONFIG_PM_WAKELOCKS=y' not in config or '# CONFIG_PM_AUTOSLEEP is not set' not in config:
        raise ValueError('F50 Pro requires userspace wake locks with autosleep disabled; rebuild the kernel')
    if 'CONFIG_ZRAM_DEF_COMP="zstd"' not in config:
        raise ValueError('F50 Pro requires Zstd as the native zram default; rebuild the kernel')
    if '# CONFIG_F50PRO_NFC_GPIO is not set' not in config:
        raise ValueError('F50 Pro requires the NFC GPIO driver disabled; rebuild the kernel')
    if '# CONFIG_CHARGER_U30PRO_SGM41513 is not set' not in config:
        raise ValueError('F50 Pro requires the SGM41513 charger driver disabled; rebuild the kernel')
    if 'CONFIG_F50PRO_ASE_SKIP_GPU=y' not in config:
        raise ValueError('F50 Pro requires the unused GPU aging sensor disabled; rebuild the kernel')
    if not {
        'CONFIG_UNISOC_AUDIO=m', 'CONFIG_SND_SOC=m', 'CONFIG_PM_GENERIC_DOMAINS_OF=y',
        'CONFIG_SPRD_DMA=m',
    }.issubset(config):
        raise ValueError('F50 Pro requires the matching cellular audio kernel')
    dma = {
        'patch_sha256': digest(overlay.parent/'sprd-dma-agcp.patch'),
        'module_sha256': digest(KERNEL/'drivers/dma/sprd-dma.ko'),
    }
    if report.get('audio_dma') != dma:
        raise ValueError('F50 Pro audio DMA receipt mismatch; rebuild the kernel')
    cfg80211 = report.get('cfg80211_initramfs', {})
    wireless_core = Path(LAYOUT['kernel_source'])/'net/wireless/core.c'
    if (cfg80211.get('prepare_sha256') != digest(overlay.parent/'apply_overlay.py') or
            cfg80211.get('source_sha256') != digest(wireless_core) or
            cfg80211.get('system_map_sha256') != digest(KERNEL/'System.map')):
        raise ValueError('Missing or stale cfg80211 initramfs ordering receipt; rebuild the kernel')
    return report


def owned():
    if STAGE.is_symlink() or not STAGE.resolve().is_relative_to(WORK.resolve()):
        raise ValueError('Invalid U30 Pro staging location')
    if not (STAGE / '.owner').is_file() or (STAGE / '.owner').read_text().strip() != OWNER:
        raise ValueError('Unowned U30 Pro staging')


def enable_service(root, name):
    """Enable the tracked service once; retire only links owned by that service."""
    service = root / 'etc/init.d' / name
    if not service.is_file():
        raise ValueError('Required service is missing: ' + name)
    service.chmod(0o755)
    text = service.read_text()
    rc = root / 'etc/rc.d'
    rc.mkdir(exist_ok=True)
    wanted = []
    for tag, key in (('S', 'START'), ('K', 'STOP')):
        match = re.search(r'^' + key + r'=[\'"]?([0-9]+)', text, re.M)
        if match:
            wanted.append(tag + f'{int(match[1]):02}' + name)
    target = '../init.d/' + name
    # A refreshed prepared root must not keep both S95 and S14 for the panel.
    for old in rc.glob('[SK][0-9][0-9]' + name):
        if old.name not in wanted and old.is_symlink() and os.readlink(old) == target:
            old.unlink()
    for item in wanted:
        link = rc / item
        if link.is_symlink() and os.readlink(link) == target:
            continue
        if link.exists() or link.is_symlink():
            raise ValueError('Conflicting service entry: ' + str(link))
        link.symlink_to(target)


def bootstrap():
    if STAGE.exists():
        raise ValueError('U30 Pro staging exists; inspect it, do not extract over a prepared root')
    if not BASE.is_file() or digest(BASE) != BASE_SHA:
        raise ValueError('Missing/invalid registered official OpenWrt base; nothing extracted')
    STAGE.mkdir(parents=True)
    (STAGE / '.owner').write_text(OWNER + '\n')
    ROOT.mkdir()
    with tarfile.open(BASE) as archive:
        members = archive.getmembers()
        # Regular content before links; never traverse a previously extracted link.
        for links in (False, True):
            for member in members:
                name = PurePosixPath(member.name.removeprefix('./'))
                if str(name) in ('', '.'):
                    continue
                if name.is_absolute() or '..' in name.parts or '\\' in str(name):
                    raise ValueError('Unsafe official base path')
                if member.issym() != links:
                    continue
                target = ROOT / str(name)
                if not target.parent.resolve().is_relative_to(ROOT.resolve()):
                    raise ValueError('Base path escaped staging')
                target.parent.mkdir(parents=True, exist_ok=True)
                if member.isdir():
                    target.mkdir(exist_ok=True)
                elif member.issym():
                    target.symlink_to(member.linkname)
                elif member.isfile() or member.islnk():
                    target.write_bytes(archive.extractfile(member).read())
                    target.chmod(member.mode)
    (STAGE / 'state.json').write_text(json.dumps({'base': BASE_SHA, 'step': 'base-extracted'}))
    print('Official OpenWrt root prepared: ' + str(ROOT))


def install_lpac():
    runpy.run_path(str(TOP/'openwrt/stage-lpac.py'))['install'](ROOT, LAYOUT['lpac_apks'], ROOT_IMAGE)


def install_wifi():
    policy = runpy.run_path(str(TOP/'tools/stage-wifi-patches.py'))
    runpy.run_path(str(TOP/'tools/f50pro-wifi.py'))['install'](
        ROOT, WORK, ROOT_IMAGE, STAGE/'shared-patches.json',
        {**dict.fromkeys(policy['PATCHES'], policy['RELATIVE']),
         F50PRO_VIF_PATCH: 'usr/share/hostap/common.uc'})


def require_wifi():
    wifi = runpy.run_path(str(TOP/'tools/f50pro-wifi.py'))
    if (STAGE/wifi['INSTALL_JOURNAL']).exists():
        raise ValueError('Wi-Fi installation is incomplete; run finish')
    wifi['audit'](ROOT)
    policy = runpy.run_path(str(TOP/'tools/stage-wifi-patches.py'))
    records = json.loads((STAGE/'shared-patches.json').read_text())
    for names, path in ((policy['PATCHES'], policy['RELATIVE']),
                        ((F50PRO_VIF_PATCH,), 'usr/share/hostap/common.uc')):
        for name in names:
            expected = {'patch': digest(TOP/'openwrt/patches'/name), 'result': digest(ROOT/path)}
            if records.get(name) != expected:
                raise ValueError('Prepared Wi-Fi patch differs from its receipt: ' + name)


def apk_command():
    # Use the pinned base image's distribution feeds for firmware packages.
    # Keep application feeds in the prepared root for use on the device.
    return ['docker', 'run', '--rm', '--platform', 'linux/arm64',
            '-v', str(ROOT) + ':/target', '--entrypoint', '/usr/bin/apk',
            ROOT_IMAGE, '--root', '/target', '--timeout', '60',
            '--repositories-file', '/etc/apk/repositories.d/distfeeds.list']


def installed_packages():
    return {line[2:] for line in (ROOT/'lib/apk/db/installed').read_text().splitlines()
            if line.startswith('P:')}


def dnsmasq_full_installed():
    installed = installed_packages()
    return 'dnsmasq-full' in installed and not installed.intersection(('dnsmasq', 'dnsmasq-dhcpv6'))


def require_dnsmasq_full():
    if not dnsmasq_full_installed():
        raise ValueError('Expected dnsmasq-full as the sole DNS/DHCP package; run sources')


def materialize_package_users():
    # Materialize only package user declarations; never start target services.
    subprocess.run(['docker', 'run', '--rm', '--platform', 'linux/arm64',
                    '-v', str(ROOT) + ':/target', '--entrypoint', '/bin/sh',
                    ROOT_IMAGE, '-ec',
                    'export IPKG_INSTROOT=/target; root=/target; . /target/lib/functions.sh; '
                    'for f in /target/lib/apk/packages/*.rusers; do [ ! -f "$f" ] || add_group_and_user "$f"; done'], check=True)


def dependencies():
    owned()
    command = apk_command()
    subprocess.run(command + ['update'], check=True)
    subprocess.run(command + ['add', '--scripts=no', '--commit-hooks=no', *PACKAGES, *EASYTIER_DEPS], check=True)
    require_dnsmasq_full()
    install_lpac()
    materialize_package_users()
    (STAGE / 'state.json').write_text(json.dumps({'base': BASE_SHA, 'step': 'dependencies-installed'}))


def copy_tree(source, target):
    if not source.is_dir():
        raise ValueError('Missing source overlay: ' + str(source))
    for path in sorted(source.rglob('*')):
        relative = path.relative_to(source)
        if '__pycache__' in relative.parts:
            continue
        destination = target / relative
        if not destination.parent.resolve().is_relative_to(target.resolve()):
            raise ValueError('Source overlay escaped staging: ' + str(relative))
        if path.is_dir():
            destination.mkdir(parents=True, exist_ok=True)
        elif path.is_symlink():
            destination.unlink(missing_ok=True)
            destination.symlink_to(os.readlink(path))
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.is_symlink():
                destination.unlink()
            data = path.read_bytes()
            # Windows-edited scripts must have a Linux interpreter line.
            # Compiling ucode alone does not detect an executable '#!...\r'.
            if data.startswith(b'#!'):data=data.replace(b'\r\n',b'\n')
            destination.write_bytes(data)
            executable = data.startswith(b'#!') or relative.parts[0] in ('bin', 'sbin')
            destination.chmod(0o755 if executable else 0o644)


def sources(refresh=False):
    owned()
    state = json.loads((STAGE / 'state.json').read_text())
    allowed=('packaged',) if refresh else ('dependencies-installed', 'sources-installed', 'root-ready', 'packaged')
    if state['step'] not in allowed:
        raise ValueError('Finish target dependency installation before applying sources')
    if state.get('base') != BASE_SHA:
        raise ValueError('Retained root has a different OpenWrt base')
    if ROOT.is_symlink() or ROOT.resolve().parent != STAGE.resolve() or not ROOT.is_dir():
        raise ValueError('Retained root escaped its owned staging')
    if state['step'] in ('root-ready', 'packaged'):
        if (ROOT/'etc/mu300/platform').read_text().strip()!='u30pro':
            raise ValueError('Retained root is not the registered U30 Pro profile')
    installed = installed_packages()
    missing = [name for name in (*EASYTIER_DEPS, *PYTHON_RUNTIME, *LUCI_PACKAGES) if name not in installed]
    if not dnsmasq_full_installed():
        missing.append('dnsmasq-full')
    if 'bluez-daemon' not in installed:
        missing.append('bluez-daemon')
    if 'alsa-utils' not in installed:
        missing.append('alsa-utils')
    if missing:
        # Refresh stale prepared roots before the native module selection below.
        command = apk_command()
        subprocess.run(command + ['update'], check=True)
        subprocess.run(command + ['add', '--scripts=no', '--commit-hooks=no', *missing], check=True)
        require_dnsmasq_full()
        if 'bluez-daemon' in missing:
            materialize_package_users()
    retired_themes = THEME['retired_packages'](installed)
    retired = [name for name in RETIRED_APKS if name in installed] + retired_themes
    if retired:
        command = apk_command()
        offline = ['--no-network', '--scripts=no', '--commit-hooks=no']
        keep = PYTHON_RUNTIME if 'python3' in retired else ()
        if retired_themes:
            keep += LUCI_PACKAGES
        if keep:
            # Keep the individual components installed when dropping their old collections.
            subprocess.run(command + ['add', *offline, *keep], check=True)
        subprocess.run(command + ['del', *offline, *retired], check=True)
    installed = installed_packages()
    if set(retired) & installed:
        raise ValueError('Retired F50 Pro APKs remain in the prepared root')
    install_lpac()
    # The prepared root belongs to this workspace, not to the previous ZIP's
    # checkout location. Archives may be moved/deleted after publication.
    # Reapply current sources, then verify kernel/runtime and the resulting root
    # before a new package; never treat the old archive as a build input.
    # Reuse software, configuration and netifd protocol implementation, not any
    # MU300 board blobs or its 6.18/7.2 kernel.
    copy_tree(TOP / 'rootfs/overlay/opt/mu300', ROOT / 'opt/mu300')
    # U30 Pro uses its native CP loader, not the inherited SC2355/UMS9620
    # binary patch adapter (which used to carry firmware-build hash profiles).
    (ROOT / 'opt/mu300/bin/mu300-modem-coldboot').unlink(missing_ok=True)
    copy_tree(TOP / 'rootfs/overlay/usr/share/ucode/mu300', ROOT / 'usr/share/ucode/mu300')
    copy_tree(TOP / 'openwrt/overlay', ROOT)
    plugin = TOP / 'openwrt/luci-app-mu300'
    copy_tree(plugin / 'root', ROOT)
    copy_tree(plugin / 'htdocs', ROOT / 'www')
    translations = ROOT / 'usr/lib/lua/luci/i18n'
    translations.mkdir(parents=True, exist_ok=True)
    for p in (plugin / 'lmo').glob('*.lmo'):
        shutil.copyfile(p, translations / p.name)
    wheel = F50PRO_OVERLAY/'usr/lib/f50pro-bluetooth/vendor'/DBUS_WHEEL
    if digest(wheel) != DBUS_WHEEL_SHA:
        raise ValueError('Bluetooth Python dependency checksum mismatch')
    copy_tree(F50PRO_OVERLAY, ROOT)
    if MODEL['id']=='f50pro':
        runpy.run_path(str(TOP/'tools/f50pro-web-phone.py'))['stage'](ROOT, WORK)
    if MODEL['id']!='f50pro':
        if digest(BASE)!=BASE_SHA:raise ValueError('Invalid registered baseline')
        runpy.run_path(str(TOP/'tools/f50pro-system-image.py'))['restore_runtime'](ROOT,BASE)
    # Both Pro products now use the same pre-CP entry, with separate mux maps.
    (ROOT/'usr/sbin/f50pro-sim-preinit').unlink(missing_ok=True)
    # Superseded by the LED owner's kernel link subscription, not a second
    # early hotplug refresh which races AP startup.
    (ROOT/'etc/hotplug.d/net/96-f50pro-leds').unlink(missing_ok=True)
    (ROOT/'etc/mu300/model').write_text(MODEL['id']+'\n')
    if not MODEL['screen']:
        (ROOT/'usr/share/luci/menu.d/u30pro-wallpaper.json').unlink(missing_ok=True)
    if MODEL['id']!='f50pro':
        (ROOT/'etc/modules.d/61-f50pro-leds').unlink(missing_ok=True)
    # Shared platform repository keys; no native display payload.
    native_files = {

        'feed/packages/u30pro-feed-immortalwrt/files/etc/apk/keys/immortalwrt-25.12.pem':'etc/apk/keys/immortalwrt-25.12.pem',
        'feed/packages/u30pro-feed-immortalwrt/files/etc/apk/repositories.d/immortalwrt.list':'etc/apk/repositories.d/immortalwrt.list',
    }
    for source,destination in native_files.items():
        path=ROOT/destination;path.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(NATIVE/source,path)
        path.chmod(0o755 if path.read_bytes().startswith(b'#!') else 0o644)
    # Shared modem service has one C transport and one ucode policy owner.
    transport = Path(LAYOUT['at_transport'])
    checker = importlib.util.spec_from_file_location('io_artifact', TOP / 'tools/atd-io/artifact.py')
    module = importlib.util.module_from_spec(checker)
    checker.loader.exec_module(module)
    module.check(transport)
    shutil.copyfile(transport, ROOT / 'opt/mu300/bin/mu300-atd-io')
    (ROOT / 'opt/mu300/bin/mu300-atd-io').chmod(0o755)
    runtime = json.loads((RUNTIME / 'runtime.json').read_text())
    if set(runtime.get('files', {})) != set(runpy.run_path(str(TOP/'tools/u30pro-runtime.py'))['SOURCES']):
        raise ValueError('Hardware runtime helpers incomplete; run tools/u30pro-runtime.py')
    for name, row in runtime['files'].items():
        path = RUNTIME / name
        if digest(path) != row['sha256']:
            raise ValueError('Hardware runtime changed: ' + name)
        destination = ROOT / ('opt/mu300/bin' if name == 'sml-voltage-check' else 'usr/sbin') / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)
        destination.chmod(0o755)
    board = json.loads((BOARD / 'board-inputs.json').read_text())
    for name, row in board['files'].items():
        if not name.startswith(('etc/u30pro/modem/', 'odm/firmware/aic8800/')):
            continue
        path = BOARD / name
        if digest(path) != row['sha256']:
            raise ValueError('Hardware input changed: ' + name)
        relative = ('opt/mu300/vendor/u30pro/modem/'+name.removeprefix('etc/u30pro/modem/')
                    if name.startswith('etc/u30pro/modem/') else
                    'opt/mu300/vendor/u30pro/firmware/aic8800/'+name.removeprefix('odm/firmware/aic8800/'))
        destination = ROOT / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)
    usb = NATIVE / 'ui/native-control/overlay/usr/sbin/u30pro-usb'
    shutil.copyfile(usb, ROOT / 'usr/sbin/u30pro-usb')
    (ROOT / 'usr/sbin/u30pro-usb').chmod(0o755)
    # Install exactly the modules selected by this kernel's modules.order.
    report = verified_kernel()
    if 'CONFIG_NF_CT_NETLINK=y' not in (KERNEL/'.config').read_text().splitlines():
        raise ValueError('dnsmasq-full requires native conntrack netlink support')
    abi = runpy.run_path(str(TOP/'tools/kernel-abi.py'))['receipt'](Path(LAYOUT['kernel_source']), KERNEL)
    (ROOT/'usr/share/mu300').mkdir(parents=True,exist_ok=True)
    (ROOT/'usr/share/mu300/kernel-abi.json').write_text(json.dumps(abi,sort_keys=True)+'\n')
    module_root = ROOT / 'lib/modules' / report['version']
    module_root.mkdir(parents=True, exist_ok=True)
    old_order=set((module_root/'modules.order').read_text().splitlines()) if (module_root/'modules.order').is_file() else set()
    seen = set()
    for name in (KERNEL / 'modules.order').read_text().splitlines():
        name = name.strip()
        # Linux 6.12 records composite .o names in modules.order; the loadable
        # artifact is .ko. Never ship intermediate relocation objects as modules.
        if name.endswith('.o'):
            (module_root / Path(name).name).unlink(missing_ok=True)
            name = name[:-2] + '.ko'
        if '..' in PurePosixPath(name).parts or name.startswith('/'):
            raise ValueError('Unsafe module output name')
        if Path(name).name in seen:
            raise ValueError('Flattened kernel module collision: '+name)
        seen.add(Path(name).name)
        metadata = subprocess.check_output(['modinfo','-F','vermagic',str(KERNEL/name)],text=True)
        if metadata.split()[0] != report['version']:
            raise ValueError('Kernel module vermagic mismatch: '+name)
        shutil.copyfile(KERNEL / name, module_root / Path(name).name)
    for name in ('modules.builtin', 'modules.builtin.modinfo'):
        shutil.copyfile(KERNEL / name, module_root / name)
    (module_root/'modules.order').write_text(''.join(name+'\n' for name in sorted(seen)))
    for name in old_order-seen:
        if Path(name).name!=name or not name.endswith('.ko'):
            raise ValueError('Invalid previously owned module name')
        (module_root/name).unlink(missing_ok=True)
    # Same MU300 root assembly rule: distro armsr modules are for another
    # kernel build. Keep package metadata, but never ship those unused .ko's.
    for directory in (ROOT/'lib/modules').iterdir():
        if directory==module_root:continue
        if directory.is_symlink() or directory.resolve().parent!=(ROOT/'lib/modules').resolve():
            raise ValueError('Unexpected module root')
        if not re.fullmatch(r'6\.12\.94',directory.name):
            raise ValueError('Unregistered distribution module directory: '+directory.name)
        shutil.rmtree(directory)
    # The APK dependency is satisfied at runtime by the built-in driver above.
    (ROOT/'etc/modules.d/nf-conntrack-netlink').unlink(missing_ok=True)
    # The native Bluetooth stack is built into Image, and the board UART
    # power driver is requested only by its service.
    for policy in ('etc/modules.d', 'etc/modules-boot.d'):
        # ALSA tools pull the distribution sound package; diagnostics load the source-built modules.
        for name in (*BLUETOOTH_DISTRO_AUTOLOAD, AUDIO_DISTRO_AUTOLOAD):
            (ROOT/policy/name).unlink(missing_ok=True)
    # Firmware follows MU300's protected per-device vendor namespace. Keep the
    # hardware driver's original firmware path through a relative link only.
    link=ROOT/'odm/firmware/aic8800'
    link.parent.mkdir(parents=True, exist_ok=True)
    if link.is_dir() and not link.is_symlink():
        if any(p.name not in {Path(n).name for n in board['files'] if n.startswith('odm/firmware/aic8800/')} for p in link.iterdir()):
            raise ValueError('Unowned files in old firmware staging')
        shutil.rmtree(link)
    if not link.is_symlink():link.symlink_to('../../opt/mu300/vendor/u30pro/firmware/aic8800')
    old=ROOT/'etc/u30pro/modem'
    if old.is_dir() and not old.is_symlink():shutil.rmtree(old)
    mapfile = ROOT / 'opt/mu300/vendor/u30pro/modem/map.tsv'
    logical = [row.split()[0] for row in mapfile.read_text().splitlines() if row.strip()]
    if any(not re.fullmatch(r'[A-Za-z0-9_]+', name) for name in logical):
        raise ValueError('Invalid logical modem partition map')
    mapfile.write_text(''.join(name + ' /dev/block/by-name/' + name + '\n' for name in logical))
    config = ROOT / 'etc/config/u30pro_native_control'
    config.write_text("config control 'settings'\n\toption home_short_action 'none'\n\toption home_long_action 'none'\n\toption wifi_admin '1'\n")
    # Install the ABI-matching iwinfo package through apk, retaining ownership,
    # dependencies and checksums instead of overwriting a library behind apk.
    iwinfo = runpy.run_path(str(TOP/'tools/u30pro-iwinfo.py'))
    packages = iwinfo['verified_packages']()
    subprocess.run(['docker', 'run', '--rm', '--platform', 'linux/arm64',
        '-v', str(ROOT)+':/target', '-v', str(iwinfo['OUT'])+':/iwinfo:ro',
        '--entrypoint', '/usr/bin/apk', ROOT_IMAGE, '--root', '/target',
        'add', '--allow-untrusted', '--no-network', '--scripts=no',
        '--commit-hooks=no', *['/iwinfo/'+p.name for p in packages]], check=True)
    if digest(ROOT/'usr/lib/libiwinfo.so.20230701') != iwinfo['sha'](iwinfo['OUT']/'libiwinfo.so.20230701'):
        raise ValueError('Prepared root does not contain the verified iwinfo library')
    receipt = ROOT/'usr/share/mu300/iwinfo-aic-build.json'
    receipt.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(iwinfo['OUT']/'build.json', receipt)
    PAYLOAD['prune'](ROOT, MODEL)
    (STAGE / 'state.json').write_text(json.dumps({
        'base': BASE_SHA, 'step': 'sources-installed',
        'image_sha256': report['image_sha256'],
    }))
    print('Shared UMS9632 sources installed for '+MODEL['label']+': ' + str(ROOT))


def refresh_sources():
    """Incrementally refresh the owned retained root after verified assembly."""
    sources(refresh=True)


def target(command, *, readonly=False):
    mount = str(ROOT) + (':/target:ro' if readonly else ':/target')
    return subprocess.check_output(['docker', 'run', '--rm', '--platform', 'linux/arm64',
        '-v', mount, '--entrypoint', '/bin/sh',
        ROOT_IMAGE, '-ec', command], text=True)


def regulatory_database():
    path = ROOT/REGDB
    if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError('Missing or invalid prepared root file: '+REGDB)
    # APK verifies the distribution package at install time. Check that the
    # installed database still owns this exact file and its content matches.
    result = target(f'apk --root /target --no-network info --who-owns /{REGDB}\n'
                    'apk --root /target --no-network audit --system /lib/firmware', readonly=True)
    lines = result.splitlines()
    owner = re.fullmatch(rf'/{re.escape(REGDB)} is owned by (wireless-regdb-\S+)', lines[0]) if lines else None
    if not owner or any(line.endswith(' '+REGDB) for line in lines[1:]):
        raise ValueError('Prepared root regulatory.db differs from the wireless-regdb APK')
    data = path.read_bytes()
    if len(data) < 12 or data[:8] != b'RGDB\x00\x00\x00\x14':
        raise ValueError('Prepared root regulatory.db is incompatible with cfg80211')
    print(f'Early regulatory database: {owner[1]} sha256={hashlib.sha256(data).hexdigest()}')
    return data


def apply_alternatives(root):
    """Apply package-declared command priorities without running service scripts."""
    chosen={}
    for manifest in sorted((root/'lib/apk/packages').glob('*.alternatives')):
        for row in manifest.read_text().split():
            priority,link,destination=row.split(':',2)
            if not priority.isdigit() or any(not n.startswith('/') or '..' in PurePosixPath(n).parts for n in (link,destination)):
                raise ValueError('Invalid package alternative: '+str(manifest))
            previous=chosen.get(link)
            candidate=(int(priority),destination)
            if previous is None or candidate[0]>previous[0]:chosen[link]=candidate
            elif candidate[0]==previous[0] and candidate[1]!=previous[1]:
                raise ValueError('Conflicting package alternative: '+link)
    for link,(_,destination) in chosen.items():
        path=root/link.lstrip('/'); target=root/destination.lstrip('/')
        if not target.is_file():raise ValueError('Missing alternative target: '+destination)
        path.parent.mkdir(parents=True,exist_ok=True)
        if not path.parent.resolve().is_relative_to(root.resolve()):raise ValueError('Alternative escaped root: '+link)
        if path==target:raise ValueError('Self-referencing package alternative: '+link)
        path.unlink(missing_ok=True)
        path.symlink_to(os.path.relpath(target,path.parent))


def busybox_aliases(root, applets):
    bindir = root/'opt/mu300/busybox-bin'
    bindir.mkdir(parents=True, exist_ok=True)
    (root/'bin').mkdir(exist_ok=True)
    for applet in applets:
        if not re.fullmatch(r'[A-Za-z0-9_\[.\]-]+', applet) or applet in ('.','..'):
            raise ValueError('Invalid busybox applet')
        link = bindir/applet
        # This is the generated alias namespace, not package-owned /bin.
        # Retire a prior regular shim when the selected BusyBox now supplies it.
        if link.is_dir() and not link.is_symlink():
            raise ValueError('Unexpected directory in BusyBox aliases: '+applet)
        if link.exists() or link.is_symlink():
            link.unlink()
        link.symlink_to('../bin/busybox')
        if not any((root/folder/applet).exists() or (root/folder/applet).is_symlink()
                   for folder in ('bin','sbin','usr/bin','usr/sbin')):
            (root/'bin'/applet).symlink_to('/opt/mu300/bin/busybox')


def configure_bluetooth():
    for name in ('usr/bin/bluetoothd', 'usr/bin/btattach', 'etc/init.d/dbus',
                 'etc/init.d/bluetoothd', 'etc/bluetooth/keys'):
        if not (ROOT/name).exists():
            raise ValueError('Missing Bluetooth dependency: ' + name)
    path = ROOT/'etc/bluetooth/main.conf'
    content = path.read_text()
    if re.search(r'^AutoEnable\s*=', content, flags=re.M):
        content = re.sub(r'^AutoEnable\s*=.*$', 'AutoEnable=false', content, flags=re.M)
    elif re.search(r'^\[Policy\][ \t]*$', content, flags=re.M):
        content = re.sub(r'^\[Policy\][ \t]*$', '[Policy]\nAutoEnable=false', content, flags=re.M)
    else:
        content += '\n[Policy]\nAutoEnable=false\n'
    path.write_text(content)


def finish():
    owned()
    state = json.loads((STAGE/'state.json').read_text())
    if state['step'] != 'sources-installed':
        raise ValueError('Apply current sources before root finalization')
    report = verified_kernel()
    require_root_kernel(state, report)
    install_wifi()
    if MODEL['id']=='f50pro':
        runpy.run_path(str(TOP/'tools/f50pro-tailscale.py'))['install'](ROOT, WORK, KERNEL, ROOT_IMAGE, target)
        runpy.run_path(str(TOP/'tools/f50pro-easytier.py'))['install'](ROOT, WORK, ROOT_IMAGE)
        runpy.run_path(str(TOP/'tools/f50pro-vpn-firewall.py'))['install'](target)
    runpy.run_path(str(TOP/'tools/stage-ra-renew.py'))['stage'](ROOT)
    bb = ROOT / 'opt/mu300/bin/busybox'
    shutil.copyfile(LAYOUT['busybox'], bb); bb.chmod(0o755)
    applets = target('/target/opt/mu300/bin/busybox --list').splitlines()
    busybox_aliases(ROOT, applets)
    ntpd = runpy.run_path(str(TOP/'tools/f50pro-ntpd.py'))
    shutil.copy(ntpd['build'](LAYOUT, WORK), bb.with_name('ntpd'))
    runpy.run_path(str(TOP/'tools/stage-ntp.py'))['stage'](ROOT)
    etc = ROOT / 'etc/mu300'; etc.mkdir(exist_ok=True)
    if (etc/'model').read_text().strip()!=MODEL['id']:
        raise ValueError('Prepared root product differs; run sources for the selected profile first')
    (etc/'hotspot.conf').write_text('SSID='+MODEL['hostname']+'-OpenWrt\nPSK=openwrt1234\nBAND=5\nCHANNEL=36\nCOUNTRY=CN\n')
    (etc/'default-boot').write_text('android\n')
    (ROOT/'etc/inittab').write_text('::sysinit:/etc/init.d/rcS S boot\n::shutdown:/etc/init.d/rcS K shutdown\nttyGS0::askfirst:/usr/libexec/login.sh\n')
    password = subprocess.check_output(['openssl','passwd','-6','-salt','u30pro','root'], text=True).strip()
    shadow = ROOT/'etc/shadow'
    shadow.write_text(re.sub(r'^root:[^:]*:', 'root:' + password + ':', shadow.read_text(), flags=re.M))
    shadow.chmod(0o600)
    defaults = ROOT/'etc/uci-defaults/99-u30pro'
    defaults.write_text("#!/bin/sh\nuci set system.@system[0].hostname='U30Pro'\nuci set system.@system[0].zonename='Asia/Shanghai'\nuci set system.@system[0].timezone='CST-8'\nuci set unisoc_modem.main.at_port='/dev/stty_nr2'\nuci set unisoc_modem.main.sim_slots='2'\nuci set unisoc_modem.main.platform_defaults='u30pro'\nuci set luci.main.lang='zh_cn'\nuci commit system\nuci commit unisoc_modem\nuci commit luci\nexit 0\n")
    defaults.chmod(0o755)
    defaults.write_text(defaults.read_text().replace("hostname='U30Pro'", "hostname='"+MODEL['hostname']+"'"))
    if MODEL['id']=='f50pro':
        # OpenWrt creates /etc/config/system on first boot, before these defaults run.
        defaults.write_text(defaults.read_text().replace('uci commit system\n',
            "uci set 'system.@system[0].zram_comp_algo=zstd'\nuci commit system\n"))
        # Standard route priority only; no reachability monitor or Wi-Fi scanner.
        defaults.write_text(defaults.read_text().replace('exit 0\n',
            "uci set network.wan.metric='100'\nuci commit network\n"+
            runpy.run_path(str(TOP/'tools/f50pro-ipv6-config.py'))['COMMANDS']+'\nexit 0\n'))
    target("zone=$(uci -c /target/etc/config show firewall | sed -n \"s/^firewall\\.\\([^.=]*\\)\\.name='wan'$/\\1/p\"); "
           "[ -n \"$zone\" ]; uci -c /target/etc/config -q del_list firewall.$zone.network=wwan || true; "
           "uci -c /target/etc/config add_list firewall.$zone.network=wwan; uci -c /target/etc/config commit firewall")
    THEME['install'](ROOT, target, copy_tree)
    # Explicit service ownership. Never enable old MU300 Android chroots,
    # SC2355 LED/key/audio/DWC3 handlers, nor the reference celld/atd.
    selected = ('boot','sysfixtime','system','sysctl','log','urandom_seed','urngd',
        'network','dnsmasq','odhcpd','firewall','dropbear','rpcd','uhttpd','wpad',
        'cron','sysntpd','done','umount','u30pro-watchdog','u30pro-factory','mu300-cpu-driver','mu300-vendor','mu300-hw',
        'mu300-atd','mu300-smsd','mu300-modem-log','mu300-network-recovery','mu300-accounts','mu300-user-packages','ttyd',
        'mu300-ndp','mu300-post','unisoc-modem-ui',
        'unisoc-cpu','unisoc-cpu-cores','unisoc-network-performance','unisoc-sms-forward',
        'unisoc-traffic','unisoc-ttl','unisoc-ra-renew')
    rc = ROOT/'etc/rc.d'; rc.mkdir(exist_ok=True)
    configure_bluetooth()
    selected+=('f50pro-leds','f50pro-led-ready','f50pro-buttons','f50pro-system',
               'dbus','bluetoothd','f50pro-bluetooth')
    if MODEL['id']=='f50pro':
        selected+=('tailscale-settings','easytier','f50pro-web-phone','maofan-collector')
    for name in ('S09mu300-vendor', 'S15mu300-wifi-client'):
        old=rc/name
        if old.is_symlink() and os.readlink(old)=='../init.d/'+name[3:]:old.unlink()
    for name in selected:
        enable_service(ROOT, name)
    apply_alternatives(ROOT)
    subprocess.run(['depmod','-b',str(ROOT),'-F',str(KERNEL/'System.map'),report['version']],check=True)
    if MODEL['id']!='f50pro':
        sys.path.insert(0,str(TOP/'installer'))
        runpy.run_path(str(TOP/'installer/stage-ota.py'))['stage'](ROOT)
    THEME['audit'](ROOT, target)
    target('ucode /target/usr/libexec/unisoc-modem/limit-wifi-widths /target')
    patched=STAGE/'shared-patches.json'
    applied=json.loads(patched.read_text()) if patched.is_file() else {}
    # Migrate the previous fixed-SIPA patch through the reviewed source transform.
    runpy.run_path(str(TOP/'tools/stage-flow-offload.py'))['stage'](ROOT)
    if applied.pop('fw4-sipa-offload.patch', None) is not None:
        patched.write_text(json.dumps(applied,indent=2)+'\n')
    runpy.run_path(str(TOP/'tools/stage-wifi-patches.py'))['stage'](ROOT,TOP/'openwrt/patches',patched)
    applied=json.loads(patched.read_text())
    for name, relative in ((F50PRO_VIF_PATCH,'usr/share/hostap/common.uc'),):
        source=TOP/'openwrt/patches'/name; file=ROOT/relative
        before=applied.get(name)
        if before:
            if before!={'patch':digest(source),'result':digest(file)}:
                raise ValueError('Shared root patch source/result changed: '+name)
        else:
            subprocess.run(['patch','--batch','--fuzz=0','-d',str(ROOT),'-p1','-i',str(source)],check=True)
            applied[name]={'patch':digest(source),'result':digest(file)}
            patched.write_text(json.dumps(applied,indent=2)+'\n')
    baseline=target('MU300_LIB=1; export MU300_LIB; . /target/opt/mu300/bin/mu300-update; upk_manual /target openwrt')
    if not baseline.strip():raise ValueError('Image package baseline is empty')
    (etc/'image-packages').write_text(baseline)
    (ROOT/'etc/.mu300-accounts-from-image').touch()
    if MODEL['id']=='f50pro':
        runpy.run_path(str(TOP/'tools/f50pro-system-image.py'))['install_runtime'](ROOT)
    # This native board does not use the SC2355 firmware-SAE bridge.
    bad = [p for p in ROOT.rglob('*') if p.is_file() and p.name in ('xray','sing-box','singbox','openvpn')]
    if bad: raise ValueError('Unexpected bundled VPN engine')
    PAYLOAD['prune'](ROOT, MODEL)
    (STAGE/'state.json').write_text(json.dumps({**state, 'step': 'root-ready'}))
    print(MODEL['label']+' root ready; shared modem/USB, screen='+str(MODEL['screen'])+', battery='+str(MODEL['battery']))


def canonical_boot():
    owned()
    check = runpy.run_path(str(TOP/'tools/u30pro-build.py'))
    check['check_sources']()
    _, paths = check['load_layout'](None, WORK)
    check['check_inputs'](paths)
    report = verified_kernel()
    image = KERNEL/'arch/arm64/boot/Image'
    wrapped = STAGE/'Image.wrapped'
    if wrapped.is_file():
        proof = json.loads(wrapped.with_suffix('.manifest.json').read_text())
        if proof['input_sha256'] != digest(image) or proof['output_sha256'] != digest(wrapped):
            raise ValueError('Wrapped Image is stale; inspect owned staging')
    else:
        subprocess.run([sys.executable,str(NATIVE/'kernel/ums9632/wrap_image.py'),
                        '--image',str(image),'--out',str(wrapped)],check=True)
    fw = runpy.run_path(str(NATIVE/'tools/firmware.py'))
    builder = runpy.run_path(str(TOP/'boot/build-boot-image.py'))
    files = {}
    for name, path in {
        'init':TOP/'platforms/ums9632/init', 'bin/busybox':Path(LAYOUT['busybox']),
        'bin/mu300-lan-ip':TOP/'rootfs/overlay/opt/mu300/bin/mu300-lan-ip',
        'etc/u30pro-boot-wait.sh':TOP/'platforms/ums9632/boot-wait.sh',
        'etc/mu300-storage.sh':TOP/'rootfs/overlay/opt/mu300/lib/storage.sh',
        'usr/sbin/u30pro-nodes':RUNTIME/'u30pro-nodes',
        'usr/sbin/u30pro-usb':NATIVE/'ui/native-control/overlay/usr/sbin/u30pro-usb'}.items():
        files[name] = (path.read_bytes().replace(b'\r\n',b'\n') if name != 'bin/busybox' and path.read_bytes().startswith(b'#!') else path.read_bytes(), stat.S_IFREG|0o755)
    files['etc/mu300-model'] = ((MODEL['id']+'\n').encode(),stat.S_IFREG|0o644)
    if MODEL['id']=='f50pro':
        files['etc/f50pro-root.sh'] = ((TOP/'devices/f50pro/system/root.sh').read_bytes(),stat.S_IFREG|0o644)
        files['etc/f50pro-kernel-sha256'] = ((digest(wrapped)+'\n').encode(),stat.S_IFREG|0o644)
        files[REGDB] = (regulatory_database(), stat.S_IFREG|0o644)
    ram = builder['lz4_legacy'](builder['cpio_archive']({'dev','proc','sys','run','tmp','disk','newroot'},files))
    stock = (paths['boot_templates']/'boot.img').read_bytes()
    header = bytearray(stock[:4096]); kernel = wrapped.read_bytes()
    struct.pack_into('<II',header,8,len(kernel),len(ram))
    struct.pack_into('<I',header,1580,0)
    header[44:1580] = b'loglevel=5\0'.ljust(1536,b'\0')
    result = fw['retain_avb_container'](stock,bytes(header)+kernel+bytes(-len(kernel)%4096)+ram)
    if len(result) != 64<<20 or 4096+len(kernel)+len(ram)>48<<20:
        raise ValueError('Canonical boot does not fit the MU300 boot ABI')
    (STAGE/'boot-linux.img').write_bytes(result)
    print('Canonical MU300 boot built with wrapped U30 Pro Image; device/slot binding is deferred to installation')


def boot_smoke(package_root):
    import zlib
    def load(name,path):
        spec=importlib.util.spec_from_file_location(name,path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module
    builder=load('native_package_repacker',package_root/'desktop/boot_image.py')
    native=load('native_package_containers',package_root/'desktop/native_u30pro.py')
    parser=load('native_package_metadata',TOP/'installer/runtime/luci-app-unisoc-ota/root/usr/lib/unisoc-ota/boot.py')
    base=(package_root/'payload/boot-linux.img').read_bytes()
    assert base[44:55]==b'loglevel=5\0'
    if MODEL['id']=='f50pro':
        expected_regdb = {REGDB: ((ROOT/REGDB).read_bytes(), stat.S_IFREG|0o644)}
        assert parser.metadata(base,'mu300',lambda n:n==REGDB) == expected_regdb
        android_compress = runpy.run_path(str(TOP/'android/f50pro-reinstall/install.py'))['lz4_literals']
    # Maintenance starts from the canonical payload, not the installation-bound
    # boot. Prove its early init dependencies are present before releasing it.
    from backend.uninstall_boot import build as uninstall_boot
    for slot in ('a','b'):
        request=uninstall_boot(base,'mu300',{},android_slot=slot)
        early=parser.metadata(request,'mu300',lambda n:n in (
            'init','etc/mu300-storage.sh','etc/u30pro-boot-wait.sh','etc/mu300-desktop-root-mode'))
        assert early['etc/mu300-storage.sh'][0] == (TOP/'rootfs/overlay/opt/mu300/lib/storage.sh').read_bytes().replace(b'\r\n',b'\n')
        assert b'. /etc/mu300-storage.sh' in early['init'][0]
        assert b'. /etc/mu300-desktop-storage.sh' not in early['init'][0]
        assert b'exec /bin/busybox sh /openwrt-uninstall/worker.sh' in early['init'][0]
        assert early['etc/mu300-desktop-root-mode'][0] == b'prepare\n'
    print('Canonical uninstall init dependencies: both slots verified',flush=True)
    stock=Path(LAYOUT['boot_templates'])
    templates={name:(stock/(name+'.img')).read_bytes() for name in ('boot','vendor_boot','init_boot')}
    proof=[]
    for slot,mode in (('a','part'),('b','part'),('a','prepare'),('b','install-part')):
        live=bytearray(32);live[:4]=('_'+slot).encode()+b'\0\0';live[4:8]=b'BCAB';live[8]=1;live[9]=2
        live[12]=0x8f;live[14]=0x8e
        if slot=='b':live[12],live[14]=live[14],live[12]
        struct.pack_into('<I',live,28,zlib.crc32(live[:28]))
        compress = android_compress if MODEL['id']=='f50pro' and (slot,mode)==('b','part') else None
        image=builder.build(base,package_root/'desktop/files/boot',mode,bytes(live),slot,
            prepare='CID:mmcblk0p99:1:2:3' if mode=='prepare' else None,
            identity='CID:mmcblk0p99:1:2:3' if mode=='install-part' else None,
            compress=compress)
        metadata=parser.metadata(image,'mu300',lambda n:n in ('init','etc/mu300-android-slot','etc/mu300-desktop-root-mode','etc/u30pro-boot-wait.sh'))
        assert metadata['etc/mu300-android-slot'][0]==(slot+'\n').encode()
        assert metadata['etc/mu300-desktop-root-mode'][0]==(mode+'\n').encode()
        assert b'U30PRO-MU300 storage bootstrap' in metadata['init'][0]
        assert metadata['etc/u30pro-boot-wait.sh'][0] == (TOP/'platforms/ums9632/boot-wait.sh').read_bytes().replace(b'\r\n', b'\n')
        if MODEL['id']=='f50pro':
            early=parser.metadata(image,'mu300',lambda n:n in ('bin/mu300-lan-ip','etc/f50pro-root.sh','etc/f50pro-kernel-sha256'))
            assert early['bin/mu300-lan-ip'][0]==(TOP/'rootfs/overlay/opt/mu300/bin/mu300-lan-ip').read_bytes()
            assert early['etc/f50pro-root.sh'][0]==(TOP/'devices/f50pro/system/root.sh').read_bytes()
            assert early['etc/f50pro-kernel-sha256'][0].strip()==digest(STAGE/'Image.wrapped').encode()
        outputs=native.images(package_root,image,templates)
        assert outputs['boot'][44:1580]==base[44:1580], 'Native binding lost product kernel parameters'
        if MODEL['id']=='f50pro':
            assert parser.metadata(outputs['boot'],'mu300',lambda n:n==REGDB) == expected_regdb
            assert parser.native_boot_parts(outputs['boot'])[1] == parser.native_vendor_parts(outputs['vendor_boot'])[0]
        if mode == 'part':
            # Test the actual release -> installed -> OTA path, not only the
            # fresh installer. A consistent three-image set can still fail
            # before root mount if OTA loses the installed storage adapter.
            installed = parser.metadata(outputs['boot'], 'mu300', parser._native_storage)
            rebound = parser.bind(base, outputs['boot'], 'mu300')
            kept = parser.metadata(rebound, 'mu300', parser._native_storage)
            assert installed and kept == installed, 'OTA lost installed native storage/repair dependencies'
            for required in ('etc/mu300-desktop-storage.sh', 'etc/mu300-internal-ext4.sh',
                             'repair/usr/sbin/e2fsck', 'repair/lib/ld-musl-aarch64.so.1'):
                assert required in kept, 'OTA boot is missing '+required
            updated = parser.native_images(rebound, outputs)
            assert parser.native_boot_parts(updated['boot'])[1] == parser.native_vendor_parts(updated['vendor_boot'])[0]
            assert parser.native_vendor_parts(updated['vendor_boot'])[1:3] == parser.native_vendor_parts(outputs['vendor_boot'])[1:3]
        args=outputs['vendor_boot'][28:2076].split(b'\0',1)[0]
        if MODEL['id']=='f50pro':
            assert b'u30pro_sim_mux.layout=mu3356' in args
            assert b'u30pro_ump965x_fgu.battery_present=0' in args
            assert b'f50pro_external_power_only=1' in args
        else:
            assert b'layout=mu3356' not in args
        proof.append({'android_slot':slot,'linux_slot':'b' if slot=='a' else 'a','mode':mode,
            'images':{name:hashlib.sha256(data).hexdigest() for name,data in outputs.items()}})
        print('Packaged boot/stock-DTB/slot smoke: '+slot+' -> '+mode,flush=True)
    (package_root/'docs/BOOT-SMOKE.json').write_text(json.dumps({'device_writes':False,'cases':proof},indent=2)+'\n')


def root_archive_member(member):
    # A retained build root may have been used for isolated chroot tests.
    # Runtime state belongs to the next boot, never to a distributable image.
    parts = PurePosixPath(member.name).parts
    if len(parts) > 1 and parts[0] in ('tmp', 'run'):
        return None
    return member


def require_root_kernel(state, report):
    if state.get('image_sha256') != report['image_sha256']:
        raise ValueError('Prepared root and kernel differ; reapply sources')


def require_audio(report):
    module_root = ROOT / 'lib/modules' / report['version']
    outputs = [Path(name).with_suffix('.ko') for name in
               (KERNEL / 'modules.order').read_text().splitlines()]
    audio_outputs = {path.name: KERNEL / path for path in outputs if path.name in AUDIO_MODULES}
    if audio_outputs.keys() != AUDIO_MODULES:
        raise ValueError('Build is missing source-built cellular audio modules')
    for name, built in audio_outputs.items():
        prepared = module_root / name
        if not prepared.is_file() or digest(prepared) != digest(built):
            raise ValueError('Prepared audio module differs from the build: '+name)
    installed = installed_packages()
    if 'alsa-utils' not in installed:
        raise ValueError('Prepared root is missing the ALSA tools package')
    for name in ('amixer', 'arecord', 'aplay'):
        path = ROOT/'usr/bin'/name
        if not path.is_file() or not os.access(path, os.X_OK):
            raise ValueError('Prepared ALSA tool is missing or not executable: '+name)
    for name in ('prepare-audio', 'pcm-scene', 'check-audio'):
        path = ROOT/AUDIO_RUNTIME/name
        expected = (F50PRO_OVERLAY/AUDIO_RUNTIME/name).read_bytes().replace(b'\r\n', b'\n')
        if not path.is_file() or not os.access(path, os.X_OK) or path.read_bytes() != expected:
            raise ValueError('Prepared audio diagnostic is missing, stale or not executable: '+name)
    for directory in ('etc/modules.d', 'etc/modules-boot.d'):
        for path in (ROOT/directory).iterdir():
            if not path.is_file():
                continue
            for line in path.read_text().splitlines():
                fields = line.split()
                if fields and fields[0].replace('_', '-') + '.ko' in AUDIO_MODULES:
                    raise ValueError('Unexpected audio boot autoload: '+str(path.relative_to(ROOT)))
    if any(name.startswith(('asterisk', 'luci-app-f50pro-voice')) for name in installed):
        raise ValueError('Unexpected SIP package in the prepared F50 Pro root')
    for relative in ('etc/asterisk', 'etc/init.d/f50pro-voice', 'usr/libexec/f50pro-voice',
                     'usr/libexec/rpcd/f50pro_voice', 'usr/share/luci/menu.d/luci-app-f50pro-voice.json'):
        if os.path.lexists(ROOT/relative):
            raise ValueError('Unexpected SIP runtime in the prepared F50 Pro root: '+relative)


def package():
    owned()
    report = verified_kernel()
    state = json.loads((STAGE/'state.json').read_text())
    if state['step'] != 'root-ready':
        raise ValueError('Root is not finalized')
    require_root_kernel(state, report)
    require_audio(report)
    require_dnsmasq_full()
    require_wifi()
    runpy.run_path(str(TOP/'tools/f50pro-ntpd.py'))['audit'](ROOT, WORK, LAYOUT)
    if MODEL['id']=='f50pro':
        installed = installed_packages()
        if not set(PYTHON_RUNTIME) <= installed or set(RETIRED_APKS) & installed:
            raise ValueError('Unexpected F50 Pro Python or storage packages; run sources')
        if not set(LUCI_PACKAGES) <= installed or THEME['retired_packages'](installed):
            raise ValueError('Unexpected F50 Pro LuCI package selection; run sources')
        THEME['audit'](ROOT, target)
        runpy.run_path(str(TOP/'tools/f50pro-web-phone.py'))['audit'](ROOT, WORK)
        runpy.run_path(str(TOP/'tools/f50pro-tailscale.py'))['audit'](ROOT)
        runpy.run_path(str(TOP/'tools/f50pro-easytier.py'))['audit'](ROOT)
        runpy.run_path(str(TOP/'tools/f50pro-vpn-firewall.py'))['audit'](target)
    package_root = STAGE/'package'
    if package_root.exists():
        raise ValueError('Package staging already exists; inspect it before clean-staging')
    # Validate source-pinned shared installers before assembling anything.
    sys.path.insert(0,str(TOP/'installer'))
    gui = runpy.run_path(str(TOP/'installer/package_gui.py'))
    artifacts = Path(LAYOUT['installer_artifacts'])
    # Select explicit native inputs exactly as the shared E5/MU300 packagers do.
    # Validate before assembly; a stale artifact never selects another cache.
    selected = {key:Path(os.environ.get(key,str(artifacts/name))) for key,name in (
        ('OPENWRT_GUI_ARTIFACT','windows'),('OPENWRT_GUI_MACOS_ARTIFACT','macos-arm64'),
        ('OPENWRT_GUI_ANDROID_ARTIFACT','android'))}
    for platform,key in (('windows-x64','OPENWRT_GUI_ARTIFACT'),('macos-arm64','OPENWRT_GUI_MACOS_ARTIFACT')):
        gui['validate_artifact'](selected[key],platform,gui['sources']())
    os.environ.update({key:str(path) for key,path in selected.items()})
    if MODEL['id']!='f50pro':
        runpy.run_path(str(TOP/'installer/package_android.py'))['artifact'](selected['OPENWRT_GUI_ANDROID_ARTIFACT'])
    canonical_boot()
    if (ROOT/'etc/mu300/model').read_text().strip()!=MODEL['id']:
        raise ValueError('Prepared root product differs from requested release')
    release = runpy.run_path(str(TOP/'tools/release-identity.py'))['identify'](TOP,MODEL['id'],report['version'])
    release['android_models']=MODEL['android_models']
    release['distribution'] = 'full-installer'
    clean = MODEL['id']=='f50pro'
    release['storage_layout'] = 'mu300root-container'
    if clean:
        release['install_policy'] = 'clean-only'
    release['hardware_reference'] = json.loads((TOP/'platforms/ums9632/profile.json').read_text())['hardware_reference']['commit']
    (ROOT/'etc/mu300/release.json').write_text(json.dumps(release,indent=2)+'\n')
    (ROOT/'etc/mu300/image-version').write_text(release['image_version']+'\n')
    package_root.mkdir()
    archive_path = package_root/'mu300-openwrt.tar.gz'
    if clean:
        config = (KERNEL/'.config').read_text().splitlines()
        for flag in ('CONFIG_SQUASHFS=y','CONFIG_SQUASHFS_ZLIB=y','CONFIG_OVERLAY_FS=y'):
            if flag not in config:
                raise ValueError('Missing kernel capability: '+flag)
        image = runpy.run_path(str(TOP/'tools/f50pro-system-image.py'))
        image['clean_payload'](ROOT,archive_path,report['version'],digest(STAGE/'Image.wrapped'))
    else:
        (ROOT/'etc/unisoc-ota/current.json').write_text(json.dumps({'family':'mu300','profile':MODEL['id'],
            'version':release['image_version'],'kernel_release':report['version']})+'\n')
        with tarfile.open(archive_path,'w:gz',compresslevel=3,dereference=False) as archive:
            for path in sorted(ROOT.iterdir()): archive.add(path,arcname=path.name,filter=root_archive_member)
    shutil.copyfile(STAGE/'boot-linux.img',package_root/'boot-linux.img')
    shutil.copyfile(LAYOUT['busybox'],package_root/'busybox')
    files = {
        'module.prop':TOP/'android/magisk/mu300-openwrt-tf/module.prop',
        'locale.sh':TOP/'android/magisk/mu300-openwrt-tf/locale.sh',
        'switch.sh':TOP/'android/magisk/mu300-linux-switch/switch.sh',
        'bootchain.sh':TOP/'android/magisk/mu300-linux-switch/bootchain.sh'}
    names = ('android-bootchain.sh','mu300-vendor-from-device.sh')
    if not clean:
        names += ('android-install.sh','tf-storage.sh','tf-stage.sh','tf-install-worker.sh')
    for name in names:
        files[name]=TOP/'tools'/name
    for name,path in files.items(): shutil.copyfile(path,package_root/name)
    shutil.copyfile(ROOT/'opt/mu300/vendor/u30pro/modem/map.tsv',package_root/'u30pro-map.tsv')
    (package_root/'module.prop').write_text('id='+MODEL['id']+'_openwrt\nname='+MODEL['label']+' OpenWrt (desktop installer)\nversion='+release['image_version']+'\nversionCode='+str(release['build_epoch'])+'\nauthor=minikano\ndescription=Extract and use OpenWrt Installer; native boot containers generated per device\n')
    # A Magisk shell cannot construct U30 Pro's three boot containers. Do not
    # let the legacy MU300 single-boot worker flash an incomplete chain.
    (package_root/'customize.sh').write_text("#!/system/bin/sh\nabort '"+MODEL['label']+": extract ZIP and use OpenWrt Installer; direct Magisk flashing is not supported.'\n")
    runpy.run_path(str(TOP/'tools/tf-payload-manifest.py'))['manifest'](package_root, clean=clean)
    runpy.run_path(str(TOP/'desktop/package.py'))['assemble'](
        package_root,Path(LAYOUT['maintenance']),report['version'],clean=clean)
    (package_root/'desktop/release.json').write_text(json.dumps(release,indent=2)+'\n')
    (package_root/'START-HERE.md').write_text((TOP/'devices'/MODEL['id']/'START-HERE.md').read_text(),encoding='utf-8')
    if not clean:
        shutil.copyfile(TOP/'docs/U30PRO-INSTALLER-20261102.zh-CN.md',
                        package_root/'docs/U30PRO-INSTALLER-20261102.zh-CN.md')
    shutil.copyfile(TOP/'docs/DATA-ROAMING-20261103.zh-CN.md',
                    package_root/'docs/DATA-ROAMING-20261103.zh-CN.md')
    for name in ('EUICC.zh-CN.md','INCOMING-CALL-ALERTS.zh-CN.md','FLOW-OFFLOAD-SWITCH.zh-CN.md','EXTERNAL-MODULE-ABI.zh-CN.md'):
        shutil.copyfile(TOP/'docs'/name,package_root/'docs'/name)
    shutil.copyfile(STAGE/'Image.manifest.json',package_root/'docs/KERNEL-WRAPPER.json')
    shutil.copyfile(KERNEL/'u30pro-build.json',package_root/'docs/KERNEL-BUILD.json')
    shutil.copyfile(RUNTIME/'runtime.json',package_root/'docs/HARDWARE-RUNTIME.json')
    boot_smoke(package_root)
    manifest_path=package_root/'desktop/manifest.json'
    manifest=json.loads(manifest_path.read_text())
    manifest['product']=MODEL['id']
    manifest['android_models']=MODEL['android_models']
    mobile_key = os.environ.get('F50PRO_REINSTALL_SIGNING_KEY')
    if clean and mobile_key:
        runpy.run_path(str(TOP/'tools/f50pro-android-payload.py'))['sign'](
            package_root,ROOT,release,Path(mobile_key))
    for path in package_root.rglob('*'):
        if path.is_file() and path!=manifest_path:
            name=path.relative_to(package_root).as_posix()
            if name not in manifest['magisk']: manifest['desktop'][name]=digest(path)
    manifest_path.write_text(json.dumps(manifest,indent=2)+'\n')
    # The shared package checker must accept the assembled MU300-family layout.
    from backend.package import inspect_package
    inspect_package(package_root)
    output_dir=TOP/'release'; output_dir.mkdir(exist_ok=True)
    output=output_dir/(release['package_name']+'.zip')
    if output.exists(): raise ValueError('Existing release will not be overwritten')
    from archive_tools import write_member
    candidate=output.with_suffix('.zip.pending')
    with zipfile.ZipFile(candidate,'x',zipfile.ZIP_DEFLATED,compresslevel=3) as archive:
        for path in sorted(package_root.rglob('*')):
            if path.is_file():
                normalize_zip_timestamp(path)
                write_member(archive,path,path.relative_to(package_root).as_posix())
    runpy.run_path(str(TOP/'tools/build-release.py'))['verify_archive'](
        candidate,require_diff=not clean,require_android=not clean,require_clean=clean)
    candidate.rename(output)
    sha=digest(output)
    Path(str(output)+'.sha256').write_text(sha+'  '+output.name+'\n')
    (STAGE/'state.json').write_text(json.dumps({'base':BASE_SHA,'step':'packaged','release':str(output),'sha256':sha}))
    if package_root.is_symlink() or package_root.resolve().parent != STAGE.resolve():
        raise ValueError('Package staging cleanup escaped its owner')
    shutil.rmtree(package_root)
    print(json.dumps({'release':str(output),'sha256':sha,'bytes':output.stat().st_size,'hardware_tested':False}))


def clean_staging():
    owned()
    path=STAGE/'package'
    if path.is_symlink() or path.resolve().parent!=STAGE.resolve():
        raise ValueError('Refusing unowned package staging')
    if path.exists():shutil.rmtree(path)
    for name in ('Image.wrapped','Image.manifest.json','boot-linux.img'):
        (STAGE/name).unlink(missing_ok=True)
    print('Removed owned package assembly staging only; prepared root, inputs and releases retained')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage', choices=('bootstrap', 'dependencies', 'sources', 'refresh-sources', 'finish', 'canonical_boot', 'package','clean-staging'))
    args = p.parse_args()
    if os.environ.get('U30PRO_BUILD_LOCKED') != '1':
        raise SystemExit('Use tools/build-release.py run')
    globals()[args.stage.replace('-','_')]()
