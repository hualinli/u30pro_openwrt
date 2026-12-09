"""Install and verify the sole LuCI theme in the F50 Pro image."""
from pathlib import Path

OPENWRT = Path(__file__).resolve().parents[1] / 'openwrt'
SOURCE = OPENWRT / 'luci-theme-maofan'
DASHBOARD = OPENWRT / 'luci-app-maofan'
MEDIA = '/luci-static/maofan'
TREES = ((SOURCE/'htdocs', 'www'),
         (SOURCE/'ucode/template', 'usr/share/ucode/luci/template'),
         (DASHBOARD/'htdocs', 'www'), (DASHBOARD/'root', '.'))
LICENSES = ('LICENSE', 'NOTICE')
LICENSE_DIR = 'usr/share/licenses/luci-theme-maofan'
TEMPLATES = 'usr/share/ucode/luci/template/themes'
LEGACY = ('www/luci-static/aurora', 'www/luci-static/bootstrap',
          'www/luci-static/bootstrap-dark', 'www/luci-static/bootstrap-light',
          'www/luci-static/resources/menu-aurora.js', 'www/luci-static/resources/menu-bootstrap.js',
          'usr/lib/lua/luci/view/themes/aurora', 'usr/lib/lua/luci/view/themes/bootstrap',
          'etc/uci-defaults/30_luci-theme-aurora', 'etc/uci-defaults/30_luci-theme-bootstrap')


def retired_packages(installed):
    return sorted(name for name in installed if name in ('luci', 'luci-light', 'luci-app-aurora-config')
                  or name.startswith(('luci-theme-', 'luci-ssl', 'luci-i18n-aurora-config-')))


def audit(root, target):
    for original, installed in TREES:
        for source in original.rglob('*'):
            if source.is_file():
                path = root/installed/source.relative_to(original)
                if path.is_symlink() or not path.is_file() or path.read_bytes() != source.read_bytes():
                    raise ValueError(f'Prepared MaoFan file differs from source: {path.relative_to(root)}')
    for name in LICENSES:
        if (root/LICENSE_DIR/name).read_bytes() != (SOURCE/name).read_bytes():
            raise ValueError(f'Prepared MaoFan license differs from source: {name}')
    if ({path.name for path in (root/TEMPLATES).iterdir()} != {'maofan'} or
            any((root/path).exists() or (root/path).is_symlink() for path in LEGACY)):
        raise ValueError('Unexpected alternate LuCI theme in the prepared root')
    config = target('uci -c /target/etc/config show luci.themes\n'
                    'uci -c /target/etc/config get luci.main.mediaurlbase').splitlines()
    if config != ['luci.themes=internal', f"luci.themes.Maofan='{MEDIA}'", MEDIA]:
        raise ValueError('Prepared LuCI root must register MaoFan as its sole active theme')
    for script in ('etc/init.d/maofan-collector', 'usr/libexec/maofan-run', 'usr/libexec/rpcd/maofan'):
        if not (root/script).stat().st_mode & 0o100:
            raise ValueError(f'Prepared MaoFan script is not executable: {script}')
    for name in ('S95maofan-collector', 'K10maofan-collector'):
        link = root/'etc/rc.d'/name
        if not link.is_symlink() or link.readlink() != Path('../init.d/maofan-collector'):
            raise ValueError(f'Prepared MaoFan collector link is missing or invalid: {name}')


def install(root, target, copy_tree):
    for original, installed in TREES:
        copy_tree(original, root/installed)
    directory = root/LICENSE_DIR
    directory.mkdir(parents=True, exist_ok=True)
    for name in LICENSES:
        (directory/name).write_bytes((SOURCE/name).read_bytes())
    target(f'''uci -c /target/etc/config -q delete luci.themes || true
uci -c /target/etc/config batch <<'F50PRO_THEME'
set luci.themes=internal
set luci.themes.Maofan='{MEDIA}'
set luci.main.mediaurlbase='{MEDIA}'
commit luci
F50PRO_THEME''')
