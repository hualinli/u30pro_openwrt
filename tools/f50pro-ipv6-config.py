#!/usr/bin/env python3
"""One-shot native UCI defaults; shared by image first boot and live setup."""

COMMANDS = r'''
. /lib/functions.sh
config_load firewall || exit 1
f50_ipv6_zone=
f50_ipv6_find_zone() {
    local name
    config_get name "$1" name
    [ "$name" != wan ] || f50_ipv6_zone=$1
}
config_foreach f50_ipv6_find_zone zone
[ -n "$f50_ipv6_zone" ] || exit 1
uci batch <<'F50_IPV6_UCI' || exit 1
set network.wwan6=interface
set network.wwan6.proto='dhcpv6'
set network.wwan6.device='@wwan'
set network.wwan6.reqaddress='try'
set network.wwan6.reqprefix='no'
set network.wwan6.delegate='0'
set network.wwan6.sourcefilter='0'
set network.wwan6.fakeroutes='0'
set network.wwan6.metric='40'
set network.lan.ip6assign='64'
set dhcp.lan.ra='server'
set dhcp.lan.dhcpv6='server'
set dhcp.lan.ndp='disabled'
set dhcp.lan.ra_default='1'
set dhcp.lan.ra_slaac='1'
set dhcp.wan.master='0'
set dhcp.wan.ra='disabled'
set dhcp.wan.dhcpv6='disabled'
set dhcp.wan.ndp='disabled'
F50_IPV6_UCI
uci -q delete dhcp.lan.ra_flags || true
uci add_list dhcp.lan.ra_flags='other-config' || exit 1
uci -q del_list "firewall.$f50_ipv6_zone.network=wwan6" || true
uci add_list "firewall.$f50_ipv6_zone.network=wwan6" || exit 1
uci set "firewall.$f50_ipv6_zone.masq6=1" || exit 1
uci commit network || exit 1
uci commit dhcp || exit 1
uci commit firewall || exit 1
'''

if __name__ == '__main__':
    print(COMMANDS)
