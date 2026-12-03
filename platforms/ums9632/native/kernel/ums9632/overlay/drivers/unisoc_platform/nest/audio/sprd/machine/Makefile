# SPDX-FileCopyrightText: 2015 Spreadtrum Communications (Shanghai) Co., Ltd
# SPDX-FileCopyrightText: 2016 Unisoc (Shanghai) Technologies Co., Ltd
# SPDX-License-Identifier: GPL-2.0-only

subdir-ccflags-y += \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd/include \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/audiosipc \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/audio_module_kctr \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/aaudio \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/agdsp_pd \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd_audio/audiomem

audio-card-y := \
	audio-card-base.o \
	sprd_card/sprd_card.o \
	sprd_card/sprd_card_board_controls.o \
	sprd_card/sprd_card_ext_hooks.o \
	sprd_card/sprd_card_smartamp_boost.o \
	sprd_card/sprd_card_zte_ext_iic_pa_hook.o \
	common/sprd-asoc-common.o \
	common/sprd-asoc-card-utils.o

obj-$(CONFIG_UNISOC_AUDIO) += audio-card.o
