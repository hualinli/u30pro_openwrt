# Sourced by the native initramfs after mounting the ext4 container.
# No eval, partition writes, mount probing, or implicit legacy fallback.
f50_id() { [ "${#1}" = 66 ] && [ "${1#s-}" != "$1" ] && case ${1#s-} in *[!0-9a-f]*) false;; *) true;; esac; }
f50_data() { [ "${#1}" = 34 ] && [ "${1#d-}" != "$1" ] && case ${1#d-} in *[!0-9a-f]*) false;; *) true;; esac; }
f50_pair() { { f50_id "$1" && f50_data "$2"; } || [ "$1:$2" = legacy:legacy ] || [ "$1:$2" = -:- ]; }
f50_save() {
    printf 'F50PRO_ROOT_V1\n%s\n%s\n%s\n%s\n%s\n%s\n' "$f50_current" "$f50_generation" "$f50_previous" "$f50_olddata" "$f50_pending" "$f50_tries" > "$f50_base/state.new" || return 1
    sync && mv "$f50_base/state.new" "$f50_base/state" && sync
}
f50_load() {
    [ ! -L "$f50_base/state" ] && [ "$(wc -l < "$f50_base/state")" = 7 ] || return 1
    {
        read -r f50_tag; read -r f50_current; read -r f50_generation
        read -r f50_previous; read -r f50_olddata; read -r f50_pending; read -r f50_tries
    } < "$f50_base/state"
    [ "$f50_tag" = F50PRO_ROOT_V1 ] &&
        f50_pair "$f50_current" "$f50_generation" && [ "$f50_current" != - ] &&
        f50_pair "$f50_previous" "$f50_olddata" || return 1
    case $f50_pending:$f50_tries in [01]:[012]) ;; *) return 1;; esac
}
f50_previous() {
    [ "$f50_previous" != - ] || return 1
    f50_current=$f50_previous; f50_generation=$f50_olddata
    f50_previous=-; f50_olddata=-; f50_pending=0; f50_tries=0
    f50_save
}
f50_mount_once() {
    local release kernel kernel_sha image_sha
    release=$f50_base/releases/$f50_current
    [ ! -L "$release" ] && [ ! -L "$release/system.squashfs" ] && [ ! -L "$release/boot" ] || return 1
    [ "$(wc -l < "$release/boot")" = 3 ] || return 1
    { read -r kernel; read -r kernel_sha; read -r image_sha; } < "$release/boot"
    [ "$kernel" = "$(uname -r)" ] && [ "$kernel_sha" = "$(cat /etc/f50pro-kernel-sha256)" ] || return 1
    [ "$f50_current" = "s-$image_sha" ] &&
        [ "$(sha256sum "$release/system.squashfs" | cut -d ' ' -f1)" = "$image_sha" ] || return 1
    local data=$f50_base/data/$f50_generation
    for path in "$f50_base/data" "$data" "$data/upper" "$data/work"; do
        [ -d "$path" ] && [ ! -L "$path" ] || return 1
    done
    mkdir -p /f50pro-rom
    mount -t squashfs -o loop,ro "$release/system.squashfs" /f50pro-rom || return 1
    if [ "$(cat /f50pro-rom/etc/mu300/model)" != f50pro ] ||
       [ "$(cat /f50pro-rom/etc/f50pro-system-layout)" != F50PRO_ROOT_V1 ] ||
       ! mount -t overlay overlay -o "lowerdir=/f50pro-rom,upperdir=$data/upper,workdir=$data/work" /newroot; then
        umount /f50pro-rom; return 1
    fi
    if [ ! -x /newroot/sbin/init ] || [ "$(cat /newroot/etc/mu300/model)" != f50pro ]; then
        umount /newroot; umount /f50pro-rom; return 1
    fi
    # ROM/data remain visible for standard OpenWrt tooling. Per-device firmware
    # is outside resettable layers, mounted read-only above the merged root.
    mkdir -p /newroot/rom /newroot/overlay /newroot/opt/mu300/vendor/u30pro
    mount --move /f50pro-rom /newroot/rom || return 1
    mount --bind "$data" /newroot/overlay || return 1
    mount --bind "$f50_base/device/vendor" /newroot/opt/mu300/vendor/u30pro || return 1
    mount -o remount,bind,ro /newroot/opt/mu300/vendor/u30pro || return 1
    mkdir -p /run/f50pro-system
    printf '%s\n%s\n' "$f50_current" "$f50_generation" > /run/f50pro-system/active
    touch /run/f50pro-system/mounted
}
f50_mount() {
    if f50_mount_once; then return 0; fi
    # A failed mount handoff must be dismantled before mounting the old root.
    umount /newroot/opt/mu300/vendor/u30pro 2>/dev/null || :
    umount /newroot/overlay 2>/dev/null || :
    umount /newroot/rom 2>/dev/null || :
    umount /newroot 2>/dev/null || :
    umount /f50pro-rom 2>/dev/null || :
    return 1
}
f50_reset() {
    # Executed OFFLINE before any overlay is mounted. All user generations are
    # retired, including old-version settings; ROMs and factory firmware stay.
    [ ! -L "$f50_base/reset" ] && [ "$(cat "$f50_base/reset")" = "$f50_current" ] || return 1
    local data=$f50_base/data gen=d-00000000000000000000000000000000
    [ ! -L "$data" ] && [ ! -e "$f50_base/reset-data" ] || return 1
    # A durable journal makes interruption after either rename restartable.
    printf '%s\n' "$f50_current" > "$f50_base/reset-in-progress"; sync
    mv "$data" "$f50_base/reset-data" && mkdir -m 700 "$data" || return 1
    mkdir -p "$data/$gen/upper" "$data/$gen/work" || return 1
    chmod 700 "$data/$gen" "$data/$gen/work"
    chmod 755 "$data/$gen/upper"
    f50_generation=$gen; f50_olddata=-; f50_previous=-; f50_pending=0; f50_tries=0
    f50_save || return 1
    rm -f "$f50_base/reset" "$f50_base/reset-in-progress"; sync
    # Fixed, validated, unmounted directory owned by this layout only.
    rm -rf "$f50_base/reset-data"
}
f50_root_start() {
    f50_base=/disk/f50pro-system
    mkdir -p /run/mu300
    echo 1 > /run/mu300/f50pro-root-abi
    [ ! -L "$f50_base" ] || return 1
    if [ ! -e "$f50_base/state" ]; then
        mount --bind /disk/openwrt /newroot
        return $?
    fi
    for path in "$f50_base/releases" "$f50_base/device" "$f50_base/device/vendor"; do
        [ -d "$path" ] && [ ! -L "$path" ] || return 1
    done
    f50_load || return 1
    if [ -d "$f50_base/reset-data" ] && [ ! -e "$f50_base/reset-in-progress" ]; then
        [ ! -L "$f50_base/reset-data" ] || return 1
        rm -rf "$f50_base/reset-data"
    fi
    # Never guess after an interrupted reset: finish the same empty generation.
    if [ -e "$f50_base/reset-in-progress" ]; then
        [ ! -L "$f50_base/reset-in-progress" ] && [ ! -L "$f50_base/data" ] && [ ! -L "$f50_base/reset-data" ] || return 1
        [ "$(cat "$f50_base/reset-in-progress")" = "$f50_current" ] || return 1
        [ -d "$f50_base/reset-data" ] || mv "$f50_base/data" "$f50_base/reset-data" || return 1
        mkdir -p "$f50_base/data/d-00000000000000000000000000000000/upper" "$f50_base/data/d-00000000000000000000000000000000/work"
        chmod 700 "$f50_base/data/d-00000000000000000000000000000000" "$f50_base/data/d-00000000000000000000000000000000/work"
        chmod 755 "$f50_base/data/d-00000000000000000000000000000000/upper"
        f50_generation=d-00000000000000000000000000000000
        f50_previous=-; f50_olddata=-; f50_pending=0; f50_tries=0
        f50_save || return 1
        rm -f "$f50_base/reset" "$f50_base/reset-in-progress"; sync
        rm -rf "$f50_base/reset-data"
    fi
    [ ! -e "$f50_base/reset" ] || f50_reset || return 1
    if [ "$f50_pending" = 1 ]; then
        if [ "$f50_tries" = 2 ]; then f50_previous || return 1
        else f50_tries=$((f50_tries + 1)); f50_save || return 1; fi
    fi
    if [ "$f50_current" = legacy ]; then
        [ -x /disk/openwrt/sbin/init ] && mount --bind /disk/openwrt /newroot || return 1
        f50_pending=0; f50_tries=0; f50_save
        return $?
    fi
    if ! f50_mount; then
        # Only a verified old selection is a fallback. Invalid state never
        # searches random roots or overwrites boot/GPT/NV.
        f50_previous || return 1
        if [ "$f50_current" = legacy ]; then mount --bind /disk/openwrt /newroot
        else f50_mount; fi
    fi
}
