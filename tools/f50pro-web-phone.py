#!/usr/bin/env python3
"""Build, install and verify the F50 Pro LuCI telephony service."""
import hashlib
import json
import os
from pathlib import Path
import platform
import runpy
import shutil
import subprocess

TOP = Path(__file__).resolve().parents[1]
SOURCE = TOP/'devices/f50pro/web-phone'
APP = Path('usr/sbin/f50pro-web-phone')
HELPERS = Path('usr/libexec/f50pro-web-phone')
RECEIPT = Path('usr/share/mu300/f50pro-web-phone.json')
VERSION = '1.27.4'


def hashes(paths, base):
    return {str(p.relative_to(base)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}


def inputs():
    return hashes([p for p in SOURCE.glob('*.go') if not p.name.endswith('_test.go')] +
                  [SOURCE/'go.mod', SOURCE/'go.sum'], SOURCE)


def artifact(work):
    return work/'artifacts/f50pro-web-phone'/APP.name


def proof(binary):
    data = binary.read_bytes()
    if not data.startswith(b'\x7fELF\x02\x01') or data[18:20] != b'\xb7\0':
        raise ValueError('Expected the ARM64 F50 Pro web phone binary')
    return {'go': VERSION, 'sources': inputs(), 'binary_sha256': hashlib.sha256(data).hexdigest()}


def verified(work):
    binary = artifact(work)
    receipt = binary.with_suffix('.json')
    if not receipt.is_file() or not binary.is_file() or json.loads(receipt.read_text()) != proof(binary):
        raise ValueError('Missing or stale web phone build receipt; run the f50pro-web-phone build stage')
    return binary, receipt


def build(work):
    binary = artifact(work)
    try:
        verified(work)
    except (OSError, ValueError):
        pass
    else:
        print('Reusing the verified F50 Pro web phone build', flush=True)
        return
    arch = {'x86_64': 'amd64', 'aarch64': 'arm64'}.get(platform.machine())
    if platform.system() != 'Linux' or arch is None:
        raise ValueError('Build the F50 Pro web phone stage on Linux amd64 or arm64')
    bootstrap = runpy.run_path(str(TOP/'tools/u30pro-bootstrap.py'))
    record = bootstrap['LOCK']['assets']['go_linux_'+arch]
    filename = f'go{VERSION}.linux-{arch}.tar.gz'
    archive = bootstrap['fetch'](record, work/'cache/f50pro-web-phone'/filename)
    go = bootstrap['materialize'](archive, work/'toolchains'/f'go{VERSION}-{arch}', record)/'bin/go'
    binary.parent.mkdir(parents=True, exist_ok=True)
    expected = inputs()
    env = dict(os.environ, GOENV='off', GOTOOLCHAIN='local', GOWORK='off', GOFLAGS='',
               GOROOT=str(go.parents[1]), GOMODCACHE=str(work/'cache/f50pro-web-phone/modules'),
               GOCACHE=str(work/'cache/f50pro-web-phone/build'), GOOS='linux',
               GOARCH='arm64', GOARM64='v8.0', CGO_ENABLED='0', GOPATH=str(work/'cache/f50pro-web-phone/gopath'),
               GOPROXY='https://proxy.golang.org', GOSUMDB='sum.golang.org',
               GOPRIVATE='', GONOPROXY='', GONOSUMDB='')
    pending = binary.with_suffix('.new')
    if pending.exists() or pending.is_symlink():
        raise ValueError('Failed web phone build retained: '+str(pending))
    subprocess.run([str(go), 'build', '-trimpath', '-buildvcs=false', '-mod=readonly',
                    '-ldflags=-s -w', '-o', str(pending), '.'],
                   cwd=SOURCE, env=env, check=True)
    result = proof(pending)
    if result['sources'] != expected:
        raise ValueError('Web phone sources changed while building')
    pending.replace(binary)
    receipt = binary.with_suffix('.json')
    pending_receipt = receipt.with_suffix('.new.json')
    pending_receipt.write_text(json.dumps(result, sort_keys=True)+'\n')
    pending_receipt.replace(receipt)


def files():
    overlay = SOURCE/'overlay'
    for source in sorted(overlay.rglob('*')):
        if source.is_file() and '__pycache__' not in source.parts:
            name = source.relative_to(overlay)
            yield name, source, 0o755 if name.parts[:2] in (('etc', 'init.d'), ('usr', 'libexec')) else 0o644
    for name in ('cellular.py', 'pcm-stream.py'):
        yield HELPERS/name, SOURCE/name, 0o644


def stage(root, work):
    binary, receipt = verified(work)
    for name, source, mode in [*files(), (APP, binary, 0o755), (RECEIPT, receipt, 0o644)]:
        destination = root/name
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.is_symlink():
            raise ValueError('Unexpected web phone path symlink: '+str(name))
        shutil.copyfile(source, destination)
        destination.chmod(mode)


def audit(root, work):
    binary, receipt = verified(work)
    for name, source, mode in [*files(), (APP, binary, 0o755), (RECEIPT, receipt, 0o644)]:
        path = root/name
        if (path.is_symlink() or not path.is_file() or path.read_bytes() != source.read_bytes() or
                path.stat().st_mode & 0o777 != mode):
            raise ValueError('Prepared web phone payload differs from the build: '+str(name))
    for order, name in (('96', 'unisoc-sms-forward'), ('97', 'f50pro-web-phone')):
        link = root/'etc/rc.d'/('S'+order+name)
        if not link.is_symlink() or os.readlink(link) != '../init.d/'+name:
            raise ValueError('Prepared phone service is not enabled: '+name)
    overlay = TOP/'openwrt/luci-app-mu300/root'
    for name in ('usr/libexec/unisoc-modem/call-notify', 'usr/libexec/unisoc-modem/call-notify-events.uc',
                 'etc/init.d/unisoc-sms-forward'):
        path = root/name
        if path.is_symlink() or not path.is_file() or path.read_bytes() != (overlay/name).read_bytes():
            raise ValueError('Prepared call observer differs from source: '+name)


if __name__ == '__main__':
    if os.environ.get('U30PRO_BUILD_LOCKED') != '1':
        raise SystemExit('Use tools/build-release.py run --label web-phone -- python3 tools/f50pro-web-phone.py')
    _, workspace, _ = runpy.run_path(str(TOP/'tools/build-settings.py'))['settings']()
    build(workspace)
