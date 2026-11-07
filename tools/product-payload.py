"""Product-only userspace pruning; never changes boot, drivers or power paths."""
import json
from pathlib import Path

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
