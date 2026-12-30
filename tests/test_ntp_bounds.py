"""Exercise the patched adjtimex request in memory, never touch the host clock."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

TOP = Path(__file__).resolve().parents[1]


class ErrorBounds(unittest.TestCase):
    @unittest.skipUnless(shutil.which('cc'), 'C compiler required')
    def test_busybox_discipline_update(self):
        patch = (TOP/'openwrt/patches/busybox-ntpd-error-bounds.patch').read_text()
        update = '\n'.join(line[1:] for line in patch.splitlines()
                           if line.startswith('+') and not line.startswith('+++'))
        fixture = r"""
#include <assert.h>
#include <math.h>
#define MAXD(a, b) ((a) > (b) ? (a) : (b))
#define MAXDISP 16
enum { ADJ_OFFSET=1, ADJ_STATUS=2, ADJ_TIMECONST=4, ADJ_MAXERROR=8, ADJ_ESTERROR=16 };
enum { STA_PLL=1, STA_UNSYNC=64, STA_FREQHOLD=128 };
static struct { long modes, status, maxerror, esterror; } tmx;
static void sample(double delay, double dispersion, double jitter)
{
    struct { double rootdelay, rootdisp, discipline_jitter; } G = {delay, dispersion, jitter};
    double dtemp;
    tmx.status = STA_PLL | STA_FREQHOLD;
    /* UPDATE */
    assert(tmx.modes == (ADJ_OFFSET|ADJ_STATUS|ADJ_TIMECONST|ADJ_MAXERROR|ADJ_ESTERROR));
}
int main(void)
{
    sample(0.0625, 0.125, 0.015625);
    assert(tmx.maxerror == 156250 && tmx.esterror == 15625);
    assert(tmx.status == (STA_PLL|STA_FREQHOLD));
    sample(0, 0.03125, 0.0625);
    assert(tmx.maxerror == 62500 && tmx.esterror == 62500);
    double bad[] = {-1, 16, INFINITY, NAN};
    for (unsigned i = 0; i < sizeof(bad)/sizeof(bad[0]); i++) {
        sample(0, bad[i], 0.001);
        assert((tmx.status & STA_UNSYNC) && tmx.maxerror == 16000000);
        sample(0, 0.01, bad[i]);
        assert((tmx.status & STA_UNSYNC) && tmx.esterror == 16000000);
    }
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'bounds'
            subprocess.run(['cc', '-Wall', '-Werror', '-x', 'c', '-', '-o', exe],
                           input=fixture.replace('/* UPDATE */', update), text=True, check=True)
            subprocess.run([exe], check=True)
