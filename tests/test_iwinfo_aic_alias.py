"""Compile and exercise the actual patch's alias resolver with synthetic netdevs."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

TOP=Path(__file__).resolve().parents[1]


class Alias(unittest.TestCase):
    @unittest.skipUnless(shutil.which('cc'),'C compiler required')
    def test_alias_prefers_associated_client_and_explicit_ap_remains_ap(self):
        patch=(TOP/'openwrt/patches/iwinfo-aic-station.patch').read_text()
        additions='\n'.join(line[1:] for line in patch.splitlines() if line.startswith('+') and not line.startswith('+++'))
        start=additions.index('static const char *nl80211_aic_ifname(const char *ifname)\n{')
        end=additions.index('\nstatic int nl80211_is_aic_station',start)
        resolver=additions[start:end]
        harness=r'''
#include <stdio.h>
#include <string.h>
#include <dirent.h>
#include <limits.h>
#include <net/if.h>
#include <assert.h>
struct nl80211_ssid_bssid { int unused; };
static int connected=1, aic=1, phy=0, index_=0;
static const char *names[]={"ap0","sta0","other"};
static int nl80211_phy_idx_from_phy(const char *name) { return !strcmp(name,"phy0") ? 0 : -1; }
static int nl80211_phy_idx_from_uci(const char *name) { return !strcmp(name,"radio0") ? 0 : -1; }
static int nl80211_is_aic_netdev(const char *name) { return aic && !strcmp(name,"sta0"); }
static int nl80211_aic_peer(const char *name, void *sb) { return !strcmp(name,"sta0") && connected ? 0 : -1; }
static int nl80211_readint(const char *path) { return strstr(path,"/sta0/") ? phy : 0; }
static DIR *fake_opendir(const char *path) { index_=0; return (DIR *)1; }
static struct dirent *fake_readdir(DIR *dir) {
    static struct dirent entry;
    if (index_==3) return NULL;
    strcpy(entry.d_name,names[index_++]); return &entry;
}
static int fake_closedir(DIR *dir) { return 0; }
#define opendir fake_opendir
#define readdir fake_readdir
#define closedir fake_closedir
'''
        checks=r'''
int main(void) {
    assert(!strcmp(nl80211_aic_ifname("phy0"),"sta0"));
    assert(!strcmp(nl80211_aic_ifname("radio0"),"sta0"));
    assert(!strcmp(nl80211_aic_ifname("sta0"),"sta0"));
    assert(nl80211_aic_ifname("ap0")==NULL);
    connected=0; assert(nl80211_aic_ifname("phy0")==NULL);
    assert(!strcmp(nl80211_aic_ifname("sta0"),"sta0"));
    connected=1; phy=1; assert(nl80211_aic_ifname("radio0")==NULL);
    phy=0; aic=0; assert(nl80211_aic_ifname("phy0")==NULL);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as d:
            source=Path(d)/'test.c';source.write_text(harness+resolver+checks)
            subprocess.run(['cc','-Wall','-Werror',str(source),'-o',str(Path(d)/'test')],check=True,capture_output=True)
            subprocess.run([str(Path(d)/'test')],check=True)

    @unittest.skipUnless(shutil.which('cc'),'C compiler required')
    def test_bssid_resolution_survives_a_disappearing_alias(self):
        patch=(TOP/'openwrt/patches/iwinfo-aic-station.patch').read_text()
        additions='\n'.join(line[1:] for line in patch.splitlines() if line.startswith('+') and not line.startswith('+++'))
        start=additions.index('const char *station = nl80211_aic_ifname(ifname);\n\tif (station)')
        end=additions.index('\n\t}',start)+len('\n\t}')
        branch=additions[start:end]
        harness=r'''
#include <assert.h>
#include <stddef.h>
struct nl80211_ssid_bssid { int present; };
static int calls, available=1, connected=1;
static const char *nl80211_aic_ifname(const char *name) {
    (void)name;
    /* A second lookup loses the interface after the first successful one. */
    return available && ++calls == 1 ? "sta0" : NULL;
}
static int nl80211_aic_peer(const char *name, struct nl80211_ssid_bssid *sb) {
    assert(name != NULL); sb->present=connected; return connected ? 0 : -1;
}
static int get_bssid(const char *ifname) {
    struct nl80211_ssid_bssid sb = {0};
'''
        checks=r'''
    return 7; /* standard driver/AP path */
found:
    return 0;
}
int main(void) {
    calls=0; assert(get_bssid("phy0")==0); assert(calls==1);
    calls=0; connected=0; assert(get_bssid("phy0")==-1); assert(calls==1);
    calls=0; available=0; assert(get_bssid("phy0")==7);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as d:
            source=Path(d)/'test.c';source.write_text(harness+branch+checks)
            subprocess.run(['cc','-Wall','-Werror',str(source),'-o',str(Path(d)/'test')],check=True,capture_output=True)
            subprocess.run([str(Path(d)/'test')],check=True)


if __name__=='__main__':unittest.main()
