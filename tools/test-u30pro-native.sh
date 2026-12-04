#!/bin/sh
# Host-only integration checks. All modem bytes go to synthetic PTYs.
set -eu
[ "${U30PRO_BUILD_LOCKED:-}" = 1 ] || { echo 'Use tools/build-release.py run' >&2; exit 2; }
top=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
native=$top/platforms/ums9632/native
testdir=$(mktemp -d "${TMPDIR:?runner supplies owned temporary storage}/u30pro-native.XXXXXX")
trap 'rm -rf -- "$testdir"' EXIT HUP INT TERM
python3 "$top/tools/u30pro-build.py" check --sources-only
python3 "$top/tests/u30pro_port.py"
python3 "$top/tests/u30pro_sdio_clock.py"
python3 "$top/tests/u30pro_sdio_pipeline.py"
python3 "$top/tests/u30pro_sdio_recovery.py"
python3 "$top/tests/u30pro_sipa_flow.py"
python3 "$top/tests/u30pro_sipa_datapath.py"
python3 "$top/tests/u30pro_sipa_buffers.py"
python3 "$top/tests/u30pro_sipa_lifecycle.py"
python3 "$top/tests/test_sipc_mailboxes.py"
python3 -m unittest discover -s "$top/tests" -p test_u30pro_ase.py
python3 "$top/openwrt/tests/f50pro-audio.py"
python3 "$top/tests/test_pdp_ipv6.py"
python3 "$top/tests/test_cell_signal.py"
python3 "$top/tests/u30pro_restart.py"
python3 "$top/openwrt/tests/ra-renew.py"
python3 "$top/openwrt/tests/ttl.py"
python3 -m unittest discover -s "$top/tests" -p test_u30pro_package_state.py
python3 -m unittest discover -s "$top/tests" -p test_u30pro_public_build.py
python3 "$top/tests/u30pro_uninstall_storage.py"
test_busybox=$(python3 -c 'import runpy,sys; print(runpy.run_path(sys.argv[1])["settings"]()[2]["busybox"])' "$top/tools/build-settings.py")
OPENWRT_TEST_BUSYBOX="$test_busybox" python3 -m unittest discover -s "$top/installer/tests" -p test_native_worker.py
python3 "$top/tests/test_usb_link.py"
python3 -m unittest discover -s "$top/tests" -p test_u30pro_nfc.py
python3 -m unittest discover -s "$top/tests" -p test_nfc_dashboard.py
python3 -m unittest discover -s "$top/tests" -p test_v50_sim.py
python3 -m unittest discover -s "$top/tests" -p test_f50pro_cards.py
PYTHONPATH="$top/tests" python3 -m unittest test_sim_radio test_u30_dsds test_data_sim test_dual_radio
python3 -m unittest discover -s "$top/tests" -p test_f50pro_hardware.py
python3 -m unittest discover -s "$top/tests" -p test_product_payload.py

PYTHONPATH="$top/tests" python3 -m unittest test_cellular_mobility
python3 -m unittest discover -s "$top/tests" -p test_f50pro_system.py
python3 -m unittest discover -s "$top/tests" -p test_f50pro_upgrade.py
python3 -m unittest discover -s "$top/tests" -p test_reference_import.py
python3 -m unittest discover -s "$top/tests" -p test_iwinfo_aic_alias.py
if command -v node >/dev/null 2>&1; then
    node "$top/openwrt/tests/dashboard-ttl.js"
else
    echo 'TTL JavaScript test requires Node.js; run node openwrt/tests/dashboard-ttl.js on the host.'
fi

python3 -m unittest discover -s "$top/tests" -p test_wifi_config_preserve.py
python3 -m unittest discover -s "$top/tests" -p test_wifi_patch_layout.py
python3 -m unittest discover -s "$top/tests" -p test_shell_thermal_logging.py
python3 "$top/openwrt/tests/call-notify.py"
python3 "$top/openwrt/tests/euicc-build.py"
python3 "$top/openwrt/tests/flow-offload-settings.py"
test_root=$(python3 -c 'import runpy,sys; p=runpy.run_path(sys.argv[1]);print(p["ROOT"])' "$top/tools/u30pro-package.py")
UNISOC_WIFI_TEST_IMAGE="${FLOW_TEST_IMAGE:-u30pro-rootfs:25.12.5}" UNISOC_WIFI_TEST_WIRELESS="$test_root/www/luci-static/resources/view/network/wireless.js" python3 "$top/openwrt/tests/wifi-widths.py"
