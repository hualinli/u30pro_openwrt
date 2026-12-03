# SPDX-FileCopyrightText: 2015 Spreadtrum Communications (Shanghai) Co., Ltd
# SPDX-FileCopyrightText: 2016 Unisoc (Shanghai) Technologies Co., Ltd
# SPDX-License-Identifier: GPL-2.0-only

subdir-ccflags-y += \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd/include

audio-misc-y := \
	audio-misc-base.o \


audio-misc-$(CONFIG_UNISOC_AUDIO_MISC_MEM) += \
	audiomem/audio_mem.o

subdir-ccflags-$(CONFIG_UNISOC_AUDIO_MISC_MEM) += \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/audiomem

audio-misc-$(CONFIG_UNISOC_AUDIO_MISC_AGDSP_PD) += \
	agdsp_pd/agdsp_pd.o

subdir-ccflags-$(CONFIG_UNISOC_AUDIO_MISC_AGDSP_PD) += \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/agdsp_pd

audio-misc-$(CONFIG_UNISOC_AUDIO_MISC_SIPC) += \
	audiosipc/audio-sipc.o \
	audiosipc/audio-smsg.o

subdir-ccflags-$(CONFIG_UNISOC_AUDIO_MISC_SIPC) += \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/audiosipc

audio-misc-$(CONFIG_UNISOC_AUDIO_MISC_DSPDUMP) += \
	audiodspdump/audio_dsp_dump.o \
	audiodspdump/audio_sblock.o

subdir-ccflags-$(CONFIG_UNISOC_AUDIO_MISC_DSPDUMP) += \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/audiodspdump

audio-misc-$(CONFIG_UNISOC_AUDIO_MISC_PIPE) += \
	audiopipe/audio-pipe.o

audio-misc-$(CONFIG_UNISOC_AUDIO_MISC_CPBOOT) += \
	audiocpboot/sprd_audcp_boot.o

subdir-ccflags-$(CONFIG_UNISOC_AUDIO_MISC_CPBOOT) += \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/audiocpboot

audio-misc-$(CONFIG_UNISOC_AUDIO_MISC_MODULE_KCTR) += \
	audio_module_kctr/audio_module_kctr.o \
	audio_module_kctr/audio_module_kctr_phy.o

subdir-ccflags-$(CONFIG_UNISOC_AUDIO_MISC_MODULE_KCTR) += \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/audio_module_kctr \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd/platform/platform_routing

audio-misc-$(CONFIG_UNISOC_AUDIO_MISC_HFIFO_AP) += \
	hfifo_ap/hfifo_ap.o

subdir-ccflags-$(CONFIG_UNISOC_AUDIO_MISC_HFIFO_AP) += \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/hfifo_ap

audio-misc-$(CONFIG_UNISOC_AUDIO_MISC_MCDT_LARK_R1) += \
	mcdt/mcdt_lark_r1p0/mcdt_lark_r1p0.o

subdir-ccflags-$(CONFIG_UNISOC_AUDIO_MISC_MCDT_LARK_R1) += \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/mcdt \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/mcdt/mcdt_lark_r1p0

ccflags-$(CONFIG_UNISOC_AUDIO_MISC_MCDT_LARK_R1) += \
	-DCONFIG_UNISOC_AUDIO_MCDT_LARK_R1P0

audio-misc-$(CONFIG_UNISOC_AUDIO_MISC_VOLT_SENSOR) += \
	volt_sensor/audio_volt_sensor.o

subdir-ccflags-$(CONFIG_UNISOC_AUDIO_SOC_N5) += \
	-DCONFIG_SPRD_USB_OFFLOAD_V3

obj-$(CONFIG_UNISOC_AUDIO) += audio-misc.o
