#!/usr/bin/env python3
"""Compile actual SDIO recovery/tuning functions against offline fault fixtures."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
TOP=Path(__file__).resolve().parents[1]
BASE=TOP/'platforms/ums9632/native/kernel/ums9632/overlay/drivers'
HOST=BASE/'mmc/host/sdhci-sprd.c'
AIC=BASE/'unisoc_platform/aic8800/aic8800_fdrv'


def function(text,name):
    m=re.search(r'^(?:static )?(?:(?:int|bool|void|u32) |char \*)'+name+r'\([^;]*?\)\s*\{',text,re.M)
    if not m: raise AssertionError(name)
    end=m.end();depth=1
    while depth: depth+=(text[end]=='{')-(text[end]=='}');end+=1
    return text[m.start():end]


@unittest.skipUnless(os.name=='posix','native kernel fault fixtures require POSIX')
class Recovery(unittest.TestCase):
    def compile_run(self,code):
        with tempfile.TemporaryDirectory(prefix='pro-sdio-recovery-') as temp:
            folder=Path(temp);src=folder/'test.c';out=folder/'test';src.write_text(code)
            result=subprocess.run(['clang','-std=gnu11','-g','-O1','-pthread','-Wall','-Wextra','-Werror',
                '-Wno-unused-parameter','-Wno-unused-variable','-Wno-unused-function','-Wno-sign-compare',
                '-fsanitize=address,undefined','-fno-omit-frame-pointer',str(src),'-o',str(out)],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            result=subprocess.run([str(out)],capture_output=True,text=True,timeout=15)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_d80x2_wake_requires_firmware_ack(self):
        wake = function((AIC/'aicwf_sdio.c').read_text(), 'aicwf_sdio_wakeup')
        fixture = (TOP/'tests/fixtures/aic_sdio_wakeup.c').read_text()
        self.compile_run(fixture.replace('/* PRODUCTION_WAKEUP */', wake))

    def test_actual_tuning_complete_scan_rollback_temperature_and_lifecycle(self):
        source=HOST.read_text()
        state=source[source.index('#define SDIO_T_NONE'):source.index('struct sdhci_sprd_host {')]
        names=['sdhci_sprd_drain_cmd19_end','sdhci_sprd_sdio_temperatures','sdhci_sprd_sdio_tune_work','sdhci_sprd_sdio_activity',
               'sdhci_sprd_sdio_tune_init','sdhci_sprd_sdio_tune_pause','sdhci_sprd_sdio_tune_resume',
               'sdhci_sprd_sdio_try','sdhci_sprd_sdio_execute_tuning']
        self.compile_run((TOP/'tests/fixtures/sdio_tuning.c').read_text().replace('/* PRODUCTION_STATE */',state)
                         .replace('/* PRODUCTION_FUNCTIONS */','\n'.join(function(source,n) for n in names)))

    def test_credit_retries_and_actual_send_never_replay_partial_fifo(self):
        header=re.sub(r'^#include <linux/[^>]+>\n','',(AIC/'aicwf_sdio_recovery.h').read_text(),flags=re.M)
        source=(AIC/'aicwf_sdio.c').read_text()
        self.compile_run((TOP/'tests/fixtures/aic_sdio_recovery.c').read_text().replace('/* PRODUCTION_HEADER */',header)
                         .replace('/* PRODUCTION_SEND */',function(source,'aicwf_sdio_send_pkt')))

    def test_production_power_and_remove_wiring(self):
        source=HOST.read_text()
        for n in ['sdhci_sprd_remove','sdhci_sprd_runtime_suspend']:
            f=function(source,n)
            self.assertLess(f.index('sdhci_sprd_sdio_tune_pause'),f.index('clk_disable_unprepare'))
        self.assertLess(function(source,'sdhci_sprd_remove').index('sdhci_sprd_sdio_tune_pause'),
                        function(source,'sdhci_sprd_remove').index('sdhci_remove_host'))
        self.assertIn('cancel_work_sync',function(source,'sdhci_sprd_sdio_tune_pause'))
        work=function(source,'sdhci_sprd_sdio_tune_work')
        self.assertNotIn('schedule_',work);self.assertNotIn('delayed_work',source)
        self.assertNotIn('sdio_inject',source)
        self.assertLess(work.index('sdhci_sprd_sdio_temperatures'),work.index('mutex_lock'))
        self.assertNotIn('thermal_zone_get_temp',function(source,'sdhci_sprd_sdio_execute_tuning'))
        probe=function(source,'sdhci_sprd_probe')
        self.assertLess(probe.index('sdhci_sprd_sdio_tune_init'),probe.index('__sdhci_add_host'))
        self.assertIn('sdhci_sprd_sdio_tune_pause(host, true)',source[source.index('err_cleanup_host:'):])

    def test_d80x2_optional_rf_cache_and_bounded_confirmation(self):
        tx = (AIC / 'rwnx_msg_tx.c').read_text()
        rx = function((AIC / 'rwnx_cmds.c').read_text(), 'cmd_mgr_msgind')
        wire = (AIC / 'lmac_msg.h').read_text()
        types = wire[wire.index('#define DRIVER_GET_WIFI_CALRES_MAGIC_NUM'):
                     wire.index('struct mm_get_mac_addr_req')]
        copy = rx[rx.index('if (cmd->cfm_bounds)'):rx.index('if (RWNX_CMD_WAIT_COMPLETE')]
        reply = """
            struct { struct rwnx_cfm_bounds *cfm_bounds; void *e2a_msg; } command = {bounds, cfm}, *cmd = &command;
            struct { u16 param_len; unsigned char param[768]; } response = {.param_len = reply_size}, *msg = &response;
            memset(msg->param, 0x55, sizeof(msg->param));
        """
        fixture = (TOP / 'tests/fixtures/aic_rf_calibration.c').read_text()
        self.compile_run(fixture.replace('/* WIRE_TYPES */', types)
                         .replace('/* PRODUCTION_COPY */', reply + copy)
                         .replace('/* DRIVER */', function(tx, 'rwnx_read_rf_cache') + '\n' +
                                  function(tx, 'rwnx_send_rf_calib_req') + '\n' +
                                  function((AIC / 'aic_vendor.c').read_text(), 'aicwf_vendor_get_rf_calib')))

    def test_log_priority_and_userconfig_override(self):
        driver = (AIC / 'rwnx_platform.c').read_text()
        load = function(driver, 'rwnx_load_firmware')
        probe = load[load.index('if(!strcmp(name,custom_fw))'):
                     load.index('    size = i_size_read(file_inode(fp));')]
        paths = '\n'.join(line for line in driver.splitlines()
                          if re.match(r'#define (custom_fw|custom_path) ', line))
        header = (AIC.parent / 'aicwf_log.h').read_text().replace('#include <linux/printk.h>\n', '')
        fixture = (TOP / 'tests/fixtures/aic_logging.c').read_text()
        for log_header in (AIC / 'aicwf_debug.h', AIC.parent / 'aic8800_bsp/aic_bsp_driver.h'):
            mask = next(line for line in log_header.read_text().splitlines()
                        if line.startswith('#define AICWF_LOG_MASK '))
            self.compile_run(fixture.replace('/* LOG_HEADER */', header + '\n' + mask)
                             .replace('/* PATHS */', paths)
                             .replace('/* PRODUCTION_PROBE */', probe))

    def test_power_timer_quiesces_before_deliberate_bus_hold_or_stop(self):
        source = (AIC / 'aicwf_sdio.c').read_text()
        signature = 'static void aicwf_sdio_bus_pwrctl(struct timer_list *t)\n'
        callback = source.split(signature + '#endif\n', 1)[1]
        callback = signature + callback[:callback.index('\n}\n') + 2]
        routines = '\n'.join(function(source, name) for name in (
            'aicwf_sdio_pwrctl_timer', 'aicwf_sdio_pwr_stctl',
            'aicwf_sdio_bus_quiesce', 'aicwf_sdio_bus_hold'))
        fixture = (TOP / 'tests/fixtures/aic_power_timer.c').read_text()
        self.compile_run(fixture.replace('/* PRODUCTION_CALLBACK */', callback)
                         .replace('/* PRODUCTION_ROUTINES */', routines))

        init = source[source.index('void *aicwf_sdio_bus_init('):source.index('uint8_t crc8')]
        self.assertLess(init.index('timer_setup(&sdiodev->timer'), init.index('aicwf_rx_init'))
        self.assertLess(init.index('sema_init(&sdiodev->pwrctl_wakeup_sema'), init.index('aicwf_rx_init'))
        main = (AIC / 'rwnx_main.c').read_text()
        for name in ('rwnx_cfg80211_init', 'rwnx_close'):
            start = main.index(f'int {name}(')
            path = main[start:main.index('\n}', start)]
            self.assertLess(path.index('aicwf_sdio_bus_hold('),
                            path.index('aicbsp_set_subsys(AIC_WIFI, AIC_PWR_OFF)'))
        release = function(source, 'aicwf_sdio_release')
        self.assertLess(release.index('aicwf_sdio_bus_quiesce('), release.index('sdio_claim_host('))
        bus_stop = function(source, 'aicwf_sdio_bus_stop')
        self.assertLess(bus_stop.index('aicwf_sdio_bus_quiesce('), bus_stop.index('aicwf_txpipe_cancel('))

    def test_card_setup_and_fifo_errors_preserve_non_replay_semantics(self):
        for path in [AIC/'aicwf_sdio.c',AIC.parent/'aic8800_bsp/aicsdio.c']:
            text=path.read_text();start=text.index('int aicwf_sdiov3_func_init(')
            text=text[start:text.index('\n}',start)]
            self.assertGreater(text.index('mmc_retune_needed(host)'),text.rindex('aicwf_sdio_writeb('))
        text=(AIC/'aicwf_sdio.c').read_text()
        self.assertEqual(text.count('aicwf_sdio_fifo_error(sdiodev->func, ret)'),3)
        self.assertEqual(text.count('sdio_writesb(sdiodev->func, sdiodev->sdio_reg.wr_fifo_addr, buf, count)'),1)
        self.assertIn('regaddr == sdiodev->sdio_reg.flow_ctrl_reg',text)
        self.assertNotIn('sdio_retune_crc_disable(func)',text)

    def test_regulatory_updates_survive_only_intentional_power_hold(self):
        source = (AIC / 'rwnx_main.c').read_text()
        reinit = function(source, 'rwnx_cfg80211_reinit')
        power_up = function(source, 'rwnx_open')
        channel_config = 'rwnx_send_me_chan_config_req(rwnx_hw, rwnx_reg_country(rwnx_hw));'
        self.assertLess(reinit.index('rwnx_send_reset'), reinit.index(channel_config))
        self.assertLess(power_up.index('do_fdrv_sdio_recovery()'),
                        power_up.index('rwnx_cfg80211_reinit(rwnx_hw)'))
        self.assertLess(power_up.index('rwnx_cfg80211_reinit(rwnx_hw)'),
                        power_up.index('rwnx_send_start(rwnx_hw)'))
        fixture = (TOP / 'tests/fixtures/aic_regulatory.c').read_text()
        self.compile_run(fixture.replace('/* PRODUCTION_NOTIFIER */',
                                         function(source, 'rwnx_reg_notifier'))
                         .replace('/* PRODUCTION_COUNTRY */', function(source, 'rwnx_reg_country'))
                         .replace('/* PRODUCTION_REPLAY */', channel_config))

    def test_d80_irq_sees_ready_bus_at_host_release(self):
        bsp = (AIC.parent / 'aic8800_bsp/aicsdio.c').read_text()
        fixture = r'''
#include <assert.h>
#include <stddef.h>
#define BUS_HOLD_ST 1
#define BUS_UP_ST 2
#define sdio_err(...) ((void)0)
struct sdio_func { int held, irq_handler; };
struct aicwf_bus { int state; };
struct aic_sdio_dev {
    struct sdio_func *func;
    struct aicwf_bus *bus_if;
    struct { unsigned intr_config_reg; } sdio_reg;
};
static struct aicwf_bus bus;
static int fail, delivered, powered = 1, releases;
static void aic_pwrkey_ctrl(int on) { assert(!on && powered); powered = 0; }
static void aicwf_sdio_hal_irqhandler(struct sdio_func *func) {
    assert(!func->held && bus.state == BUS_UP_ST);
    delivered++;
}
static void sdio_claim_host(struct sdio_func *func) { assert(!func->held++); }
static int sdio_claim_irq(struct sdio_func *func, void (*irq)(struct sdio_func *)) {
    assert(func->held && irq == aicwf_sdio_hal_irqhandler);
    if (fail == 1) return -1;
    func->irq_handler = 1;
    return 0;
}
static void sdio_f0_writeb(struct sdio_func *func, int val, int reg, int *err) {
    assert(func->held && func->irq_handler && val == 7 && reg == 4);
    *err = fail == 2 ? -2 : 0;
}
static void sdio_writeb(struct sdio_func *func, int val, unsigned reg, int *err) {
    assert(func->held && func->irq_handler && val == 7 && reg == 16);
    *err = fail == 3 ? -3 : 0;
}
static int sdio_release_irq(struct sdio_func *func) {
    assert(powered && func->held && func->irq_handler);
    func->irq_handler = 0;
    releases++;
    return 0;
}
static void sdio_release_host(struct sdio_func *func) {
    assert(func->held-- == 1);
    if (func->irq_handler) aicwf_sdio_hal_irqhandler(func);
}
/* PRODUCTION */
int main(void) {
    for (fail = 3; fail >= 0; fail--) {
        struct sdio_func func = {0};
        struct aic_sdio_dev sdio = { .func = &func, .bus_if = &bus, .sdio_reg = {16} };
        bus.state = BUS_HOLD_ST;
        assert(aicwf_sdio_start_d80_irq(&sdio) == -fail);
        assert(!func.held && func.irq_handler == !fail && delivered == !fail);
        assert(bus.state == (fail ? BUS_HOLD_ST : BUS_UP_ST));
    }
    struct sdio_func func = { .irq_handler = 1 };
    aicbsp_zte_power_off(&func);
    assert(!func.held && !func.irq_handler && !powered && releases == 3);
    powered = 1;
    aicbsp_zte_power_off(&func);
    assert(!powered && releases == 3);
    powered = 1;
    aicbsp_zte_power_off(NULL);
    assert(!powered && releases == 3);
}
'''
        self.compile_run(fixture.replace('/* PRODUCTION */', '\n'.join(
            function(bsp, name) for name in ('aicwf_sdio_start_d80_irq', 'aicbsp_zte_power_off'))))

    def test_zte_cmd5_restores_clock_before_releasing_retune_hold(self):
        bsp = (AIC.parent / 'aic8800_bsp/aicsdio.c').read_text()
        fixture = r'''
#include <assert.h>
#include <errno.h>
typedef unsigned int u32;
struct mmc_host;
struct mmc_ios { unsigned int clock; };
struct mmc_host_ops { void (*set_ios)(struct mmc_host *, struct mmc_ios *); };
struct mmc_host { struct mmc_ios ios; const struct mmc_host_ops *ops; unsigned int hold; };
static unsigned int clock_updates, original;
static int failure, waited;
static void usleep_range(unsigned int min, unsigned int max) {
    assert(min == 1000 && max == 1250 && clock_updates == 1);
    waited++;
}
static void set_ios(struct mmc_host *host, struct mmc_ios *ios) {
    assert(host->hold == 1);
    assert(ios == &host->ios);
    assert(ios->clock == (clock_updates++ ? original : 400000));
}
static void mmc_retune_hold_now(struct mmc_host *host) { assert(!host->hold++); }
static void mmc_retune_release(struct mmc_host *host) {
    assert(host->ios.clock == original && host->hold-- == 1);
}
static int mmc_send_io_op_cond(struct mmc_host *host, u32 arg, u32 *ocr) {
    assert(!arg && host->ios.clock == 400000);
    assert(host->hold == (original > 400000));
    assert(waited == (original > 400000));
    *ocr = 0x20ffff00;
    return failure;
}
/* PRODUCTION */
int main(void) {
    static const struct mmc_host_ops ops = { .set_ios = set_ios };
    struct mmc_host host = { .ops = &ops };
    u32 ocr;
    for (int i = 0; i < 3; i++) {
        original = i < 2 ? 204800000 : 400000;
        host.ios.clock = original;
        clock_updates = 0;
        waited = 0;
        failure = i == 1 ? -ETIMEDOUT : 0;
        assert(aicbsp_zte_query_ocr(&host, &ocr) == failure);
        assert(ocr == 0x20ffff00 && host.ios.clock == original && !host.hold);
        assert(clock_updates == (original == 400000 ? 0 : 2));
    }
}
'''
        self.compile_run(fixture.replace('/* PRODUCTION */', function(bsp, 'aicbsp_zte_query_ocr')))

if __name__=='__main__': unittest.main(verbosity=2)
