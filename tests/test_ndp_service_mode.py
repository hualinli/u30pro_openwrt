"""The relay worker must not rewrite prefixes in server/NAT66 mode."""
from helpers import ShellTest, TOP


class NdpServiceMode(ShellTest):
    def test_only_relay_modes_start_the_prefix_worker(self):
        source=(TOP/'openwrt/overlay/etc/init.d/mu300-ndp').read_text()
        for shell in self.each_shell():
            for mode in ('relay','hybrid','server','disabled'):
                code='''
uci() { printf '%s\\n' "$TEST_RA_MODE"; }
procd_open_instance() { echo worker-start; }
procd_set_param() { :; }
procd_close_instance() { :; }
'''+source+'\nstart_service\n'
                result=self.sh(shell,code,TEST_RA_MODE=mode)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertEqual('worker-start' in result.stdout,mode in ('relay','hybrid'))
