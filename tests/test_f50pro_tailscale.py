"""Exercise the F50 Pro uhttpd patch without changing the host network."""
from pathlib import Path
import runpy
import subprocess
import unittest

TOP = Path(__file__).resolve().parents[1]
api = runpy.run_path(str(TOP/'tools/f50pro-tailscale.py'))
patch = api['lan_https_script']
INIT = """start_instance()
{
	local cfg="$1" https
	config_get https "$cfg" listen_https
	config_get UHTTPD_KEY  "$cfg" key  /etc/uhttpd.key
	printf '%s\\n' $https
}
service_triggers()
{
	procd_add_reload_trigger "uhttpd"
}
"""


class Serve(unittest.TestCase):
    def listeners(self, v4='', v6='', cfg='main', binds='0.0.0.0:443 [::]:443'):
        script = patch(INIT).replace('. /lib/functions/network.sh', ':')
        script += """
config_get() { [ "$1" != https ] || https="$binds"; }
network_get_device() { return 1; }
network_get_ipaddrs() { [ "$2" = lan ] || exit 1; export "$1=$ipv4"; }
network_get_ipaddrs6() { [ "$2" = lan ] || exit 1; export "$1=$ipv6"; }
ipv4=$1 ipv6=$2 binds=$3
start_instance "$4"
"""
        return subprocess.check_output(['sh', '-c', script, 'test', v4, v6, binds, cfg],
                                       text=True).split()

    def test_lan_changes_and_network_startup(self):
        self.assertEqual(self.listeners(), [])
        self.assertEqual(self.listeners('192.168.126.1', 'fd00::1 fd00:1::1'),
                         ['192.168.126.1:443', '[fd00::1]:443', '[fd00:1::1]:443'])
        self.assertEqual(self.listeners('10.1.2.1 10.2.3.1'), ['10.1.2.1:443', '10.2.3.1:443'])
        self.assertEqual(self.listeners(v6='fd00::5'), ['[fd00::5]:443'])

    def test_preserve_explicit_settings_and_other_instances(self):
        custom = '127.0.0.1:443 0.0.0.0:9443 [::1]:443'
        self.assertEqual(self.listeners(binds=custom), custom.split())
        self.assertEqual(self.listeners('10.1.2.1', binds='[::]:443'), [])
        self.assertEqual(self.listeners('10.1.2.1', binds=''), [])
        self.assertEqual(self.listeners(cfg='other'), ['0.0.0.0:443', '[::]:443'])

    def test_wait_for_tentative_ipv6_address_is_bounded(self):
        script = patch(INIT).replace('. /lib/functions/network.sh', ':')
        script += """
network_get_device() { dev=br-lan; }
network_get_ipaddrs() { v4=192.168.126.1; }
network_get_ipaddrs6() { v6=fd00::1; }
ip() {
    [ "$*" = "-o -6 addr show dev br-lan -tentative" ] || exit 1
    if [ "$tries" -ge "$delay" ]; then echo "3: br-lan inet6 fd00::1/64"; fi
}
sleep() { echo waiting; }
delay=$1
f50pro_lan_https '[::]:443'
"""
        for delay in (0, 2, 20):
            out = subprocess.check_output(['sh', '-c', script, 'test', str(delay)], text=True)
            self.assertEqual(out.split(), ['waiting']*min(delay, 6) + ['[fd00::1]:443'])

    def test_repeatable_and_detects_drift(self):
        script = patch(INIT)
        self.assertEqual(patch(script), script)
        self.assertEqual(patch(script.replace(api['LAN_HTTPS'], api['LAN_HTTPS_V1'])), script)
        self.assertEqual(script.count('procd_add_interface_trigger "interface.*" lan /etc/init.d/uhttpd reload'), 1)
        self.assertIn(api['UHTTPD'], api['FILES'])
        for bad in (INIT.replace('listen_https', 'tls'), INIT+INIT,
                    script.replace('ipaddrs6', 'unsupported')):
            with self.assertRaises(ValueError):
                patch(bad)
