/* Offline driver fixture. File I/O and the firmware reply are controlled by the test. */
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#define RF_WRITE_FILE_GKI
#define FW_RF_CALIB_FILE "aic_rf_calib.bin"
#define RWNX_DBG(...)
#define AICWFDBG(...)
#define printk(...)
#define pr_err(...)
#define pr_warn(...) (++warnings)
#define spin_lock_bh(lock) ((void)0)
#define spin_unlock_bh(lock) ((void)0)
typedef uint32_t u32_l;
typedef uint8_t u8_l;
typedef uint16_t u16;
#if defined(__APPLE__)
typedef off_t loff_t;
#endif
typedef struct { int enable, xtal_cap, xtal_cap_fine; } xtal_cap_conf_t;
#define get_userconfig_xtal_cap(p) ((void)0)
enum { PRODUCT_ID_AIC8801, PRODUCT_ID_AIC8800DC, PRODUCT_ID_AIC8800DW,
       PRODUCT_ID_AIC8800D80, PRODUCT_ID_AIC8800D80X2 };
/* WIRE_TYPES */
struct sdio_dev { int chipid; };
struct rwnx_hw { struct sdio_dev *sdiodev; bool rf_calib_ready; unsigned char rf_calib_buffer[536]; };
struct rwnx_cfm_bounds { u16 capacity, received; };
struct file { int size; };
static struct file file;
char aic_fw_path[200] = "/odm/firmware/aic8800";
static int opens, warnings, file_error, read_len, request_error;
static bool expect_set;
static u16 reply_size;
#define IS_ERR(f) ((intptr_t)(f) < 0)
#define PTR_ERR(f) ((intptr_t)(f))
#define file_inode(f) (f)
#define i_size_read(f) ((f)->size)
#define filp_close(f, unused) ((void)0)
static struct file *filp_open(const char *path, int flags, int mode)
{
	assert(!strcmp(path, "/odm/firmware/aic8800/aic_rf_calib.bin"));
	opens++;
	return file_error ? (struct file *)(intptr_t)-file_error : &file;
}
static ssize_t kernel_read(struct file *f, void *dest, size_t size, loff_t *pos)
{
	if (read_len > 0)
		memset(dest, 0x33, read_len);
	return read_len;
}
#define rwnx_msg_zalloc(id, task, src, size) calloc(1, size)
#define rwnx_send_msg(hw, req, wait, id, cfm) (free(req), -EINVAL)
#define MM_SET_RF_CALIB_CFM 1
static int rwnx_send_msg_bounded(struct rwnx_hw *hw, struct mm_set_rf_calib_req_v2 *req,
				 int wait, int id, struct mm_set_rf_calib_cfm_v2 *cfm,
				 struct rwnx_cfm_bounds *bounds)
{
	assert(bounds->capacity == 568 && wait && id == MM_SET_RF_CALIB_CFM);
	assert(req->cal_res.magic_num == (expect_set ? DRIVER_SET_WIFI_CALRES_MAGIC_NUM :
						       DRIVER_GET_WIFI_CALRES_MAGIC_NUM));
	assert(req->cal_res.info_flag == (expect_set ? 0x4f : 0));
	assert(req->cal_res.calib_flag == (expect_set ? 0 : 0x4f));
	const unsigned char *data = (void *)req->cal_res.res_data;
	for (size_t i = 0; i < sizeof(req->cal_res.res_data); i++)
		assert(data[i] == (expect_set ? 0x33 : 0));
	free(req);
	if (request_error)
		return request_error;
	/* PRODUCTION_COPY */
	return 0;
}
struct wiphy { struct rwnx_hw *hw; };
struct wireless_dev { int unused; };
struct sk_buff { unsigned char bytes[536]; };
static bool alloc_fails, put_fails;
#define wiphy_priv(wiphy) ((wiphy)->hw)
#define nla_total_size(size) ((size) + 4)
#define LOGGER_ATTRIBUTE_GET_RF_CALIB 1
#define kfree_skb(skb) free(skb)
static struct sk_buff *cfg80211_vendor_cmd_alloc_reply_skb(struct wiphy *wiphy, size_t size)
{
	assert(size == 540);
	return alloc_fails ? NULL : malloc(sizeof(struct sk_buff));
}
static int nla_put(struct sk_buff *skb, int attr, size_t len, const void *data)
{
	assert(attr == LOGGER_ATTRIBUTE_GET_RF_CALIB && len == sizeof(skb->bytes));
	if (put_fails)
		return -EMSGSIZE;
	memcpy(skb->bytes, data, len);
	return 0;
}
static int cfg80211_vendor_cmd_reply(struct sk_buff *skb)
{
	for (size_t i = 0; i < sizeof(skb->bytes); i++)
		assert(skb->bytes[i] == 0x55);
	free(skb);
	return 0;
}
/* DRIVER */
static void run(int open_error, int file_size, int read_size, u16 response,
		int transport_error, int expected_error, int expected_warnings)
{
	struct sdio_dev card = { PRODUCT_ID_AIC8800D80X2 };
	struct rwnx_hw hw = { .sdiodev = &card };
	struct mm_set_rf_calib_cfm gains = {};
	opens = warnings = 0;
	file_error = open_error;
	file.size = file_size;
	read_len = read_size;
	reply_size = response;
	request_error = transport_error;
	expect_set = !open_error && file_size == 536 && read_size == 536;
	assert(rwnx_send_rf_calib_req(&hw, &gains) == expected_error);
	assert(opens == 1 && warnings == expected_warnings);
	assert(hw.rf_calib_ready == (!expect_set && response == 568 && !transport_error));
	assert(gains.rxgain_24g_addr == (expected_error ? 0 : 0x55555555));
	if (hw.rf_calib_ready)
		for (size_t i = 0; i < sizeof(hw.rf_calib_buffer); i++)
			assert(hw.rf_calib_buffer[i] == 0x55);
	struct wiphy wiphy = { .hw = &hw };
	if (hw.rf_calib_ready) {
		alloc_fails = true;
		assert(aicwf_vendor_get_rf_calib(&wiphy, NULL, NULL, 0) == -ENOMEM);
		alloc_fails = false;
		put_fails = true;
		assert(aicwf_vendor_get_rf_calib(&wiphy, NULL, NULL, 0) == -EMSGSIZE);
		put_fails = false;
		assert(aicwf_vendor_get_rf_calib(&wiphy, NULL, NULL, 0) == 0);
	}
	assert(aicwf_vendor_get_rf_calib(&wiphy, NULL, NULL, 0) == -ENODATA);
}
int main(void)
{
	run(ENOENT, 0, 0, 568, 0, 0, 0);
	run(0, 536, 536, 568, 0, 0, 0);
	run(0, 535, 0, 568, 0, 0, 1);
	run(0, 536, 12, 568, 0, 0, 1);
	run(EACCES, 0, 0, 568, 0, 0, 1);
	run(ENOENT, 0, 0, 16, 0, 0, 0);
	run(ENOENT, 0, 0, 0, 0, -EPROTO, 0);
	run(ENOENT, 0, 0, 245, 0, -EPROTO, 0);
	run(ENOENT, 0, 0, 720, 0, -EPROTO, 0);
	run(ENOENT, 0, 0, 0, -ENETDOWN, -ENETDOWN, 0);
	return 0;
}
