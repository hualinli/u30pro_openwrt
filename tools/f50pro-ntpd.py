"""Build a standalone ntpd without changing the system or installer BusyBox."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile

TOP = Path(__file__).resolve().parents[1]
PATCH = TOP/'openwrt/patches/busybox-ntpd-error-bounds.patch'
CC = runpy.run_path(str(TOP/'tools/u30pro-compiler.py'))
sha = CC['sha']


def inputs(layout):
    asset = json.loads((TOP/'tools/public-inputs.lock.json').read_text())['assets']['busybox']
    return {'source': asset, 'compiler': layout['compiler'], 'builder': sha(__file__),
            'cc': sha(TOP/'tools/u30pro-compiler.py'), 'patch': sha(PATCH)}


def artifact(work):
    return work/'artifacts/f50pro-ntpd/ntpd'


def build(layout, work, jobs=2):
    identity = inputs(layout)
    target = artifact(work)
    receipt = target.with_suffix('.build.json')
    if target.is_file() and receipt.is_file() and json.loads(receipt.read_text()) == {
            'inputs': identity, 'sha256': sha(target)}:
        return target
    source = identity['source']
    archive = work/'cache/u30pro-downloads'/source['url'].rsplit('/', 1)[1]
    if sha(archive) != source['sha256']:
        raise ValueError('Unexpected BusyBox archive')
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work/'tmp') as tmp:
        tree = Path(tmp)/'busybox'
        runpy.run_path(str(TOP/'tools/u30pro-bootstrap.py'))['extract'](archive, tree, strip_root=True)
        subprocess.run(['patch', '-p1', '--fuzz=0', '-i', PATCH.resolve()], cwd=tree, check=True)
        make = ['make', '-C', tree, 'ARCH=arm64', 'CROSS_COMPILE='+CC['prefix'](layout)]
        env = {'SOURCE_DATE_EPOCH': '1792195200', 'TZ': 'UTC'}
        CC['execute'](make+['allnoconfig'], layout, work, env)
        config = tree/'.config'
        settings = 'STATIC NTPD FEATURE_NTPD_SERVER FEATURE_NTPD_CONF FEATURE_IPV6 SHOW_USAGE FEATURE_VERBOSE_USAGE LONG_OPTS'.split()
        text = config.read_text()
        for name in settings:
            text = text.replace('# CONFIG_'+name+' is not set', 'CONFIG_'+name+'=y')
        config.write_text(text)
        CC['execute'](make+['oldconfig'], layout, work, env)
        enabled = set(config.read_text().splitlines())
        for name in settings:
            if 'CONFIG_'+name+'=y' not in enabled:
                raise ValueError('Missing ntpd build setting: '+name)
        CC['execute'](make+['-j'+str(jobs)], layout, work, env)
        shutil.copyfile(tree/'busybox', target)
        target.chmod(0o755)
        receipt.write_text(json.dumps({'inputs': identity, 'sha256': sha(target)}, indent=2)+'\n')
    return target


def audit(root, work, layout):
    target = artifact(work)
    receipt = json.loads(target.with_suffix('.build.json').read_text())
    daemon = root/'opt/mu300/bin/ntpd'
    if (daemon.is_symlink() or not daemon.stat().st_mode & 0o111
            or receipt != {'inputs': inputs(layout), 'sha256': sha(daemon)}
            or sha(target) != receipt['sha256']):
        raise ValueError('Stale ntpd receipt or binary')
    wrapper = Path('opt/mu300/bin/mu300-ntpd')
    service = (root/'etc/init.d/sysntpd').read_text()
    if ((root/wrapper).read_bytes() != (TOP/'openwrt/overlay'/wrapper).read_bytes()
            or 'PROG=/opt/mu300/bin/mu300-ntpd' not in service
            or service.count('procd_add_jail_mount /opt/mu300/bin/ntpd /opt/mu300/bin/busybox') != 1
            or 'procd_add_jail_mount /usr/sbin/ntpd ' in service):
        raise ValueError('Stale ntpd wrapper or jail mounts')
