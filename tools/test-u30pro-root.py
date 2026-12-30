#!/usr/bin/env python3
"""Target-root offline checks in an isolated container. No hardware mounts."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import shutil
import runpy
import shlex
import tempfile

TOP=Path(__file__).resolve().parents[1]
_, WORK, LAYOUT=runpy.run_path(str(TOP/'tools/build-settings.py'))['settings']()
ROOT=WORK/'package-work/u30pro-release/root'
MODEL=runpy.run_path(str(TOP/'tools/ums9632-profile.py'))['selected']()
PAYLOAD=runpy.run_path(str(TOP/'tools/product-payload.py'))


def run(command, platform_fixture=None):
    # A chroot is not booted: expose only entropy/null/zero, not host hardware.
    uptime=ROOT/'proc/uptime'
    created_uptime=not uptime.exists()
    if created_uptime:uptime.touch()
    zero=ROOT/'dev/zero';created_zero=not zero.exists()
    if created_zero:zero.touch()
    mounts=['--mount','type=bind,source=/dev/urandom,target=/target/dev/urandom,readonly',
            '--mount','type=bind,source=/dev/null,target=/target/dev/null',
            '--mount','type=bind,source=/dev/zero,target=/target/dev/zero,readonly',
            '--mount','type=bind,source=/proc/uptime,target=/target/proc/uptime,readonly']
    if platform_fixture:
        mounts+=['--mount','type=bind,source='+str(platform_fixture)+',target=/target/etc/mu300/platform,readonly']
    try:
        return subprocess.check_output(['docker','run','--rm','--platform','linux/arm64',
            '-v',str(ROOT)+':/target',*mounts,'--entrypoint','/bin/sh',LAYOUT['rootfs_image'],
            '-ec',command],text=True)
    finally:
        if created_uptime:uptime.unlink(missing_ok=True)
        if created_zero:zero.unlink(missing_ok=True)


def stage_unittest(fixture):
    """Make unittest available to a test fixture without installing an APK in the image."""
    library = fixture/'test-python'
    library.mkdir()
    directory = '/target/' + library.relative_to(ROOT).as_posix()
    run(f'cd {shlex.quote(directory)}; '
        'mkdir -p etc/apk; cp -R /etc/apk/keys /etc/apk/arch etc/apk/; '
        'cp /etc/apk/repositories.d/distfeeds.list etc/apk/repositories; '
        'apk --root "$PWD" --arch "$(cat etc/apk/arch)" --initdb --no-cache add '
        '--scripts=no --commit-hooks=no python3-unittest')
    module, = (library/'usr/lib').glob('python3.*/unittest')
    if not (ROOT/'usr/bin'/module.parent.name).is_file():
        raise ValueError('Test-only unittest does not match the target Python minor version')
    imports = fixture/'python-modules'
    imports.mkdir()
    module.rename(imports/'unittest')
    shutil.rmtree(library)
    return '/' + imports.relative_to(ROOT).as_posix()


def kernel_checks():
    """A refreshed root must contain the exact reviewed kernel's modules."""
    runpy.run_path(str(TOP/'tools/f50pro-ntpd.py'))['audit'](ROOT, WORK, LAYOUT)
    run('/target/opt/mu300/bin/ntpd --help 2>&1 | grep -q "NTP client/server"')
    runpy.run_path(str(TOP/'openwrt/stage-lpac.py'))['audit'](ROOT)
    package=runpy.run_path(str(TOP/'tools/u30pro-package.py'))
    report=package['verified_kernel']()
    package['require_audio'](report)
    runpy.run_path(str(TOP/'tools/f50pro-web-phone.py'))['audit'](ROOT, WORK)
    rpc = json.loads(run('chroot /target /usr/libexec/rpcd/f50pro-phone list'))
    assert set(rpc) == {'state', 'history', 'connect', 'action'}, 'Unexpected web phone RPC methods'
    run('chroot /target /usr/bin/amixer --version; '
        'chroot /target /usr/bin/arecord --version; '
        'chroot /target /usr/bin/aplay --version; '
        'chroot /target /usr/libexec/f50pro-audio/check-audio --help')
    abi=runpy.run_path(str(TOP/'tools/kernel-abi.py'))['receipt'](Path(LAYOUT['kernel_source']),Path(LAYOUT['kernel_objects']))
    assert json.loads((ROOT/'usr/share/mu300/kernel-abi.json').read_text())==abi, 'Stale module ABI receipt'
    objects=Path(LAYOUT['kernel_objects'])
    module_root=ROOT/'lib/modules'/report['version']
    assert set(module_root.parent.iterdir()) == {module_root}, 'Unexpected distribution module directory'
    expected=set()
    for name in (objects/'modules.order').read_text().splitlines():
        if name.endswith('.o'):name=name[:-2]+'.ko'
        if '..' in Path(name).parts or Path(name).is_absolute():
            raise ValueError('Unsafe kernel module receipt: '+name)
        installed=module_root/Path(name).name
        assert installed.is_file() and package['digest'](installed)==package['digest'](objects/name), \
            'Prepared kernel module differs from the current build: '+name
        expected.add(installed.name)
    actual={path.name for path in module_root.glob('*.ko')}
    assert actual==expected, f'Unexpected prepared kernel modules: {sorted(actual-expected)}'
    print(f'Matched Image/config/source receipt and {len(expected)} installed modules')


def tailscale_login_checks():
    tailscale = runpy.run_path(str(TOP/'tools/f50pro-tailscale.py'))
    tailscale['audit'](ROOT)
    with tempfile.TemporaryDirectory(prefix='tailscale-login-', dir=ROOT/'tmp') as directory:
        fixture = Path(directory)
        chroot_dir = '/' + fixture.relative_to(ROOT).as_posix()
        stub = fixture/'tailscale'
        stub.write_text(r"""#!/bin/sh
case "$1" in
    status)
        if [ "${2:-}" = --json ]; then
            printf '%s\n' '{"BackendState":"NeedsLogin"}'
        elif [ -s "$LOGIN_ARGS" ]; then
            printf '%s\n' 'Log in at: https://login.invalid/fixture'
        fi
        ;;
    login) printf '%s\n' "$@" > "$LOGIN_ARGS" ;;
    *) exit 2 ;;
esac
""")
        stub.chmod(0o755)
        script = f"""
let rpc = loadfile('/{tailscale['RPC']}')();
let reply = rpc.tailscale.do_login.call({{args:{{form_data:{{loginserver:'', loginserver_authkey:''}}}}}});
assert(reply.success && reply.url == 'https://login.invalid/fixture', sprintf('%J', reply));
"""
        command = f'export PATH={shlex.quote(chroot_dir)}:/usr/sbin:/usr/bin:/sbin:/bin; ' \
                  f'export LOGIN_ARGS={shlex.quote(chroot_dir + "/args")}; ' \
                  'ucode -e ' + shlex.quote(script)
        run('chroot /target /bin/sh -ec ' + shlex.quote(command))
        assert (fixture/'args').read_text().splitlines() == ['login', '--hostname=' + tailscale['HOSTNAME']]
    print('Tailscale LuCI first-login RPC passed the configured hostname')


def dnsmasq_checks():
    package=runpy.run_path(str(TOP/'tools/u30pro-package.py'))
    package['require_dnsmasq_full']()
    assert not (ROOT/'etc/modules.d/nf-conntrack-netlink').exists(), 'Built-in conntrack must not use distro autoload'
    output=run('chroot /target /usr/sbin/dnsmasq --version')
    features=next(line.split(':',1)[1].split() for line in output.splitlines()
                  if line.startswith('Compile time options:'))
    assert {'DHCPv6','DNSSEC','nftset','conntrack'}.issubset(features), output
    run('chroot /target /usr/sbin/dnsmasq --test --conf-file=/etc/dnsmasq.conf')


def bluetooth_checks():
    package = runpy.run_path(str(TOP/'tools/u30pro-package.py'))
    overlay = TOP/'devices/f50pro/overlay'
    library = Path('usr/lib/f50pro-bluetooth')
    files = [p.relative_to(overlay) for p in (overlay/library).rglob('*')
             if p.is_file() and '__pycache__' not in p.parts]
    files += [Path(name) for name in ('etc/init.d/f50pro-bluetooth',
        'usr/libexec/rpcd/f50pro-bluetooth',
        'usr/share/rpcd/acl.d/f50pro-bluetooth.json', 'usr/share/luci/menu.d/f50pro-bluetooth.json',
        'www/luci-static/resources/view/f50pro-bluetooth.js')]
    for name in files:
        assert (ROOT/name).read_bytes() == (overlay/name).read_bytes(), f'Stale Bluetooth file: {name}'
    for name in package['BLUETOOTH_DISTRO_AUTOLOAD']:
        for directory in ('etc/modules.d', 'etc/modules-boot.d'):
            assert not (ROOT/directory/name).exists(), f'Distro Bluetooth autoload: {name}'
    for service in ('dbus', 'bluetoothd', 'f50pro-bluetooth'):
        assert any(p.readlink().as_posix() == '../init.d/'+service
                   for p in (ROOT/'etc/rc.d').glob('S[0-9][0-9]'+service) if p.is_symlink())
    assert 'AutoEnable=false' in (ROOT/'etc/bluetooth/main.conf').read_text().splitlines()
    assert any(line.startswith('dbus:') for line in (ROOT/'etc/passwd').read_text().splitlines())
    kernel = package['verified_kernel']()['version']
    deps = (ROOT/'lib/modules'/kernel/'modules.dep').read_text().splitlines()
    assert any(line.startswith('aic_bt_rfkill.ko:') and 'aic8800_bsp.ko' in line for line in deps)
    assert 'btattach' in run('chroot /target /usr/bin/btattach --help')
    methods = json.loads(run('chroot /target /usr/libexec/rpcd/f50pro-bluetooth list'))
    assert set(methods) == {'status', 'pairing', 'command', 'reply'}
    script = 'import sys; sys.path.insert(0, "/usr/lib/f50pro-bluetooth"); import daemon'
    run('chroot /target /usr/bin/python3 -B -c '+shlex.quote(script))
    print('Matched native Bluetooth power module, service ordering, RPC, LuCI and ARM64 dependencies')


def fast_boot_checks():
    name = 'lib/preinit/31_unisoc_fast_boot'
    assert (ROOT/name).read_bytes() == (TOP/'openwrt/overlay'/name).read_bytes()
    for explicit, expected in ((0, 'y::lan'), (1, ':rescued:')):
        script = f'''
grep() {{ return {1-explicit}; }}
failsafe_wait() {{ FAILSAFE=rescued; }}
preinit_ip_deconfig() {{ pi_ifname=; }}
FAILSAFE=queued
pi_ifname=lan
. /{name}
failsafe_wait
preinit_ip_deconfig
[ "$pi_preinit_no_failsafe:$FAILSAFE:$pi_ifname" = "{expected}" ]
'''
        run('chroot /target /bin/sh -ec '+shlex.quote(script))
    print('Checked ordinary preinit skips the wait and explicit failsafe retains its original handlers')


def wifi_checks():
    """Check already-staged output without patching or refreshing receipts."""
    package = runpy.run_path(str(TOP/'tools/u30pro-package.py'))
    package['require_wifi']()
    scope=runpy.run_path(str(TOP/'tools/stage-wifi-patches.py'))
    target=ROOT/scope['RELATIVE']
    text=target.read_text()
    for function in ('device_no_dfs','device_chanlist_band'):
        assert text.count(function+'(config);')==1, 'Missing or duplicate Wi-Fi policy: '+function
    view=(ROOT/'www/luci-static/resources/view/network/wireless.js').read_text()
    assert 'unisoc-wifi-width-options:v1' in view, 'Missing unsupported-width UI policy'
    modules = ('/usr/share/hostap/common.uc', '/usr/share/ucode/wifi/ap.uc',
               '/usr/share/ucode/wifi/supplicant.uc')
    imports = '\n'.join(f"import * as wifi{i} from '{module}';"
                        for i, module in enumerate(modules))
    run('chroot /target /usr/bin/ucode -c -o /dev/null -e '+shlex.quote(imports))
    for program in ('hostapd.uc', 'wpa_supplicant.uc'):
        run('chroot /target /usr/bin/ucode -c -o /dev/null /usr/share/hostap/'+program)
    import_check = """import { phy_supports_ap_sta_mcc } from '/usr/share/hostap/common.uc';
if (phy_supports_ap_sta_mcc('f50pro-test-missing-phy'))
    die('Unexpected capability for a missing PHY');"""
    run('chroot /target /usr/bin/ucode -e '+shlex.quote(import_check))
    wifi = ROOT/'usr/share/ucode/wifi'
    hostap = ROOT/'usr/share/hostap'
    common = (hostap/'common.uc').read_text()
    host = (hostap/'hostapd.uc').read_text()
    ap = (wifi/'ap.uc').read_text()
    client = (wifi/'supplicant.uc').read_text()
    snippet = (TOP/'tests/f50pro_wifi_apsta.uc').read_text()
    snippets = {
        '// APSTA_CAPABILITIES': common[common.index('function phy_supports_ap_sta_mcc('):
                                         common.index('function wdev_set_radio_mask(')],
        '// APSTA_CREATE': host[host.index('function iface_add('):
                                host.index('function iface_config_macaddr_list(')],
        '/* APSTA_EVENTS */': host.split('\tapsta_state: {', 1)[1].split('\n\tconfig_get_macaddr_list:', 1)[0].rsplit('},', 1)[0],
        '/* APSTA_AP_DISABLED */': ap.split('config.start_disabled = ', 1)[1].split(';', 1)[0],
        '// APSTA_FREQUENCIES': client[client.index('function freq_in_range('):client.index('export function generate(')],
        '// APSTA_SCAN': client[client.index('\tif (!data.config.scan_list)'):
                                client.index('\n\tif (data.config.scan_list)')],
    }
    for marker, content in snippets.items():
        snippet = snippet.replace(marker, content)
    fixture = ROOT/'tmp/f50pro-wifi-apsta.uc'
    try:
        fixture.write_text(snippet)
        print(run('chroot /target /usr/bin/ucode /tmp/f50pro-wifi-apsta.uc'), end='')
    finally:
        fixture.unlink(missing_ok=True)
    print('Matched AP/STA packages, native F50 Pro VIF and composed DFS/band-list policy')


def modem_checks(include_dashboard=True):
    if os.environ.get('U30PRO_BUILD_LOCKED')!='1':raise ValueError('Use build-release.py run')
    assert (ROOT/'etc/mu300/model').read_text().strip()==MODEL['id']
    if MODEL['id']=='f50pro':
        commands=runpy.run_path(str(TOP/'tools/f50pro-ipv6-config.py'))['COMMANDS']
        assert commands in (ROOT/'etc/uci-defaults/99-u30pro').read_text(), 'Stale IPv6 first-boot defaults'
        fixture=ROOT/'tmp/f50-ipv6-config-test'
        fixture.mkdir()
        try:
            for name in ('network','dhcp','firewall'):
                shutil.copyfile(ROOT/'etc/config'/name,fixture/name)
            shell='UCI_CONFIG_DIR=/tmp/f50-ipv6-config-test; export UCI_CONFIG_DIR; uci() { /sbin/uci -c "$UCI_CONFIG_DIR" "$@"; };\n'
            shell+=commands+'\n'+commands+'\n'
            shell+='''
test "$(uci get network.wwan6.proto)" = dhcpv6
test "$(uci get network.wwan6.device)" = @wwan
test "$(uci get network.wwan6.sourcefilter)" = 0
test "$(uci get network.wwan6.fakeroutes)" = 0
test "$(uci get network.wwan6.metric)" = 40
test "$(uci get network.lan.ip6assign)" = 64
test "$(uci get dhcp.lan.ra)" = server
test "$(uci get dhcp.lan.ra_flags)" = other-config
test "$(uci get dhcp.wan.master)" = 0
test "$(uci get firewall.$f50_ipv6_zone.masq6)" = 1
test "$(uci get firewall.$f50_ipv6_zone.network | tr ' ' '\\n' | grep -cx wwan6)" = 1
echo 'PASS native IPv6 UCI defaults, idempotence and NAT66 zone'
'''
            print(run('chroot /target /bin/sh -ec '+shlex.quote(shell)),end='')
        finally:
            shutil.rmtree(fixture)
    common=ROOT/'usr/share/hostap/common.uc'
    vif_patch='wifi-scripts-f50pro-vif.patch'
    patches=json.loads((ROOT.parent/'shared-patches.json').read_text())
    package=runpy.run_path(str(TOP/'tools/u30pro-package.py'))
    assert patches.get(vif_patch)=={'patch':package['digest'](TOP/'openwrt/patches'/vif_patch),
                                   'result':package['digest'](common)}, 'Stale F50 Pro VIF patch'
    fixture=ROOT/'tmp/f50pro-wifi-vif.uc'
    try:
        source=common.read_text()
        start=source.index('function find_reusable_wdev(')
        end=source.index('\nfunction ',start+1)
        fixture.write_text((TOP/'tests/f50pro_wifi_vif.uc').read_text().replace(
            '// INSERT_PREPARED_FUNCTION',source[start:end]))
        print(run('chroot /target /usr/bin/ucode /tmp/f50pro-wifi-vif.uc'),end='')
    finally:
        fixture.unlink(missing_ok=True)
    iwinfo=runpy.run_path(str(TOP/'tools/u30pro-iwinfo.py'))
    iwinfo['verified_packages']()
    receipt=json.loads((ROOT/'usr/share/mu300/iwinfo-aic-build.json').read_text())
    assert receipt['inputs']==iwinfo['identity'](), 'Stale iwinfo source receipt in prepared root'
    assert iwinfo['sha'](ROOT/'usr/lib/libiwinfo.so.20230701')==receipt['files']['libiwinfo.so.20230701'], 'Prepared iwinfo library differs from verified APK'
    assert not (ROOT/'usr/sbin/f50pro-sim-preinit').exists(), 'Retired duplicate pre-CP helper remains'
    run('chroot /target /bin/sh -n /usr/sbin/u30pro-sim-preinit')
    for target,source in {
        'etc/init.d/mu300-ndp':'openwrt/overlay/etc/init.d/mu300-ndp',
        'lib/netifd/proto/mu300cell.sh':'openwrt/overlay/lib/netifd/proto/mu300cell.sh',
        'opt/mu300/bin/mu300-modemd':'rootfs/overlay/opt/mu300/bin/mu300-modemd',
        'opt/mu300/lib/data-events.sh':'rootfs/overlay/opt/mu300/lib/data-events.sh',
        'opt/mu300/lib/pdp-address.sh':'rootfs/overlay/opt/mu300/lib/pdp-address.sh',
        'opt/mu300/lib/sms-events.sh':'rootfs/overlay/opt/mu300/lib/sms-events.sh',
        'opt/mu300/lib/modemd-service.sh':'rootfs/overlay/opt/mu300/lib/modemd-service.sh',
        'lib/netifd/proto/mu300cell-v6.sh':'openwrt/overlay/lib/netifd/proto/mu300cell-v6.sh',
    }.items():
        assert (ROOT/target).read_bytes()==(TOP/source).read_bytes(), 'Stale modem input: '+target
    # Native dashboard on target Python/ucode, with private sysfs/netlink/ubus
    # fixtures. Copy only the small sources this fixture actually exercises.
    snapshot=ROOT/'tmp/u30pro-snapshot-test'
    snapshot.mkdir(exist_ok=False)
    try:
        names=['tests/test_sms_receive_store.py','tests/test_sms_slot_receive.py','rootfs/overlay/opt/mu300/bin/mu300-sms','rootfs/overlay/opt/mu300/bin/mu300-cmt-spool','rootfs/overlay/opt/mu300/lib/sms-pdu.awk','openwrt/luci-app-mu300/root/usr/libexec/unisoc-modem/call-notify','tests/helpers.py','tests/native_dashboard_fixture.py','tests/test_native_dashboard.py','tests/test_modemd.py',
               'rootfs/overlay/opt/mu300/bin/mu300-modemd',
               'openwrt/luci-app-mu300/root/usr/libexec/unisoc-modem/cell',
               'openwrt/luci-app-mu300/root/usr/libexec/unisoc-modem/dashboard-network.sh',
               'openwrt/luci-app-mu300/root/usr/share/ucode/mu300/dash.uc',
               'openwrt/luci-app-mu300/root/usr/libexec/unisoc-modem/hotspot.uc',
               'openwrt/luci-app-mu300/root/usr/libexec/unisoc-modem/apn.uc',
               'openwrt/luci-app-mu300/root/usr/share/rpcd/acl.d/luci-app-mu300.json']
        names += ['tests/test_cellular_mobility.py','tests/test_data_events.py',
                  'tests/test_ndp_service_mode.py','openwrt/overlay/etc/init.d/mu300-ndp',
                  'tests/test_sms_events.py','tests/test_registration_scope.py',
                  'rootfs/overlay/opt/mu300/bin/mobile-data',
                  'rootfs/overlay/opt/mu300/bin/mu300-smsd',
                  'rootfs/overlay/opt/mu300/bin/mu300-sim-env',
                  'rootfs/overlay/opt/mu300/lib/data-events.sh',
                  'rootfs/overlay/opt/mu300/lib/pdp-address.sh',
                  'rootfs/overlay/opt/mu300/lib/sms-events.sh',
                  'rootfs/overlay/opt/mu300/lib/sms-pool.sh',
                  'rootfs/overlay/opt/mu300/lib/modemd-service.sh',
                  'openwrt/overlay/lib/netifd/proto/mu300cell-v6.sh',
                  'openwrt/overlay/lib/netifd/proto/mu300cell.sh']
        for name in names:
            dest=snapshot/name;dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes((TOP/name).read_bytes())
            if name.startswith('rootfs/overlay/opt/mu300/bin/'):dest.chmod(0o755)
        test_python = 'PYTHONPATH=' + stage_unittest(snapshot) + ' PYTHONDONTWRITEBYTECODE=1 '
        if include_dashboard:
            print(run('chroot /target /bin/sh -ec "cd /tmp/u30pro-snapshot-test/tests; '
                      + test_python + 'python3 -m unittest test_native_dashboard.NativeSnapshot"'),end='')
        platform_fixture=snapshot/'platform.fixture'
        platform_fixture.write_text('mu300\n')
        print(run('chroot /target /bin/sh -ec "mkdir -p /var/run/ubus; cd /tmp/u30pro-snapshot-test/tests; '
                  'MU300_TEST_SHELLS=sh MU300_TEST_UBUSD=/sbin/ubusd MU300_TEST_UBUS=/bin/ubus '
                  + test_python + 'python3 -m unittest -v '
                  'test_modemd.ModemdUbus.test_scoped_collect_writes_only_the_requested_sim_cache_and_channel '
                  'test_modemd.ModemdUbus.test_full_round_publishes_serving_and_neighbors_while_identity_is_pending '
                  'test_modemd.ModemdUbus.test_unanswered_core_publishes_error_without_identity_or_number_reads '
                  'test_modemd.ModemdUbus.test_at_status_and_events '
                  'test_cellular_mobility test_data_events test_sms_events test_sms_slot_receive test_sms_receive_store test_registration_scope test_ndp_service_mode"',platform_fixture),end='')
        print(run('chroot /target /bin/sh -ec "mkdir -p /var/run/ubus; cd /tmp/u30pro-snapshot-test/tests; '
                  'MU300_TEST_SHELLS=sh MU300_TEST_UBUSD=/sbin/ubusd MU300_TEST_UBUS=/bin/ubus '
                  + test_python + 'python3 -m unittest -v '
                  'test_modemd.ModemdUbus.test_pro_shared_pool_publishes_the_requested_card '
                  'test_modemd.ModemdUbus.test_pro_bearer_events_during_commands_and_idle '
                  'test_modemd.ModemdUbus.test_pro_nr0_voice_reaches_forwarding_and_screen_through_owner"'),end='')
    finally:
        shutil.rmtree(snapshot)
        # These unbooted-test directories are empty; never remove live files.
        for path in (ROOT/'tmp/run/ubus',ROOT/'tmp/run'):
            try:path.rmdir()
            except OSError:pass

def euicc_checks():
    """Run the installed ARM64 lpac against synthetic cards, never a modem."""
    fixture=ROOT/'tmp/f50pro-euicc-test';fixture.mkdir(exist_ok=False)
    names=('openwrt/tests/euicc.py',
           'openwrt/luci-app-mu300/root/usr/libexec/unisoc-modem/euicc',
           'openwrt/luci-app-mu300/root/usr/libexec/unisoc-modem/euicc-progress.py',
           'openwrt/luci-app-mu300/root/usr/share/unisoc-euicc/ca/gsma-rsp2-root-ci1.pem')
    try:
        for name in names:
            dest=fixture/name;dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(TOP/name,dest)
        print(run('chroot /target /bin/sh -ec '+shlex.quote(
            'UNISOC_LPAC_REFERENCE=/usr/lib/lpac PYTHONDONTWRITEBYTECODE=1 PYTHONPATH='
            + stage_unittest(fixture) + ' python3 /tmp/f50pro-euicc-test/openwrt/tests/euicc.py')),end='')
    finally:shutil.rmtree(fixture)
    print('PASS installed ARM64 lpac, mock eUICC read/write and routing locks; no card access')


def runtime_network_checks():
    """Run the production IPv6/AP migrations in the prepared target root."""
    image=LAYOUT['rootfs_image']
    for name in ('ipv6_inbound_netns.py','f50pro_wifi_ifname.py'):
        subprocess.run([sys.executable,str(TOP/'tests'/name),
                        '--root',str(ROOT),'--image',image],check=True,timeout=120)


def main():
    if os.environ.get('U30PRO_BUILD_LOCKED')!='1':raise ValueError('Use build-release.py run')
    kernel_checks()
    dnsmasq_checks()
    fast_boot_checks()
    bluetooth_checks()
    wifi_checks()
    euicc_checks()
    subprocess.run([sys.executable,str(TOP/'openwrt/tests/forward-regex-run.py'),
                    '--root',str(ROOT),'--image',LAYOUT['rootfs_image']],check=True)
    runtime_network_checks()
    flow=runpy.run_path(str(TOP/'tools/stage-flow-offload.py'))
    assert flow['FIXED'] in (ROOT/'usr/share/ucode/fw4.uc').read_text(), 'Stale fw4 topology discovery in prepared root'
    # These are production inputs, never files recovered from a hotfixed device.
    # Compare the assembled root too: source-only syntax tests miss stale staging.
    inputs={
        **{name:'openwrt/luci-app-mu300/root/'+name for name in ('usr/libexec/unisoc-modem/call-notify','usr/libexec/unisoc-modem/call-notify-events.uc','usr/libexec/unisoc-modem/sms-forward','usr/libexec/unisoc-modem/forward-filter.uc','usr/libexec/unisoc-modem/flow-offload.uc','usr/libexec/unisoc-modem/limit-wifi-widths')},
        'usr/libexec/unisoc-modem/ttl-engine':'openwrt/luci-app-mu300/root/usr/libexec/unisoc-modem/ttl-engine',
        'usr/libexec/unisoc-modem/ttl':'openwrt/luci-app-mu300/root/usr/libexec/unisoc-modem/ttl',
        'etc/hotplug.d/net/92-unisoc-ttl':'openwrt/luci-app-mu300/root/etc/hotplug.d/net/92-unisoc-ttl',
        'www/luci-static/resources/view/mu300/ttl.js':'openwrt/luci-app-mu300/htdocs/luci-static/resources/view/mu300/ttl.js',
        'opt/mu300/bin/led-status':'rootfs/overlay/opt/mu300/bin/led-status',
        'opt/mu300/bin/mu300-led':'rootfs/overlay/opt/mu300/bin/mu300-led',
        'opt/mu300/bin/mu300-sysd':'rootfs/overlay/opt/mu300/bin/mu300-sysd',
        'opt/mu300/bin/mu300-lowlatency':'rootfs/overlay/opt/mu300/bin/mu300-lowlatency',
        'opt/mu300/bin/mu300-toolkit':'rootfs/overlay/opt/mu300/bin/mu300-toolkit',
        'opt/mu300/bin/mu300-wifi-band':'rootfs/overlay/opt/mu300/bin/mu300-wifi-band',
        'usr/libexec/unisoc-modem/buttons':'openwrt/luci-app-mu300/root/usr/libexec/unisoc-modem/buttons',
        'www/luci-static/resources/mu300/buttons.js':'openwrt/luci-app-mu300/htdocs/luci-static/resources/mu300/buttons.js',
        'www/luci-static/resources/view/system/leds.js':'openwrt/overlay/www/luci-static/resources/view/system/leds.js',
        'www/luci-static/resources/view/mu300/battery.js':'openwrt/luci-app-mu300/htdocs/luci-static/resources/view/mu300/battery.js',

        'opt/mu300/bin/mu300-modemd':'rootfs/overlay/opt/mu300/bin/mu300-modemd',
        'opt/mu300/lib/modemd-service.sh':'rootfs/overlay/opt/mu300/lib/modemd-service.sh',
        'opt/mu300/bin/mu300-at':'rootfs/overlay/opt/mu300/bin/mu300-at',
        'opt/mu300/bin/mu300-dual-radio':'rootfs/overlay/opt/mu300/bin/mu300-dual-radio',
        'opt/mu300/bin/mu300-sim-env':'rootfs/overlay/opt/mu300/bin/mu300-sim-env',
        'opt/mu300/bin/mu300-smsd':'rootfs/overlay/opt/mu300/bin/mu300-smsd',
        'opt/mu300/bin/mu300-usb':'rootfs/overlay/opt/mu300/bin/mu300-usb',
        'opt/mu300/bin/mu300-physical-sim':'rootfs/overlay/opt/mu300/bin/mu300-physical-sim',
        'opt/mu300/bin/mu300-v50-sim':'rootfs/overlay/opt/mu300/bin/mu300-v50-sim',
        'opt/mu300/bin/mu300-data-sim':'rootfs/overlay/opt/mu300/bin/mu300-data-sim',
        'opt/mu300/bin/mobile-data':'rootfs/overlay/opt/mu300/bin/mobile-data',
        'opt/mu300/bin/mu300-sim-radio':'rootfs/overlay/opt/mu300/bin/mu300-sim-radio',
        'opt/mu300/bin/mu300-radio-allowed':'rootfs/overlay/opt/mu300/bin/mu300-radio-allowed',
        'usr/libexec/unisoc-modem/data-sim':'openwrt/luci-app-mu300/root/usr/libexec/unisoc-modem/data-sim',
        'usr/libexec/unisoc-modem/traffic':'openwrt/luci-app-mu300/root/usr/libexec/unisoc-modem/traffic',
        'usr/libexec/unisoc-modem/traffic-core.uc':'openwrt/luci-app-mu300/root/usr/libexec/unisoc-modem/traffic-core.uc',
        'usr/libexec/unisoc-modem/cell':'openwrt/luci-app-mu300/root/usr/libexec/unisoc-modem/cell',
        'usr/libexec/rpcd/mu300dash':'openwrt/luci-app-mu300/root/usr/libexec/rpcd/mu300dash',
        'www/luci-static/resources/view/mu300/sim.js':'openwrt/luci-app-mu300/htdocs/luci-static/resources/view/mu300/sim.js',
        'www/luci-static/resources/view/mu300/apn.js':'openwrt/luci-app-mu300/htdocs/luci-static/resources/view/mu300/apn.js',
        'www/luci-static/resources/view/mu300/forward.js':'openwrt/luci-app-mu300/htdocs/luci-static/resources/view/mu300/forward.js',
        'usr/libexec/unisoc-modem/lock':'openwrt/luci-app-mu300/root/usr/libexec/unisoc-modem/lock',
        'usr/libexec/unisoc-modem/lock-apply.sh':'openwrt/luci-app-mu300/root/usr/libexec/unisoc-modem/lock-apply.sh',
        'www/luci-static/resources/view/mu300/locks.js':'openwrt/luci-app-mu300/htdocs/luci-static/resources/view/mu300/locks.js',
        'usr/libexec/unisoc-modem/device-usb':'openwrt/luci-app-mu300/root/usr/libexec/unisoc-modem/device-usb',
        'usr/libexec/unisoc-modem/usb-link.uc':'openwrt/luci-app-mu300/root/usr/libexec/unisoc-modem/usb-link.uc',
        'www/luci-static/resources/mu300/common.js':'openwrt/luci-app-mu300/htdocs/luci-static/resources/mu300/common.js',
        'www/luci-static/resources/mu300/sim-radio.js':'openwrt/luci-app-mu300/htdocs/luci-static/resources/mu300/sim-radio.js',
        'www/luci-static/resources/view/mu300/home.js':'openwrt/luci-app-mu300/htdocs/luci-static/resources/view/mu300/home.js',
        'www/luci-static/resources/mu300/home-panel.js':'openwrt/luci-app-mu300/htdocs/luci-static/resources/mu300/home-panel.js',
        'www/luci-static/resources/mu300/refresh.js':'openwrt/luci-app-mu300/htdocs/luci-static/resources/mu300/refresh.js',
        'www/luci-static/resources/view/mu300/device.js':'openwrt/luci-app-mu300/htdocs/luci-static/resources/view/mu300/device.js',
        'www/luci-static/resources/mu300/roaming.js':'openwrt/luci-app-mu300/htdocs/luci-static/resources/mu300/roaming.js',
        'www/luci-static/resources/view/mu300/locks.js':'openwrt/luci-app-mu300/htdocs/luci-static/resources/view/mu300/locks.js',
        'opt/mu300/lib/roaming.uc':'rootfs/overlay/opt/mu300/lib/roaming.uc',
        'opt/mu300/lib/registration.sh':'rootfs/overlay/opt/mu300/lib/registration.sh',
        'usr/share/ucode/mu300/registration.uc':'rootfs/overlay/usr/share/ucode/mu300/registration.uc',
        'usr/share/ucode/mu300/signal-queue.uc':'rootfs/overlay/usr/share/ucode/mu300/signal-queue.uc',
        'opt/mu300/lib/network-recovery.uc':'openwrt/overlay/opt/mu300/lib/network-recovery.uc',
        'opt/mu300/bin/mu300-network-recovery':'openwrt/overlay/opt/mu300/bin/mu300-network-recovery',
        'opt/mu300/bin/mu300-ntpd':'openwrt/overlay/opt/mu300/bin/mu300-ntpd',
        'opt/mu300/bin/zram-start':'rootfs/overlay/opt/mu300/bin/zram-start',
        'usr/libexec/unisoc-modem/roaming':'openwrt/luci-app-mu300/root/usr/libexec/unisoc-modem/roaming',
        'usr/libexec/rpcd/unisoc-roaming':'openwrt/luci-app-mu300/root/usr/libexec/rpcd/unisoc-roaming',
        'usr/share/rpcd/acl.d/luci-app-mu300.json':'openwrt/luci-app-mu300/root/usr/share/rpcd/acl.d/luci-app-mu300.json',
        'opt/mu300/bin/openwrt-wifi-config':'rootfs/overlay/opt/mu300/bin/openwrt-wifi-config',
        'usr/share/ucode/mu300/native-channel.uc':'rootfs/overlay/usr/share/ucode/mu300/native-channel.uc',
        'usr/share/ucode/mu300/carrier.uc':'rootfs/overlay/usr/share/ucode/mu300/carrier.uc',
        'lib/netifd/proto/mu300cell.sh':'openwrt/overlay/lib/netifd/proto/mu300cell.sh',
        'lib/netifd/proto/mu300cell-v6.sh':'openwrt/overlay/lib/netifd/proto/mu300cell-v6.sh',
        'usr/libexec/unisoc-modem/cpu-voltage.uc':'openwrt/luci-app-mu300/root/usr/libexec/unisoc-modem/cpu-voltage.uc',
        'usr/libexec/unisoc-modem/cpu-cores.uc':'openwrt/luci-app-mu300/root/usr/libexec/unisoc-modem/cpu-cores.uc',
        'www/luci-static/resources/mu300/cpu-cores.js':'openwrt/luci-app-mu300/htdocs/luci-static/resources/mu300/cpu-cores.js',
        'usr/libexec/unisoc-modem/action':'openwrt/luci-app-mu300/root/usr/libexec/unisoc-modem/action',
        'usr/share/ucode/mu300/dash.uc':'openwrt/luci-app-mu300/root/usr/share/ucode/mu300/dash.uc',
        'www/luci-static/resources/view/mu300/cpu.js':'openwrt/luci-app-mu300/htdocs/luci-static/resources/view/mu300/cpu.js',
    }
    # Every native adapter and its menu/catalog files must reach the root too.
    overlay=TOP/'devices/f50pro/overlay'
    for path in overlay.rglob('*'):
        relative=path.relative_to(overlay)
        if path.is_file() and '__pycache__' not in relative.parts:
            inputs[str(relative)]=str(path.relative_to(TOP))
    if not MODEL['screen']:
        inputs.pop('usr/share/luci/menu.d/u30pro-wallpaper.json',None)
        assert not (ROOT/'usr/share/luci/menu.d/u30pro-wallpaper.json').exists()
    if MODEL['id']!='f50pro':
        inputs.pop('etc/modules.d/61-f50pro-leds',None)
        assert not (ROOT/'etc/modules.d/61-f50pro-leds').exists()
    absent=set(PAYLOAD['excluded'](MODEL))
    if MODEL['id']=='f50pro':
        runtime=runpy.run_path(str(TOP/'tools/f50pro-system-image.py'))
        runtime['verify_clean_root'](ROOT)
        runpy.run_path(str(TOP/'tools/f50pro-luci-theme.py'))['audit'](ROOT, run)
        run('for file in /target/usr/share/ucode/luci/template/themes/maofan/*.ut; do '
            'chroot /target /usr/bin/ucode -T -c -o /dev/null "${file#/target}" || exit; done')
        run('for file in /target/usr/share/maofan/*.uc; do '
            'case "${file##*/}" in conntrack-accounting.uc|wan.uc) continue;; esac; '
            'chroot /target /usr/bin/ucode -c -o /dev/null "${file#/target}" || exit; done')
        defaults = (ROOT/'etc/uci-defaults/99-u30pro').read_text()
        assert "uci set 'system.@system[0].zram_comp_algo=zstd'\nuci commit system\n" in defaults
        tailscale_login_checks()
        runpy.run_path(str(TOP/'tools/f50pro-vpn-firewall.py'))['audit'](run)
        easytier = runpy.run_path(str(TOP/'tools/f50pro-easytier.py'))
        easytier['audit'](ROOT)
        print(run(easytier['SMOKE']), end='')
        print(run('chroot /target /usr/sbin/tailscale version; '
                  'chroot /target /usr/bin/ucode -c -o /dev/null /usr/share/rpcd/ucode/tailscale.uc'), end='')
        retired = (*runtime['OTA_FILES'], *runtime['OTA_DIRS'])
        inputs = {name:source for name,source in inputs.items()
                  if not any(name == path or name.startswith(path+'/') for path in retired)}
        for source,destination in runtime['RUNTIME'].items():
            assert (ROOT/destination).read_bytes()==(runtime['SOURCE']/source).read_bytes(), 'Stale F50 root runtime: '+destination
        assert (ROOT/'etc/rc.d/S99f50pro-system').is_symlink()
        inventory=json.loads((ROOT/'usr/share/f50pro-system/defaults.json').read_text())
        assert {'90-mu300','99-u30pro'}.issubset(inventory), 'Missing product defaults inventory'
        shell='''if sysupgrade -F /tmp/not-an-image || sysupgrade --restore-backup - </dev/null; then exit 1; fi
if f50pro-system stage /tmp || f50pro-system activate test || firstboot -y; then exit 1; fi
test ! -e /mnt/mu300-disk/f50pro-system/state
echo 'PASS upgrade and restore rejection; reset requires the booted ROM'
'''
        print(run('chroot /target /bin/sh -ec '+shlex.quote(shell)),end='')
        assert json.loads((ROOT/'usr/share/f50pro/component-audit.json').read_text())==PAYLOAD['audit'](ROOT,MODEL)
    for relative in absent:
        inputs.pop(relative,None)
        assert not (ROOT/relative).exists() and not (ROOT/relative).is_symlink(), 'Unwanted product payload: '+relative
    assert (ROOT/'etc/mu300/model').read_text().strip()==MODEL['id']
    for target,source in inputs.items():
        expected=(TOP/source).read_bytes()
        if target==PAYLOAD['MENU']:
            assert json.loads((ROOT/target).read_text())==PAYLOAD['menu_for_product'](json.loads(expected),MODEL)
            continue
        if expected.startswith(b'#!'):expected=expected.replace(b'\r\n',b'\n')
        if target in PAYLOAD['CPU_IDLE_EDITS']:
            expected=PAYLOAD['product_text'](target,expected.decode(),MODEL).encode()
        assert (ROOT/target).read_bytes()==expected,'Prepared root missed current source: '+source
    print('Current hotfix sources/native adapters/catalogs match prepared root: '+str(len(inputs)))
    scripts=['/opt/mu300/bin/mu300-modemd','/usr/sbin/u30pro-ui-feed','/opt/mu300/bin/mu300-sysd',
        '/usr/sbin/f50pro-leds',
        '/usr/libexec/unisoc-modem/roaming','/opt/mu300/bin/mu300-network-recovery',
        '/usr/share/ucode/mu300/dash.uc','/usr/libexec/unisoc-modem/charge.uc',
        '/opt/mu300/bin/wifi-client','/usr/share/ucode/mu300/wifi-native.uc',
        '/usr/share/u30pro/wallpaper.uc',
        '/usr/libexec/unisoc-modem/cpu-voltage.uc']
    for script in scripts:
        if script.lstrip('/') in absent:continue
        first=(ROOT/script.lstrip('/')).read_bytes().split(b'\n',1)[0]
        if first.startswith(b'#!'):assert b'\r' not in first,script+' has a Windows shebang'
        module = {'/usr/share/ucode/mu300/dash.uc': 'mu300.dash',
                  '/usr/share/ucode/mu300/wifi-native.uc': 'mu300.wifi-native'}.get(script)
        source = "-e \"import * as checked from '"+module+"';\"" if module else script
        run('chroot /target /usr/bin/ucode -c -o /tmp/u30pro-syntax '+source+'; rm -f /target/tmp/u30pro-syntax')
    # No-argument entry exits with usage before any DRM/input access. This
    # checks actual ELF relocation/library resolution, including non-PIE ELF.
    key_source=(TOP/'rootfs/overlay/opt/mu300/bin/mu300-sysd').read_text()
    dispatch=key_source[key_source.index('function on_line(line) {'):key_source.index('\nfunction helper_close()',key_source.index('function on_line(line) {'))]
    key_fixture=ROOT/'tmp/f50pro-key-dispatch.uc'
    try:
        for f50 in (True,False):
            key_fixture.write_text('const F50PRO_KEYS='+('true' if f50 else 'false')+';const KEY_POWER=116;const KEY_WIFI='+('102' if f50 else '138')+';let parts={keys:true,led:false};let seen=[];function press(code,kind){push(seen,[code,kind]);}\n'+dispatch+'\nfor(let line in ["102 short","102 long","116 long","138 short","115 short"])on_line(line);printf("%J",seen);')
            actual=json.loads(run('chroot /target /usr/bin/ucode /tmp/f50pro-key-dispatch.uc'))
            expected=[[102,'short'],[102,'long']] if f50 else [[116,'long'],[138,'short']]
            assert actual==expected,(f50,actual)
    finally:key_fixture.unlink(missing_ok=True)
    print('PASS actual key dispatch: MU3356 KEY_HOME only; other models retain original power/Wi-Fi keys')
    for service in ('mu300-vendor','mu300-hw','mu300-atd','u30pro-watchdog','u30pro-factory','mu300-cpu-driver'):
        if 'etc/init.d/'+service in absent:continue
        run('chroot /target /bin/sh -n /etc/init.d/'+service)
    assert 'iproute2' in run('chroot /target /sbin/ip -V')
    for script in ('/usr/sbin/u30pro-usb-role', '/usr/libexec/unisoc-modem/device-usb', '/opt/mu300/bin/mu300-usb',
                   '/opt/mu300/bin/mu300-physical-sim','/opt/mu300/bin/mu300-u30pro-sim',
                   '/usr/sbin/u30pro-sim-preinit'):
        assert os.access(ROOT/script.lstrip('/'), os.X_OK), script+' is not executable'
        run('chroot /target /bin/sh -n '+script)
    run('chroot /target /bin/sh -n /opt/mu300/bin/cpu-voltage-platform')
    run('chroot /target /bin/sh -n /opt/mu300/bin/f50pro-card-pair')
    assert (ROOT/'etc/rc.d/S14u30pro-panel').is_symlink()==MODEL['screen']
    assert (ROOT/'etc/rc.d/S11f50pro-leds').is_symlink()==(MODEL['id']=='f50pro')
    assert (ROOT/'etc/rc.d/S99f50pro-led-ready').is_symlink()==(MODEL['id']=='f50pro')
    assert (ROOT/'etc/rc.d/S95f50pro-buttons').is_symlink()==(MODEL['id']=='f50pro')
    assert not (ROOT/'etc/hotplug.d/net/96-f50pro-leds').exists(), 'Retired early Wi-Fi hotplug refresh remains'
    assert not (ROOT/'etc/rc.d/S96f50pro-leds').exists()
    for name in ('mu300-charge','u30pro-battlog'):
        active=any((ROOT/'etc/rc.d').glob('S[0-9][0-9]'+name))
        assert active==MODEL['battery'], 'Wrong battery service policy: '+name
    assert not (ROOT/'etc/rc.d/S95u30pro-panel').is_symlink()
    assert (ROOT/'etc/rc.d/S08mu300-cpu-driver').is_symlink()
    assert not (ROOT/'usr/share/u30pro/ui-plugins/nfc.plugin').exists()
    import hashlib
    runtime=json.loads((WORK/'artifacts/u30pro-runtime/runtime.json').read_text())
    panel=ROOT/'opt/u30pro/bin/u30pro-panel'
    assert not panel.exists()
    assert 'u30pro-nfc' not in runtime['files'], 'The NFC helper was built'
    assert 'nfc-toggle' not in (ROOT/'www/luci-static/resources/mu300/buttons.js').read_text()
    keys=ROOT/'usr/sbin/mu300-keys'
    assert os.access(keys,os.X_OK), 'Button service input-event helper is missing'
    assert hashlib.sha256(keys.read_bytes()).hexdigest()==runtime['files']['mu300-keys']['sha256']
    run('set +e; output=$(chroot /target /usr/sbin/mu300-keys -Z 2>&1); rc=$?; '
        'set -e; [ "$rc" = 2 ]; case "$output" in *"usage: mu300-keys"*) ;; *) exit 1;; esac')
    version=(ROOT/'lib/modules').iterdir()
    modules=next(version)
    if MODEL['id']=='f50pro':
        for entry in (ROOT/'etc/modules.d/61-f50pro-leds').read_text().splitlines():
            driver=entry.split()[0]
            assert (modules/(driver+'.ko')).is_file(), 'Missing F50 indicator driver: '+driver
            assert driver+'.ko:' in (modules/'modules.dep').read_text()
        handoff=modules/'f50pro-led-handoff.ko'
        assert 'enabled:bool' in subprocess.check_output(['modinfo','-F','parmtype',str(handoff)],text=True)
        assert not subprocess.check_output(['modinfo','-F','alias',str(handoff)],text=True).strip(), 'F50 handoff must not autoload on U30 Pro'
    # OpenWrt does not load arbitrary USB modaliases in this native root.
    # Validate the profile's boot-loaded OTG drivers and depmod metadata.
    for driver in (ROOT/'etc/modules.d/60-u30pro-host').read_text().splitlines():
        assert (modules/(driver+'.ko')).is_file(), 'Missing host driver: '+driver
        assert driver+'.ko:' in (modules/'modules.dep').read_text(), 'Missing module dependencies: '+driver
    assert (modules/'sprd-cpufreq-v2.ko').is_file()
    assert (modules/'u30pro-sprd-scufreq.ko').is_file()
    assert 'voltage_offset_uv:array of int' in subprocess.check_output(['modinfo','-F','parmtype',str(modules/'sprd-cpufreq-v2.ko')],text=True)
    for fixture in ('cpu_voltage_fixture.sh','u30pro_cpu_voltage.sh'):
        path=ROOT/'tmp'/fixture
        try:
            path.write_bytes((TOP/'tests'/fixture).read_bytes())
            print(run('chroot /target /bin/sh /tmp/'+fixture+' /usr/libexec/unisoc-modem/cpu-voltage.uc'),end='')
        finally:path.unlink(missing_ok=True)
    paths=(ROOT/'opt/mu300/vendor/u30pro/modem/map.tsv').read_text().splitlines()
    assert paths and all(row.split()[1]=='/dev/block/by-name/'+row.split()[0] for row in paths)
    assert not (ROOT/'etc/rc.d/S19u30pro-atd').exists()
    assert not (ROOT/'etc/rc.d/S09mu300-vendor').exists()
    assert not (ROOT/'etc/rc.d/S15mu300-wifi-client').exists()
    assert (ROOT/'etc/rc.d/S08u30pro-factory').is_symlink()
    assert (ROOT/'etc/rc.d/S13mu300-vendor').is_symlink()
    for link in ('S98unisoc-ra-renew','K10unisoc-ra-renew'):
        assert os.readlink(ROOT/'etc/rc.d'/link)=='../init.d/unisoc-ra-renew'
    run('chroot /target /bin/sh -n /etc/init.d/unisoc-ra-renew')
    run('chroot /target /usr/bin/python3 -c "import os,time; fd=os.timerfd_create(time.CLOCK_BOOTTIME, flags=os.TFD_NONBLOCK); os.close(fd)"')
    assert 'mu300cellv6' not in (ROOT/'etc/config/network').read_text()
    assert '/dev/stty_nr0' in (ROOT/'opt/mu300/lib/modemd-service.sh').read_text()
    modem_checks()
    # Execute the real target ucode/UCI module with an isolated configuration
    # and mocked ubus, never attach a physical wireless interface.
    for source in ('u30pro_wifi_native.uc','u30pro_channels.uc','u30pro_carrier.uc','roaming.uc','signal_queue.uc','f50pro_led.uc','f50pro_feedback.uc'):
        testfile=ROOT/'tmp'/source
        try:
            content=(TOP/'tests'/source).read_bytes()
            for original,target in {
                b'../rootfs/overlay/opt/mu300/lib/roaming.uc':b'/opt/mu300/lib/roaming.uc',
                b'../openwrt/overlay/opt/mu300/lib/network-recovery.uc':b'/opt/mu300/lib/network-recovery.uc',
                b'../rootfs/overlay/usr/share/ucode/mu300/signal-queue.uc':b'/usr/share/ucode/mu300/signal-queue.uc',
            }.items():content=content.replace(original,target)
            testfile.write_bytes(content)
            print(run('chroot /target /usr/bin/ucode /tmp/'+source),end='')
        finally:
            testfile.unlink(missing_ok=True)
            shutil.rmtree(ROOT/'tmp/u30pro-wifi-native-fixture',ignore_errors=True)
    lifecycle=ROOT/'tmp/f50pro-led-lifecycle.uc'
    try:
        daemon=(TOP/'devices/f50pro/overlay/usr/sbin/f50pro-leds').read_text()
        daemon='\n'.join(line for line in daemon.splitlines() if not line.startswith(('#!','import ')))
        lifecycle.write_text("import { colours,output,boot_colours } from 'mu300.f50pro-led';\n"+
                             "import { feedback } from 'mu300.f50pro-feedback';\n"+
                             (TOP/'tests/f50pro_led_lifecycle.uc').read_text()+'\n'+daemon+'\n')
        for case in ('boot','ready','disabled','race','wireless'):
            print(run('chroot /target /usr/bin/ucode /tmp/f50pro-led-lifecycle.uc '+case),end='')
    finally:
        lifecycle.unlink(missing_ok=True)
    print('Target ucode, F50 services, logical NV map and product removal audit: PASS; no hardware access')


if __name__=='__main__':
    if sys.argv[1:]==['--euicc-only']:euicc_checks()
    elif sys.argv[1:]==['--modem-only']:modem_checks(include_dashboard=False)
    elif sys.argv[1:]==['--kernel-only']:kernel_checks()
    elif len(sys.argv)==1:main()
    else:raise SystemExit('Usage: test-u30pro-root.py [--euicc-only|--modem-only|--kernel-only]')
