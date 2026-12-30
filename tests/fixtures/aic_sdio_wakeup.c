#include <assert.h>
#include <errno.h>
typedef unsigned char u8;
enum { SDIO_SLEEP_ST, SDIO_ACTIVE_ST, PRODUCT_ID_AIC8800D80, PRODUCT_ID_AIC8800D80X2 };
struct aic_sdio_dev {
    int state, chipid, active_duration;
    struct { int wakeup_reg; } sdio_reg;
};
static int request, reads, timers, ready, write_error, read_error;
#define BIT(n) (1U << (n))
#define udelay(n) ((void)0)
static int aicwf_sdio_writeb(struct aic_sdio_dev *d, int reg, u8 value)
{
    request = value;
    return write_error;
}
static int aicwf_sdio_readb(struct aic_sdio_dev *d, int reg, u8 *value)
{
    *value = ++reads < ready;
    return read_error;
}
static void aicwf_sdio_pwrctl_timer(struct aic_sdio_dev *d, int duration)
{
    assert(d->state == SDIO_ACTIVE_ST);
    timers++;
}

/* PRODUCTION_WAKEUP */

int main(void)
{
    struct aic_sdio_dev dev = { .chipid = PRODUCT_ID_AIC8800D80X2 };
    write_error = -EIO;
    assert(aicwf_sdio_wakeup(&dev) == -EIO);
    assert(request == 0x11 && !reads && !timers && dev.state == SDIO_SLEEP_ST);
    write_error = 0;
    ready = 51;
    assert(aicwf_sdio_wakeup(&dev) == -ETIMEDOUT);
    assert(reads == 50 && !timers && dev.state == SDIO_SLEEP_ST);
    read_error = -EIO;
    assert(aicwf_sdio_wakeup(&dev) == -EIO);
    assert(!timers && dev.state == SDIO_SLEEP_ST);
    read_error = reads = 0;
    ready = 3;
    assert(!aicwf_sdio_wakeup(&dev));
    assert(reads == 3 && timers == 1 && dev.state == SDIO_ACTIVE_ST);
    assert(!aicwf_sdio_wakeup(&dev) && reads == 3 && timers == 1);
}
