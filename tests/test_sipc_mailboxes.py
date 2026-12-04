"""Exercise the production probe with the B28 mailbox layouts and failures."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from helpers import TOP
from test_upstream_power_order import function


SIPC = TOP / (
    'platforms/ums9632/native/kernel/ums9632/overlay/'
    'drivers/unisoc_platform/modem/sipc/sipc.c'
)


HARNESS = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

enum { SIPC_ID_WCN = 3, SIPC_ID_PSCP = 5, SIPC_ID_PM_SYS = 6, SIPC_ID_CH = 9 };
struct device_node { int dst, count; };
struct device { struct device_node *of_node; };
struct platform_device { struct device dev; };
struct mbox_chan { void *con_priv; };
struct mbox_client {
    struct device *dev;
    bool tx_block, knows_txdone;
    void (*tx_done)(void);
    void (*rx_callback)(void);
};
struct smsg_ipc {
    int dst;
    struct mbox_client cl, sensor_cl;
    struct mbox_chan *chan, *sensor_chan;
    unsigned int sensor_core;
    int suspend_wait, suspend_pinlock, txpinlock;
};

static struct smsg_ipc instance;
static struct mbox_chan channels[2];
static int requested, populated, reports, fail_index;

#define devm_kzalloc(dev, size, flags) memset(&instance, 0, size)
#define smsg_ipc_create(ipc) ((void)0)
#define platform_set_drvdata(pdev, ipc) ((void)0)
#define init_waitqueue_head(wait) ((void)0)
#define spin_lock_init(lock) ((void)0)
#define dev_info(dev, ...) ((void)0)
#define dev_err(dev, ...) (++reports)
#define dev_err_probe(dev, error, ...) (++reports, (error))
#define PTR_ERR(ptr) ((intptr_t)(ptr))
#define IS_ERR(ptr) ((uintptr_t)(ptr) >= (uintptr_t)-4095)

static void sprd_rx_callback(void) {}
static void sprd_sensor_rx_callback(void) {}
static void sprd_wcn_mbox_rx_callback(void) {}
static void mbox_free_channel(struct mbox_chan *channel) { assert(!channel); }

static int of_count_phandle_with_args(struct device_node *node,
                                      const char *property, const char *cells)
{
    assert(!strcmp(property, "mboxes") && !strcmp(cells, "#mbox-cells"));
    return node->count;
}

static int sprd_ipc_parse_dt(struct device *dev, struct device_node *node,
                             struct smsg_ipc *ipc)
{
    ipc->dst = node->dst;
    return 0;
}

static struct mbox_chan *mbox_request_channel(struct mbox_client *client, int index)
{
    assert(index == requested++ && index < client->dev->of_node->count);
    if (index == 1)
        assert(client->rx_callback == sprd_sensor_rx_callback);
    else if (instance.dst == SIPC_ID_WCN)
        assert(client->rx_callback == sprd_wcn_mbox_rx_callback);
    else
        assert(client->rx_callback == sprd_rx_callback);

    if (fail_index == index)
        return (struct mbox_chan *)(intptr_t)-EIO;
    return &channels[index];
}

static int devm_of_platform_populate(struct device *dev)
{
    populated++;
    return 0;
}

/* PRODUCTION_PROBE */

int main(int argc, char **argv)
{
    assert(argc == 8);
    struct device_node node = { .dst = atoi(argv[1]), .count = atoi(argv[2]) };
    struct platform_device pdev = { .dev.of_node = &node };
    fail_index = atoi(argv[3]);
    channels[1].con_priv = (void *)6;

    assert(sprd_ipc_probe(&pdev) == atoi(argv[4]));
    assert(requested == atoi(argv[5]));
    assert(populated == atoi(argv[6]));
    assert(reports == atoi(argv[7]));
    if (requested == 2 && fail_index != 1)
        assert(instance.sensor_core == 6);
    return 0;
}
'''


@unittest.skipUnless(shutil.which('cc'), 'C compiler required')
class SipcMailboxes(unittest.TestCase):
    def test_required_primary_and_declared_sensor_mailboxes(self):
        probe = function(SIPC.read_text(), 'sprd_ipc_probe')
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'probe.c'
            executable = source.with_suffix('')
            source.write_text(HARNESS.replace('/* PRODUCTION_PROBE */', probe))
            subprocess.run(['cc', '-Wall', '-Werror', str(source), '-o', str(executable)], check=True)
            for name, args in (
                ('B28 PM_SYS', (6, 1, -1, 0, 1, 1, 0)),
                ('B28 CH', (9, 2, -1, 0, 2, 1, 0)),
                ('B28 PSCP', (5, 1, -1, 0, 1, 1, 0)),
                ('WCN callback', (3, 1, -1, 0, 1, 1, 0)),
                ('PM_SYS with a declared sensor', (6, 2, -1, 0, 2, 1, 0)),
                ('missing primary', (6, 0, -1, -22, 0, 0, 1)),
                ('malformed declaration', (9, -22, -1, -22, 0, 0, 1)),
                ('primary acquisition failure', (6, 1, 0, -5, 1, 0, 1)),
                ('sensor acquisition failure', (9, 2, 1, 0, 2, 1, 1)),
            ):
                with self.subTest(name=name):
                    subprocess.run([str(executable), *map(str, args)], check=True)


if __name__ == '__main__':
    unittest.main(verbosity=2)
