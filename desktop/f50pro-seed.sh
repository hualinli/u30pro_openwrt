# Shell helper sourced by android-image.sh on a freshly made ext4 container.
f50pro_seed() {
    local M=$1 R=$2 KERNEL=$3 PWHASH=$4
    local release version kernel_sha image_sha extra sha checksum system gen data vendor relative
    release=$R/f50pro-clean
    {
        IFS= read -r version && IFS= read -r kernel_sha && IFS= read -r image_sha || return 1
        extra=
        if IFS= read -r extra || [ -n "$extra" ]; then
            return 1
        fi
    } < "$release/boot" || return 1
    [ "$version" = "$KERNEL" ] || return 1
    for sha in "$kernel_sha" "$image_sha"; do
        [ "${#sha}" = 64 ] || return 1
        case "$sha" in *[!0-9a-f]*) return 1;; esac
    done
    checksum=$(sha256sum "$release/system.squashfs") || return 1
    [ "${checksum%% *}" = "$image_sha" ] || return 1
    vendor=$R/opt/mu300/vendor/u30pro
    [ -s "$vendor/modem/map.tsv" ] && [ -s "$vendor/modem/modem_cp_info.xml" ] || return 1
    system=$M/f50pro-system
    gen=d-00000000000000000000000000000000
    data=$system/data/$gen
    mkdir -p "$system/releases" "$system/device" "$data/upper" "$data/work" || return 1
    chmod 700 "$data" "$data/work" || return 1
    chmod 755 "$data/upper" || return 1
    # AIC opens firmware under the Wi-Fi daemon's credentials when AP mode starts.
    chmod 755 "$vendor" "$vendor/firmware" "$vendor/firmware/aic8800" || return 1
    mv "$vendor" "$system/device/vendor" || return 1
    mv "$release" "$system/releases/s-$image_sha" || return 1
    # Only explicit installer choices and the stock physical SIM map are
    # eligible for the new data layer. Nothing is read from the old OpenWrt.
    for relative in etc/shadow etc/mu300/hotspot.conf etc/uci-defaults/99-desktop-apn etc/uci-defaults/99-zz-f50pro-card; do
        [ -f "$R/$relative" ] || continue
        [ "$relative" != etc/shadow ] || [ -n "${PWHASH:-}" ] || continue
        # These directories replace the ROM's directories in OverlayFS.
        # System services must be able to traverse them under their own UIDs.
        (umask 022; mkdir -p "$data/upper/${relative%/*}") || return 1
        mv "$R/$relative" "$data/upper/$relative" || return 1
    done
    # The existing Android boot repair reads identity and vermagic directly
    # from ext4. Retain these new proof files without a bootable legacy root.
    rm -f "$R/etc/shadow" "$R/etc/mu300/model" "$R/etc/mu300/platform" "$R/etc/mu300/default-boot" || return 1
    rm -rf "$R/opt" "$R/etc/uci-defaults" || return 1
    printf 'F50PRO_ROOT_V1\ns-%s\n%s\n-\n-\n0\n0\n' "$image_sha" "$gen" > "$system/state"
}
