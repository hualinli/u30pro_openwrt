#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define KERN_ERR     "\001" "3"
#define KERN_WARNING "\001" "4"
#define KERN_INFO    "\001" "6"
#define KERN_DEBUG   "\001" "7"

static unsigned errors, warnings, infos, debugs;

static void printk(const char *fmt, ...)
{
    assert(fmt[0] == '\001');
    switch (fmt[1]) {
    case '3': ++errors; break;
    case '4': ++warnings; break;
    case '6': ++infos; break;
    case '7': ++debugs; break;
    default: assert(0);
    }
}

#define pr_warn(fmt, ...) printk(KERN_WARNING fmt, ##__VA_ARGS__)
#define pr_debug(fmt, ...) printk(KERN_DEBUG fmt, ##__VA_ARGS__)

/* LOG_HEADER */
static int AICWF_LOG_MASK;

/* PATHS */
#define FW_PATH_MAX_LEN 200
#define O_RDONLY 0
#define PTR_ERR(fp) ((intptr_t)(fp))
#define IS_ERR_OR_NULL(fp) (PTR_ERR(fp) <= 0)

struct file { int unused; };
static struct file opened;
static const char *paths_opened[2];
static int open_results[2], open_count;

static struct file *filp_open(const char *path, int flags, int mode)
{
    assert(open_count < 2);
    paths_opened[open_count] = path;
    int error = open_results[open_count++];
    return error ? (struct file *)(intptr_t)error : &opened;
}

static void __putname(char *path) {}

static int probe(const char *name, int first, int second)
{
    static char base[FW_PATH_MAX_LEN], custom[FW_PATH_MAX_LEN];
    char *path = base, *custom_fw_path = custom;
    struct file *fp;
    void *out, **fw_buf = &out;
    snprintf(base, sizeof(base), "/odm/firmware/aic8800/%s", name);
    open_count = 0;
    open_results[0] = first;
    open_results[1] = second;
    errors = warnings = infos = debugs = 0;

    /* PRODUCTION_PROBE */
    return 0;
}

int main(void)
{
    AICWF_LOG_MASK = LOGINFO;
    AICWFDBG(LOGINFO, "startup\n");
    AICWFDBG(LOGWARN, "warning\n");
    AICWFDBG(LOGERROR, "masked\n");
    RWNX_DBG(RWNX_FN_ENTRY_STR);
    assert(infos == 1 && warnings == 1 && errors == 0 && debugs == 0);

    AICWF_LOG_MASK = LOGERROR | LOGDEBUG | LOGTRACE;
    AICWFDBG(LOGERROR, "failure\n");
    AICWFDBG(LOGDEBUG, "debug %d\n", 1);
    RWNX_DBG(RWNX_FN_ENTRY_STR);
    assert(infos == 1 && warnings == 1 && errors == 1 && debugs == 2);

    AICWF_LOG_MASK = LOGERROR | LOGINFO;
    assert(probe(custom_fw, -ENOENT, 0) == 0);
    assert(open_count == 2 && debugs == 1 && warnings == 0 && errors == 0);
    assert(!strcmp(paths_opened[0], "/mnt/vendor/aic_userconfig_8800d80x2.txt"));
    assert(!strcmp(paths_opened[1], "/odm/firmware/aic8800/aic_userconfig_8800d80x2.txt"));

    assert(probe(custom_fw, 0, 0) == 0);
    assert(open_count == 2 && !strcmp(paths_opened[0], paths_opened[1]));
    assert(debugs == 0 && warnings == 0 && errors == 0);
    assert(probe(custom_fw, -EACCES, 0) == 0);
    assert(open_count == 2 && warnings == 1 && errors == 0 && debugs == 0);
    assert(probe(custom_fw, -ENOENT, -EIO) == -1);
    assert(open_count == 2 && debugs == 1 && errors == 1);

    assert(probe("other.bin", 0, -EIO) == 0);
    assert(open_count == 1 && errors == 0 && warnings == 0 && debugs == 0);
    return 0;
}
