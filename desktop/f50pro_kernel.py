"""Offline, same-release F50 Pro kernel replacement from a complete package."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tarfile
import tempfile


def sha(data):
    return hashlib.sha256(data).hexdigest()


def prepare(archive, version, kernel, folder):
    if not re.fullmatch(r'6\.12[.a-zA-Z0-9_+-]*', version):
        raise ValueError('Unsupported kernel release')
    with tarfile.open(archive, 'r:gz') as tar:
        files = {}
        for item in tar:
            name = item.name.removeprefix('./')
            if name in files:
                raise ValueError('Duplicate package member')
            files[name] = item

        def read(name):
            if name not in files:
                raise ValueError('Missing F50 Pro package file: '+name)
            item = files[name]
            if not item.isfile() or item.size > 16 << 20:
                raise ValueError('Invalid kernel metadata or module')
            return tar.extractfile(item).read()

        if (read('etc/mu300/model').strip() != b'f50pro' or
                read('etc/mu300/platform').strip() != b'u30pro'):
            raise ValueError('Wrong product')
        raw = read('f50pro-clean/manifest.json')
        meta = json.loads(raw)
        rom = meta['sha256']
        boot = read('f50pro-clean/boot')
        if (meta['format'] != 1 or meta['product'] != 'f50pro' or
                not re.fullmatch('[0-9a-f]{64}', rom) or meta['id'] != 's-'+rom or
                meta['files'].get('etc/f50pro-system-layout') != sha(b'F50PRO_ROOT_V1\n') or
                meta['kernel_release'] != version or meta['kernel_sha256'] != kernel or
                boot != f'{version}\n{kernel}\n{rom}\n'.encode()):
            raise ValueError('F50 Pro kernel and ROM mismatch')
        modules = [n for n in files if n.startswith('lib/modules/')]
        if len(modules) != 1 or not re.fullmatch(
                'lib/modules/'+re.escape(version)+r'/(?:extra/|modem/|modules/)?[a-zA-Z0-9_.+-]+\.ko', modules[0]):
            raise ValueError('Expected one boot recovery module')
        module = modules[0]
        proof = read(module)
        if not proof or sha(proof) != meta['files'][module]:
            raise ValueError('Module checksum mismatch')
        item = files['f50pro-clean/system.squashfs']
        if not item.isfile() or item.size != meta['bytes'] or item.size <= 4096:
            raise ValueError('Invalid ROM size')
        with tar.extractfile(item) as src, (folder/'system.squashfs').open('xb') as dst:
            digest = hashlib.sha256()
            for chunk in iter(lambda: src.read(1048576), b''):
                digest.update(chunk)
                dst.write(chunk)
        if digest.hexdigest() != rom:
            raise ValueError('ROM checksum mismatch')
    (folder/'boot').write_bytes(boot)
    (folder/'manifest.json').write_bytes(raw)
    (folder/'module').write_bytes(proof)
    (folder/'checksums').write_bytes(
        f'{rom}  system.squashfs\n{sha(raw)}  manifest.json\n{sha(boot)}  boot\n'.encode())
    return dict(version=version, rom=rom, rombytes=item.size, module=module, modhash=sha(proof))


def snapshot(a, node, size, digest):
    # Bounded ADB transfers avoid a second whole partition on Android /data.
    a.native_backup.chmod(0o700)
    dest = a.native_backup/'mu300root.ext4'
    if shutil.disk_usage(dest.parent).free < size + (512 << 20):
        raise ValueError('Insufficient space for full mu300root backup')
    remote = '/dev/block/'+node
    chunk = dest.with_suffix('.chunk')
    with dest.open('xb') as out:
        if os.name != 'nt':
            os.fchmod(out.fileno(), 0o600)
        for offset in range(0, size, 128 << 20):
            length = min(128 << 20, size-offset)
            if offset % (1 << 30) == 0:
                print(f'Backing up mu300root / 备份进度 {offset/size:.0%}', flush=True)
            a.download(f'dd if={remote} bs=1048576 skip={offset >> 20} count={(length+1048575) >> 20} 2>/dev/null',
                       chunk, expected_size=length)
            with chunk.open('rb') as src:
                shutil.copyfileobj(src, out)
            chunk.unlink()
        out.flush()
        os.fsync(out.fileno())
    checksum = digest(dest)
    if dest.stat().st_size != size or a.shell('sha256sum '+remote).split()[0] != checksum:
        raise ValueError('mu300root backup verification failed')
    (dest.parent/'mu300root.sha256').write_text(checksum+'  mu300root.ext4\n')
    return checksum


def upgrade(api, root, manifest, a, storage, builder, native):
    node = storage.get('ROOT', '')
    if not re.fullmatch(r'mmcblk[0-9]+p[0-9]+|sd[a-z]+[0-9]+', node):
        raise ValueError('Existing internal mu300root required')
    sectors = int(a.shell('cat /sys/class/block/'+node+'/size').strip())
    parts = [p for p in a.gpt(storage)['parts'] if p['name'] == 'mu300root']
    if (len(parts) != 1 or sectors <= 0 or parts[0]['end']-parts[0]['start']+1 != sectors or
            parts[0]['start'] != int(a.shell('cat /sys/class/block/'+node+'/start').strip())):
        raise ValueError('mu300root GPT geometry mismatch')
    live = a.live()
    bc = builder.boot_control(live, a.slot)
    image = api['boot'](root, builder, 'part', live, a.slot)
    codec = native.codec(root)
    previous = (a.native_backup/('boot_'+a.linux+'.bin')).read_bytes()
    old_image = codec.native_boot_parts(previous)[0]
    if not old_image or previous[44:1580].split(b'\0', 1)[0].split()[:1] != [b'loglevel=5']:
        raise ValueError('Existing Linux boot image required')
    oldkernel = sha(old_image)
    kernel = sha(codec.native_boot_parts(image)[0])
    same_kernel = oldkernel == kernel
    if same_kernel:
        codec.native_inspect_route(a.read, a.shell, a.linux)
    action = '保留匹配的内核，仅更新只读系统' if same_kernel else '更新内核和只读系统'
    print('Backup / 备份目录', a.native_backup)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        values = prepare(api['payload_file'](root, 'mu300-openwrt.tar.gz'),
                         manifest['kernel'], kernel, folder)
        values.update(oldkernel=oldkernel, node=node, sectors=sectors,
                      start=parts[0]['start'], cid=storage['CID'])
        a.prepare_payload(root, with_rootfs=False)
        a.push(root/'desktop/f50pro-kernel.sh', 'f50pro-kernel.sh')
        setup = api['env'](values)+'. "$P/f50pro-kernel.sh"\n'
        a.run(setup+'kernel_phase check')
        api['confirm'](f'备份完整分区（{sectors/2097152:.2f} GiB），{action}，保留全部数据层。'
                       '旧插件可能不兼容。写入期间请勿断电。')
        checksum = snapshot(a, node, sectors*512, api['digest'])
        for path in folder.iterdir():
            a.push(path, 'kernel-'+path.name)
    if a.live() != live:
        raise ValueError('Slot control changed during backup')
    guard = f'[ "$(sha256sum /dev/block/{node} | cut -d " " -f1)" = "{checksum}" ]\n'
    rollback = ('if [ -f "$T/kernel-selecting" ]; then kernel_phase restore; '
                '[ "$?" = 0 ] || echo "ROOT RESTORE FAILED"; fi')
    select = 'kernel_phase select\nkernel_phase verify'
    if same_kernel:
        # A matching kernel needs neither a boot-container rewrite nor a slot
        # change. Use the existing boot-openwrt action after readback.
        guard += f'[ "$(getprop ro.boot.slot_suffix)" = "_{a.slot}" ]\n'
        guard += f'[ "$(sha256sum /dev/block/by-name/boot_{a.linux} | cut -d " " -f1)" = "{sha(previous)}" ]\n'
        body = setup + guard + 'kernel_phase stage\n' + """
restore_root() {
    rc=$?
    trap - EXIT INT TERM
    set +e
    """ + rollback + """
    exit "$rc"
}
trap restore_root EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
""" + select + """
trap - EXIT INT TERM
echo F50PRO-ROM-VERIFIED
"""
        if 'F50PRO-ROM-VERIFIED' not in a.run(body).splitlines():
            raise ValueError('Missing ROM readback confirmation; inspect the device before rebooting')
        a.discard_payload()
        return api['Outcome']('success', '只读系统已更新并回读，保留原内核和数据层。',
                              '使用 --boot-openwrt 启动验证。保留电脑备份 '+str(a.native_backup))
    native.flash(a, image, bc, root, None, before_write=setup+guard+'kernel_phase stage',
                 before_misc=select, on_failure=rollback)
    a.discard_payload()
    return api['Outcome']('success', '内核及只读系统已写入并回读，保留原数据层。',
                          '请手动重启并检查 OpenWrt。保留电脑备份 '+str(a.native_backup))
