"""Run a verified full reinstall from the target's rooted Android."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import runpy
import shlex
import shutil
import stat
import struct
import subprocess
import tempfile

BY_NAME = Path('/dev/block/by-name')
SYSTEM = '/system/bin/sh'


def load(path):
    return runpy.run_path(str(path))


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def say(message):
    print(message, flush=True)


def lz4_literals(data):
    # Legacy LZ4 blocks can be all literals. The extra initramfs is small
    # enough to stay within desktop/boot_image.py's normal AVB size limit.
    frame = bytearray(bytes.fromhex('02214c18'))
    for offset in range(0, len(data), 8 << 20):
        chunk = data[offset:offset+(8 << 20)]
        length = len(chunk)
        block = bytearray([min(length, 15) << 4])
        if length >= 15:
            extra = length - 15
            block.extend(b'\xff'*(extra//255))
            block.append(extra%255)
        frame.extend(struct.pack('<I', len(block)+length))
        frame.extend(block)
        frame.extend(chunk)
    return bytes(frame)


class Android:
    """Local implementation of the existing native boot writer's transport."""

    def __init__(self, package, staging):
        self.root = package
        self.directory = staging
        self.p = str(staging)
        self.t = str(staging/'work')
        self.bb = str(staging/'busybox')
        work = Path(self.t)
        work.mkdir()
        tools = work/'bin'
        tools.mkdir()
        shutil.copy2(package/'payload/busybox', self.bb)
        Path(self.bb).chmod(0o700)
        subprocess.run([self.bb,'--install','-s',str(tools)], check=True)
        self.env = {
            'PATH': str(tools)+':/system/bin:/product/bin:/vendor/bin',
            'HOME': self.t, 'TMPDIR': self.t,
            'MU300_PAYLOAD_DIR': self.p, 'MU300_INSTALL_TMP': self.t, 'MU300_BUSYBOX': self.bb,
        }
        self.slot = self.prop('ro.boot.slot_suffix').removeprefix('_')
        if self.slot not in ('a','b'):
            raise ValueError('无法核实当前 Android 槽位')
        self.linux = 'b' if self.slot == 'a' else 'a'
        self.serial = self.prop('ro.serialno')
        if not self.serial:
            raise ValueError('无法核实设备标识')
        self.native_backup = work/'boot-backup'

    def prop(self, name):
        return self.shell('getprop '+shlex.quote(name)).strip()

    def command(self, command, **kwargs):
        return subprocess.run([SYSTEM,'-ec',command], env=self.env, check=True, **kwargs)

    def shell(self, command):
        return self.command(command, stdout=subprocess.PIPE, text=True).stdout

    def run(self, body):
        script = self.directory/'run.sh'
        script.write_text('set -eu\nP=$MU300_PAYLOAD_DIR\nT=$MU300_INSTALL_TMP\nBB=$MU300_BUSYBOX\n'+body)
        result = subprocess.run([SYSTEM,'-ec','sh '+shlex.quote(str(script))],
                                env=self.env,stdout=subprocess.PIPE,text=True)
        print(result.stdout,end='',flush=True)
        result.check_returncode()
        return result.stdout

    def push(self, source, name):
        os.link(source,self.directory/name)

    def put(self, data, name):
        (self.directory/name).write_bytes(data.encode() if isinstance(data,str) else data)

    def download(self, command, destination, *, expected_size):
        with Path(destination).open('xb') as stream:
            self.command(command, stdout=stream)
        if Path(destination).stat().st_size != expected_size:
            raise ValueError('设备启动分区备份长度不符')

    def live(self):
        return self.command('dd if=/dev/block/by-name/misc bs=1 skip=2048 count=32 2>/dev/null',
                            stdout=subprocess.PIPE).stdout

    def install_inputs(self):
        for name in ('mu300-openwrt.tar.gz','rootfs-critical.sha256','mu300-vendor-from-device.sh','u30pro-map.tsv'):
            os.link(self.root/'payload'/name, self.directory/name)
        for name in ('storage-lib.sh','android-bootchain.sh','android-loop.sh','android-image.sh',
                     'f50pro-seed.sh','android-write-part.sh'):
            os.link(self.root/'desktop'/name, self.directory/name)
        os.link(self.root/'desktop/files/boot/ext4-geometry.sh', self.directory/'ext4-geometry.sh')
        desktop = self.directory/'desktop'
        desktop.mkdir()
        (desktop/'files').symlink_to(self.root/'desktop/files', target_is_directory=True)

    def preflight(self):
        if (self.prop('ro.product.model') != 'MU3356' or self.prop('ro.board.platform') != 'ums9632'
                or not self.prop('ro.build.version.release')):
            raise ValueError('只支持从 MU3356 的原厂 Android 重装')
        for name in ('misc', *(f'{p}_{s}' for s in ('a','b') for p in ('boot','init_boot','vendor_boot','dtbo'))):
            if not stat.S_ISBLK((BY_NAME/name).stat().st_mode):
                raise ValueError('无法核实区块设备 '+name)
        for name in ('boot','init_boot','vendor_boot','dtbo'):
            if os.path.samefile(BY_NAME/(name+'_a'), BY_NAME/(name+'_b')):
                raise ValueError('启动槽指向相同设备')
        if Path('/data/mu300linux/part-install.conf').exists():
            raise ValueError('存在待完成的分区操作，请先完成安装')
        self.shell('test -x /system/bin/mke2fs')
        sectors, cid, node = self.shell('''
. "$MU300_PAYLOAD_DIR/storage-lib.sh"
disk=$(mu300_storage_disk)
node=$(mu300_storage_part mu300root "$disk")
cid=$(mu300_storage_identity "$disk")
test -b "/dev/block/$node"
cat "/sys/class/block/$node/size"
printf '%s\\n' "$cid" "$node"
''').splitlines()
        if int(sectors) < 4194304 or not node.isalnum() or len(cid) != 32:
            raise ValueError('需要已存在的 2 GiB 或更大的 OpenWrt 分区')
        self.run('"$BB" sh "$P/android-bootchain.sh" check')
        return '/dev/block/'+node, cid, sectors


def reinstall(android, package, *, inspection=False):
    version = json.loads((package/'android/reinstall.json').read_text())
    android.install_inputs()
    target = android.preflight()
    live = android.live()
    # The common healthy-slot guard and boot builder use the same BCB bytes.
    control = load(package/'desktop/boot_control.py')
    control['trial_control'](live, android.slot)
    builder = load(package/'desktop/boot_image.py')
    boot = builder['build']((package/'payload/boot-linux.img').read_bytes(),
                            package/'desktop/files/boot','part',live,android.slot,
                            compress=lz4_literals)
    bcb = builder['boot_control'](live,android.slot)
    native = load(package/'desktop/native_u30pro.py')['flash']
    say('正在验证本机启动模板')
    native(android,boot,bcb,package,None,dry_run=True,disk_images=True)
    if inspection:
        return

    # The same storage writer as desktop constructs the image and verifies
    # its readback before the native boot writer changes the next boot slot.
    android.put('IMAGE_MIB=2048\nDESKTOP_MODE=part\nGROW_FS=1\nKERNEL='+
                shlex.quote(version['kernel'])+'\n', 'desktop-settings.env')
    say('正在生成新的只读系统和数据层')
    android.run('"$BB" sh "$P/android-image.sh"')
    image = Path(android.t)/'openwrt.ext4.new'
    if android.preflight() != target or android.live() != live:
        raise ValueError('设备存储或启动状态发生变化，已停止')
    say('正在重建 OpenWrt 分区并回读')
    args = ' '.join(shlex.quote(x) for x in (*target,digest(image)))
    result = android.run('"$BB" sh "$P/android-write-part.sh" '+args)
    if 'ROOT-VERIFIED' not in result.splitlines():
        raise ValueError('OpenWrt 分区未确认写入')
    say('正在验证并切换下次启动槽')
    expected = hashlib.sha256(live).hexdigest()
    guard = ('[ "$(dd if=/dev/block/by-name/misc bs=1 skip=2048 count=32 2>/dev/null'
             ' | sha256sum | cut -d " " -f1)" = '+expected+' ]')
    native(android,boot,bcb,package,None,before_write=guard,disk_images=True)
    say('REINSTALL-VERIFIED')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package', type=Path)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    if os.geteuid() != 0:
        raise ValueError('需要原厂 Android Root 权限')
    root = args.package.resolve()
    # Keep the lock outside the job. A panel restart cannot start a second writer.
    lock = os.open('/data/adb/f50pro-reinstall.lock', os.O_CREAT|os.O_NOFOLLOW|os.O_RDWR, 0o600)
    with os.fdopen(lock,'rb') as stream:
        fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
        staging = Path(tempfile.mkdtemp(prefix='reinstall-',dir=root))
        reinstall(Android(root,staging),root,inspection=args.check)
        if args.check:
            shutil.rmtree(staging)


if __name__ == '__main__':
    try:
        main()
    except (ValueError,OSError,subprocess.SubprocessError) as error:
        raise SystemExit(str(error))
