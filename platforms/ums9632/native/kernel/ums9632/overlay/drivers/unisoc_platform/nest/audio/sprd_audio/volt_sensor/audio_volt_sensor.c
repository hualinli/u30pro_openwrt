// SPDX-License-Identifier: GPL-2.0-only
/*
 * Unisoc audio voltage sensor driver
 *
 * Copyright (C) 2024 Unisoc, Inc.
 */

#include <linux/clk.h>
#include <linux/delay.h>
#include <linux/mfd/syscon.h>
#include <linux/module.h>
#include <linux/of_platform.h>
#include <linux/platform_device.h>
#include <linux/pm_domain.h>
#include <linux/pm_runtime.h>
#include <linux/regmap.h>
#include <linux/regulator/consumer.h>

#include "audio-misc.h"
#include "audio_volt_sensor.h"
#include "audio-sipc.h"

#define AUDIO_SYS_MIN_VOLT	510000
#define AUDIO_SYS_MAX_VOLT	890000
#define TEST_TYPE_AUTO		0
#define TEST_TYPE_MANUAL	1
#define VOLT_SENSOR_ON		1
#define VOLT_SENSOR_OFF		0

#ifdef pr_fmt
#undef pr_fmt
#endif
#define pr_fmt(fmt) "[Audio:volt-snr]: " fmt

static int sensor_regmap_update_bits(struct regmap *map,
	uint32_t reg, uint32_t mask, uint32_t val)
{
	uint32_t tmp, orig;
	int ret;

	ret = regmap_read(map, reg, &orig);
	if (ret != 0)
		return ret;

	tmp = orig & ~mask;
	tmp |= val & mask;

	if (tmp != orig)
		ret = regmap_write(map, reg, tmp);

	return ret;
}

static void sensor_write(struct audio_volt_sensor_dev *sd,
	uint32_t reg, uint32_t val)
{
	pr_debug("%s: reg = 0x%x, val = 0x%x\n", __func__, reg, val);
	writel_relaxed(val, (void *__iomem)(reg + sd->volt_sensor_regs));
}

static uint32_t sensor_read(struct audio_volt_sensor_dev *sd, uint32_t reg)
{
	uint32_t val = readl_relaxed((void *__iomem)(reg + sd->volt_sensor_regs));

	pr_debug("%s: reg = 0x%x, val = 0x%x\n", __func__, reg, val);
	return val;
}

static void sensor_update_bits(struct audio_volt_sensor_dev *sd,
	uint32_t reg, uint32_t mask, uint32_t val)
{
	uint32_t tmp, orig;

	orig = sensor_read(sd, reg);

	tmp = orig & ~mask;
	tmp |= val & mask;

	if (tmp != orig)
		sensor_write(sd, reg, tmp);
}

static int change_audio_sys_volt(struct audio_volt_sensor_dev *sd, uint32_t vdd)
{
	struct regulator *regulator = sd->vddmm;
	int uV_step;
	uint32_t vdd_uV, min_uV, max_uV, actual_vdd;
	int ret;

	vdd_uV = vdd;
	min_uV = sd->sensor.min_volt;
	max_uV = sd->sensor.max_volt;

	ret = regulator_is_supported_voltage(regulator, min_uV, max_uV);
	if (ret <= 0) {
		pr_err("%s: Voltage range is not supported by the regulator\n", __func__);
		return ret;
	}

	uV_step = regulator_get_linear_step(regulator);
	ret = regulator_set_voltage(regulator, vdd_uV - uV_step/2, vdd_uV + uV_step/2);
	if (ret) {
		pr_err("%s: Failed to set voltage for the regulator ret = %d\n", __func__, ret);
		return ret;
	}
	usleep_range(50, 100);

	actual_vdd = regulator_get_voltage(regulator);
	pr_info("%s: target_vdd = %uuV, uV_step = %uuV, actual_vdd = %uuV\n", __func__,
		vdd_uV, uV_step, actual_vdd);

	ret = regulator_enable(regulator);
	if (ret) {
		pr_err("%s: Failed to enable the regulator\n", __func__);
		return ret;
	}
	usleep_range(50, 100);

	regulator_disable(regulator);

	return actual_vdd;
}

static int save_audio_context(struct audio_volt_sensor_dev *sd)
{
	struct regulator *regulator = sd->vddmm;
	int val;

	/* audio dvfs en */
	regmap_read(sd->audcp_aon, sd->audcp_dvfs_en_reg, &val);
	sd->pre_status.audcp_dvfs_en = (val & sd->audcp_dvfs_en_mask);
	pr_info("%s: dvfs en = 0x%x\n", __func__, sd->pre_status.audcp_dvfs_en);

	/* audio dvfs sel */
	regmap_read(sd->audcp_aon, sd->audcp_dvfs_sel_reg, &val);
	sd->pre_status.audcp_dvfs_sel = (val & sd->audcp_dvfs_sel_mask);
	pr_info("%s: dvfs sel = 0x%x\n", __func__, sd->pre_status.audcp_dvfs_sel);

	/* audio dsp core sel */
	regmap_read(sd->audcp_aon, sd->audcp_dsp_core_sel_reg, &val);
	sd->pre_status.dsp_core_sel = (val & sd->audcp_dsp_core_sel_mask);
	pr_info("%s: dsp core sel = 0x%x\n", __func__, sd->pre_status.dsp_core_sel);

	/* audio sys vdd  */
	sd->pre_status.audio_sys_vdd = regulator_get_voltage(regulator);
	pr_info("%s: audio sys vdd = %uuV\n", __func__, sd->pre_status.audio_sys_vdd);

	return 0;
}

static int restore_audio_context(struct audio_volt_sensor_dev *sd)
{
	int val;

	/* audio sys vdd */
	pr_info("%s: restore audio sys vdd to %uuV\n", __func__, sd->pre_status.audio_sys_vdd);
	change_audio_sys_volt(sd, sd->pre_status.audio_sys_vdd);

	/* audio dsp core sel */
	regmap_read(sd->audcp_aon, sd->audcp_dsp_core_sel_reg, &val);
	pr_info("%s: dsp core sel = 0x%x, restore to 0x%x\n",
		__func__, val & sd->audcp_dsp_core_sel_mask, sd->pre_status.dsp_core_sel);
	sensor_regmap_update_bits(sd->audcp_aon, sd->audcp_dsp_core_sel_reg,
		sd->audcp_dsp_core_sel_mask, sd->pre_status.dsp_core_sel);

	/* audio dvfs sel */
	regmap_read(sd->audcp_aon, sd->audcp_dvfs_sel_reg, &val);
	pr_info("%s: dvfs sel = 0x%x, restore to 0x%x\n",
		__func__, val & sd->audcp_dvfs_sel_mask, sd->pre_status.audcp_dvfs_sel);
	sensor_regmap_update_bits(sd->audcp_aon, sd->audcp_dvfs_sel_reg,
		sd->audcp_dvfs_sel_mask, sd->pre_status.audcp_dvfs_sel);

	/* audio dvfs en */
	regmap_read(sd->audcp_aon, sd->audcp_dvfs_en_reg, &val);
	pr_info("%s: dvfs en = 0x%x, restore to 0x%x\n",
		__func__, (val & sd->audcp_dvfs_en_mask), sd->pre_status.audcp_dvfs_en);
	sensor_regmap_update_bits(sd->audcp_aon, sd->audcp_dvfs_en_reg,
		sd->audcp_dvfs_en_mask, sd->pre_status.audcp_dvfs_en);

	return 0;
}

static int audio_volt_sensor_enable(struct audio_volt_sensor_dev *sd)
{
	int ret;

	/* 1.powerup audio sys */
	ret = pm_runtime_get_sync(sd->dev);
	if (ret < 0) {
		pr_err("%s: wake up audio dsp failed, ret = %d\n", __func__, ret);
		return ret;
	}

	/* 2.do not allow dsp enter WAIT mode */
	ret = aud_ipc_ch_open(AMSG_CH_MISC_CTRL);
	if (ret == 0 || ret == -1) {
		aud_send_cmd_no_param(AMSG_CH_MISC_CTRL, MISC_CMD_VOLT_SENSOR,
			VOLT_SENSOR_ON, 0, 0, 0, 2000);
	}

	mutex_lock(&sd->mutex_lock);

	/* 3.save audio sys status */
	save_audio_context(sd);

	/* 4.close audio dvfs */
	sensor_regmap_update_bits(sd->audcp_aon, sd->audcp_dvfs_en_reg,
		sd->audcp_dvfs_en_mask, !sd->audcp_dvfs_en_mask);

	/* 5.enable VOLT_SNR_EB, REG_AUD_CP_AUD_CP_GLB_RF_MODULE_EB_STS: bit[16]=1'b1 */
	sensor_regmap_update_bits(sd->audcp_glb, sd->volt_sensor_eb_reg,
		sd->volt_sensor_eb_mask, sd->volt_sensor_eb_mask);

	/* 6.disable AUTO_GATE_EN, REG_AUD_CP_AUD_CP_GLB_RF_MODULE_CLK_AUTO_GATE_EN: bit[8]=1'b0 */
	sensor_regmap_update_bits(sd->audcp_glb, sd->volt_sensor_auto_gate_reg,
		sd->volt_sensor_auto_gate_mask, !sd->volt_sensor_auto_gate_mask);

	mdelay(10);
	/* 7.enable SNR_APB_EN, REG_VOLT_SNR_APB_EN：bit[0]=1'b1 */
	sensor_update_bits(sd, REG_SENSOR_APB_RF_APB_EN,
		BIT_SENSOR_APB_RF_SENSOR_CLK_EN, BIT_SENSOR_APB_RF_SENSOR_CLK_EN);

	/* 8.audio dsp core sel */
	sensor_regmap_update_bits(sd->audcp_aon, sd->audcp_dsp_core_sel_reg,
		sd->audcp_dsp_core_sel_mask, sd->sensor.dsp_core_sel);

	mutex_unlock(&sd->mutex_lock);

	return 0;
}

static int audio_volt_sensor_disable(struct audio_volt_sensor_dev *sd)
{
	int ret;

	mutex_lock(&sd->mutex_lock);

	/* 1.disable SNR_APB_EN, REG_VOLT_SNR_APB_EN：bit[0]=1'b0 */
	sensor_update_bits(sd, REG_SENSOR_APB_RF_APB_EN,
		BIT_SENSOR_APB_RF_SENSOR_CLK_EN, !BIT_SENSOR_APB_RF_SENSOR_CLK_EN);

	/* 2.enable AUTO_GATE_EN, REG_AUD_CP_AUD_CP_GLB_RF_MODULE_CLK_AUTO_GATE_EN: bit[8]=1'b1 */
	sensor_regmap_update_bits(sd->audcp_glb, sd->volt_sensor_auto_gate_reg,
		sd->volt_sensor_auto_gate_mask, sd->volt_sensor_auto_gate_mask);

	/* 3.dsiable VOLT_SNR_EB, REG_AUD_CP_AUD_CP_GLB_RF_MODULE_EB_STS: bit[16]=1'b0 */
	sensor_regmap_update_bits(sd->audcp_glb, sd->volt_sensor_eb_reg,
		sd->volt_sensor_eb_mask, !sd->volt_sensor_eb_mask);

	/* 4.restore audio sys status */
	restore_audio_context(sd);

	mutex_unlock(&sd->mutex_lock);

	/* 5.allow dsp enter WAIT mode */
	ret = aud_ipc_ch_open(AMSG_CH_MISC_CTRL);
	if (ret == 0 || ret == -1) {
		aud_send_cmd_no_param(AMSG_CH_MISC_CTRL, MISC_CMD_VOLT_SENSOR,
			VOLT_SENSOR_OFF, 0, 0, 0, 2000);
	}

	/* 6.poweroff audio sys */
	pm_runtime_mark_last_busy(sd->dev);
	pm_runtime_put_autosuspend(sd->dev);

	return 0;
}

static int audio_volt_sensor_init(struct audio_volt_sensor_dev *sd,
		uint32_t vdd, uint32_t test_type)
{
	uint32_t val, mask;
	uint32_t snr_cnt = 0;
	uint32_t dp_a, dp_b, ckc_a, ckc_b, ckl_a, ckl_b;
	uint32_t cfail;

	mutex_lock(&sd->mutex_lock);

	while (snr_cnt < 6) {
		pr_debug("%s: sensor[%d] init start\n", __func__, snr_cnt);
		/* 1.reset SNR, REG_VOLT_SNR_RST_CFG */
		mask = BIT_SENSOR_APB_RF_SENSOR_RST | BIT_SENSOR_APB_RF_SENSOR_CTRL_RSTN;
		val = BIT_SENSOR_APB_RF_SENSOR_RST | !BIT_SENSOR_APB_RF_SENSOR_CTRL_RSTN;
		sensor_update_bits(sd, REG_SENSOR_APB_RF_RST_CFG, mask, val);
		pr_debug("%s: 1.set reg RF_RST_CFG(0x%x): val = 0x%x, mask = 0x%x\n", __func__,
			REG_SENSOR_APB_RF_RST_CFG, val, mask);
		udelay(10);

		/* 2.select snr, REG_VOLT_SNR_RO_SEL_CFG */
		mask = BIT_SENSOR_APB_RF_BLOCK_SEL(0xFF) | BIT_SENSOR_APB_RF_SENSOR_SEL(0x7);
		val = BIT_SENSOR_APB_RF_BLOCK_SEL(0x0) | BIT_SENSOR_APB_RF_SENSOR_SEL(snr_cnt);
		sensor_update_bits(sd, REG_SENSOR_APB_RF_RO_SEL_CFG, mask, val);
		pr_debug("%s: 2.set reg RO_SEL_CFG(0x%x): val = 0x%x, mask = 0x%x\n", __func__,
			REG_SENSOR_APB_RF_RO_SEL_CFG, val, mask);

		/* 3.release reset SNR, REG_VOLT_SNR_RST_CFG */
		mask = BIT_SENSOR_APB_RF_SENSOR_RST | BIT_SENSOR_APB_RF_SENSOR_CTRL_RSTN;
		val = (!BIT_SENSOR_APB_RF_SENSOR_RST) | BIT_SENSOR_APB_RF_SENSOR_CTRL_RSTN;
		sensor_update_bits(sd, REG_SENSOR_APB_RF_RST_CFG, mask, val);
		pr_debug("%s: 3.set reg RF_RST_CFG(0x%x): val = 0x%x, mask = 0x%x\n", __func__,
			REG_SENSOR_APB_RF_RST_CFG, val, mask);
		udelay(10);

		/* 4.enable SNR_APB_EN, REG_VOLT_SNR_APB_EN bit[0]=1'b1  */
		mask = BIT_SENSOR_APB_RF_SENSOR_CLK_EN;
		val = BIT_SENSOR_APB_RF_SENSOR_CLK_EN;
		sensor_update_bits(sd, REG_SENSOR_APB_RF_APB_EN, mask, val);
		pr_debug("%s: 4.set reg APB_EN(0x%x): val = 0x%x, mask = 0x%x\n", __func__,
			REG_SENSOR_APB_RF_APB_EN, val, mask);

		/* 5.config ro_en, REG_VOLT_SNR_WORK_MODE_CFG */
		mask = BIT_SENSOR_APB_RF_WORK_MODE_CFG(0xFFF);
		if (sd->sensor.volt_direction || (test_type == TEST_TYPE_MANUAL))
			val = BIT_SENSOR_APB_RF_WORK_MODE_CFG(0x222);
		else if ((!sd->sensor.volt_direction) && (sd->sensor.init_volt > 600000))
			val = BIT_SENSOR_APB_RF_WORK_MODE_CFG(0x111);
		else
			val = BIT_SENSOR_APB_RF_WORK_MODE_CFG(0x000);
		sensor_update_bits(sd, REG_SENSOR_APB_RF_WORK_MODE_CFG, mask, val);
		pr_debug("%s: 5.set reg WORK_MODE_CFG(0x%x): val = 0x%x, mask = 0x%x\n", __func__,
			REG_SENSOR_APB_RF_WORK_MODE_CFG, val, mask);

		/* 6.config D/L/C, REG_VOLT_SNR_A_B_PATH_DELAY */
		mask = BIT_SENSOR_APB_RF_AUTO_CFG_SEL | BIT_SENSOR_APB_RF_PATH_DELAY_CFG(0x3FFFF);
		if (sd->sensor.volt_direction || (test_type == TEST_TYPE_MANUAL)) {
			dp_a = 7; ckc_a = 0; ckl_a = 7;
			dp_b = 7; ckc_b = 0; ckl_b = 7;
		} else {
			dp_a = 0; ckc_a = 7; ckl_a = 0;
			dp_b = 0; ckc_b = 7; ckl_b = 0;
		}
		val &= !mask;
		val |= (ckl_b << 0 | ckl_a << 3 | ckc_b << 6 |
			ckc_a << 9 | dp_b << 12 | dp_a << 15);
		val |= BIT_SENSOR_APB_RF_AUTO_CFG_SEL;
		sensor_update_bits(sd, REG_SENSOR_APB_RF_A_B_PATH_DELAY, mask, val);
		pr_debug("%s: 6.set reg A_B_PATH_DELAY(0x%x): val = 0x%x, mask = 0x%x\n", __func__,
			REG_SENSOR_APB_RF_A_B_PATH_DELAY, val, mask);

		/* 7.reset SNR, REG_VOLT_SNR_RST_CFG */
		mask = BIT_SENSOR_APB_RF_SENSOR_RST | BIT_SENSOR_APB_RF_SENSOR_CTRL_RSTN;
		val = BIT_SENSOR_APB_RF_SENSOR_RST | !BIT_SENSOR_APB_RF_SENSOR_CTRL_RSTN;
		sensor_update_bits(sd, REG_SENSOR_APB_RF_RST_CFG, mask, val);
		pr_debug("%s: 7.set reg RF_RST_CFG(0x%x): val = 0x%x, mask = 0x%x\n", __func__,
			REG_SENSOR_APB_RF_RST_CFG, val, mask);
		udelay(10);

		/* 8.read REG_VOLT_SNR_WARN_MODE_CFAIL0 */
		val = sensor_read(sd, REG_SENSOR_APB_RF_WARN_MODE_CFAIL0);
		pr_debug("%s: 8.WARN_MODE_CFAIL0 = %x\n", __func__, val);
		cfail = val & (BIT(snr_cnt) >> snr_cnt);
		if (cfail) {
			pr_err("%s: snr(%d) cfail = 1!\n", __func__, snr_cnt);
			break;
		}

		/* 9.print result */
		pr_info("%s: INT VOL = %uuv, BLOCK = %d, SNR = %d, RO_EN = 0x%x, B_D=%d/L=%d/C=%d, A_D=%d/L=%d/C=%d, CFAIL=0x%x\n",
		__func__, vdd, 0, snr_cnt, sensor_read(sd, REG_SENSOR_APB_RF_WORK_MODE_CFG),
		dp_b, ckl_b, ckc_b, dp_a, ckl_a, ckc_a, cfail);
		pr_debug("%s: sensor[%d] init finished\n", __func__, snr_cnt);

		snr_cnt++;
	}
	mutex_unlock(&sd->mutex_lock);

	return cfail;
}

static void __single_sensor_loop(struct audio_volt_sensor_dev *sd,
		uint32_t snr_cnt, uint32_t vdd, uint32_t ro_en)
{
	uint32_t val, mask;
	uint32_t dp_a, dp_b, ckc_a, ckc_b, ckl_a, ckl_b;
	uint32_t cfail;

	pr_info("%s: sensor[%d] loop start\n", __func__, snr_cnt);
	for (dp_a = 0; dp_a < 8; dp_a++) {
		for (ckc_a = 0; ckc_a < 8; ckc_a++) {
			for (ckl_a = 0; ckl_a < 8; ckl_a++) {
				/* 1.select snr, REG_VOLT_SNR_RO_SEL_CFG */
				mask = BIT_SENSOR_APB_RF_BLOCK_SEL(0xFF) |
					BIT_SENSOR_APB_RF_SENSOR_SEL(0x7);
				val = BIT_SENSOR_APB_RF_BLOCK_SEL(0x0) |
					BIT_SENSOR_APB_RF_SENSOR_SEL(snr_cnt);
				sensor_update_bits(sd, REG_SENSOR_APB_RF_RO_SEL_CFG, mask, val);
				pr_debug("%s: 1.set RO_SEL_CFG(0x%x): val = 0x%x, mask = 0x%x\n",
					__func__, REG_SENSOR_APB_RF_RO_SEL_CFG, val, mask);

				/* 2.reset SNR, REG_VOLT_SNR_RST_CFG */
				mask = BIT_SENSOR_APB_RF_SENSOR_RST |
					BIT_SENSOR_APB_RF_SENSOR_CTRL_RSTN;
				val = BIT_SENSOR_APB_RF_SENSOR_RST |
					!BIT_SENSOR_APB_RF_SENSOR_CTRL_RSTN;
				sensor_update_bits(sd, REG_SENSOR_APB_RF_RST_CFG, mask, val);
				pr_debug("%s: 2.set reg RST_CFG(0x%x): val = 0x%x, mask = 0x%x\n",
					__func__, REG_SENSOR_APB_RF_RST_CFG, val, mask);
				udelay(5);

				/* 3.config D/L/C, REG_VOLT_SNR_A_B_PATH_DELAY */
				mask = BIT_SENSOR_APB_RF_AUTO_CFG_SEL |
					BIT_SENSOR_APB_RF_PATH_DELAY_CFG(0x3FFFF);
				val = sensor_read(sd, REG_SENSOR_APB_RF_A_B_PATH_DELAY);
				if (sd->sensor.volt_direction) {
					dp_b = 7; ckc_b = 0; ckl_b = 7;
				} else {
					dp_b = 0; ckc_b = 7; ckl_b = 0;
				}
				val &= !mask;
				val |= (ckl_b << 0 | ckl_a << 3 | ckc_b << 6 |
					ckc_a << 9 | dp_b << 12 | dp_a << 15);
				val |= BIT_SENSOR_APB_RF_AUTO_CFG_SEL;
				sensor_update_bits(sd, REG_SENSOR_APB_RF_A_B_PATH_DELAY, mask, val);
				pr_debug("%s: 3.set reg PATH_DELAY(0x%x): val = 0x%x, mask = 0x%x\n",
					__func__, REG_SENSOR_APB_RF_A_B_PATH_DELAY, val, mask);

				/* 4.release reset SNR, REG_VOLT_SNR_RST_CFG */
				mask = BIT_SENSOR_APB_RF_SENSOR_RST |
					BIT_SENSOR_APB_RF_SENSOR_CTRL_RSTN;
				val = (!BIT_SENSOR_APB_RF_SENSOR_RST) |
					BIT_SENSOR_APB_RF_SENSOR_CTRL_RSTN;
				sensor_update_bits(sd, REG_SENSOR_APB_RF_RST_CFG, mask, val);
				pr_debug("%s: 4.set reg RST_CFG(0x%x): val = 0x%x, mask = 0x%x\n",
					__func__, REG_SENSOR_APB_RF_RST_CFG, val, mask);
				udelay(10);

				/* 5.read REG_VOLT_SNR_WARN_MODE_CFAIL0 */
				val = sensor_read(sd, REG_SENSOR_APB_RF_WARN_MODE_CFAIL0);
				pr_debug("%s: 5.WARN_MODE_CFAIL0 = %x\n", __func__, val);
				cfail = val & (BIT(snr_cnt) >> snr_cnt);

				pr_info("%s: CUR VOL = %uuv, BLOCK = %d, SNR = %d, RO_EN = 0x%x, B_D=%d/L=%d/C=%d, A_D=%d/L=%d/C=%d, CFAIL=0x%x\n",
				__func__, vdd, 0, snr_cnt, ro_en, dp_b, ckl_b,
				ckc_b, dp_a, ckl_a, ckc_a, cfail);

				/* 6.reset SNR, REG_VOLT_SNR_RST_CFG */
				mask = BIT_SENSOR_APB_RF_SENSOR_RST |
					BIT_SENSOR_APB_RF_SENSOR_CTRL_RSTN;
				val = BIT_SENSOR_APB_RF_SENSOR_RST |
				!BIT_SENSOR_APB_RF_SENSOR_CTRL_RSTN;
				sensor_update_bits(sd, REG_SENSOR_APB_RF_RST_CFG, mask, val);
				pr_debug("%s: 6.set reg RST_CFG(0x%x): val = 0x%x, mask = 0x%x\n",
					__func__, REG_SENSOR_APB_RF_RST_CFG, val, mask);
				udelay(5);
			}
		}
	}
	pr_info("%s: sensor[%d] loop finished\n", __func__, snr_cnt);
}

static int audio_volt_sensor_loop(struct audio_volt_sensor_dev *sd, uint32_t vdd)
{
	uint32_t val, mask;
	uint32_t snr_cnt = 0;
	uint32_t ro_en;

	mutex_lock(&sd->mutex_lock);
	ro_en = sensor_read(sd, REG_SENSOR_APB_RF_WORK_MODE_CFG);

	while (snr_cnt < 6) {
		/* single sensor loop */
		__single_sensor_loop(sd, snr_cnt, vdd, ro_en);

		/* init A_B_PATH_DELAY after a single loop finished */
		mask = BIT_SENSOR_APB_RF_PATH_DELAY_CFG(0x3FFFF);
		if (sd->sensor.volt_direction)
			val = BIT_SENSOR_APB_RF_PATH_DELAY_CFG(0x3F03F);
		else
			val = BIT_SENSOR_APB_RF_PATH_DELAY_CFG(0xFC0);
		sensor_update_bits(sd, REG_SENSOR_APB_RF_A_B_PATH_DELAY, mask, val);
		pr_info("%s: set reg A_B_PATH_DELAY(0x%x): val = 0x%x, mask = 0x%x\n", __func__,
			REG_SENSOR_APB_RF_A_B_PATH_DELAY, val, mask);

		snr_cnt++;
	}
	mutex_unlock(&sd->mutex_lock);

	return 0;
}

static int audio_volt_sensor_auto_test(struct audio_volt_sensor_dev *sd)
{
	uint32_t vdd_test = 0;
	uint32_t actual_vdd_test = 0;
	int ret;

	vdd_test = sd->sensor.init_volt;
	audio_volt_sensor_enable(sd);

	if (sd->sensor.volt_direction) {
		while (vdd_test <= sd->sensor.max_volt) {
			ret = change_audio_sys_volt(sd, vdd_test);
			if (ret < 0) {
				pr_err("%s: change audio sys volt failed!\n", __func__);
				break;
			}
			actual_vdd_test = (uint32_t)ret;

			ret = audio_volt_sensor_init(sd, actual_vdd_test, TEST_TYPE_AUTO);
			if (ret) {
				pr_err("%s: audio_volt_sensor_init failed!\n", __func__);
				break;
			}
			audio_volt_sensor_loop(sd, actual_vdd_test);
			vdd_test += sd->sensor.volt_step;
		}
	} else {
		while (vdd_test >= sd->sensor.min_volt) {
			ret = change_audio_sys_volt(sd, vdd_test);
			if (ret < 0) {
				pr_err("%s: change audio sys volt failed!\n", __func__);
				break;
			}
			actual_vdd_test = (uint32_t)ret;

			ret = audio_volt_sensor_init(sd, actual_vdd_test, TEST_TYPE_AUTO);
			if (ret) {
				pr_err("%s: audio_volt_sensor_init failed!\n", __func__);
				break;
			}
			audio_volt_sensor_loop(sd, actual_vdd_test);
			vdd_test -= sd->sensor.volt_step;
		}
	}

	audio_volt_sensor_disable(sd);

	return 0;
}

static int audio_volt_sensor_manual_test(struct audio_volt_sensor_dev *sd)
{
	struct audio_volt_sensor *sensor = &sd->sensor;
	uint32_t val, mask;
	uint32_t dp_a, dp_b, ckc_a, ckc_b, ckl_a, ckl_b;
	uint32_t dp_ro_en, ckc_ro_en, ckl_ro_en;
	uint32_t vdd_test;
	uint32_t snr_cnt;
	int ret;

	dp_a = sensor->params.dp_a;
	dp_b = sensor->params.dp_b;
	ckc_a = sensor->params.ckc_a;
	ckc_b = sensor->params.ckc_b;
	ckl_a = sensor->params.ckl_a;
	ckl_b = sensor->params.ckl_b;
	dp_ro_en = sensor->params.dp_ro_en;
	ckc_ro_en = sensor->params.ckc_ro_en;
	ckl_ro_en = sensor->params.ckl_ro_en;
	vdd_test = sensor->init_volt;
	snr_cnt = sensor->snr_sel;

	audio_volt_sensor_enable(sd);
	change_audio_sys_volt(sd, vdd_test);

	ret = audio_volt_sensor_init(sd, vdd_test, TEST_TYPE_MANUAL);
	if (ret) {
		pr_err("%s: audio_volt_sensor_init failed!\n", __func__);
		return ret;
	}

	pr_info("%s: sensor[%d] manula test start\n", __func__, snr_cnt);
	/* 1.select snr, REG_VOLT_SNR_RO_SEL_CFG */
	mask = BIT_SENSOR_APB_RF_BLOCK_SEL(0xFF) |
		BIT_SENSOR_APB_RF_SENSOR_SEL(0x7);
	val = BIT_SENSOR_APB_RF_BLOCK_SEL(0x0) |
		BIT_SENSOR_APB_RF_SENSOR_SEL(snr_cnt);
	sensor_update_bits(sd, REG_SENSOR_APB_RF_RO_SEL_CFG, mask, val);
	pr_info("%s: 1.set reg RO_SEL_CFG(0x%x): val = 0x%x, mask = 0x%x\n", __func__,
		REG_SENSOR_APB_RF_RO_SEL_CFG, val, mask);

	/* 2.reset SNR, REG_VOLT_SNR_RST_CFG */
	mask = BIT_SENSOR_APB_RF_SENSOR_RST |
		BIT_SENSOR_APB_RF_SENSOR_CTRL_RSTN;
	val = BIT_SENSOR_APB_RF_SENSOR_RST |
		!BIT_SENSOR_APB_RF_SENSOR_CTRL_RSTN;
	sensor_update_bits(sd, REG_SENSOR_APB_RF_RST_CFG, mask, val);
	pr_info("%s: 2.set reg RST_CFG(0x%x): val = 0x%x, mask = 0x%x\n", __func__,
		REG_SENSOR_APB_RF_RST_CFG, val, mask);
	udelay(10);

	/* 3.config ro_en, REG_VOLT_SNR_WORK_MODE_CFG */
	mask = BIT_SENSOR_APB_RF_WORK_MODE_CFG(0xFFF);
	val &= !mask;
	val |= (ckl_ro_en << 0 | ckc_ro_en << 4 | dp_ro_en << 8);
	sensor_update_bits(sd, REG_SENSOR_APB_RF_WORK_MODE_CFG, mask, val);
	pr_info("%s: 3.set reg WORK_MODE(0x%x): val = 0x%x, mask = 0x%x\n", __func__,
		REG_SENSOR_APB_RF_WORK_MODE_CFG, val, mask);

	/* 4.config D/L/C, REG_VOLT_SNR_A_B_PATH_DELAY */
	mask = BIT_SENSOR_APB_RF_PATH_DELAY_CFG(0x3FFFF);
	val = sensor_read(sd, REG_SENSOR_APB_RF_A_B_PATH_DELAY);
	val &= !mask;
	val |= (ckl_b << 0 | ckl_a << 3 | ckc_b << 6 |
		ckc_a << 9 | dp_b << 12 | dp_a << 15);
	sensor_update_bits(sd, REG_SENSOR_APB_RF_A_B_PATH_DELAY, mask, val);
	pr_info("%s: 4.set reg A_B_PATH_DELAY(0x%x): val = 0x%x, mask = 0x%x\n", __func__,
		REG_SENSOR_APB_RF_A_B_PATH_DELAY, val, mask);

	/* 5.release reset SNR, REG_VOLT_SNR_RST_CFG */
	mask = BIT_SENSOR_APB_RF_SENSOR_RST |
		BIT_SENSOR_APB_RF_SENSOR_CTRL_RSTN;
	val = (!BIT_SENSOR_APB_RF_SENSOR_RST) |
		BIT_SENSOR_APB_RF_SENSOR_CTRL_RSTN;
	sensor_update_bits(sd, REG_SENSOR_APB_RF_RST_CFG, mask, val);
	pr_info("%s: 5.set reg RST_CFG(0x%x): val = 0x%x, mask = 0x%x\n", __func__,
		REG_SENSOR_APB_RF_RST_CFG, val, mask);
	udelay(10);

	/* 6.read REG_VOLT_SNR_WARN_MODE_CFAIL0 */
	val = sensor_read(sd, REG_SENSOR_APB_RF_WARN_MODE_CFAIL0);
	pr_info("%s: 6.WARN_MODE_CFAIL0 = %x\n", __func__, val);
	ret = val & (BIT(snr_cnt) >> snr_cnt);
	sensor->params.cfail0 = ret;

	pr_info("%s: 6.volt = %d, block = %d, SNR = %d, RO_EN = 0x%x, B_D/L/C = %d/%d/%d, A_D/L/C = %d/%d/%d, WARN_MODE_CFAIL0 = %d\n",
	__func__, vdd_test, 0, snr_cnt, (ckl_ro_en << 0 | ckc_ro_en << 4 | dp_ro_en << 8),
	dp_b, ckl_b, ckc_b, dp_a, ckl_a, ckc_a, ret);

	/* 7.reset SNR, REG_VOLT_SNR_RST_CFG */
	mask = BIT_SENSOR_APB_RF_SENSOR_RST | BIT_SENSOR_APB_RF_SENSOR_CTRL_RSTN;
	val = BIT_SENSOR_APB_RF_SENSOR_RST | !BIT_SENSOR_APB_RF_SENSOR_CTRL_RSTN;
	sensor_update_bits(sd, REG_SENSOR_APB_RF_RST_CFG, mask, val);
	pr_info("%s: 7.set reg RST_CFG(0x%x): val = 0x%x, mask = 0x%x\n", __func__,
		REG_SENSOR_APB_RF_RST_CFG, val, mask);
	udelay(10);
	pr_info("%s: sensor[%d] manula test finished\n", __func__, snr_cnt);

	return 0;
}

/* sysfs interfaces */
ssize_t volt_sensor_trigger_show(struct device *dev, struct device_attribute *attr,
		char *buf)
{
	struct audio_volt_sensor_dev *sd = dev_get_drvdata(dev);
	int ret;

	mutex_lock(&sd->mutex_lock);
	ret = sprintf(buf, "trigger = %u\n", sd->sensor.trigger);
	mutex_unlock(&sd->mutex_lock);

	return ret;
}

ssize_t volt_sensor_trigger_store(struct device *dev, struct device_attribute *attr,
		const char *buf, size_t count)
{
	struct audio_volt_sensor_dev *sd = dev_get_drvdata(dev);
	int ret;

	mutex_lock(&sd->mutex_lock);
	pr_info("%s: trigger = '%s'\n", __func__, buf);
	ret = sscanf(buf, "%u\n", &sd->sensor.trigger);
	if (ret != 1) {
		mutex_unlock(&sd->mutex_lock);
		return -EINVAL;
	}

	mutex_unlock(&sd->mutex_lock);
	return count;
}

ssize_t volt_sensor_step_show(struct device *dev, struct device_attribute *attr,
		char *buf)
{
	struct audio_volt_sensor_dev *sd = dev_get_drvdata(dev);
	int ret;

	mutex_lock(&sd->mutex_lock);
	ret = sprintf(buf, "volt_step = %u\n", sd->sensor.volt_step);
	mutex_unlock(&sd->mutex_lock);

	return ret;
}

ssize_t volt_sensor_step_store(struct device *dev, struct device_attribute *attr,
		const char *buf, size_t count)
{
	struct audio_volt_sensor_dev *sd = dev_get_drvdata(dev);
	int ret;

	mutex_lock(&sd->mutex_lock);
	pr_info("%s: volt_step = '%s'\n", __func__, buf);
	ret = sscanf(buf, "%u\n", &sd->sensor.volt_step);
	if (ret != 1) {
		mutex_unlock(&sd->mutex_lock);
		return -EINVAL;
	}

	mutex_unlock(&sd->mutex_lock);
	return count;
}

ssize_t volt_sensor_volt_range_show(struct device *dev, struct device_attribute *attr,
		char *buf)
{
	struct audio_volt_sensor_dev *sd = dev_get_drvdata(dev);
	int ret;

	mutex_lock(&sd->mutex_lock);
	ret = sprintf(buf, "volt_range = %u %u\n", sd->sensor.max_volt, sd->sensor.min_volt);
	mutex_unlock(&sd->mutex_lock);

	return ret;
}

ssize_t volt_sensor_volt_range_store(struct device *dev, struct device_attribute *attr,
		const char *buf, size_t count)
{
	struct audio_volt_sensor_dev *sd = dev_get_drvdata(dev);
	int ret;

	mutex_lock(&sd->mutex_lock);
	pr_info("%s: volt_range = '%s'\n", __func__, buf);
	ret = sscanf(buf, "%u %u\n", &sd->sensor.max_volt, &sd->sensor.min_volt);
	if (ret != 2) {
		mutex_unlock(&sd->mutex_lock);
		return -EINVAL;
	}

	if (sd->sensor.max_volt > AUDIO_SYS_MAX_VOLT) {
		pr_err("%s: max volt = %u, larger than audio sys max volt (%u)\n",
			__func__, sd->sensor.max_volt, AUDIO_SYS_MAX_VOLT);
		sd->sensor.max_volt = AUDIO_SYS_MAX_VOLT;
		mutex_unlock(&sd->mutex_lock);
		return -EINVAL;
	}

	if (sd->sensor.min_volt < AUDIO_SYS_MIN_VOLT) {
		pr_err("%s: min volt = %u, smaller than audio sys min volt (%u)\n",
			__func__, sd->sensor.min_volt, AUDIO_SYS_MIN_VOLT);
		sd->sensor.min_volt = AUDIO_SYS_MIN_VOLT;
		mutex_unlock(&sd->mutex_lock);
		return -EINVAL;
	}

	mutex_unlock(&sd->mutex_lock);
	return count;
}

ssize_t volt_sensor_init_volt_show(struct device *dev, struct device_attribute *attr,
		char *buf)
{
	struct audio_volt_sensor_dev *sd = dev_get_drvdata(dev);
	int ret;

	mutex_lock(&sd->mutex_lock);
	ret = sprintf(buf, "init_volt = %u\n", sd->sensor.init_volt);
	mutex_unlock(&sd->mutex_lock);

	return ret;
}

ssize_t volt_sensor_init_volt_store(struct device *dev, struct device_attribute *attr,
		const char *buf, size_t count)
{
	struct audio_volt_sensor_dev *sd = dev_get_drvdata(dev);
	int ret;

	mutex_lock(&sd->mutex_lock);
	pr_info("%s: init_volt = '%s'\n", __func__, buf);
	ret = sscanf(buf, "%u\n", &sd->sensor.init_volt);
	if (ret != 1) {
		mutex_unlock(&sd->mutex_lock);
		return -EINVAL;
	}

	mutex_unlock(&sd->mutex_lock);
	return count;
}

ssize_t volt_sensor_direction_show(struct device *dev, struct device_attribute *attr,
		char *buf)
{
	struct audio_volt_sensor_dev *sd = dev_get_drvdata(dev);
	int ret;

	mutex_lock(&sd->mutex_lock);
	ret = sprintf(buf, "direction = %u\n", sd->sensor.volt_direction);
	mutex_unlock(&sd->mutex_lock);

	return ret;
}

ssize_t volt_sensor_direction_store(struct device *dev, struct device_attribute *attr,
		const char *buf, size_t count)
{
	struct audio_volt_sensor_dev *sd = dev_get_drvdata(dev);
	int ret;

	mutex_lock(&sd->mutex_lock);
	pr_info("%s: direction = '%s'\n", __func__, buf);
	ret = sscanf(buf, "%u\n", &sd->sensor.volt_direction);
	if (ret != 1) {
		mutex_unlock(&sd->mutex_lock);
		return -EINVAL;
	}

	mutex_unlock(&sd->mutex_lock);
	return count;
}

/* cgm_dsp_core_sel:  0: 26m  1:61.44m  2: 294.912m  3:368.64m  4: 589.824m  5:737.28m */
ssize_t volt_sensor_dsp_freq_show(struct device *dev, struct device_attribute *attr,
		char *buf)
{
	struct audio_volt_sensor_dev *sd = dev_get_drvdata(dev);
	int ret;

	mutex_lock(&sd->mutex_lock);
	ret = sprintf(buf, "dsp_core_sel = %u\n", sd->sensor.dsp_core_sel);
	mutex_unlock(&sd->mutex_lock);

	return ret;
}

ssize_t volt_sensor_dsp_freq_store(struct device *dev, struct device_attribute *attr,
		const char *buf, size_t count)
{
	struct audio_volt_sensor_dev *sd = dev_get_drvdata(dev);
	int ret;

	mutex_lock(&sd->mutex_lock);
	pr_info("%s: dsp_core_sel = '%s'\n", __func__, buf);
	ret = sscanf(buf, "%u\n", &sd->sensor.dsp_core_sel);
	if (ret != 1) {
		mutex_unlock(&sd->mutex_lock);
		return -EINVAL;
	}

	if (sd->sensor.dsp_core_sel > 5) {
		pr_err("%s: INVALID dsp_core_sel = %u!\n",
			__func__, sd->sensor.dsp_core_sel);
		sd->sensor.dsp_core_sel = 5;
		mutex_unlock(&sd->mutex_lock);
		return -EINVAL;
	}
	mutex_unlock(&sd->mutex_lock);

	/* start sensor test from here */
	if (sd->sensor.trigger)
		audio_volt_sensor_auto_test(sd);
	else
		audio_volt_sensor_manual_test(sd);


	return count;
}

ssize_t volt_sensor_sel_show(struct device *dev, struct device_attribute *attr,
		char *buf)
{
	struct audio_volt_sensor_dev *sd = dev_get_drvdata(dev);
	int ret;

	mutex_lock(&sd->mutex_lock);
	ret = sprintf(buf, "sensor_sel = %u\n", sd->sensor.snr_sel);
	mutex_unlock(&sd->mutex_lock);

	return ret;
}

ssize_t volt_sensor_sel_store(struct device *dev, struct device_attribute *attr,
		const char *buf, size_t count)
{
	struct audio_volt_sensor_dev *sd = dev_get_drvdata(dev);
	int ret;

	mutex_lock(&sd->mutex_lock);
	pr_info("%s: sensor_sel = '%s'\n", __func__, buf);
	ret = sscanf(buf, "%u\n", &sd->sensor.snr_sel);
	if (ret != 1) {
		mutex_unlock(&sd->mutex_lock);
		return -EINVAL;
	}

	mutex_unlock(&sd->mutex_lock);
	return count;
}

ssize_t volt_sensor_params_show(struct device *dev, struct device_attribute *attr,
		char *buf)
{
	struct audio_volt_sensor_dev *sd = dev_get_drvdata(dev);
	int ret;

	mutex_lock(&sd->mutex_lock);
	ret = sprintf(buf, "dp_ro=%u, ckc_ro=%u, ckl_ro=%u, dp_a = %u, dp_b = %u, ",
		sd->sensor.params.dp_ro_en, sd->sensor.params.ckc_ro_en,
		sd->sensor.params.ckl_ro_en, sd->sensor.params.dp_a,
		sd->sensor.params.dp_b);
	ret += sprintf(buf + ret, "ckc_a = %u, ckc_b = %u, ckl_a = %u, ckl_b = %u\n",
		sd->sensor.params.ckc_a, sd->sensor.params.ckc_b,
		sd->sensor.params.ckl_a, sd->sensor.params.ckl_b);
	mutex_unlock(&sd->mutex_lock);

	return ret;
}

ssize_t volt_sensor_params_store(struct device *dev, struct device_attribute *attr,
		const char *buf, size_t count)
{
	struct audio_volt_sensor_dev *sd = dev_get_drvdata(dev);
	int ret;

	mutex_lock(&sd->mutex_lock);
	pr_info("%s: params = '%s'\n", __func__, buf);
	ret = sscanf(buf, "%u %u %u %u %u %u %u %u %u",
			&sd->sensor.params.dp_ro_en, &sd->sensor.params.ckc_ro_en,
			&sd->sensor.params.ckl_ro_en, &sd->sensor.params.dp_a,
			&sd->sensor.params.dp_b, &sd->sensor.params.ckc_a,
			&sd->sensor.params.ckc_b, &sd->sensor.params.ckl_a,
			&sd->sensor.params.ckl_b);

	if (ret != 9) {
		mutex_unlock(&sd->mutex_lock);
		pr_err("%s: Failed to parse params, expected 9 values\n", __func__);
		return -EINVAL;
	}

	mutex_unlock(&sd->mutex_lock);
	return count;
}

ssize_t volt_sensor_cfail0_show(struct device *dev, struct device_attribute *attr,
		char *buf)
{
	struct audio_volt_sensor_dev *sd = dev_get_drvdata(dev);
	int ret;

	mutex_lock(&sd->mutex_lock);
	ret = sprintf(buf, "cfail0 = %u\n", sd->sensor.params.cfail0);
	mutex_unlock(&sd->mutex_lock);

	return ret;
}

static DEVICE_ATTR_RW(volt_sensor_trigger);
static DEVICE_ATTR_RW(volt_sensor_step);
static DEVICE_ATTR_RW(volt_sensor_volt_range);
static DEVICE_ATTR_RW(volt_sensor_init_volt);
static DEVICE_ATTR_RW(volt_sensor_direction);
static DEVICE_ATTR_RW(volt_sensor_dsp_freq);
static DEVICE_ATTR_RW(volt_sensor_sel);
static DEVICE_ATTR_RW(volt_sensor_params);
static DEVICE_ATTR_RO(volt_sensor_cfail0);

static struct attribute *audio_volt_sensor_attrs[] = {
	&dev_attr_volt_sensor_trigger.attr,
	&dev_attr_volt_sensor_step.attr,
	&dev_attr_volt_sensor_volt_range.attr,
	&dev_attr_volt_sensor_init_volt.attr,
	&dev_attr_volt_sensor_direction.attr,
	&dev_attr_volt_sensor_dsp_freq.attr,
	/* below are used for manual */
	&dev_attr_volt_sensor_sel.attr,
	&dev_attr_volt_sensor_params.attr,
	&dev_attr_volt_sensor_cfail0.attr,
	NULL,
};
ATTRIBUTE_GROUPS(audio_volt_sensor);

static void audio_volt_sensor_set_default(struct audio_volt_sensor_dev *sd)
{
	struct audio_volt_sensor *sensor = &sd->sensor;

	sensor->trigger = 1;
	sensor->volt_step = 3125;
	sensor->min_volt = AUDIO_SYS_MIN_VOLT;
	sensor->max_volt = AUDIO_SYS_MAX_VOLT;
	sensor->init_volt = 600000;
	sensor->volt_direction = 1;
	sensor->dsp_core_sel = 2;
	sensor->snr_sel = 0;
	sensor->params.dp_ro_en = 0x2;
	sensor->params.ckc_ro_en = 0x2;
	sensor->params.ckl_ro_en = 0x2;
	sensor->params.dp_a = 0x7;
	sensor->params.dp_b = 0x7;
	sensor->params.ckc_a = 0x0;
	sensor->params.ckc_b = 0x0;
	sensor->params.ckl_a = 0x7;
	sensor->params.ckl_b = 0x7;
	sensor->params.cfail0 = 1;
}

static int audio_volt_sensor_parse_regs(struct device_node *node,
		struct audio_volt_sensor_dev *sd)
{
	struct regmap *regmap;
	unsigned int args[2] = {0};

	regmap = syscon_regmap_lookup_by_phandle_args(node,
		"volt_sensor_eb", 2, args);
	if (IS_ERR(regmap)) {
		pr_info("%s: parse volt_sensor_eb fail\n", __func__);
		return -EINVAL;
	}
	sd->volt_sensor_eb_reg = args[0];
	sd->volt_sensor_eb_mask = args[1];
	pr_info("%s: volt_sensor_eb: reg:0x%x, mask:0x%x\n",
		__func__, args[0], args[1]);

	regmap = syscon_regmap_lookup_by_phandle_args(node,
		"volt_sensor_auto_gate_en", 2, args);
	if (IS_ERR(regmap)) {
		pr_info("%s: parse volt_sensor_auto_gate_en fail\n", __func__);
		return -EINVAL;
	}
	sd->volt_sensor_auto_gate_reg = args[0];
	sd->volt_sensor_auto_gate_mask = args[1];
	pr_info("%s: volt_sensor_auto_gate_en: reg:0x%x, mask:0x%x\n",
		__func__, args[0], args[1]);

	regmap = syscon_regmap_lookup_by_phandle_args(node,
		"audcp_dvfs_sel_cfg", 2, args);
	if (IS_ERR(regmap)) {
		pr_info("%s: parse audcp_dvfs_sel_cfg fail\n", __func__);
		return -EINVAL;
	}
	sd->audcp_dvfs_sel_reg = args[0];
	sd->audcp_dvfs_sel_mask = args[1];
	pr_info("%s: audcp_dvfs_sel_cfg: reg:0x%x, mask:0x%x\n",
		__func__, args[0], args[1]);

	regmap = syscon_regmap_lookup_by_phandle_args(node,
		"audcp_dvfs_en", 2, args);
	if (IS_ERR(regmap)) {
		pr_info("%s: parse audcp_dvfs_en fail\n", __func__);
		return -EINVAL;
	}
	sd->audcp_dvfs_en_reg = args[0];
	sd->audcp_dvfs_en_mask = args[1];
	pr_info("%s: audcp_dvfs_en: reg:0x%x, mask:0x%x\n",
		__func__, args[0], args[1]);

	regmap = syscon_regmap_lookup_by_phandle_args(node,
		"audcp_dsp_core_sel", 2, args);
	if (IS_ERR(regmap)) {
		pr_info("%s: parse audcp_dsp_core_sel fail\n", __func__);
		return -EINVAL;
	}
	sd->audcp_dsp_core_sel_reg = args[0];
	sd->audcp_dsp_core_sel_mask = args[1];
	pr_info("%s: audcp_dsp_core_sel: reg:0x%x, mask:0x%x\n",
		__func__, args[0], args[1]);

	return 0;
}

static int audio_volt_sensor_parse_syscon(struct device_node *node,
		struct audio_volt_sensor_dev *sd)
{
	struct regmap *regmap;

	regmap = syscon_regmap_lookup_by_phandle(node,
		"sprd,syscon-agcp-ahb");
	if (IS_ERR(regmap)) {
		pr_err("%s, ERROR: agcp-ahb not exist!\n", __func__);
		return -EINVAL;
	}
	sd->audcp_glb = regmap;

	regmap = syscon_regmap_lookup_by_phandle(node,
		"sprd,syscon-agcp-aon");
	if (IS_ERR(regmap)) {
		pr_err("%s, ERROR: agcp-ahb not exist!\n", __func__);
		return -EINVAL;
	}
	sd->audcp_aon = regmap;

	return 0;
}

static int audio_volt_sensor_probe(struct platform_device *pdev)
{
	struct device_node *np = pdev->dev.of_node;
	struct audio_volt_sensor_dev *sd;
	struct resource *res;
	int ret;

	sd = devm_kzalloc(&pdev->dev,
		sizeof(struct audio_volt_sensor_dev), GFP_KERNEL);
	if (!sd)
		return -ENOMEM;

	ret = audio_volt_sensor_parse_syscon(np, sd);
	if (ret) {
		pr_err("%s: parse syscon failed, ret = %d\n", __func__, ret);
		return ret;
	}

	ret = audio_volt_sensor_parse_regs(np, sd);
	if (ret) {
		pr_err("%s: parse regs failed, ret = %d\n", __func__, ret);
		return ret;
	}

	res = platform_get_resource(pdev, IORESOURCE_MEM, 0);
	if (!res) {
		pr_err("%s: get resource failed!\n", __func__);
		return -EINVAL;
	}
	sd->volt_sensor_regs_phys = res->start;
	sd->volt_sensor_regs = devm_ioremap_resource(&pdev->dev, res);
	if (IS_ERR_VALUE(sd->volt_sensor_regs)) {
		pr_err("%s: audio volt sensor ioremap_nocache error!\n", __func__);
		return -ENOMEM;
	}
	pr_info("%s: volt_sensor_regs_phys = 0x%llx, volt_sensor_regs = %p\n",
		__func__, sd->volt_sensor_regs_phys, sd->volt_sensor_regs);

	sd->vddmm = devm_regulator_get(&pdev->dev, "vddmm1");
	if (IS_ERR(sd->vddmm)) {
		pr_err("%s: can not get 'vddmm1' regulator, err = %ld\n",
			__func__, PTR_ERR(sd->vddmm));
		return PTR_ERR(sd->vddmm);
	}

	ret = sysfs_create_groups(&pdev->dev.kobj, audio_volt_sensor_groups);
	if (ret) {
		pr_err("%s: failed to create sys fs, ret = %d\n", __func__, ret);
		return ret;
	}

	mutex_init(&sd->mutex_lock);
	sd->dev = &pdev->dev;
	pm_runtime_set_active(&pdev->dev);
	pm_runtime_enable(&pdev->dev);
	dev_info(&pdev->dev, "<-- agdsp_pd is enabled for THIS device now\n");
	audio_volt_sensor_set_default(sd);
	platform_set_drvdata(pdev, sd);

	return 0;
}

static void audio_volt_sensor_remove(struct platform_device *pdev)
{
	struct audio_volt_sensor_dev *sd = platform_get_drvdata(pdev);

	if (sd)
		devm_kfree(&pdev->dev, sd);

}

static const struct of_device_id audio_volt_sensor_match_table[] = {
	{.compatible = "unisoc,audio-volt-sensor",},
	{ },
};

struct platform_driver audio_volt_sensor_driver = {
	.driver = {
		.name = "audio-volt-sensor-drv",
		.owner = THIS_MODULE,
		.of_match_table = audio_volt_sensor_match_table,
	},
	.probe = audio_volt_sensor_probe,
	.remove = audio_volt_sensor_remove,
};

MODULE_AUTHOR("Wei Chen <wei.chen3@unisoc.com>");
MODULE_DESCRIPTION("Unisoc Audio Voltage Sensor Driver");
MODULE_LICENSE("GPL");
