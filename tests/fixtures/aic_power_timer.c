#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>

#define KERNEL_VERSION(a, b, c) (((a) << 16) | ((b) << 8) | (c))
#define LINUX_VERSION_CODE KERNEL_VERSION(6, 12, 94)
#define CONFIG_SDIO_PWRCTRL 1
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x, value) ((x) = (value))
#define msecs_to_jiffies(ms) (ms)
#define from_timer(ptr, timer, field) \
    ((struct aic_sdio_dev *)((char *)(timer) - offsetof(struct aic_sdio_dev, field)))

typedef unsigned int uint;
enum aicwf_bus_state { BUS_DOWN_ST, BUS_UP_ST, BUS_HOLD_ST };
enum { SDIO_SLEEP_ST, SDIO_ACTIVE_ST };
struct aicwf_bus { enum aicwf_bus_state state; };
struct timer_list { bool pending, running; };
struct aic_sdio_dev {
    struct timer_list timer;
    struct aicwf_bus *bus_if;
    uint state, active_duration;
    bool pwrctl_tsk;
    unsigned pwrctrl_trgg;
    bool pwrctl_wakeup_sema;
};

static unsigned jiffies, errors, deletions, power_io;

static void down(bool *held)
{
    assert(!*held);
    *held = true;
}

static void up(bool *held)
{
    assert(*held);
    *held = false;
}

#define sdio_err(...) (++errors)
static void complete(unsigned *trigger) { ++*trigger; }

/* PRODUCTION_CALLBACK */

static void timer_delete_sync(struct timer_list *timer)
{
    struct aic_sdio_dev *dev = from_timer(dev, timer, timer);

    assert(dev->pwrctl_wakeup_sema);
    ++deletions;
    timer->pending = false;
    if (timer->running) {
        /* The callback may still be running after it leaves the timer queue. */
        aicwf_sdio_bus_pwrctl(timer);
        timer->running = false;
    }
}

static void mod_timer(struct timer_list *timer, unsigned expires)
{
    struct aic_sdio_dev *dev = from_timer(dev, timer, timer);

    assert(dev->pwrctl_wakeup_sema && dev->bus_if->state == BUS_UP_ST);
    timer->pending = true;
}

static int aicwf_sdio_wakeup(struct aic_sdio_dev *dev)
{
    assert(dev->pwrctl_wakeup_sema);
    ++power_io;
    return -EIO;
}

static int aicwf_sdio_sleep_allow(struct aic_sdio_dev *dev)
{
    assert(dev->pwrctl_wakeup_sema);
    ++power_io;
    return -EIO;
}

/* PRODUCTION_ROUTINES */

int main(void)
{
    struct aicwf_bus bus = {BUS_UP_ST};
    struct aic_sdio_dev dev = {
        .bus_if = &bus, .state = SDIO_ACTIVE_ST, .active_duration = 30,
        .pwrctl_tsk = true,
    };

    assert(aicwf_sdio_pwr_stctl(&dev, SDIO_ACTIVE_ST) == 0 && dev.timer.pending);
    aicwf_sdio_bus_hold(&dev);
    assert(bus.state == BUS_HOLD_ST && !dev.timer.pending && deletions == 1);
    assert(aicwf_sdio_pwr_stctl(&dev, SDIO_SLEEP_ST) == -1);
    assert(aicwf_sdio_pwr_stctl(&dev, SDIO_ACTIVE_ST) == -1);
    assert(!dev.timer.pending && !power_io && !dev.pwrctrl_trgg && !errors);

    bus.state = BUS_UP_ST;
    dev.timer.running = true;
    aicwf_sdio_bus_hold(&dev);
    assert(bus.state == BUS_HOLD_ST && !dev.timer.running && deletions == 2);
    assert(dev.pwrctrl_trgg == 1 && !errors);

    bus.state = BUS_UP_ST;
    assert(aicwf_sdio_pwr_stctl(&dev, SDIO_ACTIVE_ST) == 0 && dev.timer.pending);
    aicwf_sdio_bus_quiesce(&dev, BUS_DOWN_ST);
    aicwf_sdio_bus_quiesce(&dev, BUS_DOWN_ST);
    assert(bus.state == BUS_DOWN_ST && deletions == 4 && !dev.timer.pending);

    /* An unexpected failure can still stop the bus ahead of the callback. */
    aicwf_sdio_bus_pwrctl(&dev.timer);
    assert(errors == 1 && dev.pwrctrl_trgg == 1);
    bus.state = BUS_UP_ST;
    assert(aicwf_sdio_pwr_stctl(&dev, SDIO_SLEEP_ST) == -EIO);
    dev.state = SDIO_SLEEP_ST;
    assert(aicwf_sdio_pwr_stctl(&dev, SDIO_ACTIVE_ST) == -EIO);
    assert(power_io == 2 && !dev.pwrctl_wakeup_sema);
    return 0;
}
