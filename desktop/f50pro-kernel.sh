# Sourced by the offline Android worker only. All paths below the ext4 root
# are checked before traversal, including dangling symlinks and whiteouts.
k_dir() { [ ! -L "$1" ] && [ -d "$1" ]; }
k_file() { [ ! -L "$1" ] && [ -f "$1" ]; }
k_absent() { [ ! -L "$1" ] && [ ! -e "$1" ]; }
k_hash() { sha256sum "$1" | cut -d ' ' -f1; }

k_check() {
    for path in "$base" "$base/releases" "$base/data" "$base/device" "$base/device/vendor" \
        "$disk/openwrt" "$disk/openwrt/lib" "$disk/openwrt/lib/modules" \
        "$disk/openwrt/lib/modules/$version" "$disk/boot"; do
        k_dir "$path"
    done
    k_dir "$disk/.mu300"
    k_file "$disk/.mu300/boot-os"
    [ "$(cat "$disk/.mu300/boot-os")" = openwrt ]
    k_file "$disk/boot/installed.kernel"
    [ "$(cat "$disk/boot/installed.kernel")" = "$version" ]
    for flag in reset reset-in-progress reset-data state.new; do k_absent "$base/$flag"; done
    k_file "$base/state"
    current=$(sed -n 2p "$base/state")
    generation=$(sed -n 3p "$base/state")
    echo "$current" | grep -Eq '^s-[0-9a-f]{64}$'
    echo "$generation" | grep -Eq '^d-[0-9a-f]{32}$'
    printf 'F50PRO_ROOT_V1\n%s\n%s\n-\n-\n0\n0\n' "$current" "$generation" | cmp -s - "$base/state"
    old=$base/releases/$current
    k_dir "$old"
    k_file "$old/boot"
    k_file "$old/system.squashfs"
    printf '%s\n%s\n%s\n' "$version" "$oldkernel" "${current#s-}" | cmp -s - "$old/boot"
    [ "$(k_hash "$old/system.squashfs")" = "${current#s-}" ]
    data=$base/data/$generation
    k_dir "$data"
    k_dir "$data/work"
    k_dir "$data/upper"
    if ! k_absent "$data/upper/sbin"; then
        k_dir "$data/upper/sbin"
        k_absent "$data/upper/sbin/init"
    fi
    if ! k_absent "$data/upper/lib"; then
        k_dir "$data/upper/lib"
        k_absent "$data/upper/lib/modules"
    fi
    if ! k_absent "$data/upper/usr"; then
        k_dir "$data/upper/usr"
        if ! k_absent "$data/upper/usr/lib"; then
            k_dir "$data/upper/usr/lib"
            k_absent "$data/upper/usr/lib/modules"
        fi
    fi
    k_dir "${proof%/*}"
    k_file "$proof"
    [ "$current" != "s-$rom" ] || { echo "This ROM is already installed" >&2; exit 1; }
    k_absent "$new"
    k_absent "$journal"
    free=$(df -Pk "$disk" | awk 'END {print $4}')
    [ "$free" -gt "$((rombytes / 1024 + 65536))" ]
}

k_stage() {
    k_check
    mkdir -m 700 "$journal"
    cp "$base/state" "$journal/before"
    cp -p "$proof" "$journal/module"
    printf 'F50PRO_ROOT_V1\ns-%s\n%s\n-\n-\n0\n0\n' "$rom" "$generation" > "$journal/after"
    mkdir "$journal/release"
    for file in boot manifest.json system.squashfs; do
        cp "$P/kernel-$file" "$journal/release/$file"
    done
    (cd "$journal/release" && sha256sum -c "$P/kernel-checksums")
    cp "$P/kernel-module" "$journal/replacement"
    chmod 644 "$journal/replacement"
    [ "$(k_hash "$journal/replacement")" = "$modhash" ]
    sync
    mv "$journal/release" "$new"
    sync
}

k_select() {
    k_dir "$journal"
    k_dir "$new"
    cmp -s "$journal/before" "$base/state"
    cmp -s "$journal/module" "$proof"
    (cd "$new" && sha256sum -c "$P/kernel-checksums")
    [ "$(k_hash "$journal/replacement")" = "$modhash" ]
    cp "$journal/after" "$journal/select"
    touch "$T/kernel-selecting"
    mv -f "$journal/replacement" "$proof"
    mv -f "$journal/select" "$base/state"
    sync
    cmp -s "$journal/after" "$base/state"
    [ "$(k_hash "$proof")" = "$modhash" ]
}

k_restore() {
    k_dir "$journal"
    cmp -s "$journal/after" "$base/state" || cmp -s "$journal/before" "$base/state"
    cp -p "$journal/module" "$journal/restore-module"
    cp "$journal/before" "$journal/restore-state"
    mv -f "$journal/restore-module" "$proof"
    mv -f "$journal/restore-state" "$base/state"
    sync
    cmp -s "$journal/before" "$base/state"
    cmp -s "$journal/module" "$proof"
}

kernel_phase() (
    set -eu
    set -o pipefail
    echo "F50 Pro kernel: $1"
    . "$P/storage-lib.sh"
    sys=/sys/class/block/$node
    grep -qx PARTNAME=mu300root "$sys/uevent"
    [ "$(mu300_storage_identity "$(mu300_storage_parent "$node")")" = "$cid" ]
    [ "$(cat "$sys/size")" = "$sectors" ]
    [ "$(cat "$sys/start")" = "$start" ]
    [ -z "$(ls -A "$sys/holders")" ]
    [ ! -e /data/mu300linux/part-install.conf ]
    identity=$(cat "$sys/dev")
    for info in /proc/[0-9]*/mountinfo; do
        [ -r "$info" ] || continue
        if awk -v n="$identity" '$3==n {found=1} END {exit !found}' "$info"; then
            echo 'mu300root mounted' >&2
            exit 1
        fi
    done
    disk=$T/kernel-root
    mkdir -p "$disk"
    mode=rw
    if [ "$1" = verify ]; then
        mode=ro,noload
    elif [ "$1" = check ]; then
        mode=ro,noload
        repair=$P/desktop/files/boot/repair
        "$repair/lib/ld-musl-aarch64.so.1" --library-path "$repair/lib:$repair/usr/lib" "$repair/usr/sbin/e2fsck" -fn "/dev/block/$node"
    fi
    mount -t ext4 -o "$mode,nosuid,nodev,noexec" "/dev/block/$node" "$disk"
    trap 'umount "$disk"' EXIT
    base=$disk/f50pro-system
    new=$base/releases/s-$rom
    journal=$base/kernel-$rom
    proof=$disk/openwrt/$module
    case "$1" in
        check) k_check ;;
        stage) k_stage ;;
        select) k_select ;;
        verify)
            cmp -s "$journal/after" "$base/state"
            [ "$(k_hash "$proof")" = "$modhash" ]
            (cd "$new" && sha256sum -c "$P/kernel-checksums")
            ;;
        restore) k_restore ;;
        *) exit 1 ;;
    esac
    umount "$disk"
    trap - EXIT
)
