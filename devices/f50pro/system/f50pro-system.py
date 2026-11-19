#!/usr/bin/python3
"""F50 Pro SquashFS releases and per-release overlay generations.

Never partitions, formats, writes boot containers, or automatically reboots.
The ext4 container and legacy /openwrt remain recovery assets.
"""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import stat
import struct
import subprocess
import tempfile
import uuid
import time

FORMAT = 'F50PRO_ROOT_V1'
ID = re.compile(r's-[0-9a-f]{64}\Z')
GEN = re.compile(r'd-[0-9a-f]{32}\Z')
KEEP = ('etc/config', 'etc/dropbear', 'etc/shadow', 'etc/passwd', 'etc/group',
        'etc/mu300/hotspot.conf', 'etc/unisoc-modem', 'etc/f50pro-bluetooth',
        'etc/bluetooth/keys')


# Only audited initialization whose persistent results live in KEEP may be
# suppressed. Rootfs policies, service links, key cleanup and unknown/new
# defaults must run again on each fresh overlay, even with --keep-config.
CONFIG_DEFAULTS = frozenset({
    '00_uhttpd_ubus', '05-migrate-ten64-gpio', '10_migrate-shadow',
    '11_network-migrate-bridges', '12_network-generate-ula',
    '14_migrate-dhcp-release', '14_network-generate-duid',
    '15_migrate-time-zonename', '15_odhcpd',
    '30_luci-theme-aurora', '30_luci-theme-bootstrap', '50-attendedsysupgrade',
    '50-dnsmasq-migrate-ipset.sh', '50-dnsmasq-migrate-resolv-conf-auto.sh',
    '50-dropbear', '50-migrate-rpcd-ubus-sock.sh', '50-root-passwd',
    '50_luci-mod-admin-full', '51-attendedsysupgrade-owut', '90-mu300',
    '95-disable-ap-uapsd', '95-luci-app-attendedsysupgrade-housekeeping',
    '99-u30pro', 'luci-i18n-base-zh-cn', 'luci-i18n-firewall-zh-cn',
    'luci-i18n-package-manager-zh-cn', 'luci-i18n-ttyd-zh-cn',
})


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)


def publish(path, text):
    path = Path(path)
    fd, name = tempfile.mkstemp(prefix='.pending-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as f:
            f.write(text); f.flush(); os.fsync(f.fileno())
        os.replace(name, path); sync_dir(path.parent)
    finally:
        Path(name).unlink(missing_ok=True)


def state_parse(text):
    lines = text.splitlines()
    if (len(lines) != 7 or lines[0] != FORMAT or
            any(not (ID.fullmatch(r) and GEN.fullmatch(g) or r == g == 'legacy' or r == g == '-')
                for r, g in ((lines[1], lines[2]), (lines[3], lines[4]))) or
            lines[1] == '-' or lines[5] not in ('0', '1') or lines[6] not in ('0','1','2')):
        raise ValueError('Invalid root selection; recovery required')
    return lines


def state_read(path):
    regular(path)
    return state_parse(Path(path).read_text())


def regular(path):
    if not stat.S_ISREG(Path(path).lstat().st_mode):
        raise ValueError('Regular file required: '+str(path))


def mount_record(path, table=Path('/proc/self/mountinfo')):
    # ismount() misses bind/moved mounts on the same ext4 filesystem as '/'.
    # The legacy OpenWrt root and its container are exactly that arrangement.
    for line in table.read_text().splitlines():
        fields=line.split()
        name=re.sub(r'\\([0-7]{3})',lambda m:chr(int(m[1],8)),fields[4])
        if name==str(path):return fields[2],fields[fields.index('-')+1]
    return None


def manifest(folder):
    folder = Path(folder)
    regular(folder/'manifest.json'); regular(folder/'system.squashfs')
    m = json.loads((folder/'manifest.json').read_text())
    if not isinstance(m, dict): raise ValueError('Manifest must be an object')
    for key in ('id','sha256','kernel_sha256','kernel_release'):
        if not isinstance(m.get(key), str): raise ValueError('Invalid manifest field: '+key)
    if (type(m.get('format')) is not int or m.get('format') != 1 or m.get('product') != 'f50pro' or
            not ID.fullmatch(m.get('id','')) or m['id'] != 's-'+m.get('sha256','') or
            not re.fullmatch(r'[0-9a-f]{64}', m.get('kernel_sha256','')) or
            not re.fullmatch(r'[A-Za-z0-9._+-]+', m.get('kernel_release','')) or
            type(m.get('bytes')) is not int or m['bytes'] <= 4096 or
            (folder/'system.squashfs').stat().st_size != m['bytes'] or
            sha(folder/'system.squashfs') != m['sha256']):
        raise ValueError('Invalid release identity, size or checksum')
    files = m.get('files', {})
    required = {'etc/mu300/model','etc/mu300/platform','etc/f50pro-system-layout',
                'usr/libexec/f50pro-system.py','bin/busybox','usr/sbin/u30-modemd'}
    if not isinstance(files, dict) or any(not isinstance(p,str) or not isinstance(h,str) for p,h in files.items()):
        raise ValueError('Release proof must map paths to checksum strings')
    if not required.issubset(files) or not any(p.startswith('lib/modules/'+m['kernel_release']+'/') for p in files):
        raise ValueError('Incomplete release proof')
    for p, h in files.items():
        if (not p or p.startswith('/') or '..' in Path(p).parts or
                not re.fullmatch(r'[0-9a-f]{64}', h)):
            raise ValueError('Unsafe release member')
    return m


@contextmanager
def trial_mount(folder):
    m = manifest(folder)
    with tempfile.TemporaryDirectory(prefix='f50pro-verify-') as directory:
        subprocess.run(['mount','-t','squashfs','-o','loop,ro',str(Path(folder)/'system.squashfs'),directory], check=True)
        try:
            root = Path(directory)
            for p, h in m['files'].items():
                path = root/p
                if not path.resolve().is_relative_to(root.resolve()) or sha(path) != h:
                    raise ValueError('Mounted release proof differs: '+p)
            if ((root/'etc/mu300/model').read_text().strip() != 'f50pro' or
                    (root/'etc/f50pro-system-layout').read_text().strip() != FORMAT or
                    not (root/'sbin/init').exists()):
                raise ValueError('Mounted system identity/init differs')
            yield m
        finally:
            subprocess.run(['umount',directory], check=True)


def runtime_identity(root=Path('/')):
    if (root/'etc/mu300/model').read_text().strip() != 'f50pro':
        raise ValueError('F50 Pro runtime required')
    slot = (root/'run/mu300/linux-slot').read_text().strip()
    if slot not in ('a','b'): raise ValueError('Unconfirmed Linux slot')
    # Exact kernel equality, not just uname/vermagic: root-only releases may
    # never cause a fallback root to boot with another kernel build.
    with (root/('dev/block/by-name/boot_'+slot)).open('rb') as f:
        header = f.read(4096)
        if header[:8] != b'ANDROID!': raise ValueError('Unknown native boot')
        size, = struct.unpack_from('<I',header,8)
        if not 4096 < size < 48 << 20: raise ValueError('Invalid kernel size')
        h = hashlib.sha256(); left = size
        while left:
            data = f.read(min(left, 1 << 20))
            if not data: raise ValueError('Short kernel read')
            h.update(data); left -= len(data)
    return os.uname().release, h.hexdigest()


class Store:
    def __init__(self, disk):
        self.disk = Path(disk).resolve()
        self.base = self.disk/'f50pro-system'
        if self.base.is_symlink(): raise ValueError('Symlinked storage')

    @contextmanager
    def lock(self):
        # Never create a layout on an arbitrary directory or the OS partition.
        record=mount_record(self.disk)
        if not record or record[1]!='ext4' or self.disk == Path('/'):
            raise ValueError('Mounted system container required')
        device = Path('/run/mu300/disk-dev').read_text().strip()
        info = os.stat(device)
        if (not stat.S_ISBLK(info.st_mode) or info.st_rdev != self.disk.stat().st_dev or
                record[0]!=f'{os.major(info.st_rdev)}:{os.minor(info.st_rdev)}'):
            raise ValueError('Selected mount is not the verified system container')
        self.base.mkdir(mode=0o700, exist_ok=True)
        for name in ('releases','data','device'):
            path = self.base/name
            if path.is_symlink(): raise ValueError('Symlinked store')
            path.mkdir(mode=0o700, exist_ok=True)
        fd = os.open(self.base/'lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'r+') as f:
            fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
            yield

    def state(self): return state_read(self.base/'state')
    def save(self, s):
        text = '\n'.join(s)+'\n'
        # Validate before publication using the same schema as the loader.
        state_parse(text)
        publish(self.base/'state',text)

    def generation(self):
        name = 'd-'+uuid.uuid4().hex
        path = self.base/'data'/name
        path.mkdir(mode=0o700)
        # The upper directory supplies '/' metadata to OverlayFS. Making it
        # 0700 would prevent dnsmasq/network and other non-root users booting.
        (path/'upper').mkdir(mode=0o755); (path/'work').mkdir(mode=0o700)
        (path/'upper').chmod(0o755)
        sync_dir(path); sync_dir(path.parent)
        return name

    def initialize(self):
        if (self.base/'state').exists(): return self.state()
        old = self.disk/'openwrt'
        if (old/'etc/mu300/model').read_text().strip() != 'f50pro':
            raise ValueError('Verified legacy F50 Pro root required')
        # Only proprietary firmware namespace, no NV partitions or user config.
        vendor = old/'opt/mu300/vendor/u30pro'
        if not (vendor/'modem/map.tsv').is_file(): raise ValueError('Missing native runtime')
        target = self.base/'device/vendor'
        if target.exists(): raise ValueError('Incomplete initialization; inspect device snapshot')
        shutil.copytree(vendor,target,symlinks=True)
        for p in target.rglob('*'):
            if p.is_symlink() and not p.resolve().is_relative_to(target.resolve()):
                raise ValueError('Vendor snapshot escapes namespace')
        os.sync()
        s = [FORMAT,'legacy','legacy','-','-','0','0']; self.save(s); return s

    def stage(self, source, identity):
        m = manifest(source)
        if (m['kernel_release'],m['kernel_sha256']) != identity:
            raise ValueError('Kernel differs; this root-only updater cannot update boot partitions')
        target = self.base/'releases'/m['id']
        if target.exists():
            with trial_mount(target): pass
            return m['id']
        if shutil.disk_usage(self.base).free < m['bytes'] + (64 << 20):
            raise ValueError('Insufficient space to retain old release')
        with tempfile.TemporaryDirectory(prefix='.stage-',dir=target.parent) as temp:
            for name in ('system.squashfs','manifest.json'):
                regular(Path(source)/name); shutil.copyfile(Path(source)/name,Path(temp)/name)
            with trial_mount(temp) as checked:
                if checked != m: raise ValueError('Release changed during staging')
            # Loader metadata is generated from verified manifest, never sourced.
            publish(Path(temp)/'boot', '\n'.join((m['kernel_release'],m['kernel_sha256'],m['sha256']))+'\n')
            os.sync(); os.rename(temp,target); sync_dir(target.parent)
            # TemporaryDirectory must not remove a published release.
            Path(temp).mkdir()
        return m['id']

    def idle(self):
        if any((self.base/name).exists() for name in ('reset','reset-in-progress','reset-data')):
            raise ValueError('Pending reset must finish first')

    def activate(self, release, keep_config=False, root=Path('/')):
        s = self.state()
        self.idle()
        if s[5] != '0': raise ValueError('Pending boot must finish first')
        if not ID.fullmatch(release): raise ValueError('Invalid release ID')
        with trial_mount(self.base/'releases'/release): pass
        data = self.generation()
        if keep_config:
            upper = self.base/'data'/data/'upper'
            for p in KEEP:
                src, dst = root/p, upper/p
                if not src.exists(): continue
                # Do not import links to outside the allowlisted subtree.
                if src.is_symlink() or any(q.is_symlink() for q in src.rglob('*')):
                    raise ValueError('Symlink in saved configuration: '+p)
                dst.parent.mkdir(parents=True,exist_ok=True)
                if src.is_dir(): shutil.copytree(src,dst)
                else: shutil.copy2(src,dst)
            # Preserve only audited configuration defaults; rootfs policies rerun.
            inventory = root/'usr/share/f50pro-system/defaults.json'
            if inventory.is_file(): names = json.loads(inventory.read_text())
            elif (root/'rom/etc/uci-defaults').is_dir():
                names = [p.name for p in (root/'rom/etc/uci-defaults').iterdir() if p.is_file()]
            else:
                # Pre-inventory legacy F50 roots shipped these two product defaults.
                names = ['90-mu300','99-u30pro']
            if not isinstance(names,list) or any(not isinstance(n,str) or not re.fullmatch(r'[A-Za-z0-9_.+-]+',n) for n in names):
                raise ValueError('Invalid defaults inventory')
            for name in names:
                if name in CONFIG_DEFAULTS and not (root/'etc/uci-defaults'/name).exists():
                    dst=upper/'etc/uci-defaults'/name
                    dst.parent.mkdir(parents=True,exist_ok=True)
                    dst.write_text('#!/bin/sh\n# Already applied in the retained configuration.\nexit 0\n')
                    dst.chmod(0o755)
        os.sync()
        self.save([FORMAT,release,data,s[1],s[2],'1','0'])

    def rollback(self):
        s = self.state()
        self.idle()
        if s[5] != '0' or s[3] == '-': raise ValueError('No confirmed rollback target')
        if s[3] != 'legacy':
            with trial_mount(self.base/'releases'/s[3]): pass
        self.save([FORMAT,s[3],s[4],s[1],s[2],'1','0'])

    def commit(self, runtime=Path('/run/f50pro-system')):
        s = self.state()
        selected = (runtime/'active').read_text().split()
        if selected != s[1:3] or not ID.fullmatch(s[1]): raise ValueError('Running release differs from selection')
        if not (runtime/'mounted').exists(): raise ValueError('Overlay mount not confirmed')
        management_ready()
        s[5:] = ['0','0']; self.save(s)


def uci_list(value):
    if isinstance(value, str): return value.split()
    if isinstance(value, list) and all(isinstance(v, str) for v in value): return value
    raise ValueError('Expected UCI string or string list')


def management_port(value):
    if not isinstance(value, str) or not value or not value.isascii():
        raise ValueError('Invalid management port')
    if value.isdecimal():
        port = int(value)
    else:
        try: port = socket.getservbyname(value, 'tcp')
        except OSError as error: raise ValueError('Invalid management service') from error
    if not 1 <= port <= 65535: raise ValueError('Invalid management port')
    return port


def management_ready(root=Path('/')):
    # Only services enabled at boot are required. Honour their configured ports,
    # including HTTPS-only uhttpd; no Internet or modem dependency.
    subprocess.run(['ubus','call','system','board'],check=True,stdout=subprocess.DEVNULL)
    link = json.loads(subprocess.check_output(['ubus','call','network.interface.lan','status'],text=True))
    if not link.get('up') or not link.get('ipv4-address'): raise ValueError('LAN not ready')
    address = link['ipv4-address'][0]['address']
    ipv6=[a['address'] for a in link.get('ipv6-address',[])]
    ipv6 += [a['local-address']['address'] for a in link.get('ipv6-prefix-assignment',[]) if a.get('local-address')]
    ipv6=ipv6 or ['::1']
    for service in ('dropbear','uhttpd'):
        if not any((root/'etc/rc.d').glob('S*'+service)): continue
        result = json.loads(subprocess.check_output(
            ['ubus','call','uci','get',json.dumps({'config':service})],text=True))
        endpoints=[]
        for section in result.get('values',{}).values():
            if section.get('.type') != service or str(section.get('enable',section.get('enabled','1'))).lower() in ('0','off','false','no'): continue
            if service == 'dropbear':
                interface=section.get('Interface','lan')
                if isinstance(interface,str): interface=interface.split()
                if 'lan' not in interface: continue
                addresses=ipv6 if section.get('AddressFamily')=='ipv6' else [address]
                for port in uci_list(section.get('Port','22')):
                    endpoints.extend((a,management_port(port)) for a in addresses)
            else:
                for key in ('listen_http','listen_https'):
                    for listener in uci_list(section.get(key,[])):
                        host,port=listener.rsplit(':',1) if ':' in listener else ('0.0.0.0',listener)
                        port=management_port(port)
                        host=host.strip('[]')
                        if host in ('0.0.0.0',address): endpoints.append((address,port))
                        elif host=='::': endpoints.extend((a,port) for a in ipv6)
                        elif host in ipv6: endpoints.append((host,port))
        if not endpoints: continue  # Explicitly disabled/unbound management service.
        errors=[]
        for host,port in endpoints:
            try:
                with socket.create_connection((host,port),timeout=2): pass
                break  # A configured listener for this service is sufficient.
            except OSError as e: errors.append(e)
        else: raise ValueError('Management service not ready: '+service) from errors[-1]


def commit_with_retry(store, timeout=180, interval=5):
    deadline=time.monotonic()+timeout
    while True:
        try:
            store.commit(); return
        except (ValueError,OSError,subprocess.CalledProcessError):
            if time.monotonic() >= deadline: raise
            time.sleep(min(interval,max(0,deadline-time.monotonic())))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('command',choices=('status','verify','stage','activate','rollback','reset','commit'))
    p.add_argument('target',nargs='?');p.add_argument('--disk',default='/mnt/mu300-disk')
    p.add_argument('--confirm',action='store_true');p.add_argument('--keep-config',action='store_true')
    a = p.parse_args(); store = Store(a.disk)
    if a.command in ('activate','rollback','reset') and not a.confirm:
        raise ValueError('Explicit --confirm required; nothing changed')
    if a.command in ('verify','stage','activate') and not a.target:
        raise ValueError('Release directory/ID required')
    if a.command == 'activate' and not ID.fullmatch(a.target):
        raise ValueError('Invalid release ID')
    if a.command == 'status':
        print(json.dumps({'state':store.state() if (store.base/'state').exists() else None,
                          'running':Path('/run/f50pro-system/active').read_text().split() if Path('/run/f50pro-system/active').exists() else 'legacy'}));return
    if os.geteuid() != 0: raise ValueError('Root required')
    if a.command == 'verify':
        with trial_mount(a.target) as m: print(json.dumps(m))
        return
    # Recovery and confirmation use the loader's verified selection; they must
    # remain available when the Android boot device is temporarily unavailable.
    identity = runtime_identity() if a.command in ('stage','activate') else None
    if a.command in ('reset','rollback','commit') and not (store.base/'state').is_file():
        raise ValueError('Immutable layout is not installed; stage and activate a release first')
    if not Path('/run/mu300/f50pro-root-abi').exists():
        raise ValueError('Install the F50 Pro root-v1 boot adapter first; nothing changed')
    with store.lock():
        if a.command in ('stage','activate'): store.initialize()
        if a.command == 'stage': print(store.stage(a.target,identity))
        elif a.command == 'commit': commit_with_retry(store)
        else:
            if a.command == 'activate':
                m = manifest(store.base/'releases'/a.target)
                if (m['kernel_release'],m['kernel_sha256']) != identity: raise ValueError('Kernel differs')
                store.activate(a.target,a.keep_config)
            elif a.command == 'rollback': store.rollback()
            elif a.command == 'reset':
                store.idle()
                s = store.state()
                if s[5] != '0' or s[1] == 'legacy': raise ValueError('Confirmed immutable system required')
                publish(store.base/'reset',s[1]+'\n')
            print('Saved. Reboot normally to apply; no automatic restart.')


if __name__ == '__main__':
    try: main()
    except (ValueError,OSError,subprocess.CalledProcessError) as e:
        raise SystemExit(str(e))
