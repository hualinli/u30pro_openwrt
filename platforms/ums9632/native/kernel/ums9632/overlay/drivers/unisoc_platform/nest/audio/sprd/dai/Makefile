# SPDX-FileCopyrightText: 2015 Spreadtrum Communications (Shanghai) Co., Ltd
# SPDX-FileCopyrightText: 2016 Unisoc (Shanghai) Technologies Co., Ltd
# SPDX-License-Identifier: GPL-2.0-only

subdir-ccflags-y += \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd/include \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd/machine \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd/platform/include \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd/platform/dmaengine_pcm/ \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd/platform/platform_routing/ \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd/platform/deepbuffer/ \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/audiomem/ \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/audiosipc/

subdir-ccflags-$(CONFIG_UNISOC_AUDIO_MISC_MCDT_LARK_R1) += \
	-DCONFIG_UNISOC_AUDIO_MCDT_LARK_R1P0

audio-dai-y := \
	audio-dai-base.o

audio-dai-$(CONFIG_UNISOC_AUDIO_DAI_LARK) += \
	lark/sprd-be-dai-lark.o \
	lark/sprd-fe-dai-lark.o

subdir-ccflags-$(CONFIG_UNISOC_AUDIO_DAI_LARK) += \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd/dai/lark/ \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/mcdt/ \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/hfifo_ap/ \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/audio_module_kctr/ \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/usb_offload/

obj-$(CONFIG_UNISOC_AUDIO) += audio-dai.o
