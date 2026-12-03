/*
 * SPDX-FileCopyrightText: 2015 Spreadtrum Communications (Shanghai) Co., Ltd
 * SPDX-FileCopyrightText: 2016 Unisoc (Shanghai) Technologies Co., Ltd
 * SPDX-License-Identifier: GPL-2.0-only
 *
 */

#define pr_fmt(fmt) "[Audio:DSPDUMP] "fmt

#include <linux/cdev.h>
#include <linux/delay.h>
#include <linux/interrupt.h>
#include <linux/kernel.h>
#include <linux/kthread.h>
#include <linux/ktime.h>
#include <linux/module.h>
#include <linux/of_device.h>
#include <linux/poll.h>
#include <linux/platform_device.h>
#include <linux/pm_runtime.h>
#include <linux/sched.h>
#include <linux/slab.h>
#include <linux/string.h>
#include <linux/time.h>
#include <linux/time64.h>
#include <linux/timekeeping.h>
#include <uapi/sound/sprd_audiodsp_ioctl.h>

#include "agdsp_pd.h"
#include "audio_mem.h"
#include "audio_sblock.h"
#include "audio-sipc.h"
#include "sprd-string.h"
#include "audio-misc.h"

#define  DSP_ASSERT_MEMORY_DUMP_ADDR	0xaa

#define PACKET_HEADER_SIZE		20

/* total 60KB */
#define IPC_DUMP_SIZE			(58*1024)
#define DSP_EXCEPTION_INFO_SIZE		(2*1024)
#define RAM_DUMP_OFFSET			(IPC_DUMP_SIZE + DSP_EXCEPTION_INFO_SIZE)

#define MAX_MEMORY_LOG_BUFFER_SIZE	(5*1024*1024)

#define MAX_PRINT_LOG_POINTS		1024

/*flag for TP log output*/
#define AUDIO_LOG_DISABLE	0
#define AUDIO_LOG_BY_UART	1
#define AUDIO_LOG_BY_ARMCOM	2

enum dump_type_e {
	DSP_LOG = 0,
	DSP_PCM,
	DSP_MEM,
	DSP_CALL_INFO,
	DSP_CHAR_LOG,
	DSP_HOT_WORD,
	DSP_TEST1,
	DSP_TEST2,
	DSP_ERR,
};

/*  cmd type definition for sblock */
enum{
	SBLOCK_TYPE_NONE = 0,
	SBLOCK_TYPE_DUMP = 0x20,
	SBLOCK_TYPE_SEND_ADDR = 0x21,
	SBLOCK_TYPE_RESPONSE_ADDR = 0x22,
	SBLOCK_TYPE_EVENT = 0x23,
	SBLOCK_TYPE_TPLOG = 0x24,
	AUDIO_DUMP_MEMORY_LOG_ENABLE = 0x25,
	AUDIO_DUMP_CALL_INFO = 0x26,
	AUDIO_DUMP_SEND_TIME = 0x30,
	AUDIO_DUMP_PCM_SET_POINT = 0x31,
	AUDIO_DUMP_PCM_GET_POINT = 0x32,
};

enum{
	DUMP_CALL_INFO_DISABLE = 0,
	DUMP_CALL_INFO_ENABLE,
	DUMP_CALL_INFO_RESET,
};

#define SPRD_MAX_NAME_LEN 64

struct dsp_log_init_data {
	char name[SPRD_MAX_NAME_LEN];
	char dump_content[SPRD_MAX_NAME_LEN];
	u32 dump_type;
	u32 usedmem_type;
	u32 usedmem_size;
	u32 dump_mem_addr;
	void *dump_mem_addr_v;
	u32 dump_mem_dsp;
	void *dump_ram1_v;
	u32 dump_ram1_p;
	u32 dump_ram1_bytes;
	void *dump_ram2_v;
	u32 dump_ram2_p;
	u32 dump_ram2_bytes;
	void *dump_ram3_v;
	u32 dump_ram3_p;
	u32 dump_ram3_bytes;
	void *dump_ram4_v;
	u32 dump_ram4_p;
	u32 dump_ram4_bytes;
	void *dump_dsp_ddr_v;
	u32 dump_dsp_ddr_p;
	u32 dump_dsp_ddr_bytes;
	void *dump_exception_info_v;
	u32 dump_exception_info_p;
	u32 dump_exception_info_bytes;
	u8 dst;
	u8 channel;
	s32 ctrl_channel;
	u32 txblocknum;
	u32 txblocksize;
	u32 rxblocknum;
	u32 rxblocksize;
	u32 dump_enable;
};

struct dsp_log_device {
	struct dsp_log_init_data *init;
	int major;
	int minor;
	struct cdev cdev;
	struct device *dev;
	wait_queue_head_t mem_ready_wait;
	struct mutex mutex;
	int dsp_assert;
	u32 mem_log_addr;
	u32  mem_log_size;
	u32 *mem_log_addr_v;
};

struct dsp_log_sbuf {
	u8 dst;
	u16 channel;
	s32 ctrl_channel;
	void *sblockhandle;
	int dump_type;
	u32 dump_mem_dsp;
	void *dump_mem_addr_v;
	u32 usedmem_size;
	u8 header_buf[PACKET_HEADER_SIZE];
	int need_packed;
	int sn_number;
	wait_queue_head_t *wait;
	struct dsp_log_device *dev_res;
	struct sblock blk;
	u32 offset;
	void *dump_dsp_ddr_v;
	u32 dump_dsp_ddr_bytes;
	u32 dump_ram1_bytes;
	u32 dump_ram2_bytes;
	u32 dump_ram3_bytes;
	u32 dump_ram4_bytes;
	u32 rw_timeout;
};

struct audio_dsp_dump {
	struct mutex mutex;
	bool dsp_dump_init;
};

static struct class *audio_dsp_class;
static struct audio_dsp_dump g_audio_dsp_dump;
static long timezone_offset;

static void audio_dsp_send_time_to_dsp(void *data)
{
	struct dsp_log_device *dsp_log = (struct dsp_log_device *)data;
	struct dsp_log_init_data *init = dsp_log ? dsp_log->init : NULL;
	struct tm tm;
	struct timespec64 ts;
	uint32_t hour, min, sec, msec;

	if (!init)
		return;

	ts = ktime_to_timespec64(ktime_get_real());

	msec = (ts.tv_sec*1000LL + ts.tv_nsec/1000000) % 1000;

	time64_to_tm(ts.tv_sec, 0, &tm);
	pr_info("%s: UTC time: %lld (%02d:%02d:%02d.%03d)", __func__,
		ts.tv_sec, tm.tm_hour, tm.tm_min, tm.tm_sec, msec);

	time64_to_tm(ts.tv_sec + timezone_offset, 0, &tm);
	hour = tm.tm_hour;
	min = tm.tm_min;
	sec = tm.tm_sec;

	pr_info("%s: Local time to dsp: %lld (%02d:%02d:%02d.%03d)", __func__,
		ts.tv_sec + timezone_offset, tm.tm_hour, tm.tm_min, tm.tm_sec, msec);

	aud_send_cmd_no_wait(init->ctrl_channel, AUDIO_DUMP_SEND_TIME,
			hour, min, sec, msec);
}

static int audio_dsp_log_set_time_ioctl_handler(unsigned long arg)
{
	struct tm tm;
	struct timespec64 ts;

	ts = ktime_to_timespec64(ktime_get_real());
	time64_to_tm(ts.tv_sec, 0, &tm);
	pr_info("%s: kernel time: %lld (%02d:%02d:%02d)", __func__,
		ts.tv_sec, tm.tm_hour, tm.tm_min, tm.tm_sec);

	time64_to_tm(arg, 0, &tm);
	pr_info("%s: android time: %ld (%02d:%02d:%02d)", __func__,
		arg, tm.tm_hour, tm.tm_min, tm.tm_sec);

	timezone_offset = arg - ts.tv_sec;
	time64_to_tm(timezone_offset, 0, &tm);
	pr_info("%s: offset = %ld (%02d:%02d:%02d)", __func__,
		timezone_offset, tm.tm_hour, tm.tm_min, tm.tm_sec);

	return 0;
}

/* add_headers - add SMP header and MSG_HEADER_T.
 * @buf: buffer to fill headers
 * @len: data length after the SMP and MSG_HEADER_T headers
 * @type: the lower 4 bit of subtype.
 */
static void audio_dsp_add_headers(u8 *buf, int len, u8 type,
				  u32 m_sn)
{
	int pkt_len = 0;
	u32 n = 0;
	/* SMP header first */

	/* FLAGS */
	buf[0] = 0x7e;
	buf[1] = 0x7e;
	buf[2] = 0x7e;
	buf[3] = 0x7e;
	/* LEN (length excluding FLAGS in little Endian) */
	pkt_len = len + 8 + 8;
	buf[4] = (u8) pkt_len;
	buf[5] = (u8)(pkt_len >> 8);
	/* CHANNEL */
	buf[6] = 0;
	/* TYPE */
	buf[7] = 0;
	/* RESERVED */
	buf[8] = 0x5a;
	buf[9] = 0x5a;
	/* Checksum (only cover LEN, CHANNEL, TYPE and RESERVED) */
	n = (u32)pkt_len + 0x5a5a;
	n = (n & 0xffff) + (n >> 16);
	n = ~n;
	buf[10] = (u8)(n);
	buf[11] = (u8)(n >> 8);

	/* MSG_HEAD_T */

	/* SN */
	buf[12] = (u8)m_sn;
	buf[13] = (u8)(m_sn >> 8);
	buf[14] = (u8)(m_sn >> 16);
	buf[15] = (u8)(m_sn >> 24);

	/* length */
	pkt_len = len + 8;
	buf[16] = (u8)(pkt_len);
	buf[17] = (u8)(pkt_len >> 8);
	/* type */
	buf[18] = 0x9d;
	/* subtype: AG-DSP */
	buf[19] = (u8)(0x40 | type);
}

static int audio_dsp_mem_poll(struct file *filp, poll_table *wait)
{
	struct dsp_log_sbuf *audio_buf = filp->private_data;
	unsigned int mask = 0;

	poll_wait(filp, audio_buf->wait, wait);
	mutex_lock(&audio_buf->dev_res->mutex);
	if (audio_buf->dev_res->dsp_assert)
		mask |= POLLIN | POLLRDNORM;
	mutex_unlock(&audio_buf->dev_res->mutex);

	return mask;
}

static int audio_dsp_open(struct inode *inode, struct file *filp)
{
	int minor = iminor(filp->f_path.dentry->d_inode);
	static struct dsp_log_device *dsp_log;
	struct dsp_log_sbuf *audio_buf;

	mutex_lock(&g_audio_dsp_dump.mutex);
	dsp_log = container_of(inode->i_cdev, struct dsp_log_device, cdev);
	pr_info("%s, minor = %d, dsp_log->minor =%d, name=%s\n", __func__, minor,
		dsp_log->minor, dsp_log->init->name);

	audio_buf = kzalloc(sizeof(struct dsp_log_sbuf), GFP_KERNEL);
	if (!audio_buf) {
		mutex_unlock(&g_audio_dsp_dump.mutex);
		return -ENOMEM;
	}

	audio_buf->dst = dsp_log->init->dst;
	audio_buf->channel = dsp_log->init->channel;
	audio_buf->ctrl_channel = dsp_log->init->ctrl_channel;
	audio_buf->dump_type = dsp_log->init->dump_type;
	audio_buf->dump_mem_dsp = dsp_log->init->dump_mem_dsp;
	audio_buf->dump_mem_addr_v = dsp_log->init->dump_mem_addr_v;
	audio_buf->usedmem_size = dsp_log->init->usedmem_size;
	audio_buf->sn_number  = 0;
	audio_buf->wait = (wait_queue_head_t *) &dsp_log->mem_ready_wait;
	audio_buf->dev_res = dsp_log;
	audio_buf->dump_dsp_ddr_v = dsp_log->init->dump_dsp_ddr_v;
	audio_buf->dump_ram1_bytes = dsp_log->init->dump_ram1_bytes;
	audio_buf->dump_ram2_bytes = dsp_log->init->dump_ram2_bytes;
	audio_buf->dump_ram3_bytes = dsp_log->init->dump_ram3_bytes;
	audio_buf->dump_ram4_bytes = dsp_log->init->dump_ram4_bytes;
	audio_buf->dump_dsp_ddr_bytes = dsp_log->init->dump_dsp_ddr_bytes;
	audio_buf->rw_timeout = -1;
	filp->private_data = audio_buf;

	pr_info("%s end, dump_mem_dsp=0x%x, name=%s\n", __func__,
			audio_buf->dump_mem_dsp, dsp_log->init->name);
	mutex_unlock(&g_audio_dsp_dump.mutex);

	return 0;
}

static int audio_dsp_release(struct inode *inode, struct file *filp)
{
	struct dsp_log_sbuf *audio_buf = filp->private_data;

	kfree(audio_buf);
	pr_info("%s\n", __func__);

	return 0;
}
static unsigned int audio_dsp_poll(struct file *filp, poll_table *wait)
{
	/* struct spipe_sbuf *sbuf = filp->private_data; */
	struct dsp_log_sbuf *audio_buf = filp->private_data;

	if (audio_buf->dump_type == DSP_MEM)
		return audio_dsp_mem_poll(filp,  wait);
	else
		return audio_sblock_poll_wait(audio_buf->dst,
				audio_buf->channel, filp, wait);
	return 0;
}

static int audio_dsp_ram_copy(struct device *dev,
		struct dsp_log_init_data *init, void *buf)
{
	int bytes = 0;

	pr_info("%s: dump_ram1_p: 0x%x, size: %d,  dump_ram2_p: 0x%x, size: %d\n",
		 __func__, init->dump_ram1_p, init->dump_ram1_bytes,
		init->dump_ram2_p, init->dump_ram2_bytes);
	pr_info("%s: dump_ram3_p: 0x%x, size: %d,  dump_ram4_p: 0x%x, size: %d\n",
		__func__, init->dump_ram3_p, init->dump_ram3_bytes,
		init->dump_ram4_p, init->dump_ram4_bytes);
	pr_info("%s: dump_dsp_ddr_p: 0x%x, size: %d\n", __func__,
		init->dump_dsp_ddr_p, init->dump_dsp_ddr_bytes);

	if ((init->dump_ram1_bytes + init->dump_ram2_bytes + init->dump_ram3_bytes +
		init->dump_ram4_bytes + RAM_DUMP_OFFSET) > init->usedmem_size) {
		pr_err("%s: ram1 + ram2 + ram3 + ram4 + ipc + exception_info size > mem size(%d)!\n",
			__func__, init->usedmem_size);
		return 0;
	}

	if (!init->dump_enable)
		return 0;

	if (pm_runtime_get_sync(dev) < 0)
		return 0;

	if (!agdsp_can_access()) {
		pr_err("%s: agdsp can not access, skip ram dump\n", __func__);
		return 0;
	}

	if (init->dump_ram1_v && init->dump_ram1_bytes) {
		unalign_memcpy(buf, init->dump_ram1_v, init->dump_ram1_bytes);
		bytes = init->dump_ram1_bytes;
		pr_info("%s: dump_ram1: bytes = %d, total bytes = %d\n",
			__func__, init->dump_ram1_bytes, bytes);
	}

	if (init->dump_ram2_v && init->dump_ram2_bytes) {
		unalign_memcpy((char *)buf + bytes, init->dump_ram2_v,
			       init->dump_ram2_bytes);
		bytes += init->dump_ram2_bytes;
		pr_info("%s: dump_ram2: bytes = %d, total bytes = %d\n",
			__func__, init->dump_ram2_bytes, bytes);
	}

	if (init->dump_ram3_v && init->dump_ram3_bytes) {
		unalign_memcpy((char *)buf + bytes, init->dump_ram3_v,
			       init->dump_ram3_bytes);
		bytes += init->dump_ram3_bytes;
		pr_info("%s: dump_ram3: bytes = %d, total bytes = %d\n",
			__func__, init->dump_ram3_bytes, bytes);
	}

	if (init->dump_ram4_v && init->dump_ram4_bytes) {
		unalign_memcpy((char *)buf + bytes, init->dump_ram4_v,
			       init->dump_ram4_bytes);
		bytes += init->dump_ram4_bytes;
		pr_info("%s: dump_ram4: bytes = %d, total bytes = %d\n",
			__func__, init->dump_ram4_bytes, bytes);
	}

	pm_runtime_mark_last_busy(dev);
	pm_runtime_put_autosuspend(dev);

	return bytes;
}

static int audio_dsp_exception_info_dump(struct dsp_log_init_data *init, void *buf)
{
	int bytes = 0;

	pr_info("%s: dump_exception_info_p: 0x%x, size: %d\n",
		 __func__, init->dump_exception_info_p, init->dump_exception_info_bytes);

	bytes = (init->dump_exception_info_bytes > DSP_EXCEPTION_INFO_SIZE) ?
		DSP_EXCEPTION_INFO_SIZE : init->dump_exception_info_bytes;

	if (init->dump_exception_info_v && init->dump_exception_info_bytes) {
		unalign_memcpy(buf, init->dump_exception_info_v, bytes);
		pr_info("%s: dump_exception_info: bytes = %d\n",
			__func__, bytes);
	}

	return bytes;
}

static void adsp_memlog_print(struct dsp_log_device *dsp_log)
{
	int i;
	u32 *mem_log_addr;
	u32 last_log_pos;
	u32 log_print_count;
	u32 total_point_count;
	u32 max_print_count = MAX_PRINT_LOG_POINTS;

	if (!dsp_log)
		return;

	if (dsp_log->mem_log_addr_v) {
		last_log_pos = *((u32 *)dsp_log->mem_log_addr_v + 2);
		mem_log_addr = (u32 *)dsp_log->mem_log_addr_v + 3;
		total_point_count = (dsp_log->mem_log_size>>2) - 3;

		if (max_print_count > total_point_count)
			max_print_count = total_point_count;

		if (last_log_pos > total_point_count-1) {
			pr_err("last_log_pos error");
			last_log_pos = total_point_count-1;
		}

		pr_info("last_log_pos:%d,total:%d, max :%d\n", last_log_pos,
			total_point_count, max_print_count);

		log_print_count = (last_log_pos + 1) > max_print_count
			? max_print_count : (last_log_pos + 1);

		for (i = 0; i < max_print_count - log_print_count; i++) {
			pr_info("dsplog:%d:  %x\n", i,
			*(mem_log_addr + (total_point_count - 1)
				- (max_print_count - log_print_count)
				+ 1+i));
		}

		for (i = 0; i < log_print_count; i++) {
			pr_info("dsplog:%d:  %x\n", max_print_count
				- log_print_count + i,
				*(mem_log_addr + last_log_pos
					- log_print_count + 1+i));
		}
	}
}

static int audio_dsp_mem_dump(void *private, u32 is_timeout)
{
	u32 bytes = 0;
	struct dsp_log_device *dsp_log = private;
	struct dsp_log_init_data *init = NULL;

	if (!dsp_log)
		return -1;

	init = dsp_log->init;

	if (!init)
		return -1;

	bytes = aud_ipc_dump(init->dump_mem_addr_v, IPC_DUMP_SIZE);
	pr_info("%s: ipc dump bytes : %d", __func__, bytes);

	bytes = audio_dsp_exception_info_dump(init, init->dump_mem_addr_v + IPC_DUMP_SIZE);
	pr_info("%s: dsp exception info dump bytes : %d", __func__, bytes);

	bytes = audio_dsp_ram_copy(dsp_log->dev, init, (char *) init->dump_mem_addr_v
			+ RAM_DUMP_OFFSET);
	pr_info("%s: dsp mem dump bytes : %d", __func__, bytes);

	return bytes;
}

static int audio_dsp_log_dump(void *private, u32 is_timeout)
{
	struct dsp_log_device *dsp_log = private;
	struct dsp_log_init_data *init = NULL;

	if (!dsp_log)
		return -1;

	init = dsp_log->init;

	if (!init)
		return -1;

	pr_info("%s: mem_log_addr : %x, mem_log_size:%d", __func__,
			dsp_log->mem_log_addr, dsp_log->mem_log_size);

	adsp_memlog_print(dsp_log);

	return 0;
}

static ssize_t audio_dsp_mem_dump_read(struct dsp_log_sbuf *audio_buf,
	char __user *buf, size_t count, loff_t *ppos)
{
	int ret = 0;
	int rdsize = 0;
	loff_t pos = *ppos;
	int read_count = count;
	int dump_ram_size;

/*  below is the dump file layout: */
/*  IPC_dump  ++ Exception_Info ++ RAM1 ++ RAM2 ++ RAM3 ++ RAM4   ++   DSP_DDR_dump    */
/*    58K     ++       2K       ++  4K  ++ 128K ++ 256K ++ 64K    ++        11M        */
/*   |<-------- They are copied to dump_mem_addr ---------->|       |<- not cpoied ->| */
	dump_ram_size = audio_buf->dump_ram1_bytes + audio_buf->dump_ram2_bytes +
			audio_buf->dump_ram3_bytes + audio_buf->dump_ram4_bytes;

	/* in case of reading cross mem boundary */
	if ((dump_ram_size + RAM_DUMP_OFFSET) > audio_buf->usedmem_size) {
		pr_info("%s: dump_ram_size(%d) > usedmem_size(%d) - RAM_DUMP_OFFSET(%d)\n",
			__func__, dump_ram_size, audio_buf->usedmem_size, RAM_DUMP_OFFSET);
		dump_ram_size = audio_buf->usedmem_size - RAM_DUMP_OFFSET;
	}

	/* dump smsg & dsp ram here */
	if (pos < (dump_ram_size + RAM_DUMP_OFFSET)) {
		rdsize = (dump_ram_size + RAM_DUMP_OFFSET - pos) < read_count ?
			(dump_ram_size + RAM_DUMP_OFFSET - pos) : read_count;
		pr_debug("%s: pos = %lld, dump_ram_size = %d, RAM_DUMP_OFFSET = %d, read_count = %d, rdsize = %d\n",
			__func__, pos, dump_ram_size, RAM_DUMP_OFFSET, read_count, rdsize);
		if (unalign_copy_to_user(buf, (void *)
					 ((unsigned long)
					  (audio_buf->dump_mem_addr_v) +
					 (unsigned long)pos), rdsize)) {
			pr_err("dsp_log_read: failed to copy to user!\n");
			ret = -EFAULT;
			goto fail;
		} else {
			ret = rdsize;
		}
		*ppos += rdsize;
	/* dump dsp ddr here */
	} else if (pos < (dump_ram_size + RAM_DUMP_OFFSET + audio_buf->dump_dsp_ddr_bytes)) {
		rdsize = (dump_ram_size + RAM_DUMP_OFFSET + audio_buf->dump_dsp_ddr_bytes - pos) < read_count ?
			(dump_ram_size + RAM_DUMP_OFFSET + audio_buf->dump_dsp_ddr_bytes - pos) : read_count;
		pr_debug("%s: pos = %lld, dump_ram_size = %d, dsp_ddr_bytes = %d, read_count = %d, rdsize = %d\n",
			__func__, pos, dump_ram_size, audio_buf->dump_dsp_ddr_bytes, read_count, rdsize);
		if (unalign_copy_to_user(buf, (void *)
					 ((unsigned long)
					  (audio_buf->dump_dsp_ddr_v) +
					 (unsigned long)(pos - dump_ram_size - RAM_DUMP_OFFSET)), rdsize)) {
			pr_err("dsp_log_read: failed to copy to user!\n");
			ret = -EFAULT;
			goto fail;
		} else {
			ret = rdsize;
		}
		*ppos += rdsize;
	} else {
		pr_info("%s: pos = %lld, no data to read, maybe dump read has finished ?\n", __func__, pos);
		ret = 0;
	}

fail:
	return ret;
}

static ssize_t audio_dsp_read(struct file *filp,
		char __user *buf, size_t count, loff_t *ppos)
{
	struct dsp_log_sbuf *audio_buf = filp->private_data;
	int timeout = audio_buf->rw_timeout;
	int ret = 0;
	int rdsize = 0;
	loff_t pos = *ppos;
	int read_count = count;
	char __user *orig_buf = buf;

	if (audio_buf->need_packed) {
		if (count <= PACKET_HEADER_SIZE) {
			ret = -EFAULT;
			goto fail;
		}
		read_count = count - PACKET_HEADER_SIZE;
		buf = (u8 *) buf + PACKET_HEADER_SIZE;
	} else {
		read_count = count;
	}

	if (filp->f_flags & O_NONBLOCK)
		timeout = 0;

	if (audio_buf->dump_mem_addr_v && (audio_buf->dump_type == DSP_CALL_INFO)) {
		if (pos < audio_buf->usedmem_size) {
			rdsize = (audio_buf->usedmem_size - pos) < read_count ?
				(audio_buf->usedmem_size - pos) : read_count;
			if (unalign_copy_to_user(buf, (void *)
						 ((unsigned long)
						  (audio_buf->dump_mem_addr_v) +
						 (unsigned long)pos), rdsize)) {
				pr_err("dsp_log_read: failed to copy to user!\n");
				ret = -EFAULT;
				goto fail;
			} else {
				ret = rdsize;
			}
			/* there is no need update *ppos when dumping call info, */
			/* cause we always read from the beginning of memory. */
			/* ps. make sure memory size > read size */
		} else {
			ret = 0;
		}
	} else if (audio_buf->dump_mem_addr_v && (audio_buf->dump_type == DSP_MEM)) {
		ret = audio_dsp_mem_dump_read(audio_buf, buf, count, ppos);
		if (ret < 0) {
			pr_err("%s: audio_dsp_mem_dump_read error ret = %d\n", __func__, ret);
			goto fail;
		}
	} else {
		if (audio_buf->blk.length == 0) {
			ret = audio_sblock_receive(audio_buf->dst,
						   audio_buf->channel,
						   &audio_buf->blk, timeout);
			if (ret < 0) {
				pr_err("dsp_log_read: failed to receive block!\n");
				goto fail;
			}
			audio_buf->offset = 0;
		}
		rdsize = audio_buf->blk.length > read_count ?
			read_count : audio_buf->blk.length;

		if (unalign_copy_to_user(buf, (void *)(
			(size_t)audio_buf->blk.addr + audio_buf->offset),
			rdsize)) {
			pr_err("dsp_log: sblock_read: failed to copy to user!\n");
			ret = -EFAULT;
			goto fail;
		} else {
			audio_buf->blk.length -= rdsize;
			audio_buf->offset += rdsize;
			ret = rdsize;
		}
		if (audio_buf->blk.length == 0) {
			if (audio_sblock_release(audio_buf->dst,
				audio_buf->channel, &audio_buf->blk) < 0) {
				pr_err("dsp_log: failed to release block!\n");
				goto fail;
			}
		}
	}

	if ((ret > 0)  && (audio_buf->need_packed)) {
		u8 type = 0x1;

		if (audio_buf->dump_type == DSP_CHAR_LOG)
			type = 0;

		audio_dsp_add_headers(audio_buf->header_buf,
			ret,  type, audio_buf->sn_number);
		audio_buf->sn_number++;
		if (unalign_copy_to_user(orig_buf,
			audio_buf->header_buf,
			PACKET_HEADER_SIZE)) {
			pr_err(" dsp log add packet header failed\n");
			ret = -EFAULT;
			goto fail;
		}
	}

fail:
	return ret;
}

static ssize_t audio_dsp_write(struct file *filp,
		const char __user *buf, size_t count, loff_t *ppos)
{

	struct dsp_log_sbuf *audio_buf = filp->private_data;
	struct sblock blk = {0};
	int timeout = audio_buf->rw_timeout;
	int ret = 0;
	int wrsize = 0;
	int pos = 0;
	size_t len = count;

	if (filp->f_flags & O_NONBLOCK)
		timeout = 0;
	ret = audio_sblock_get(audio_buf->dst,
		audio_buf->channel, &blk, timeout);
	if (ret < 0) {
		pr_err("%s: sblock_write: failed to get block!\n", __func__);
		return ret;
	}

	wrsize = (blk.length > len ? len : blk.length);
	pr_debug("%s: sblock_write: blk_len %d, count %zd, wsize %d\n",
		__func__, blk.length, len, wrsize);
	if (unalign_copy_from_user(blk.addr, buf + pos, wrsize)) {
		pr_err("%s: sblock_write: failed to copy from user!\n",
		       __func__);
		ret = -EFAULT;
	} else {
		blk.length = wrsize;
		len -= wrsize;
		pos += wrsize;
	}

	if (audio_sblock_send(audio_buf->dst,
		audio_buf->channel, &blk)) {
		pr_err("%s: sblock_write: failed to send block!", __func__);
	}

	pr_debug("%s: sblock_write len= %zu, ret= %d\n", __func__, len, ret);

	return count - len;
}

static int audio_dsp_pcm_set_get_point_handler(struct dsp_log_sbuf *audio_buf,
	unsigned int cmd, unsigned long arg)
{
	struct aud_smsg smsg;
	int ret;

	if (cmd == DSPLOG_CMD_PCM_SET_POINT) {
		if (copy_from_user(&smsg, (void __user *)arg, sizeof(smsg)))
			return -EINVAL;
		pr_info("%s: dsp pcm point set 0x%x, 0x%x, 0x%x, 0x%x\n", __func__,
			smsg.parameter0, smsg.parameter1, smsg.parameter2, smsg.parameter3);
		ret = aud_send_cmd_no_wait(audio_buf->ctrl_channel, AUDIO_DUMP_PCM_SET_POINT,
			smsg.parameter0, smsg.parameter1, smsg.parameter2, smsg.parameter3);
		if (ret < 0) {
			pr_err("%s: fail to send AT command to dsp  %d\n",
				__func__, ret);
			return -EIO;
		}
		pr_info("dsp_log : %s send DSPLOG_CMD_PCM_SET_POINT successfully\n", __func__);
		return 0;
	}
	if (cmd == DSPLOG_CMD_PCM_GET_POINT) {
		ret = aud_send_cmd_no_param_result(audio_buf->ctrl_channel,
			AUDIO_DUMP_PCM_GET_POINT, 0, 0, 0, 0, msecs_to_jiffies(3000), &smsg);
		if (ret < 0) {
			pr_err("%s: fail to send AT command to dsp  %d\n",
				__func__, ret);
			return -EIO;
		}
		pr_info("%s: dsp pcm point get 0x%x, 0x%x, 0x%x, 0x%x\n", __func__,
			smsg.parameter0, smsg.parameter1, smsg.parameter2, smsg.parameter3);
		if (copy_to_user((void __user *)arg, &smsg, sizeof(smsg)))
			return -EINVAL;

		pr_info("dsp_log : %s send DSPLOG_CMD_PCM_GET_POINT successfully\n", __func__);
		return 0;
	}
	return -EINVAL;
}

static long audio_dsp_ioctl(struct file *filp,
	unsigned int cmd, unsigned long arg)
{
	struct dsp_log_sbuf *audio_buf = filp->private_data;
	struct dsp_log_device *dev_res;
	struct dsp_log_init_data *init;
	int ret = 0;
	u32 in_arg = 0;
	u32 mem_addr = 0;

	if (!audio_buf)
		return -EFAULT;
	dev_res = audio_buf->dev_res;
	if (!dev_res)
		return -EFAULT;

	if (audio_buf->ctrl_channel < 0) {
		pr_err("dsp_log %s: fail to send AT command to dsp, ctrl_channel is %d\n",
			__func__, audio_buf->ctrl_channel);
		return -EIO;
	}

	pr_info("%s: cmd = 0x%x, name = %s\n", __func__, cmd, audio_buf->dev_res->init->name);
	switch (cmd) {
	case DSPLOG_CMD_LOG_ENABLE:
		pr_info(" dsp log enable %ld, audio_buf->channel: %d\n",
				arg, audio_buf->channel);
		ret = aud_send_cmd_no_wait(audio_buf->ctrl_channel,
			SBLOCK_TYPE_TPLOG, (u32)arg, 0, 0, 0);
		if (ret < 0) {
			pr_err("dsp_log %s: fail to send AT command to dsp  %d\n",
				__func__, ret);
			return -EIO;
		}
		pr_info("dsp_log : %s send enable successfully\n", __func__);
		break;
//	case DSPLOG_CMD_LOG_PATH_SET:
//		pr_info(" dsp log path set %ld\n", arg);
//		break;
//	case DSPLOG_CMD_PCM_PATH_SET:
//		pr_info(" dsp pcm path set %ld\n", arg);
//		break;
	case DSPLOG_CMD_SET_TIME:
		ret = audio_dsp_log_set_time_ioctl_handler(arg);
		break;
	case DSPLOG_CMD_PCM_ENABLE:
		pr_info(" dsp pcm enable set %ld\n", arg);
		ret = aud_send_cmd_no_wait(audio_buf->ctrl_channel,
			SBLOCK_TYPE_DUMP, (u32)arg, 0, 0, 0);
		if (ret < 0) {
			pr_err("%s: fail to send AT command to dsp  %d\n",
				__func__, ret);
			return -EIO;
		}
		pr_info("dsp_log : %s send enable successfully\n", __func__);
		break;
	case DSPLOG_CMD_DSPASSERT:
		pr_info(" dsp assert set %ld\n", arg);
		mutex_lock(&audio_buf->dev_res->mutex);
		audio_buf->dev_res->dsp_assert = (int)arg;
		if (audio_buf->dev_res->dsp_assert == true)
			wake_up_interruptible_all(audio_buf->wait);
		mutex_unlock(&audio_buf->dev_res->mutex);
		break;
	case DSPLOG_CMD_LOG_PACKET_ENABLE:
		audio_buf->need_packed = (int)arg;
		break;
	case DSPLOG_CMD_DSPDUMP_ENABLE:
		audio_buf->dev_res->init->dump_enable = (u32)arg;
		break;
	case DSPLOG_CMD_MEMORYLOG_ENABLE:
		in_arg = (u32)arg;
		mutex_lock(&dev_res->mutex);
		if (!in_arg) {
			pr_info("DSP_LOG_TO_MEMORY_DISABLE:addr:%x, size_bytes:%d, ctrl-channel:%d\n",
				(u32)dev_res->mem_log_addr, dev_res->mem_log_size, audio_buf->ctrl_channel);
			ret = aud_send_cmd_no_wait(audio_buf->ctrl_channel,
				AUDIO_DUMP_MEMORY_LOG_ENABLE, 0, 0, 0, 0);
			if (dev_res->mem_log_addr) {
				audio_mem_free(DDR32,
						(u32)dev_res->mem_log_addr,
						dev_res->mem_log_size);
				dev_res->mem_log_addr = 0;
				dev_res->mem_log_size = 0;
				audio_mem_unmap(dev_res->mem_log_addr_v);
				dev_res->mem_log_addr_v = NULL;
			}
		} else {
			if (in_arg > MAX_MEMORY_LOG_BUFFER_SIZE)
				in_arg = MAX_MEMORY_LOG_BUFFER_SIZE;
			if (dev_res->mem_log_addr) {
				audio_mem_free(DDR32,
						(u32)dev_res->mem_log_addr,
						dev_res->mem_log_size);
				dev_res->mem_log_addr = 0;
				dev_res->mem_log_size = 0;
				audio_mem_unmap(
					(const void *)dev_res->mem_log_addr_v);
				dev_res->mem_log_addr_v = NULL;
			}
			mem_addr = audio_mem_alloc(DDR32, (u32 *)&in_arg);
			if (mem_addr) {
				dev_res->mem_log_addr = mem_addr;
				dev_res->mem_log_addr_v = (u32 *)audio_mem_vmap(
					(phys_addr_t)mem_addr, in_arg, 0);
				dev_res->mem_log_size = in_arg;
				mem_addr = audio_addr_ap2dsp(DDR32,
						mem_addr, false);
				ret = aud_send_cmd_no_wait(
						audio_buf->ctrl_channel,
						AUDIO_DUMP_MEMORY_LOG_ENABLE,
						(u32)mem_addr, in_arg, 0, 0);
			}
			pr_info("DSP_LOG_TO_MEMORY_ENABLE:addr:%x, size_bytes:%d\n",
				(u32)mem_addr, in_arg);
		}
		mutex_unlock(&dev_res->mutex);
		break;
	case DSPLOG_CMD_CALL_INFO_ENABLE:
		pr_info("call_info : %ld, audio_buf->channel: %d\n",
				arg, audio_buf->channel);
		in_arg = arg ? audio_buf->usedmem_size : DUMP_CALL_INFO_DISABLE;
		ret = aud_send_cmd_no_wait(audio_buf->channel, AUDIO_DUMP_CALL_INFO,
				(u32)audio_buf->dump_mem_dsp, in_arg, 0, 0);
		if (ret < 0) {
			pr_err("%s: fail to send AT command to dsp  %d\n",
				__func__, ret);
			return -EIO;
		}
		pr_info("call_info : %s send %s successfully, mem_addr_dsp:0x%x, mem_size:0x%x\n",
			__func__, arg ? "enable" : "disable",
			audio_buf->dump_mem_dsp, audio_buf->usedmem_size);
		break;
	case DSPLOG_CMD_CALL_INFO_SET_SIZE:
		init = audio_buf->dev_res->init;

		mutex_lock(&dev_res->mutex);
		/* release old mem */
		audio_mem_free(init->usedmem_type, init->dump_mem_addr, init->usedmem_size);
		init->dump_mem_addr = 0;

		init->usedmem_size = arg;
		mem_addr = audio_mem_alloc(
			init->usedmem_type,
			&init->usedmem_size);
		if ((mem_addr == 0) || (init->usedmem_size == 0)) {
			pr_err("Failed to create sblock with addr: %x\n",
				mem_addr);
			return -ENOMEM;
		}
		init->dump_mem_addr = mem_addr;
		pr_info("aud_dsp_addr: mem: dsp space mem_addr %x\n", mem_addr);
		if (init->usedmem_size) {
			init->dump_mem_addr_v =
				(void *)audio_mem_vmap(
					(u32)init->dump_mem_addr,
					init->usedmem_size, 1);
			memset_io(init->dump_mem_addr_v, 0, init->usedmem_size);
		}
		/* used for dumping call info */
		init->dump_mem_dsp = audio_addr_ap2dsp(init->usedmem_type,
						init->dump_mem_addr, false);

		audio_buf->dump_mem_dsp = init->dump_mem_dsp;
		audio_buf->dump_mem_addr_v = init->dump_mem_addr_v;
		audio_buf->usedmem_size = init->usedmem_size;

		ret = aud_send_cmd_no_wait(audio_buf->channel, AUDIO_DUMP_CALL_INFO,
				(u32)audio_buf->dump_mem_dsp, audio_buf->usedmem_size, 0, 0);
		if (ret < 0) {
			pr_err("%s: fail to send AT command to dsp  %d\n",
				__func__, ret);
			return -EIO;
		}
		pr_info("call_info : %s change size successfully, mem_addr_dsp:0x%x, mem_size:0x%x\n",
			__func__, audio_buf->dump_mem_dsp, audio_buf->usedmem_size);
		mutex_unlock(&dev_res->mutex);
		break;
	case DSPLOG_CMD_PCM_SET_POINT:
	case DSPLOG_CMD_PCM_GET_POINT:
		return audio_dsp_pcm_set_get_point_handler(audio_buf, cmd, arg);
	case DSPLOG_CMD_SET_RW_TIMEOUT:
		audio_buf->rw_timeout = (int)msecs_to_jiffies(arg);
		pr_info("%s: DSPLOG_CMD_SET_RW_TIMEOUT = %d, to jiffies = %d\n",
			__func__, (int)arg, audio_buf->rw_timeout);
		break;
	default:
		return -EINVAL;
	}

	return ret;
}

static inline void audio_dsp_destroy_pdata(struct dsp_log_init_data **init)
{
	struct dsp_log_init_data *pdata = *init;

	if (!pdata)
		return;

	audio_sblock_destroy(pdata->dst, pdata->channel);
	kfree(pdata);
	*init = NULL;
}

static const struct file_operations dsp_log_tp_fops = {
	.open		= audio_dsp_open,
	.release		= audio_dsp_release,
	.read			= audio_dsp_read,
	.write		= audio_dsp_write,
	.poll			= audio_dsp_poll,
	.unlocked_ioctl	= audio_dsp_ioctl,
	.compat_ioctl = audio_dsp_ioctl,
	.owner		= THIS_MODULE,
};

static int audio_dsp_parse_mem_dt(struct device_node *np,
				  struct dsp_log_init_data *pdata)
{
	int ret = 0;
	u32 val_arr[8] = {0};

	ret = of_property_read_u32(np, "sprd-usemem-bytes",
				   &pdata->usedmem_size);
	if (ret) {
		pr_info("%s no sprd-usemem-type\n", __func__);
		return ret;
	}
	pr_info("sprd-usemem-bytes %d\n", pdata->usedmem_size);

	/* dspdump-ram */
	if (of_property_read_u32_array(np, "sprd,dspdump-ram", &val_arr[0], 8))
		return 0;
	pdata->dump_ram1_p = val_arr[0];
	pdata->dump_ram1_bytes = val_arr[1];
	if (pdata->dump_ram1_bytes) {
		pdata->dump_ram1_v = audio_mem_vmap(pdata->dump_ram1_p,
						pdata->dump_ram1_bytes, 1);
	}
	pdata->dump_ram2_p = val_arr[2];
	pdata->dump_ram2_bytes = val_arr[3];
	if (pdata->dump_ram2_bytes) {
		pdata->dump_ram2_v = audio_mem_vmap(pdata->dump_ram2_p,
						pdata->dump_ram2_bytes, 1);
	}

	pdata->dump_ram3_p = val_arr[4];
	pdata->dump_ram3_bytes = val_arr[5];
	if (pdata->dump_ram3_bytes) {
		pdata->dump_ram3_v = audio_mem_vmap(pdata->dump_ram3_p,
						pdata->dump_ram3_bytes, 1);
	}

	pdata->dump_ram4_p = val_arr[6];
	pdata->dump_ram4_bytes = val_arr[7];
	if (pdata->dump_ram4_bytes) {
		pdata->dump_ram4_v = audio_mem_vmap(pdata->dump_ram4_p,
						pdata->dump_ram4_bytes, 1);
	}

	/* dspdump-ddr */
	if (of_property_read_u32_array(np, "sprd,dspdump-ddr", &val_arr[0], 2))
		return 0;
	pdata->dump_dsp_ddr_p = val_arr[0];
	pdata->dump_dsp_ddr_bytes = val_arr[1];
	if (pdata->dump_dsp_ddr_bytes) {
		pdata->dump_dsp_ddr_v = audio_mem_vmap(pdata->dump_dsp_ddr_p,
						pdata->dump_dsp_ddr_bytes, 1);
	}

	/* dspdump-exception_info */
	if (of_property_read_u32_array(np, "sprd,dspdump-exception_info", &val_arr[0], 2))
		return 0;
	pdata->dump_exception_info_p = val_arr[0];
	pdata->dump_exception_info_bytes = val_arr[1];
	if (pdata->dump_exception_info_bytes) {
		pdata->dump_exception_info_v = audio_mem_vmap(pdata->dump_exception_info_p,
						pdata->dump_exception_info_bytes, 1);
	}

	pr_info("%s: dsp_mem_dump:  dump_ram1_p:0x%x, size:%d\n",
		__func__, pdata->dump_ram1_p, pdata->dump_ram1_bytes);
	pr_info("%s: dsp_mem_dump:  dump_ram2_p:0x%x, size:%d\n",
		__func__, pdata->dump_ram2_p, pdata->dump_ram2_bytes);
	pr_info("%s: dsp_mem_dump:  dump_ram3_p:0x%x, size:%d\n",
		__func__, pdata->dump_ram3_p, pdata->dump_ram3_bytes);
	pr_info("%s: dsp_mem_dump:  dump_ram4_p:0x%x, size:%d\n",
		__func__, pdata->dump_ram4_p, pdata->dump_ram4_bytes);
	pr_info("%s: dsp_mem_dump:  dump_ddr_p:0x%x, size:%d\n",
		__func__, pdata->dump_dsp_ddr_p, pdata->dump_dsp_ddr_bytes);
	pr_info("%s: dsp_mem_dump:  dump_exception_info_p:0x%x, size:%d\n",
		__func__, pdata->dump_exception_info_p, pdata->dump_exception_info_bytes);

	return ret;
}

static const struct of_device_id audio_dsp_table[] = {
	{.compatible = "unisoc,audio_dsp_log",
		.data = (void *)DSP_LOG},
	{.compatible = "unisoc,audio_dsp_pcm",
		.data = (void *)DSP_PCM},
	{.compatible = "unisoc,audio_dsp_mem",
		.data = (void *)DSP_MEM},
	{.compatible = "unisoc,audio_dsp_call_info",
		.data = (void *)DSP_CALL_INFO},
	{.compatible = "unisoc,audio_dsp_char_log",
		.data = (void *)DSP_CHAR_LOG},
	{.compatible = "unisoc,audio_dsp_hot_word",
		.data = (void *)DSP_HOT_WORD},
	{.compatible = "unisoc,audio_dsp_test1",
		.data = (void *)DSP_TEST1},
	{.compatible = "unisoc,audio_dsp_test2",
		.data = (void *)DSP_TEST2},
	{ },
};

static int audio_dsp_set_dump_type(struct dsp_log_init_data *pdata, long type)
{
	switch (type) {
	case DSP_LOG:
		strncpy(pdata->name, "audio_dsp_log", SPRD_MAX_NAME_LEN);
		strncpy(pdata->dump_content, "log", SPRD_MAX_NAME_LEN);
		pdata->dump_type = DSP_LOG;
		break;
	case DSP_PCM:
		strncpy(pdata->name, "audio_dsp_pcm", SPRD_MAX_NAME_LEN);
		strncpy(pdata->dump_content, "pcm", SPRD_MAX_NAME_LEN);
		pdata->dump_type = DSP_PCM;
		break;
	case DSP_MEM:
		strncpy(pdata->name, "audio_dsp_mem", SPRD_MAX_NAME_LEN);
		strncpy(pdata->dump_content, "memory", SPRD_MAX_NAME_LEN);
		pdata->dump_type = DSP_MEM;
		break;
	case DSP_CALL_INFO:
		strncpy(pdata->name, "audio_dsp_call_info", SPRD_MAX_NAME_LEN);
		strncpy(pdata->dump_content, "call_info", SPRD_MAX_NAME_LEN);
		pdata->dump_type = DSP_CALL_INFO;
		break;
	case DSP_CHAR_LOG:
		strncpy(pdata->name, "audio_dsp_char_log", SPRD_MAX_NAME_LEN);
		strncpy(pdata->dump_content, "char_lg", SPRD_MAX_NAME_LEN);
		pdata->dump_type = DSP_CHAR_LOG;
		break;
	case DSP_HOT_WORD:
		strscpy(pdata->name, "audio_dsp_hot_word", SPRD_MAX_NAME_LEN);
		strscpy(pdata->dump_content, "hot_word", SPRD_MAX_NAME_LEN);
		pdata->dump_type = DSP_HOT_WORD;
		break;
	case DSP_TEST1:
		strscpy(pdata->name, "audio_dsp_test1", SPRD_MAX_NAME_LEN);
		strscpy(pdata->dump_content, "dsp_test1", SPRD_MAX_NAME_LEN);
		pdata->dump_type = DSP_TEST1;
		break;
	case DSP_TEST2:
		strscpy(pdata->name, "audio_dsp_test2", SPRD_MAX_NAME_LEN);
		strscpy(pdata->dump_content, "dsp_test2", SPRD_MAX_NAME_LEN);
		pdata->dump_type = DSP_TEST2;
		break;
	default:
		pr_err("%s not supported type %ld\n", __func__, type);
		pdata->dump_type = DSP_ERR;
		return -EINVAL;
	}

	return 0;
}

static int audio_dsp_parse_dt(
	struct dsp_log_init_data *init,
	struct device *dev)
{
	struct device_node *np = dev->of_node;
	struct dsp_log_init_data *pdata = init;
	int ret;
	const struct of_device_id *of_id;
	long type;

	of_id = of_match_node(audio_dsp_table, np);
	if (!of_id) {
		pr_err("%s Get device id failed deffer!\n", __func__);
		ret = -EPROBE_DEFER;
		goto error;
	}
	type = (long)of_id->data;

	ret = of_property_read_u32(np, "sprd-usemem-type",
		&pdata->usedmem_type);
	if (ret) {
		pr_info("%s no sprd-usemem-type\n", __func__);
		goto error;
	}
	ret = of_property_read_u8(np, "sprd-dst", &pdata->dst);
	if (ret) {
		pr_info("%s no sprd-dst\n", __func__);
		goto error;
	}
	ret = of_property_read_u8(np, "sprd-channel", &pdata->channel);
	if (ret) {
		pr_info("%s no sprd-channel\n", __func__);
		goto error;
	}
	ret = of_property_read_u8(np, "sprd-ctrl-channel", (u8 *)&pdata->ctrl_channel);
	if (ret) {
		pr_info("%s no sprd-ctrl-channel\n", __func__);
		pdata->ctrl_channel = -1;
	}

	ret = audio_dsp_set_dump_type(pdata, type);
	if (ret)
		return ret;

	if (pdata->dump_type == DSP_MEM) {
		ret = audio_dsp_parse_mem_dt(np, pdata);
		if (ret)
			goto error;
	} else if (pdata->dump_type == DSP_CALL_INFO) {
		ret = of_property_read_u32(np, "sprd-usemem-bytes",
						&pdata->usedmem_size);
		if (ret) {
			pr_info("%s, no sprd-usemem-bytes\n", __func__);
			goto error;
		}
	} else {
		ret = of_property_read_u32(np, "sprd-txblocknum",
					   &pdata->txblocknum);
		if (ret)
			pr_info("%s, no sprd-txblocknum\n", __func__);
		ret = of_property_read_u32(np, "sprd-txblocksize",
					   &pdata->txblocksize);
		if (ret)
			pr_info("%s, no sprd-txblocknum\n", __func__);
		ret = of_property_read_u32(np, "sprd-rxblocknum",
					   &pdata->rxblocknum);
		if (ret)
			pr_info("%s, no sprd-rxblocknum\n", __func__);
		ret = of_property_read_u32(np, "sprd-rxblocksize",
					   &pdata->rxblocksize);
		if (ret)
			pr_info("%s, no sprd-rxblocksize\n", __func__);
	}

	return 0;
error:
	pr_err("%s failed", __func__);

	return ret;
}

static int audio_dsp_mem_alloc(struct dsp_log_init_data *init)
{
	u32  mem_addr = 0;

	mem_addr = audio_mem_alloc(
			init->usedmem_type,
			&init->usedmem_size);
	pr_info("aud_dsp_addr: mem: mem type %d, mem_addr %x\n",
		init->usedmem_type, mem_addr);
	if ((mem_addr == 0) || (init->usedmem_size == 0)) {
		kfree(init);
		pr_err("Failed to create sblock with addr: %x\n",
			mem_addr);
		return -ENOMEM;
	}
	/* mem_addr = audio_iram_addr_ap2dsp(mem_addr); */
	init->dump_mem_addr = mem_addr;
	pr_info("aud_dsp_addr: mem: dsp space mem_addr %x\n", mem_addr);
	/* thread = kthread_create(dsp_mem_thread, init, */
	/* "sblock-%d-%d-", init->dst,init->channel); */
	/* wake_up_process(thread); */

	if (init->usedmem_size) {
		init->dump_mem_addr_v =
			(void *)audio_mem_vmap(
				(u32)init->dump_mem_addr,
				init->usedmem_size, 1);
		memset_io(init->dump_mem_addr_v, 0, init->usedmem_size);
	}
	/* used for dumping call info */
	init->dump_mem_dsp = audio_addr_ap2dsp(init->usedmem_type,
					init->dump_mem_addr, false);

	return 0;
}

/*
 * cdev interfaces:
 * /dev/audio_dsp_* [rw] [userspace]
 */
static int audio_dsp_probe(struct platform_device *pdev)
{
	struct dsp_log_init_data *init = pdev->dev.platform_data;
	struct dsp_log_device *dsp_log;
	dev_t devid;
	int rval;

	/* struct task_struct	*thread; */
	pr_info("%s in\n", __func__);
	/* parse dt
	 * confirm txbuffer, rxbuffer,their controls pointers, and target id
	 */
	if (!pdev->dev.of_node) {
		pr_err("%s defer\n", __func__);
		return -EPROBE_DEFER;
	}

	if (g_audio_dsp_dump.dsp_dump_init == false) {
		mutex_init(&g_audio_dsp_dump.mutex);
		g_audio_dsp_dump.dsp_dump_init = true;
	}

	init = kzalloc(sizeof(struct dsp_log_init_data), GFP_KERNEL);
	if (!init)
		return -ENOMEM;

	rval = audio_dsp_parse_dt(init, &pdev->dev);
	if (rval) {
		kfree(init);
		pr_err("Failed to parse dsp_log device tree, ret=%d\n",
		rval);
		return rval;
	}

	pr_info("%s:name=%s, dst=%hhu, channel=%hhu\n",
		__func__, init->name, init->dst, init->channel);
	pr_info("txblocknum=%u,txblocksize=%u rxblocknum=%u,rxblocksize=%u\n",
		init->txblocknum, init->txblocksize,
		init->rxblocknum, init->rxblocksize);

	if (init->txblocknum || init->rxblocknum) {
		pr_info("begin to creat sblock\n");
		rval = audio_sblock_init(init->dst, init->channel,
			init->txblocknum, init->txblocksize,
			init->rxblocknum, init->rxblocksize,
			init->usedmem_type);
		if (rval != 0) {
			pr_err("Failed to create sblock: %d\n", rval);
			kfree(init);
			init = NULL;
			return rval;
		}
	} else if (init->channel) {
		rval = aud_ipc_ch_open(init->channel);
		if (rval != 0) {
			pr_err("Failed to open channel : %d, ret:%d\n",
					init->channel, rval);
			kfree(init);
			init = NULL;
			return rval;
		}
		pr_info("channel %d open ok\n", init->channel);
	}

	if (init->ctrl_channel >= 0) {
		rval = aud_ipc_ch_open(init->ctrl_channel);
		pr_info("open ctrl channel : %d, ret:%d\n",
					init->ctrl_channel, rval);
	}

	if ((init->dump_type == DSP_MEM) ||
			(init->dump_type == DSP_CALL_INFO)) {
		rval = audio_dsp_mem_alloc(init);
		if (rval)
			return rval;
	}

	dsp_log = kzalloc(sizeof(struct dsp_log_device), GFP_KERNEL);
	if (dsp_log == NULL) {
		audio_dsp_destroy_pdata(&init);
		pr_err("Failed to allocate audio_pipe_device\n");
		return -ENOMEM;
	}

	dsp_log->init = init;
	mutex_init(&dsp_log->mutex);
	init_waitqueue_head(&dsp_log->mem_ready_wait);

	rval = alloc_chrdev_region(&devid, 0, 1, init->name);
	if (rval != 0) {
		mutex_destroy(&dsp_log->mutex);
		dsp_log->init = NULL;
		kfree(dsp_log);
		audio_dsp_destroy_pdata(&init);
		pr_err("Failed to alloc dsp_log chrdev\n");
		return rval;
	}
	cdev_init(&(dsp_log->cdev), &dsp_log_tp_fops);
	rval = cdev_add(&(dsp_log->cdev), devid, 1);
	if (rval != 0) {
		mutex_destroy(&dsp_log->mutex);
		dsp_log->init = NULL;
		kfree(dsp_log);
		unregister_chrdev_region(devid, 1);
		audio_dsp_destroy_pdata(&init);
		pr_err("Failed to add audio_pipe cdev\n");
		return rval;
	}
	dsp_log->major = MAJOR(devid);
	dsp_log->minor = MINOR(devid);
	dsp_log->dev = &pdev->dev;

	device_create(audio_dsp_class, NULL,
			MKDEV(dsp_log->major, dsp_log->minor),
			NULL, "%s", init->name);
	platform_set_drvdata(pdev, dsp_log);
	if (init->dump_type == DSP_MEM) {
		aud_smsg_register_log_dump_func(audio_dsp_log_dump,
				  (void *)dsp_log);
		aud_smsg_register_mem_dump_func(audio_dsp_mem_dump,
				  (void *)dsp_log);
		pm_runtime_set_active(&pdev->dev);
		pm_runtime_irq_safe(&pdev->dev);
		pm_runtime_enable(&pdev->dev);
		dev_info(&pdev->dev, "<-- agdsp_pd is enabled for THIS device now\n");
	}
	if (init->dump_type == DSP_LOG) {
		agdsp_register_send_timestamp_to_dsp(
				audio_dsp_send_time_to_dsp,
				(void *)dsp_log);
	}
	pr_info("dsp_log_tp_probe success name = %s\n", init->name);

	return 0;
}

static void audio_dsp_remove(struct platform_device *pdev)
{
	int rval;
	struct dsp_log_device *dsp_log = platform_get_drvdata(pdev);

	if (!dsp_log)
		return;

	if (dsp_log->init
		&& dsp_log->init->channel) {
		rval = aud_ipc_ch_close(dsp_log->init->channel);
		if (rval != 0)
			pr_err("Failed to close channel : %d, ret:%d\n",
				dsp_log->init->channel, rval);
	}

	if (dsp_log->mem_log_addr) {
		audio_mem_free(DDR32,
				(u32)dsp_log->mem_log_addr,
				dsp_log->mem_log_size);
		dsp_log->mem_log_addr = 0;
		dsp_log->mem_log_size = 0;
		audio_mem_unmap(dsp_log->mem_log_addr_v);
		dsp_log->mem_log_addr_v = NULL;
	}

	cdev_del(&(dsp_log->cdev));
	unregister_chrdev_region(
		MKDEV(dsp_log->major, dsp_log->minor), 1);
	audio_dsp_destroy_pdata(&dsp_log->init);
	kfree(dsp_log);
	platform_set_drvdata(pdev, NULL);

}

int audio_dsp_dump_creat_class(void)
{
	audio_dsp_class = class_create("sprd_audio_dsp_dump");
	if (IS_ERR(audio_dsp_class))
		return PTR_ERR(audio_dsp_class);
	return 0;
}
EXPORT_SYMBOL(audio_dsp_dump_creat_class);

void audio_dsp_dump_destory_class(void)
{
	class_destroy(audio_dsp_class);
}
EXPORT_SYMBOL(audio_dsp_dump_destory_class);

struct platform_driver audio_dsp_dump_driver = {
	.driver = {
		.owner = THIS_MODULE,
		.name = "sprd_audio_dsp_dump",
		.of_match_table = audio_dsp_table,
	},
	.probe = audio_dsp_probe,
	.remove = audio_dsp_remove,
};

MODULE_AUTHOR("SPRD");
MODULE_DESCRIPTION("SIPC/AUDIO_PIPE driver");
MODULE_LICENSE("GPL");
