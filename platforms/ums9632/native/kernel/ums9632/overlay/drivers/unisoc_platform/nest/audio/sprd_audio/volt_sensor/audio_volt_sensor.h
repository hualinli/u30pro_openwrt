/* SPDX-License-Identifier: GPL-2.0-only
 *
 * Unisoc audio voltage sensor driver
 *
 * Copyright (C) 2024 Unisoc, Inc.
 */

#ifndef _SENSOR_APB_RF_REG_H
#define _SENSOR_APB_RF_REG_H

struct volt_sensor_params {
	uint32_t dp_ro_en;
	uint32_t ckc_ro_en;
	uint32_t ckl_ro_en;
	uint32_t dp_a;
	uint32_t dp_b;
	uint32_t ckc_a;
	uint32_t ckc_b;
	uint32_t ckl_a;
	uint32_t ckl_b;
	uint32_t cfail0;
};

struct audio_volt_sensor {
	uint32_t trigger;
	uint32_t volt_step;
	uint32_t min_volt;
	uint32_t max_volt;
	uint32_t init_volt;
	uint32_t volt_direction;
	uint32_t dsp_core_sel;
	uint32_t snr_sel;
	struct volt_sensor_params params;
};

struct audio_sys_global_reg_status {
	uint32_t audcp_dvfs_sel;
	uint32_t audcp_dvfs_en;
	uint32_t dsp_core_sel;
	uint32_t audio_sys_vdd;
};

struct audio_volt_sensor_dev {
	struct audio_volt_sensor sensor;
	struct audio_sys_global_reg_status pre_status;
	struct device *dev;
	struct regulator *vddmm;
	struct mutex mutex_lock;
	struct regmap *audcp_glb;
	struct regmap *audcp_aon;
	void __iomem *volt_sensor_regs;
	phys_addr_t volt_sensor_regs_phys;
	uint32_t volt_sensor_eb_reg;
	uint32_t volt_sensor_eb_mask;
	uint32_t volt_sensor_auto_gate_reg;
	uint32_t volt_sensor_auto_gate_mask;
	uint32_t audcp_dvfs_sel_reg;
	uint32_t audcp_dvfs_sel_mask;
	uint32_t audcp_dvfs_en_reg;
	uint32_t audcp_dvfs_en_mask;
	uint32_t audcp_dsp_core_sel_reg;
	uint32_t audcp_dsp_core_sel_mask;
};

#define CTL_BASE_SENSOR_APB_RF 0x56232000

#define REG_SENSOR_APB_RF_APB_EN            (0x0000)
#define REG_SENSOR_APB_RF_WORK_MODE_EN      (0x0004)
#define REG_SENSOR_APB_RF_WORK_MODE_CFG     (0x0008)
#define REG_SENSOR_APB_RF_RST_CFG           (0x000C)
#define REG_SENSOR_APB_RF_RO_SEL_CFG        (0x0010)
#define REG_SENSOR_APB_RF_A_B_PATH_DELAY    (0x0014)
#define REG_SENSOR_APB_RF_RO_CNT_WIDTH_CFG  (0x0018)
#define REG_SENSOR_APB_RF_CFAIL_TEST_CFG    (0x001C)
#define REG_SENSOR_APB_RF_RO_CLK_COUNT      (0x0020)
#define REG_SENSOR_APB_RF_ATE_MODE_CFAIL    (0x0024)
#define REG_SENSOR_APB_RF_WARN_MODE_CFAIL0  (0x0028)
#define REG_SENSOR_APB_RF_WARN_MODE_CFAIL1  (0x002C)

/*-------------------------------------------------------------------------*/
// Register Name   : REG_SENSOR_APB_RF_APB_EN
// Register Offset : 0x0000
// Description     :
/*-------------------------------------------------------------------------*/

#define BIT_SENSOR_APB_RF_SENSOR_CLK_EN                        BIT(0)

/*-------------------------------------------------------------------------*/
// Register Name   : REG_SENSOR_APB_RF_WORK_MODE_EN
// Register Offset : 0x0004
// Description     :
/*-------------------------------------------------------------------------*/

#define BIT_SENSOR_APB_RF_CFAIL_TEST_DONE                      BIT(10)
#define BIT_SENSOR_APB_RF_RO_MUX_TEST_DONE                     BIT(9)
#define BIT_SENSOR_APB_RF_RO_TEST_DONE                         BIT(8)
#define BIT_SENSOR_APB_RF_FUNC_MODE_EN                         BIT(3)
#define BIT_SENSOR_APB_RF_CFAIL_TEST_EN                        BIT(2)
#define BIT_SENSOR_APB_RF_RO_MUX_TEST_EN                       BIT(1)
#define BIT_SENSOR_APB_RF_RO_TEST_EN                           BIT(0)

/*-------------------------------------------------------------------------*/
// Register Name   : REG_SENSOR_APB_RF_WORK_MODE_CFG
// Register Offset : 0x0008
// Description     :
/*-------------------------------------------------------------------------*/

#define BIT_SENSOR_APB_RF_WORK_MODE_CFG(x)                     (((x) & 0xFFF))

/*-------------------------------------------------------------------------*/
// Register Name   : REG_SENSOR_APB_RF_RST_CFG
// Register Offset : 0x000C
// Description     :
/*-------------------------------------------------------------------------*/

#define BIT_SENSOR_APB_RF_SENSOR_CTRL_RSTN                     BIT(2)
#define BIT_SENSOR_APB_RF_SENSOR_RST                           BIT(1)
#define BIT_SENSOR_APB_RF_RO_CNT_RSTN                          BIT(0)

/*-------------------------------------------------------------------------*/
// Register Name   : REG_SENSOR_APB_RF_RO_SEL_CFG
// Register Offset : 0x0010
// Description     :
/*-------------------------------------------------------------------------*/

#define BIT_SENSOR_APB_RF_BLOCK_SEL(x)                         (((x) & 0xFF) << 6)
#define BIT_SENSOR_APB_RF_SENSOR_SEL(x)                        (((x) & 0x7) << 3)
#define BIT_SENSOR_APB_RF_PATH_SEL(x)                          (((x) & 0x7))

/*-------------------------------------------------------------------------*/
// Register Name   : REG_SENSOR_APB_RF_A_B_PATH_DELAY
// Register Offset : 0x0014
// Description     :
/*-------------------------------------------------------------------------*/

#define BIT_SENSOR_APB_RF_AUTO_CFG_SEL                         BIT(18)
#define BIT_SENSOR_APB_RF_PATH_DELAY_CFG(x)                    (((x) & 0x3FFFF))

/*-------------------------------------------------------------------------*/
// Register Name   : REG_SENSOR_APB_RF_RO_CNT_WIDTH_CFG
// Register Offset : 0x0018
// Description     :
/*-------------------------------------------------------------------------*/

#define BIT_SENSOR_APB_RF_RO_CNT_WIDTH(x)                      (((x) & 0x7FFFF))

/*-------------------------------------------------------------------------*/
// Register Name   : REG_SENSOR_APB_RF_CFAIL_TEST_CFG
// Register Offset : 0x001C
// Description     :
/*-------------------------------------------------------------------------*/

#define BIT_SENSOR_APB_RF_CFAIL_TEST_CYCLE(x)                  (((x) & 0xFF))

/*-------------------------------------------------------------------------*/
// Register Name   : REG_SENSOR_APB_RF_RO_CLK_COUNT
// Register Offset : 0x0020
// Description     :
/*-------------------------------------------------------------------------*/

#define BIT_SENSOR_APB_RF_RO_CLK_CNT(x)                        (((x) & 0xFFFFF))

/*-------------------------------------------------------------------------*/
// Register Name   : REG_SENSOR_APB_RF_ATE_MODE_CFAIL
// Register Offset : 0x0024
// Description     :
/*-------------------------------------------------------------------------*/

#define BIT_SENSOR_APB_RF_ATE_MODE_CFAIL(x)                    (((x) & 0xFFFFFFFF))

/*-------------------------------------------------------------------------*/
// Register Name   : REG_SENSOR_APB_RF_WARN_MODE_CFAIL0
// Register Offset : 0x0028
// Description     :
/*-------------------------------------------------------------------------*/

#define BIT_SENSOR_APB_RF_WARN_MODE_CFAIL0(x)                  (((x) & 0xFFFFFFFF))

/*-------------------------------------------------------------------------*/
// Register Name   : REG_SENSOR_APB_RF_WARN_MODE_CFAIL1
// Register Offset : 0x002C
// Description     :
/*-------------------------------------------------------------------------*/

#define BIT_SENSOR_APB_RF_WARN_MODE_CFAIL1(x)                  (((x) & 0xFFFFFFFF))


#endif // _SENSOR_APB_RF_REG_H
