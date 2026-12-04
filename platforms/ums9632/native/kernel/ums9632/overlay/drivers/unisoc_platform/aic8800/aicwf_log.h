/* SPDX-License-Identifier: GPL-2.0 */
#ifndef _AICWF_LOG_H
#define _AICWF_LOG_H

#include <linux/printk.h>

/* Preserve the vendor's runtime diagnostic mask. */
#define LOGERROR	0x0001
#define LOGINFO		0x0002
#define LOGTRACE	0x0004
#define LOGDEBUG	0x0008
#define LOGDATA		0x0010
#define LOGIRQ		0x0020
#define LOGSDPWRC	0x0040
#define LOGWAKELOCK	0x0080
#define LOGRXPOLL	0x0100
#define LOGWARN		LOGINFO	/* Warnings previously enabled by LOGINFO. */

#define AICWF_LOG_LEVEL_LOGERROR	KERN_ERR
#define AICWF_LOG_LEVEL_LOGWARN	KERN_WARNING
#define AICWF_LOG_LEVEL_LOGINFO	KERN_INFO
#define AICWF_LOG_LEVEL_LOGTRACE	KERN_DEBUG
#define AICWF_LOG_LEVEL_LOGDEBUG	KERN_DEBUG
#define AICWF_LOG_LEVEL_LOGDATA	KERN_DEBUG
#define AICWF_LOG_LEVEL_LOGIRQ	KERN_DEBUG
#define AICWF_LOG_LEVEL_LOGSDPWRC	KERN_DEBUG
#define AICWF_LOG_LEVEL_LOGWAKELOCK	KERN_DEBUG
#define AICWF_LOG_LEVEL_LOGRXPOLL	KERN_DEBUG

#define AICWFDBG(level, fmt, ...) \
	do { \
		if (AICWF_LOG_MASK & (level)) \
			printk(AICWF_LOG_LEVEL_##level "AICWFDBG(" #level ")\t" \
			       fmt, ##__VA_ARGS__); \
	} while (0)

#define RWNX_DBG(...) AICWFDBG(LOGTRACE, __VA_ARGS__)
#define RWNX_FN_ENTRY_STR ">>> %s()\n", __func__

#endif /* _AICWF_LOG_H */
