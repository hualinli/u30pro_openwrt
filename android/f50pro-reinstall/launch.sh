#!/system/bin/sh
set -eu
umask 077
ROOT=${1:?需要已校验的安装目录}
shift
BB=$ROOT/payload/busybox
PY=$ROOT/android/runtime
mkdir "$PY"
"$BB" tar -xzf "$ROOT/android/python.tar.gz" -C "$PY"
exec env -i HOME="$ROOT" PATH=/system/bin PYTHONHOME="$PY" PYTHONDONTWRITEBYTECODE=1 \
    "$PY/lib/ld-musl-aarch64.so.1" --library-path "$PY/lib" "$PY/bin/python3" \
    "$ROOT/android/install.py" "$ROOT" "$@"
