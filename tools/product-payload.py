"""Product-only userspace pruning; never changes boot, drivers or power paths."""
import json
from pathlib import Path
import re

SCREEN = (
    'usr/libexec/unisoc-modem/euicc-screen',
    'etc/init.d/u30pro-panel', 'opt/u30pro/bin/u30pro-panel',
    'usr/sbin/u30pro-panel-control', 'usr/sbin/u30pro-ui-feed',
    'usr/share/luci/menu.d/u30pro-wallpaper.json',
    'usr/share/u30pro/wallpaper.uc', 'usr/libexec/rpcd/u30pro-wallpaper',
    'usr/share/rpcd/acl.d/u30pro-wallpaper.json',
    'www/luci-static/resources/view/system/u30pro-wallpaper.js',
    'usr/lib/lua/luci/i18n/u30pro-wallpaper.zh-cn.lmo',
    'usr/lib/lua/luci/i18n/u30pro-wallpaper.tr.lmo',
    'www/luci-static/resources/u30pro/kit.js',
    'www/luci-static/resources/u30pro/kit.css',
    'usr/share/u30pro/ui-plugins/nfc.plugin',
)
BATTERY = (
    'etc/init.d/u30pro-battlog', 'usr/sbin/u30pro-battlog',
    'usr/share/u30pro/battery-log.uc',
    'www/luci-static/resources/view/mu300/battery.js',
    'etc/init.d/mu300-charge', 'etc/config/mu300-charge',
    'etc/hotplug.d/power_supply/75-mu300-charge',
    'usr/libexec/unisoc-modem/charge-watch.uc',
    'usr/libexec/unisoc-modem/charge', 'usr/libexec/unisoc-modem/charge.uc',
    'usr/libexec/rpcd/mu300-charge', 'www/luci-static/resources/mu300/charge.js',
    'usr/libexec/unisoc-modem/power-supply.sh',
    'etc/hotplug.d/power_supply/80-unisoc-battery',
    'etc/init.d/unisoc-battery',
    'etc/init.d/mu300-charge-mode',
    'usr/libexec/unisoc-battery/policy.uc',
    'usr/libexec/unisoc-battery/adapter.uc',
    'usr/libexec/unisoc-battery/events.uc',
    'usr/libexec/unisoc-battery/read.uc',
    'usr/libexec/unisoc-battery/watch.uc',
    'usr/libexec/unisoc-battery/guard.uc',
    'opt/mu300/bin/mu300-charge-mode',
)
MENU = 'usr/share/luci/menu.d/luci-app-mu300.json'
LEGACY_STARTUP = ('mu300-audio', 'mu300-sysd', 'mu300-toolkit', 'mu300-wifi-client')
CPU_IDLE_EDITS = {
    'www/luci-static/resources/view/mu300/cpu.js': (
        ("'require mu300.cpu-idle as Idle';\n", ''),
        ('root.append(title,Cores.render(),Idle.render());', 'root.append(title,Cores.render());'),
    ),
    'opt/mu300/bin/mu300-lowlatency': ((
        '# An explicit web choice takes precedence over the previous startup policy.\n'
        'if [ -s "$R/etc/unisoc-cpu-idle.json" ]; then\n'
        '    UNISOC_IDLE_ROOT="$R" exec /usr/libexec/unisoc-modem/cpu-idle boot\n'
        'fi\n', ''),),
}
COMPONENTS = {
    'legacy_startup': {'product': 'f50pro', 'files': tuple('etc/init.d/'+name for name in LEGACY_STARTUP),
                       'services': LEGACY_STARTUP, 'references': tuple('/etc/init.d/'+name for name in LEGACY_STARTUP),
                       'menus': (), 'rpc': ()},
    'cpu_idle': {'product': 'f50pro', 'files': (
        'etc/init.d/unisoc-cpu-idle', 'etc/unisoc-cpu-idle.json', 'lib/upgrade/keep.d/unisoc-cpu-idle',
        'usr/libexec/rpcd/unisoc-cpu-idle', 'usr/share/rpcd/acl.d/unisoc-cpu-idle.json',
        'usr/libexec/unisoc-modem/cpu-idle', 'usr/libexec/unisoc-modem/cpu-idle.uc',
        'www/luci-static/resources/mu300/cpu-idle.js',
    ), 'services': ('unisoc-cpu-idle',), 'references': (
        'unisoc-cpu-idle', 'mu300.cpu-idle', 'Idle.render', '/usr/libexec/unisoc-modem/cpu-idle',
    ), 'menus': (), 'rpc': ('unisoc-cpu-idle',)},
    'traffic_csv': {'files': ('usr/libexec/unisoc-modem/traffic-csv.uc',
                             'www/luci-static/resources/mu300/traffic-csv.js'),
                    'services': (), 'references': ('traffic_export','traffic_import','traffic-csv.uc','mu300.traffic-csv'),
                    'menus': (), 'rpc': ('traffic_export','traffic_import')},
    'product_form': {'files': ('usr/libexec/unisoc-modem/product-form','usr/libexec/rpcd/unisoc-product-form','usr/share/rpcd/acl.d/unisoc-product-form.json','www/luci-static/resources/mu300/product-form.js'),
                     'services': (), 'references': ('unisoc-product-form','mu300.product-form','f50pro_board_override'), 'menus': (), 'rpc': ('unisoc-product-form',)},
    'legacy_sim': {'files': ('opt/mu300/lib/u30pro-card.sh','usr/sbin/u30pro-celld',
                                   'etc/apk/repositories.d/u30pro.list','etc/apk/keys/u30pro-feed.pem'), 'services': (),
                   'references': ('u30pro-card.sh','u30pro_boot_cards'),
                   'menus': (), 'rpc': ()},
    'screen': {'files': SCREEN, 'services': ('u30pro-panel',),
               'references': ('u30pro-panel-control','u30pro-ui-feed','u30pro-wallpaper','u30pro.panel'),
               'menus': ('admin/system/u30pro-wallpaper',), 'rpc': ('u30pro-wallpaper',)},
    'battery': {'files': BATTERY, 'services': ('u30pro-battlog','mu300-charge','unisoc-battery','mu300-charge-mode'),
                'references': ('u30pro-battlog','battery-log.uc','charge-watch.uc','unisoc-battery','mu300-charge-mode'),
                'menus': ('admin/modem/battery',), 'rpc': ('mu300-charge','u30pro.battery')},
    'nfc': {'files': ('usr/sbin/u30pro-nfc', 'usr/sbin/u30pro-nfc-control',
                      'opt/mu300/bin/mu300-nfc', 'etc/init.d/u30pro-nfc',
                      'etc/hotplug.d/net/95-u30pro-nfc', 'etc/u30pro-nfc-net-hook.disabled',
                      'usr/libexec/unisoc-modem/nfc', 'usr/libexec/rpcd/unisoc-nfc',
                      'www/luci-static/resources/mu300/nfc.js'),
            'services': ('u30pro-nfc',),
            'references': ('u30pro-nfc','u30pro-nfc-control','mu300-nfc','mu300.nfc',
                           'unisoc-nfc','f50pro-nfc-gpio'),
            'menus': (), 'rpc': ('unisoc-nfc',)},
}


def retired_components(model):
    return {name: spec for name, spec in COMPONENTS.items()
            if (spec.get('product') is None or spec['product'] == model['id']) and not model.get(name, False)}


def product_text(relative, text, model):
    if 'cpu_idle' in retired_components(model):
        for old, new in CPU_IDLE_EDITS.get(relative, ()):
            text = text.replace('\r\n', '\n')
            text = text.replace(old, new)
    return text


def audit(root, model):
    """Fail a build on incomplete removal, exported UI/ACL or stale references.

    This checks declared component boundaries, not arbitrary words such as
    'battery' in shared drivers. Shared compatibility contracts are explicit.
    """
    root=Path(root); issues=[]; report={}
    directories = ('etc/init.d','etc/hotplug.d','etc/modules.d','etc/modules-boot.d',
                   'usr/sbin','usr/libexec','usr/share/ucode','www/luci-static/resources')
    paths = [path for directory in directories for path in (root/directory).rglob('*')]
    for name, spec in retired_components(model).items():
        for p in spec['files']:
            if (root/p).exists() or (root/p).is_symlink(): issues.append('retained component file: '+p)
        if name == 'nfc':
            for path in (root/'lib/modules').rglob('f50pro-nfc-gpio.ko*'):
                issues.append('retained NFC module: '+str(path.relative_to(root)))
        for path in (root/'etc/rc.d').glob('*'):
            if any(path.name.endswith(s) for s in spec['services']): issues.append('retained startup: '+str(path.relative_to(root)))
        for path in (root/'usr/share/luci/menu.d').glob('*.json'):
            data=json.loads(path.read_text())
            for key in spec['menus']:
                if key in data: issues.append('retained menu: '+key)
        for path in (root/'usr/share/rpcd/acl.d').glob('*.json'):
            data=json.loads(path.read_text())
            for rpc in spec['rpc']:
                if rpc in path.read_text(): issues.append('retained ACL: '+str(path.relative_to(root)))
        # Inspect scripts, RPCs, UCI and LuCI JS; never decode ELF, firmware,
        # package databases or translations as source code.
        extra = [root/'opt/mu300/bin/mu300-lowlatency'] if name == 'cpu_idle' else []
        for path in paths + extra:
            if not path.is_file() or path.is_symlink() or path.stat().st_size>2<<20:continue
            try:text=path.read_text()
            except (UnicodeDecodeError,OSError):continue
            for token in spec['references']:
                if re.search(r'(?<![A-Za-z0-9_-])'+re.escape(token)+r'(?![A-Za-z0-9_-])',text):
                    issues.append('dangling reference '+token+': '+str(path.relative_to(root)))
        report[name]={'removed_files':list(spec['files']),'services':list(spec['services']),
                      'menus':list(spec['menus']),'rpc':list(spec['rpc']),
                      'shared_contract':spec.get('shared_contract')}
    if issues:raise ValueError('Incomplete product removal:\n'+'\n'.join(sorted(set(issues))))
    return {'format':1,'product':model['id'],'components':report,'issues':[]}


def excluded(model):
    return tuple(path for spec in retired_components(model).values() for path in spec['files'])


def menu_for_product(menu, model):
    menu = dict(menu)
    if not model['battery']:
        menu.pop('admin/modem/battery', None)
    return menu


def prune(root, model):
    root = Path(root)
    for relative in excluded(model):
        path = root/relative
        if not path.parent.resolve().is_relative_to(root.resolve()):
            raise ValueError('Product payload escaped prepared root: '+relative)
        path.unlink(missing_ok=True)
    # Remove old start/stop links when refreshing a previously assembled root.
    links = {'../init.d/'+s for spec in retired_components(model).values() for s in spec['services']}
    for path in (root/'etc/rc.d').glob('[SK][0-9][0-9]*'):
        if path.is_symlink() and path.readlink().as_posix() in links:
            path.unlink()
    for relative in CPU_IDLE_EDITS:
        path = root/relative
        if not path.exists():
            continue
        if path.is_symlink() or not path.parent.resolve().is_relative_to(root.resolve()):
            raise ValueError('Product payload escaped prepared root: '+relative)
        text = path.read_text()
        filtered = product_text(relative, text, model)
        if filtered != text:
            path.write_text(filtered)
    menu = root/MENU
    data = json.loads(menu.read_text())
    filtered = menu_for_product(data, model)
    if filtered != data:
        menu.write_text(json.dumps(filtered, ensure_ascii=False, indent=2)+'\n')
    result=audit(root,model)
    if result['components']:
        report=root/'usr/share/f50pro/component-audit.json'
        report.parent.mkdir(parents=True,exist_ok=True)
        report.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    elif model['id']!='f50pro':
        (root/'usr/share/f50pro/component-audit.json').unlink(missing_ok=True)
