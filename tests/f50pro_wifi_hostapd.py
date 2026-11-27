#!/usr/bin/env python3
"""Exercise both native AP/STA methods from the actual SDK build source."""
from pathlib import Path
import subprocess
import sys
import tempfile


STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef struct { int type, value; } uc_value_t;
typedef struct { int unused; } uc_vm_t;
enum { UC_OBJECT = 1, HAPD_IFACE_DISABLED, HAPD_IFACE_ENABLED, HAPD_IFACE_DFS, MSG_INFO };
struct hostapd_config {
    unsigned op_class, hw_mode, channel, secondary_channel;
    int ieee80211n, ieee80211ac, ieee80211ax, ieee80211be;
    int enable_edmg, edmg_channel, acs;
};
struct bss_config { int start_disabled; };
struct hostapd_data { int beacon_set_done; struct bss_config *conf; };
struct hostapd_iface {
    struct hostapd_config *conf;
    int num_bss, state, freq;
    struct hostapd_data *bss[2];
};
struct freq_params {
    int sec_channel_offset, ht_enabled, vht_enabled, he_enabled;
    int bandwidth, freq, center_freq1, center_freq2;
};
struct csa_settings { int cs_count; struct freq_params freq_params; };
static struct hostapd_config config = { .channel = 36 };
static struct bss_config first_conf, second_conf;
static struct hostapd_data first = { .conf = &first_conf }, second = { .conf = &second_conf };
static struct hostapd_iface iface = { &config, 2, HAPD_IFACE_ENABLED, 5180, { &first, &second } };
static struct hostapd_iface *current = &iface;
static uc_value_t request = { UC_OBJECT, 0 }, yes = { 0, 1 }, no = { 0, 0 };
static uc_value_t channel = { 0, 36 }, frequency = { 0, 5180 };
static int updates, switches, enable_error;
static struct hostapd_data *switch_failure, *beacon_failure;
static uc_vm_t vm;
static void *uc_fn_thisval(const char *name) { return current; }
static uc_value_t *uc_fn_arg(int index) { return &request; }
static int ucv_type(uc_value_t *v) { return v->type; }
static uc_value_t *ucv_object_get(uc_value_t *v, const char *key, void *unused) {
    if (!strcmp(key, "channel")) return &channel;
    if (!strcmp(key, "frequency")) return &frequency;
    return NULL;
}
static int64_t ucv_int64_get(uc_value_t *v) {
    errno = v ? 0 : EINVAL; return v ? v->value : 0;
}
static uc_value_t *ucv_boolean_new(int value) { return value ? &yes : &no; }
static int hostapd_get_oper_chwidth(struct hostapd_config *c) { return 0; }
static int hostapd_get_oper_centr_freq_seg0_idx(struct hostapd_config *c) { return 0; }
static int hostapd_get_oper_centr_freq_seg1_idx(struct hostapd_config *c) { return 0; }
static void hostapd_set_oper_centr_freq_seg0_idx(struct hostapd_config *c, int v) {}
static void hostapd_set_oper_centr_freq_seg1_idx(struct hostapd_config *c, int v) {}
static void hostapd_set_oper_chwidth(struct hostapd_config *c, int v) {}
static int hostapd_is_dfs_required(struct hostapd_iface *i) { return 0; }
static int hostapd_is_dfs_chan_available(struct hostapd_iface *i) { return 1; }
static void uc_hostapd_disable_iface(struct hostapd_iface *i) { i->state = HAPD_IFACE_DISABLED; }
static int hostapd_hw_get_freq(struct hostapd_data *bss, int ch) { return 5000 + 5 * ch; }
static int hostapd_enable_iface(struct hostapd_iface *i) { return enable_error; }
static int hostapd_set_freq(struct hostapd_data *bss, int mode, int freq, ...) {
    assert(freq == frequency.value);
    return 0;
}
static int ieee802_11_set_beacon(struct hostapd_data *bss) {
    updates++;
    if (bss == beacon_failure) return -1;
    bss->beacon_set_done = 1;
    return 0;
}
static void hostapd_owe_update_trans(struct hostapd_iface *i) {}
static void wpa_printf(int severity, const char *message) {}
static int hostapd_switch_channel(struct hostapd_data *bss, struct csa_settings *csa) {
    assert(bss->beacon_set_done);
    assert(csa->freq_params.bandwidth == 20);
    switches++;
    return bss == switch_failure ? -1 : 0;
}
'''

CASES = r'''
int main(void) {
    assert(uc_hostapd_iface_switch_channel(&vm, 1) == &yes);
    assert(updates == 2 && switches == 0);
    assert(first.beacon_set_done && second.beacon_set_done);

    assert(uc_hostapd_iface_switch_channel(&vm, 1) == &yes);
    assert(updates == 2 && switches == 2);
    second.beacon_set_done = 0;
    assert(uc_hostapd_iface_switch_channel(&vm, 1) == &yes);
    assert(updates == 4 && switches == 2 && second.beacon_set_done);

    second.beacon_set_done = 0;
    beacon_failure = &second;
    assert(uc_hostapd_iface_switch_channel(&vm, 1) == &no);
    assert(!second.beacon_set_done && switches == 2);
    beacon_failure = NULL;
    channel.value = 44;
    frequency.value = 5220;
    assert(uc_hostapd_iface_switch_channel(&vm, 1) == &yes);
    assert(second.beacon_set_done && config.channel == 44 && switches == 2);
    switch_failure = &first; /* the second BSS succeeds and cannot hide this */
    assert(uc_hostapd_iface_switch_channel(&vm, 1) == &no);
    assert(switches == 4);

    request.type = 0;
    assert(uc_hostapd_iface_switch_channel(&vm, 1) == NULL);
    request.type = UC_OBJECT;
    iface.state = HAPD_IFACE_DISABLED;
    second.beacon_set_done = 0;
    enable_error = -1;
    assert(uc_hostapd_iface_switch_channel(&vm, 1) == &no);
    current = NULL;
    assert(uc_hostapd_iface_switch_channel(&vm, 1) == NULL);
    puts("PASS hostapd AP/STA recovery, mixed BSS, live CSA and driver errors");
    return 0;
}
'''


def check(source):
    text = source.read_text()
    begin = text.index('static bool\nuc_hostapd_iface_all_beacons(')
    end = text.index('\nstatic uc_value_t *\nuc_hostapd_bss_rename(', begin)
    with tempfile.TemporaryDirectory(prefix='f50pro-hostapd-test-') as directory:
        source = Path(directory) / 'hostapd.c'
        binary = Path(directory) / 'hostapd-test'
        source.write_text(STUBS + text[begin:end] + CASES)
        subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                        '-Wno-unused-parameter', str(source), '-o', str(binary)], check=True)
        subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    check(Path(sys.argv[1]))
