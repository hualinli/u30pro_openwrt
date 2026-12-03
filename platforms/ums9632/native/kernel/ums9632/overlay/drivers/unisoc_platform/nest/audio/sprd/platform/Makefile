# SPDX-FileCopyrightText: 2015 Spreadtrum Communications (Shanghai) Co., Ltd
# SPDX-FileCopyrightText: 2016 Unisoc (Shanghai) Technologies Co., Ltd
# SPDX-License-Identifier: GPL-2.0-only

subdir-ccflags-y += \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd/include \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd/platform/include \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/audiomem/ \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/audiosipc/ \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/aaudio/

subdir-ccflags-$(CONFIG_UNISOC_AUDIO_MISC_MCDT_LARK_R1) += \
	-DCONFIG_UNISOC_AUDIO_MCDT_LARK_R1P0

subdir-ccflags-$(CONFIG_UNISOC_AUDIO_SOC_N5) += \
	-DCONFIG_NO_AUDCP_IRAM

audio-platform-y := \
	audio-platform-base.o

audio-platform-$(CONFIG_UNISOC_AUDIO_PLAT_COMPRESS) += \
	compr_2stage_dma/sprd-compr-2stage-dma.o

subdir-ccflags-$(CONFIG_UNISOC_AUDIO_PLAT_COMPRESS) += \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd/platform/compr_2stage_dma/ \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/mcdt/

audio-platform-$(CONFIG_UNISOC_AUDIO_PLAT_DMAENGINE) += \
	dmaengine_pcm/sprd-dmaengine-pcm.o

subdir-ccflags-$(CONFIG_UNISOC_AUDIO_PLAT_DMAENGINE) += \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd/platform/dmaengine_pcm/ \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd/platform/platform_routing/

audio-platform-$(CONFIG_UNISOC_AUDIO_PLAT_ROUTING_LARK) += \
	platform_routing/sprd-platform-pcm-routing-lark.o

subdir-ccflags-$(CONFIG_UNISOC_AUDIO_PLAT_ROUTING_LARK) += \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd/platform/platform_routing/

audio-platform-$(CONFIG_UNISOC_AUDIO_PLAT_DEEPBUFFER) += \
	deepbuffer/sprd-deepbuffer.o

subdir-ccflags-$(CONFIG_UNISOC_AUDIO_PLAT_DEEPBUFFER) += \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd/platform/deepbuffer/ \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/audiodspdump/

audio-platform-$(CONFIG_UNISOC_AUDIO_PLAT_DMA_LARK_NORMAL) += \
	dmaengine_pcm_lark_normal/sprd-dmaengine-pcm-lark-normal.o

subdir-ccflags-$(CONFIG_UNISOC_AUDIO_PLAT_DMA_LARK_NORMAL) += \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd/platform/dmaengine_pcm_lark_normal/ \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd/platform/platform_routing/

obj-$(CONFIG_UNISOC_AUDIO) += audio-platform.o
