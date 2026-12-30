"""Install the pinned Tailscale and LuCI APKs into the F50 Pro root."""
import hashlib
import json
from pathlib import Path
import runpy
import subprocess
import tempfile

TOP = Path(__file__).resolve().parents[1]
PACKAGES = ('tailscale', 'luci-app-tailscale-community', 'luci-i18n-tailscale-community-zh-cn')
HOSTNAME = 'f50pro-openwrt'
RPC = 'usr/share/rpcd/ucode/tailscale.uc'
LOGIN = (
    "\t\t// Run the command in the background using /bin/sh -c to handle the '&' correctly\n"
    "\t\tlet login_cmd = 'tailscale login '+join(' ', loginargs);\n"
)
LOGIN_WITH_HOSTNAME = (
    "\t\tuci.load('tailscale');\n"
    "\t\tconst hostname = trim(uci.get('tailscale', 'settings', 'hostname') || '');\n"
    "\t\tif (hostname != '')\n"
    "\t\t\tpush(loginargs, shell_quote('--hostname=' + hostname));\n\n"
    + LOGIN
)
MENU = 'usr/share/luci/menu.d/luci-app-tailscale-community.json'
UHTTPD = 'etc/init.d/uhttpd'
FILES = (
    UHTTPD,
    'usr/sbin/tailscaled', 'etc/init.d/tailscale', 'etc/config/tailscale',
    'etc/init.d/tailscale-settings', 'usr/libexec/tailscale-setup-firewall',
    RPC, 'usr/share/rpcd/acl.d/luci-app-tailscale-community.json',
    'usr/lib/lua/luci/i18n/community.zh-cn.lmo', MENU, 'www/luci-static/resources/view/tailscale.js',
)
RECEIPT = 'usr/share/f50pro/tailscale-build.json'


HTTPS_LOOKUP = '\tconfig_get https "$cfg" listen_https\n'
HTTPS_TRIGGER = '\tprocd_add_reload_trigger "uhttpd"\n'
LAN_TRIGGER = '\tprocd_add_interface_trigger "interface.*" lan /etc/init.d/uhttpd reload\n'
LAN_HTTPS_V1 = r"""# Keep wildcard LuCI HTTPS off the Tailnet addresses used by Serve.
f50pro_lan_https() {
	local listen addr v4 v6
	. /lib/functions/network.sh
	network_get_ipaddrs v4 lan
	network_get_ipaddrs6 v6 lan
	for listen in "$@"; do
		case "$listen" in
			0.0.0.0:443)
				for addr in $v4; do echo "$addr:443"; done ;;
			'[::]:443')
				for addr in $v6; do echo "[$addr]:443"; done ;;
			*) echo "$listen" ;;
		esac
	done
}

"""
V6_LISTEN = '\t\t\t\tfor addr in $v6; do echo "[$addr]:443"; done ;;'
WAIT_FOR_LAN = r"""				# netifd can publish a LAN prefix while IPv6 DAD is still running.
				local dev ready tries=0
				if [ -n "$v6" ] && network_get_device dev lan; then
					for addr in $v6; do
						while [ "$tries" -lt 6 ]; do
							ready=$(ip -o -6 addr show dev "$dev" -tentative 2>/dev/null)
							case "$ready" in *" inet6 $addr/"*) break ;; esac
							tries=$((tries + 1))
							sleep 1
						done
					done
				fi
"""
LAN_HTTPS = LAN_HTTPS_V1.replace(V6_LISTEN, WAIT_FOR_LAN + V6_LISTEN)
LAN_LOOKUP = HTTPS_LOOKUP + '\t[ "$cfg" != main ] || https="$(f50pro_lan_https $https)"\n'


def lan_https_script(text):
    start = 'start_instance()\n{\n'
    # Only replace the lookup used to construct the command. uhttpd_interfaces
    # still needs the unmodified UCI values to track explicitly bound listeners.
    lookup = HTTPS_LOOKUP + '\tconfig_get UHTTPD_KEY '
    if text.count(start) != 1 or text.count(HTTPS_TRIGGER) != 1:
        raise ValueError('Unexpected uhttpd startup or procd trigger layout')
    if text.count(LAN_HTTPS_V1 + start) == 1:
        text = text.replace(LAN_HTTPS_V1 + start, LAN_HTTPS + start)
    if 'f50pro_lan_https' in text:
        if (text.count(LAN_HTTPS + start) != 1 or text.count(HTTPS_TRIGGER + LAN_TRIGGER) != 1 or
                text.count(LAN_LOOKUP + '\tconfig_get UHTTPD_KEY ') != 1):
            raise ValueError('Stale F50 Pro uhttpd LAN binding')
        return text
    if text.count(lookup) != 1:
        raise ValueError('Unexpected uhttpd HTTPS lookup')
    return (text.replace(start, LAN_HTTPS + start)
            .replace(lookup, LAN_LOOKUP + '\tconfig_get UHTTPD_KEY ')
            .replace(HTTPS_TRIGGER, HTTPS_TRIGGER + LAN_TRIGGER))


def inputs():
    assets = json.loads((TOP/'tools/public-inputs.lock.json').read_text())['assets']
    return {name: assets[name] for name in PACKAGES}


def root_files(root):
    cli = root/'usr/sbin/tailscale'
    if not cli.is_symlink() or cli.readlink() != Path('tailscaled'):
        raise ValueError('Missing Tailscale CLI')
    return {name: hashlib.sha256((root/name).read_bytes()).hexdigest() for name in FILES}


def patch_login(root):
    path = root/RPC
    text = path.read_text()
    if text.count(LOGIN) != 1:
        raise ValueError('Tailscale LuCI login command differs from the pinned APK')
    if LOGIN_WITH_HOSTNAME not in text:
        path.write_text(text.replace(LOGIN, LOGIN_WITH_HOSTNAME, 1))


def audit(root):
    script = (root/UHTTPD).read_text()
    if lan_https_script(script) != script:
        raise ValueError('Missing F50 Pro LAN HTTPS binding; run finish')
    if (root/RPC).read_text().count(LOGIN_WITH_HOSTNAME) != 1:
        raise ValueError('Tailscale LuCI login does not apply the configured hostname; run finish')
    recorded = json.loads((root/RECEIPT).read_text())
    if recorded != {'apks': inputs(), 'hostname': HOSTNAME, 'files': root_files(root)}:
        raise ValueError('Prepared Tailscale payload differs from its receipt; run finish')
    package_db = (root/'lib/apk/db/installed').read_text().splitlines()
    if not {'P:'+name for name in (*PACKAGES, 'f50pro-kernel-tun')}.issubset(package_db) or 'P:kmod-tun' in package_db:
        raise ValueError('Tailscale must use the F50 Pro built-in TUN provider')
    settings = root/'etc/rc.d/S99tailscale-settings'
    if any((root/'etc/rc.d').glob('S[0-9][0-9]tailscale')) or not settings.is_symlink() or (
            settings.readlink() != Path('../init.d/tailscale-settings')):
        raise ValueError('Tailscale must be initially disabled with its settings service enabled')


def install(root, work, kernel, image, target):
    if 'CONFIG_TUN=y' not in (kernel/'.config').read_text().splitlines():
        raise ValueError('Tailscale requires TUN built into the registered F50 Pro kernel')
    sdk = runpy.run_path(str(TOP/'tools/f50pro-wifi.py'))['registered_sdk'](work)
    fetch = runpy.run_path(str(TOP/'tools/u30pro-bootstrap.py'))['fetch']
    assets = inputs()
    cache = work/'cache/u30pro-downloads'
    apks = [fetch(asset, cache/asset['url'].rsplit('/', 1)[1]) for asset in assets.values()]
    with tempfile.TemporaryDirectory(prefix='f50pro-tailscale-', dir=root.parent) as directory:
        stage = Path(directory)
        provider = 'f50pro-kernel-tun-1-r1.apk'
        subprocess.run([str(sdk/'staging_dir/host/bin/apk'), 'mkpkg',
                        '-I', 'name:f50pro-kernel-tun', '-I', 'version:1-r1', '-I', 'arch:noarch',
                        '-I', 'provides:kmod-tun', '-I', 'description:TUN built into the F50 Pro kernel',
                        '-o', str(stage/provider)], check=True)
        subprocess.run(['docker', 'run', '--rm', '--platform', 'linux/arm64',
                        '-v', f'{root}:/target', '-v', f'{cache}:/downloads:ro', '-v', f'{stage}:/local:ro',
                        '--entrypoint', '/usr/bin/apk', image, '--root', '/target', '--no-network', 'add',
                        '--allow-untrusted', '--scripts=no', '--commit-hooks=no', '/local/'+provider,
                        *('/downloads/'+path.name for path in apks)], check=True)
    patch_login(root)
    init = root/UHTTPD
    init.write_text(lan_https_script(init.read_text()))
    target('uci -c /target/etc/config set tailscale.settings.service_enabled=0; '
           'uci -c /target/etc/config set tailscale.settings.dns_mode=disabled; '
           f'uci -c /target/etc/config set tailscale.settings.hostname={HOSTNAME}; '
           'uci -c /target/etc/config commit tailscale; '
           f'test "$(uci -c /target/etc/config get tailscale.settings.hostname)" = {HOSTNAME}')
    state = root/'etc/tailscale'
    state.mkdir(mode=0o700, exist_ok=True)
    state.chmod(0o700)
    if any(state.iterdir()):
        raise ValueError('Tailscale runtime state cannot be packaged')
    receipt = root/RECEIPT
    receipt.parent.mkdir(parents=True, exist_ok=True)
    receipt.write_text(json.dumps({'apks': assets, 'hostname': HOSTNAME, 'files': root_files(root)}, indent=2)+'\n')
