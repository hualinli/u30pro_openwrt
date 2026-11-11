#!/bin/sh
# Build the patched eUICC client in the registered shared OpenWrt SDK.
set -eu
TOP=$(cd "$(dirname "$0")/.." && pwd)
exec python3 "$TOP/openwrt/build-lpac.py" "${1:?Pass the registered lpac artifact directory}"
