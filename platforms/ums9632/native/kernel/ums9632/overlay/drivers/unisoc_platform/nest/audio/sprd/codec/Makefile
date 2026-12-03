# SPDX-FileCopyrightText: 2015 Spreadtrum Communications (Shanghai) Co., Ltd
# SPDX-FileCopyrightText: 2016 Unisoc (Shanghai) Technologies Co., Ltd
# SPDX-License-Identifier: GPL-2.0-only

subdir-ccflags-y += \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd/include \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd/codec/sprd

audio-codec-y := \
	audio-codec-base.o \
	dummy-codec/dummy-codec.o

audio-codec-$(CONFIG_UNISOC_AUDIO_CODEC_UMP9650) += \
	sprd/ump9650/sprd-codec.o \
	sprd/ump9650/sprd-headset-ump9650.o \
	sprd/ump9650/sprd-audio-power.o \
	sprd/ump9650/sprd-audio-power-dev.o

subdir-ccflags-$(CONFIG_UNISOC_AUDIO_CODEC_UMP9650) += \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd/codec/sprd/ump9650/ \
	-I$(srctree)/drivers/unisoc_platform/nest/audio/sprd/codec/sprd/ump9650/include

obj-$(CONFIG_UNISOC_AUDIO) += audio-codec.o
