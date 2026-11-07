"""Product-only userspace pruning; never changes boot, drivers or power paths."""
import json
from pathlib import Path
import re

SCREEN = (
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
)
BATTERY = (
    'etc/init.d/u30pro-battlog', 'usr/sbin/u30pro-battlog',
    'usr/share/u30pro/battery-log.uc',
    'www/luci-static/resources/view/mu300/battery.js',
    'etc/init.d/mu300-charge', 'etc/config/mu300-charge',
    'etc/hotplug.d/power_supply/75-mu300-charge',
    'usr/libexec/unisoc-modem/charge-watch.uc',
)
MENU = 'usr/share/luci/menu.d/luci-app-mu300.json'
COMPONENTS = {
    'screen': {'files': SCREEN, 'services': ('u30pro-panel',),
               'references': ('u30pro-panel-control','u30pro-ui-feed','u30pro-wallpaper'),
               'menus': ('admin/system/u30pro-wallpaper',), 'rpc': ('u30pro-wallpaper',)},
    'battery': {'files': BATTERY, 'services': ('u30pro-battlog','mu300-charge'),
                'references': ('u30pro-battlog','battery-log.uc','charge-watch.uc'),
                'menus': ('admin/modem/battery',), 'rpc': (),
                'shared_contract': 'mu300-charge query/control RPC remains a shared unsupported-device contract; no charge worker is shipped'},
}


def audit(root, model):
    """Fail a build on incomplete removal, exported UI/ACL or stale references.

    This checks declared component boundaries, not arbitrary words such as
    'battery' in shared drivers. Shared compatibility contracts are explicit.
    """
    root=Path(root); issues=[]; report={}
    for name, spec in COMPONENTS.items():
        if model[name]: continue
        for p in spec['files']:
            if (root/p).exists() or (root/p).is_symlink(): issues.append('retained component file: '+p)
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
        for directory in ('etc/init.d','etc/hotplug.d','usr/sbin','usr/libexec','usr/share/ucode','www/luci-static/resources'):
            for path in (root/directory).rglob('*'):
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
    return tuple((() if model['screen'] else SCREEN) +
                 (() if model['battery'] else BATTERY))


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
    services = (() if model['screen'] else ('u30pro-panel',)) + (() if model['battery'] else ('u30pro-battlog', 'mu300-charge'))
    for path in (root/'etc/rc.d').glob('[SK][0-9][0-9]*'):
        if path.is_symlink() and path.readlink().as_posix() in {'../init.d/'+s for s in services}:
            path.unlink()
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
