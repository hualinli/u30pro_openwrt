import os
from pathlib import Path
import subprocess
import tempfile
import unittest


DRIVER = (Path(__file__).resolve().parents[1] / "platforms/ums9632/native/kernel"
          / "ums9632/overlay/drivers/unisoc_platform/ase/u30pro-sprd-ase.c")

FAKE_HARDWARE = r"""
#include <assert.h>
#include <stdbool.h>
#include <errno.h>
#include <string.h>

#define ASE_MAX_VOLT 50000
#define pr_err(...) ((void)0)
#define pr_info(...) ((void)0)
#define EXPECT(event) (trace[step++] = (event))
typedef unsigned int u32;
struct regmap { u32 state; bool unlocked, protected; };
struct ase_ops {
	int (*sys_prepare)(u32 id, u32 voltage);
	int (*sys_update)(u32 id, u32 margin);
};
struct ase_sys_info {
	struct ase_ops *sys_ops;
	int cpus;
	u32 id, test_volt, aging_volt;
	struct regmap *pwm_map;
	u32 pwm_reg, pwm_mask, pwm_unlock_reg, pwm_unlock_key;
};
static struct { int wake_lock, ase_lock; } device;
static typeof(device) *parchdev = &device;
static struct ase_sys_info *sensor;
static char trace[32], fail;
static unsigned step, margin;
static int nr_cpu_ids = 8;
static int online_cpu;
#define wait_event(queue, cond) ((void)0)
#define cpumask_any_and(mask, online) online_cpu
#define __pm_stay_awake(lock) ((void)(lock), EXPECT('W'))
#define __pm_relax(lock) ((void)(lock), EXPECT('w'))
#define cpu_hotplug_disable() EXPECT('H')
#define cpu_hotplug_enable() EXPECT('h')
#define cpuidle_pause_and_lock() EXPECT('I')
#define cpuidle_resume_and_unlock() EXPECT('i')
#define mutex_lock(lock) ((void)(lock), EXPECT('M'))
#define mutex_unlock(lock) ((void)(lock), EXPECT('m'))

static int regmap_read(struct regmap *map, u32 reg, u32 *value)
{
	assert(reg == sensor->pwm_reg);
	EXPECT('R');
	if (fail == 'R')
		return -EIO;
	*value = map->state;
	return 0;
}

static int regmap_write(struct regmap *map, u32 reg, u32 value)
{
	char op = value ? 'K' : 'k';

	assert(map->protected && reg == sensor->pwm_unlock_reg);
	assert(!value || value == sensor->pwm_unlock_key);
	EXPECT(op);
	if (fail == op)
		return -EIO;
	map->unlocked = value != 0;
	return 0;
}

static int regmap_update_bits(struct regmap *map, u32 reg, u32 mask, u32 value)
{
	char op = value ? 'P' : 'p';

	assert(reg == sensor->pwm_reg && mask == sensor->pwm_mask);
	assert(!map->protected || map->unlocked);
	EXPECT(op);
	if (fail == op)
		return -EIO;
	map->state = (map->state & ~mask) | value;
	return 0;
}

static void udelay(int us)
{
	assert(us == 1 || us == 20);
	EXPECT(us == 1 ? 'd' : 'D');
}

static int prepare(u32 id, u32 voltage)
{
	assert(id == sensor->id && voltage == sensor->test_volt);
	EXPECT('S');
	return fail == 'S' ? -EIO : 0;
}

static int sprd_ase_sys_trigger(u32 id, u32 *voltage)
{
	assert(id == sensor->id);
	assert(sensor->pwm_map->state & sensor->pwm_mask);
	EXPECT('T');
	if (fail == 'T') {
		sensor->aging_volt = ASE_MAX_VOLT;
		return -ETIMEDOUT;
	}
	*voltage = 3125;
	return 0;
}

static int update(u32 id, u32 voltage)
{
	assert(id == sensor->id);
	EXPECT('U');
	margin = voltage;
	return fail == 'U' ? -EIO : 0;
}
"""

CASES = r"""
static void check(char error, bool protected, bool pwm_already_on,
		  const char *expected, int status, unsigned expected_margin)
{
	struct regmap map = { .state = 0x80 | (pwm_already_on ? 4 : 0),
			      .protected = protected };
	struct ase_ops ops = { .sys_prepare = prepare, .sys_update = update };
	struct ase_sys_info info = {
		.sys_ops = &ops, .id = 4, .test_volt = 750000,
		.pwm_map = &map, .pwm_reg = 8, .pwm_mask = 4,
		.pwm_unlock_reg = protected ? 16 : 0, .pwm_unlock_key = 0x2017,
	};
	sensor = &info;
	memset(trace, 0, sizeof(trace));
	step = 0;
	margin = 0;
	fail = error;
	assert(sprd_ase_test_flow(sensor) == status);
	assert(strcmp(trace, expected) == 0);
	assert(margin == expected_margin);
	assert(map.unlocked == (error == 'k'));
	assert(map.state == (0x80 | ((pwm_already_on || error == 'p') ? 4 : 0)));
}

int main(void)
{
	check(0, true, false, "WHIMSRKPdDTpkUmihw", 0, 3125);
	check(0, false, false, "WHIMSRPdDTpUmihw", 0, 3125);
	check(0, true, true, "WHIMSRDTUmihw", 0, 3125);
	check('S', true, false, "WHIMSmihw", -EIO, 0);
	check('R', true, false, "WHIMSRUmihw", -EIO, ASE_MAX_VOLT);
	check('K', true, false, "WHIMSRKUmihw", -EIO, ASE_MAX_VOLT);
	check('P', true, false, "WHIMSRKPpkUmihw", -EIO, ASE_MAX_VOLT);
	check('T', true, false, "WHIMSRKPdDTpkUmihw", -ETIMEDOUT, ASE_MAX_VOLT);
	check('p', true, false, "WHIMSRKPdDTpkUmihw", -EIO, 3125);
	check('k', true, false, "WHIMSRKPdDTpkUmihw", -EIO, 3125);
	check('U', true, false, "WHIMSRKPdDTpkUmihw", -EIO, 3125);
	online_cpu = nr_cpu_ids;
	check(0, true, false, "WHhw", -ENODEV, 0);
	return 0;
}
"""


class TestAsePowerSequence(unittest.TestCase):
    def test_stock_pwm_sequence_and_cleanup(self):
        driver = DRIVER.read_text()
        helpers = driver[driver.index("static int sprd_ase_enable_pwm("):
                         driver.index("static void sprd_ase_work_callback(")]
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "ase-power.c"
            executable = source.with_suffix("")
            source.write_text(FAKE_HARDWARE + helpers + CASES)
            subprocess.run([os.environ.get("CC", "cc"), "-std=gnu11", "-Wall",
                            "-Werror", str(source), "-o", str(executable)], check=True)
            subprocess.run([str(executable)], check=True)
