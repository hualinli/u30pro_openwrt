#!/usr/bin/env python3
"""Backport AP/STA and cipher capability handling to the pinned Wi-Fi sources."""

def replace(path, old, new):
    text = path.read_text(encoding='utf-8')
    if new in text:
        return
    if text.count(old) != 1:
        raise ValueError('Unexpected hostapd source: ' + str(path) + ': ' + old[:65])
    path.write_text(text.replace(old, new, 1), encoding='utf-8')


def insert_import(path, anchor, declaration):
    # Composed patches share prepared sources. Keep each owned import once.
    text = path.read_text(encoding='utf-8').replace(declaration+'\n', '')
    if text.count(anchor) != 1:
        raise ValueError('Unexpected import anchor: '+str(path))
    path.write_text(text.replace(anchor, anchor+declaration+'\n', 1), encoding='utf-8')


def patch_apsta_ap(path):
    insert_import(path, "import * as fs from 'fs';\n",
                  "import { phy_supports_ap_sta_mcc } from '/usr/share/hostap/common.uc';")
    replace(path, '\tconfig.start_disabled = data.ap_start_disabled;\n',
            '\tconfig.start_disabled = data.ap_start_disabled && !phy_supports_ap_sta_mcc(data.phy);\n')


def patch_apsta_supplicant(path):
    insert_import(path, "import * as fs from 'fs';\n",
                  "import { phy_supports_ap_sta_mcc } from '/usr/share/hostap/common.uc';")
    replace(path, '\tband = wiphy_band(phy, band);\n\tif (!band)\n',
            '\tif (!phy)\n\t\treturn;\n\n'
            '\tlet bands = phy.wiphy_bands;\n'
            '\tif (band != null) {\n'
            '\t\tlet selected = wiphy_band(phy, band);\n'
            '\t\tif (!selected)\n\t\t\treturn;\n'
            '\t\tbands = [selected];\n\t}\n\tif (!bands)\n')
    replace(path, '\tfor (let chan in band.freqs)\n'
            '\t\tif (!chan.disabled && freq_in_range(ranges, chan.freq))\n'
            '\t\t\tpush(freqs, chan.freq);\n',
            '\tfor (let _, candidate in bands)\n'
            '\t\tfor (let chan in candidate?.freqs ?? [])\n'
            '\t\t\tif (!chan.disabled && freq_in_range(ranges, chan.freq))\n'
            '\t\t\t\tpush(freqs, chan.freq);\n')
    replace(path, '\t\tdata.config.scan_list = wiphy_frequencies(data.phy, data.config.band, data.config.radio);\n',
            '\t\tdata.config.scan_list = wiphy_frequencies(data.phy,\n'
            '\t\t\tinterface.config.mode == "sta" && phy_supports_ap_sta_mcc(data.phy) ? null : data.config.band,\n'
            '\t\t\tdata.config.radio);\n')


def patch_common(path):
    replace(path, 'function wdev_set_radio_mask(name, mask)\n',
            '''// Keep independent AP/STA channels only when one advertised combination
// permits both roles and at least two channels. No channel or country override.
function phy_supports_ap_sta_mcc(phy)
{
\tphy = split(phy, ".")[0]; // hostapd may append a radio index.
\tlet phy_index = readfile(`/sys/class/ieee80211/${phy}/index`);
\tif (phy_index == null)
\t\treturn false;
\tlet caps = nl80211.request(nl80211.const.NL80211_CMD_GET_WIPHY, 0, { wiphy: int(phy_index) });
\tfor (let combo in caps?.interface_combinations ?? []) {
\t\tif ((combo.maxnum ?? 0) < 2 || (combo.num_channels ?? 0) < 2)
\t\t\tcontinue;
\t\tlet ap = false, sta = false;
\t\tfor (let limit in combo.limits ?? []) {
\t\t\tif (limit.max < 1 || (limit.types?.ap && limit.types?.managed && limit.max < 2))
\t\t\t\tcontinue;
\t\t\tap = ap || !!limit.types?.ap;
\t\t\tsta = sta || !!limit.types?.managed;
\t\t}
\t\tif (ap && sta)
\t\t\treturn true;
\t}
\treturn false;
}

function wdev_set_radio_mask(name, mask)
''')
    replace(path, 'phy_is_fullmac, phy_open',
            'phy_is_fullmac, phy_supports_ap_sta_mcc, phy_open')

def patch_hostapd(path):
    replace(path, 'phy_is_fullmac, phy_open,',
            'phy_is_fullmac, phy_supports_ap_sta_mcc, phy_open,')
    replace(path,
            'function iface_add(phy, config, phy_status)\n{\n',
            '''function iface_add(phy, config, phy_status)
{
\t// A multi-channel radio need not start its AP disabled or follow the STA.
\tif (phy_supports_ap_sta_mcc(phy))
\t\tphy_status = null;
''')
    replace(path,
            '\t\t\tif (!req.args.up) {\n\t\t\t\tiface.stop();\n',
            '''\t\t\t// MCC keeps the configured AP running while the STA scans, fails,
\t\t\t// reconnects or changes channel. Regulatory checks remain in each role.
\t\t\tif (phy_supports_ap_sta_mcc(phy))
\t\t\t\treturn 0;

\t\t\tif (!req.args.up) {
\t\t\t\tiface.stop();
''')


def patch_cipher_capabilities(root):
    # HE/EHT modes alone do not establish GCMP-256 support. Keep explicitly
    # selected ciphers and derive automatic options from the existing wiphy dump.
    replace(root / 'hostapd.uc',
            '\tphy_features.ftm_responder = device_extended_features(phy.extended_features, NL80211_EXT_FEATURE_ENABLE_FTM_RESPONDER);\n',
            '\tphy_features.cipher_suites = phy.cipher_suites ?? [];\n'
            '\tphy_features.ftm_responder = device_extended_features(phy.extended_features, NL80211_EXT_FEATURE_ENABLE_FTM_RESPONDER);\n')
    replace(root / 'ap.uc',
            '\tiface.parse_encryption(config, data.config);\n',
            '\tiface.parse_encryption(config, data.config, phy_features.cipher_suites);\n')
    replace(root / 'iface.uc',
            'export function parse_encryption(config, dev_config) {',
            'export function parse_encryption(config, dev_config, cipher_suites) {')
    replace(root / 'iface.uc',
            "\tif (wildcard(dev_config?.htmode, 'EHT*') || wildcard(dev_config?.htmode, 'HE*'))\n",
            "\tif ((wildcard(dev_config?.htmode, 'EHT*') || wildcard(dev_config?.htmode, 'HE*')) &&\n"
            '\t    index(cipher_suites ?? [], 0x000fac09) >= 0)\n')


def patch_wifi(recipe):
    patch_common(recipe / 'files/usr/share/hostap/common.uc')
    ucode = recipe / 'files-ucode/usr/share/ucode/wifi'
    patch_cipher_capabilities(ucode)
    patch_apsta_ap(ucode / 'ap.uc')
    patch_apsta_supplicant(ucode / 'supplicant.uc')
