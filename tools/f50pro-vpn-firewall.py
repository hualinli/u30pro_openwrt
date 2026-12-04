"""Configure LAN-to-VPN forwarding and VPN access to F50 Pro management."""

DEVICES = {'tailscale': 'tailscale0', 'easytier': 'tun0'}


def management_defaults(name):
    rule = f'firewall.f50pro_{name}_management'
    return (
        f'{rule}=rule',
        f"{rule}.name='Allow-{name}-management'",
        f"{rule}.src='{name}'",
        f"{rule}.proto='tcp'",
        f"{rule}.dest_port='22 80 443'",
        f"{rule}.target='ACCEPT'",
    )


def defaults(name, device):
    zone = f'firewall.f50pro_{name}'
    forward = f'firewall.f50pro_lan_{name}'
    return (
        f'{zone}=zone',
        f"{zone}.name='{name}'",
        f"{zone}.input='REJECT'",
        f"{zone}.output='ACCEPT'",
        f"{zone}.forward='REJECT'",
        f"{zone}.masq='1'",
        f"{zone}.mtu_fix='1'",
        f"{zone}.device='{device}'",
        f'{forward}=forwarding',
        f"{forward}.family='ipv4'",
        f"{forward}.src='lan'",
        f"{forward}.dest='{name}'",
        *management_defaults(name),
    )


def audit(target):
    config = target('uci -c /target/etc/config show firewall').splitlines()
    for name, device in DEVICES.items():
        zone = f'firewall.f50pro_{name}'
        forward = f'firewall.f50pro_lan_{name}'
        management = f'firewall.f50pro_{name}_management'
        prefixes = tuple(section + separator for section in (zone, forward, management)
                         for separator in ('=', '.'))
        actual = set()
        for line in config:
            key, _, value = line.partition('=')
            if (line.startswith(prefixes) or value.lower() == f"'{name}'"
                    or (key.endswith('.device') and f"'{device}'" in value.split())):
                actual.add(line)
        if actual != set(defaults(name, device)):
            raise ValueError(f'Prepared {name} firewall differs from the VPN defaults; run finish')


def install(target):
    # Masquerade on the VPN interfaces so replies return without advertising the LAN subnet.
    commands = '\n'.join('set ' + line for name, device in DEVICES.items()
                         for line in defaults(name, device))
    target("uci -c /target/etc/config batch <<'F50PRO_FIREWALL'\n" + commands +
           '\ncommit firewall\nF50PRO_FIREWALL\n')
    audit(target)
