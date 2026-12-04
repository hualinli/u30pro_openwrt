"""Preinstall the fixed EasyTier core, LuCI app and translation on F50 Pro."""
import hashlib
import json
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import tempfile
import zipfile

TOP = Path(__file__).resolve().parents[1]
APKS = (
    'easytier-2.6.4.apk', 'luci-app-easytier-2.6.4-r1.apk',
    'luci-i18n-easytier-zh-cn-26.136.03667~39d7eda.apk',
)
UI = 'usr/lib/lua/luci'
INIT = 'etc/init.d/easytier'
CONTROLLER = f'{UI}/controller/easytier.lua'
STATUS_MODEL = f'{UI}/model/cbi/easytier_status.lua'
STATUS_VIEW = f'{UI}/view/easytier/easytier_status.htm'
LOG_VIEW = f'{UI}/view/easytier/easytier_log.htm'
ACL = 'usr/share/rpcd/acl.d/luci-app-easytier.json'
CONFIG = 'etc/config/easytier'
TOML = 'etc/easytier/config.toml'
LICENSES = tuple(f'usr/share/licenses/easytier/{name}' for name in
                 ('Apache-2.0', 'GPL-3.0', 'LGPL-3.0', 'SOURCES'))
BINARIES = ('usr/bin/easytier-core', 'usr/bin/easytier-cli')
FILES = (
    *BINARIES, INIT, CONTROLLER, ACL, CONFIG, TOML,
    f'{UI}/model/cbi/easytier.lua', STATUS_MODEL,
    STATUS_VIEW, LOG_VIEW, f'{UI}/view/easytier/easytier_cli.htm',
    'usr/share/easytier/firewall.sh', 'usr/share/easytier/utils.sh',
    f'{UI}/i18n/easytier.zh-cn.lmo', *LICENSES,
)
RETIRED = ('usr/bin/easytier-web', f'{UI}/view/easytier/easytier_web.htm',
           f'{UI}/view/easytier/easytier_upload.htm', 'usr/share/easytier/download.sh')
RECEIPT = 'usr/share/f50pro/easytier-build.json'
SMOKE = '\n'.join(f'chroot /target /{name} --version | grep -F " 2.6.4"' for name in BINARIES) + f"""
chroot /target /bin/sh -n /{INIT}
chroot /target /usr/bin/lua -e 'assert(loadfile("/{CONTROLLER}"));
assert(loadfile("/{UI}/model/cbi/easytier.lua"));
assert(loadfile("/{STATUS_MODEL}"))'
for option in enabled auto_config_interface auto_config_firewall; do
    test "$(uci -c /target/etc/config get "easytier.@easytier[0].$option")" = 0
done
! uci -c /target/etc/config -q get 'easytier.@easytier[0].web_enabled'
"""


def input_asset():
    return json.loads((TOP/'tools/public-inputs.lock.json').read_text())['assets']['easytier']


def receipt(root):
    return {
        'archive': input_asset(),
        'recipe': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'files': {name: hashlib.sha256((root/name).read_bytes()).hexdigest() for name in FILES},
    }


def audit(root):
    if json.loads((root/RECEIPT).read_text()) != receipt(root):
        raise ValueError('Prepared EasyTier differs from its receipt; run finish')
    packages = set((root/'lib/apk/db/installed').read_text().splitlines())
    required = ('easytier', 'luci-app-easytier', 'luci-i18n-easytier-zh-cn',
                'luci-compat', 'luci-lua-runtime', 'f50pro-kernel-tun')
    if not {'P:' + name for name in required} <= packages or 'P:kmod-tun' in packages:
        raise ValueError('EasyTier requires LuCI Lua support and the F50 Pro built-in TUN provider')
    link = root/'etc/rc.d/S99easytier'
    if not link.is_symlink() or link.readlink() != Path('../init.d/easytier'):
        raise ValueError('Missing EasyTier boot service registration')
    if any((root/name).exists() or (root/name).is_symlink() for name in RETIRED):
        raise ValueError('Unexpected EasyTier web server or program installer in the release')
    for name in (INIT, CONTROLLER, STATUS_VIEW, LOG_VIEW, CONFIG):
        text = (root/name).read_text()
        if re.search(r'easytier-web|easytierweb|web_enabled|webSwitch|toggle_web|[a-z]+_wlog', text):
            raise ValueError('Stale EasyTier web server integration: '+name)
    if set((root/'etc/easytier').iterdir()) != {root/TOML}:
        raise ValueError('Unexpected EasyTier runtime state in the release')


def replace_between(text, start, end, replacement=''):
    first = text.index(start)
    last = text.index(end, first + len(start))
    return text[:first] + replacement + text[last:]


def fixed_controller(text):
    # Retain status, configuration and logs. Binaries come from the image.
    text = replace_between(text, '\tentry({"admin", "vpn", "easytier", "upload"}',
                           '\tentry({"admin", "vpn", "easytier", "get_tun_info"}')
    text = replace_between(text, '\tentry({"admin", "vpn", "easytier", "download_easytier"}', '\nend')
    text = replace_between(text, 'function get_upload_config()', 'function get_tun_info()')
    text = replace_between(text, 'local function test_binary(', 'function get_wlog()')
    text = replace_between(text, '\tlocal cached_newtag =', '\tlocal cached_tag =')
    text = text.replace('/tmp/easytiernew.tag ', '')
    text = text.replace('uci:get_first("easytier", "easytier", "easytierbin") or "/usr/bin/easytier-core"',
                        '"/usr/bin/easytier-core"')
    text = replace_between(text, '\tlocal command4 =', '\tlocal cached_tag =')
    text = replace_between(text, '\tlocal cached_webtag =', '\te.no_tun =')
    text = replace_between(text, 'function get_wlog_size()', 'function clear_log()')
    text = replace_between(text, 'function get_wlog()', 'function clear_version_cache()')
    text = replace_between(text, 'function get_web_config()', 'function restart_service()')
    text = replace_between(text, 'function toggle_web()', '-- 检测CPU架构')
    text = text.replace('\telseif type == "web" then\n\t\tluci.sys.call("rm -f /tmp/easytierweb.tag")\n', '')
    removed = ('webconsole', 'get_wlog', 'get_wlog_size', 'clear_wlog', 'get_web_config',
               'save_web_config', 'reset_database', 'check_web_status', 'toggle_web')
    routes = tuple(f', "{name}"}}' for name in removed)
    text = ''.join(line for line in text.splitlines(keepends=True)
                   if not (line.lstrip().startswith('entry(') and any(route in line for route in routes))
                   and not any(key in line for key in ('local port = tonumber(', 'e.port =', 'e.wrunning =',
                                                       'e.wenabled =', 'e.etwebsta =')))
    return ('-- Modified for F50 Pro to use only image-managed binaries.\n'
            + text[:text.index('-- 检测CPU架构')].strip() + '\n')


def fixed_status_view(text):
    text = replace_between(text, 'function compareVersion(', 'function renderService(')
    text = text.replace('\t\tvar versionInfo = compareVersion(data.version, data.latest);\n', '')
    text = text.replace('\t\tlatest: data.etnewtag,\n', '')
    text = text.replace('version: data.ettag,\n\t\tlatest: data.etnewtag', 'version: data.ettag')
    text = text.replace("versionInfo.match ? colors.getPropertyValue('--success').trim() : "
                        "colors.getPropertyValue('--warning').trim()",
                        "colors.getPropertyValue('--success').trim()")
    text = replace_between(text, '\t\tif (!versionInfo.match', "\t\thtml += '</div>';")
    text = replace_between(text, '\t<div class="et-action-row">\n\t\t<div class="et-action-label">EasyTier Web',
                           '</div>\n\n<div class="et-status-card')
    text = replace_between(text, '\t\tif (data.port', '\n\t}\n\t// 未运行时')
    text = replace_between(text, "\thtml += renderService('EasyTier Web'", '\tcontainer.innerHTML = html;')
    text = replace_between(text, 'function toggleWeb(', "document.getElementById('coreSwitch').addEventListener")
    text = replace_between(text, "document.getElementById('webSwitch').addEventListener", 'var tunTrafficData')
    text = text.replace("var serviceType = name.indexOf('Core') !== -1 ? 'core' : 'web';", "var serviceType = 'core';")
    return ''.join(line for line in text.splitlines(keepends=True)
                   if not any(marker in line for marker in
                              ('Clear cached version and fetch latest version from GitHub?', 'webSwitch')))


def fixed_log_view(text):
    text = replace_between(text, '\t\t<div class="log-tabs">', '\t\t<div class="log-controls">')
    text = replace_between(text, 'function switchLog(', 'function formatLogLine(')
    text, count = re.subn(r"var url = currentLog === 'core'\s*\? ('[^'\n]+')\s*: '[^'\n]+';",
                         r'var url = \1;', text)
    if count != 3:
        raise ValueError('Unexpected upstream EasyTier log URLs')
    text = text.replace("var currentLog = 'core';\n", '')
    text = text.replace("currentLog === 'core' ? '/tmp/easytier.log' : '/tmp/easytierweb.log'", "'/tmp/easytier.log'")
    return text.replace("'easytier-' + currentLog + '-log.txt'", "'easytier-core-log.txt'")


def fixed_init(text):
    text = text.replace('#!/bin/sh /etc/rc.common\n', '#!/bin/sh /etc/rc.common\n'
                        '# Modified for F50 Pro to use image-managed binaries and opt-in startup.\n', 1)
    text = text.replace('[ -f "${EASYTIER_LIB_DIR}/download.sh" ] && . "${EASYTIER_LIB_DIR}/download.sh"\n', '')
    text = replace_between(text, 'check_bin() {', 'check_config() {')
    text = replace_between(text, 'start_et() {', '                ver=', """start_et() {
    easytierbin=/usr/bin/easytier-core
    [ -x "$easytierbin" ] || { logger -t easytier "Missing bundled EasyTier core"; return 1; }
    etcmd="$(uci -q get easytier.@easytier[0].etcmd)"
""")
    text = replace_between(text, 'start_web() {', 'start_service() {')
    text = replace_between(text, 'start_service() {', '\t[ "$(uci -q get easytier.@easytier[0].enabled)" = "1" ] && start_et', """start_service() {
    [ "$(uci -q get easytier.@easytier[0].enabled)" = "1" ] || return 0
    printf '\\n' >/tmp/easytier.log
""")
    return replace_between(text, '\t\tif [ "$(uci -q get easytier.@easytier[0].web_enabled)"', '\n}\n\nreload_service()')


def configured_files(original):
    acl = json.loads((original/ACL).read_text())
    acl['luci-app-easytier']['read'].pop('cgi-io')
    config = (original/CONFIG).read_text()
    config = config.replace("option auto_config_interface '1'", "option auto_config_interface '0'")
    config = config.replace("option auto_config_firewall '1'", "option auto_config_firewall '0'")
    config = re.sub(r"(?m)^[ \t]*option (?:webbin|web_(?!config\b)\w+)[ \t]+[^\n]*\n", '', config)
    return {
        INIT: fixed_init((original/INIT).read_text()),
        CONTROLLER: fixed_controller((original/CONTROLLER).read_text()),
        STATUS_VIEW: fixed_status_view((original/STATUS_VIEW).read_text()),
        LOG_VIEW: fixed_log_view((original/LOG_VIEW).read_text()),
        STATUS_MODEL: ''.join(line for line in (original/STATUS_MODEL).read_text().splitlines(keepends=True)
                              if 'src=\\"https://img.shields.io/github/v/' not in line),
        ACL: json.dumps(acl, indent=2) + '\n',
        CONFIG: config,
        TOML: '# Add your EasyTier network configuration here before enabling TOML mode.\n',
    }


def install(root, work, image):
    fetch = runpy.run_path(str(TOP/'tools/u30pro-bootstrap.py'))['fetch']
    asset = input_asset()
    archive = fetch(asset, work/'cache/u30pro-downloads'/asset['url'].rsplit('/', 1)[1])
    with tempfile.TemporaryDirectory(prefix='f50pro-easytier-', dir=root.parent) as directory:
        stage = Path(directory)
        with zipfile.ZipFile(archive) as bundle:
            for name in APKS:
                with bundle.open(name) as source, (stage/name).open('wb') as destination:
                    shutil.copyfileobj(source, destination)
        docker = ['docker', 'run', '--rm', '--platform', 'linux/arm64', '-v', f'{stage}:/inputs']
        apk = ['--entrypoint', '/usr/bin/apk', image]
        # Extract a pristine copy of the patched files even when refreshing a retained root.
        (stage/'original').mkdir()
        subprocess.run([*docker, *apk, 'extract', '--allow-untrusted', '--no-chown',
                        '--destination', '/inputs/original', '/inputs/' + APKS[1]], check=True)
        files = configured_files(stage/'original')
        (root/RECEIPT).unlink(missing_ok=True)
        subprocess.run([*docker, '-v', f'{root}:/target', *apk,
                        '--root', '/target', '--no-network', 'add', '--allow-untrusted',
                        '--scripts=no', '--commit-hooks=no', *('/inputs/' + name for name in APKS)], check=True)
    for name, content in files.items():
        (root/name).write_text(content)
    for name in RETIRED:
        (root/name).unlink(missing_ok=True)
    path = root/RECEIPT
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(receipt(root), indent=2) + '\n')
