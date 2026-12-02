"""Run the actual UMS9632 worker loops with host wait queues, never MMIO."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

TOP = Path(__file__).resolve().parents[1]
SIPA = TOP/'platforms/ums9632/native/kernel/ums9632/overlay/drivers/unisoc_platform/net/sipa_v3'


def function(source, signature):
    start = source.index(signature)
    pos = source.index('{', start)
    depth, end = 1, pos + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


HARNESS = r'''
#include <assert.h>
#include <stdbool.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <unistd.h>
struct queue { pthread_mutex_t mutex; pthread_cond_t cond; };
struct sipa_skb_sender { struct queue free_waitq; };
struct sipa_skb_receiver { struct queue fill_recv_waitq; };
static struct queue *q;
static atomic_bool stopping, pending, interrupt_wait;
static atomic_int work, waits;
#define current 0
#define sched_setscheduler(a, b, c) ((void)(c))
#define kthread_should_stop() atomic_load(&stopping)
#define wait_event_interruptible(queue, condition) ({ \
    int rc = 0; pthread_mutex_lock(&(queue).mutex); \
    while (!(condition)) { atomic_fetch_add(&waits, 1); \
        pthread_cond_wait(&(queue).cond, &(queue).mutex); \
        if (atomic_exchange(&interrupt_wait, false)) { rc = -1; break; } \
    } pthread_mutex_unlock(&(queue).mutex); rc; })
static bool sipa_sender_ck_unfree(struct sipa_skb_sender *s) {
    (void)s; return !atomic_load(&pending);
}
static bool sipa_check_need_fill_cnt(void) { return atomic_load(&pending); }
static void sipa_free_sent_items(void) {
    atomic_store(&pending, false); atomic_fetch_add(&work, 1);
}
static int sipa_fill_all_free_fifo(void) { sipa_free_sent_items(); return 0; }
#define usleep_range(a, b) usleep(a)
/* PRODUCTION_FUNCTIONS */
static int (*worker)(void *);
static void *entry(void *arg) { worker(arg); return NULL; }
static void wake(void) {
    pthread_mutex_lock(&q->mutex); pthread_cond_broadcast(&q->cond); pthread_mutex_unlock(&q->mutex);
}
static void until(atomic_int *value, int expected) {
    for (int i=0;i<1000 && atomic_load(value)<expected;i++) usleep(1000);
    assert(atomic_load(value)>=expected);
}
int main(int argc, char **argv) {
    assert(argc==3);
    bool receive=atoi(argv[1]), active=atoi(argv[2]);
    struct sipa_skb_sender sender={0}; struct sipa_skb_receiver receiver={0};
    q=receive?&receiver.fill_recv_waitq:&sender.free_waitq;
    pthread_mutex_init(&q->mutex,NULL); pthread_cond_init(&q->cond,NULL);
    worker=receive?sipa_fill_recv_thread:sipa_free_thread;
    pthread_t thread; assert(!pthread_create(&thread,NULL,entry,receive?(void*)&receiver:(void*)&sender));
    until(&waits,1);
    // A signal that interrupted the wait cannot trigger work on an empty FIFO.
    atomic_store(&interrupt_wait,true); wake(); until(&waits,2);
    assert(atomic_load(&work)==0);
    if (active) {
        atomic_store(&pending,true); wake(); until(&work,1); until(&waits,3);
        assert(atomic_load(&work)==1);
    }
    // Both an idle and a previously busy loop must terminate without work.
    int before=atomic_load(&work);
    atomic_store(&stopping,true); wake(); assert(!pthread_join(thread,NULL));
    assert(atomic_load(&work)==before);
    pthread_cond_destroy(&q->cond);pthread_mutex_destroy(&q->mutex);
    return 0;
}
'''


@unittest.skipUnless(shutil.which('cc'), 'C compiler required')
class WorkerLifecycle(unittest.TestCase):
    def test_receive_suspend_retry_unblocks_sender(self):
        source = function((SIPA/'sipa_core.c').read_text(), 'static int sipa_thread_prepare_suspend(')
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#define SIPA_THREAD_SUSPEND 1
struct sipa_plat_drv_cfg { int suspend_stage; bool *sender, *receiver; };
struct device { struct sipa_plat_drv_cfg ipa; int wakeups; };
static bool fail_sender, fail_receiver;
static struct sipa_plat_drv_cfg *dev_get_drvdata(struct device *dev) { return &dev->ipa; }
static void pm_wakeup_dev_event(struct device *dev, int ms, bool hard) {
    assert(ms == 500 && hard);
    dev->wakeups++;
}
static int sipa_sender_prepare_suspend(bool *sender) {
    assert(!*sender);
    if (fail_sender) return -EAGAIN;
    *sender = true;
    return 0;
}
static int sipa_receiver_prepare_suspend(bool *receiver) {
    assert(!*receiver);
    if (fail_receiver) return -EAGAIN;
    *receiver = true;
    return 0;
}
static void sipa_sender_prepare_resume(bool *sender) { assert(*sender); *sender = false; }
/* PRODUCTION */
int main(void) {
    bool sender = false, receiver = false;
    struct device dev = { .ipa = { .sender = &sender, .receiver = &receiver } };
    fail_sender = true;
    assert(sipa_thread_prepare_suspend(&dev) == -EAGAIN);
    assert(!sender && !receiver && !dev.ipa.suspend_stage && dev.wakeups == 1);
    fail_sender = false;
    fail_receiver = true;
    assert(sipa_thread_prepare_suspend(&dev) == -EAGAIN);
    assert(!sender && !receiver && !dev.ipa.suspend_stage && dev.wakeups == 2);
    fail_receiver = false;
    assert(sipa_thread_prepare_suspend(&dev) == 0);
    assert(sipa_thread_prepare_suspend(&dev) == 0);
    assert(sender && receiver && dev.ipa.suspend_stage && dev.wakeups == 2);
}
'''
        with tempfile.TemporaryDirectory(prefix='f50pro-sipa-suspend-') as tmp:
            fixture = Path(tmp) / 'suspend.c'
            binary = fixture.with_suffix('')
            fixture.write_text(code.replace('/* PRODUCTION */', source))
            subprocess.run(['cc', '-std=c11', str(fixture), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True, timeout=5)

    def test_real_workers_stop_and_ignore_interrupted_waits(self):
        bodies='\n'.join(function((SIPA/name).read_text(),signature) for name,signature in (
            ('sipa_skb_send.c','static int sipa_free_thread('),
            ('sipa_skb_recv.c','static int sipa_fill_recv_thread(')))
        with tempfile.TemporaryDirectory(prefix='f50pro-sipa-lifecycle-') as tmp:
            source=Path(tmp)/'worker.c'; exe=Path(tmp)/'worker'
            source.write_text(HARNESS.replace('/* PRODUCTION_FUNCTIONS */',bodies))
            subprocess.run(['cc','-std=gnu11','-O1','-g','-pthread',str(source),'-o',str(exe)],check=True)
            for receive in (0,1):
                for active in (0,1):
                    with self.subTest(receive=receive,active=active):
                        subprocess.run([str(exe),str(receive),str(active)],check=True,timeout=5)

    def test_probe_errors_and_devm_lifetime_contract(self):
        recv=(SIPA/'sipa_skb_recv.c').read_text(); send=(SIPA/'sipa_skb_send.c').read_text()
        for text,kind,thread in ((recv,'receiver','fill_recv_thread'),(send,'sender','free_thread')):
            create=function(text,'int sipa_create_skb_'+kind+'(')
            self.assertNotIn('kfree(',create)
            self.assertIn('devm_add_action_or_reset(ipa->dev, sipa_stop_'+kind+'_thread',create)
            self.assertLess(create.index('devm_add_action_or_reset'),create.index('*'+kind+'_pp ='))
            cleanup=function(text,'static void sipa_stop_'+kind+'_thread(')
            self.assertIn('kthread_stop(data);',cleanup)
            # UMS9632 still starts its worker on the first vendor resume.
            self.assertNotIn('wake_up_process(',create)
        create=function(recv,'int sipa_create_skb_receiver(')
        self.assertRegex(create,r'ret = sipa_init_recv_array\([\s\S]*?if \(ret\)\s+return ret;')
        destroy=function(send,'void destroy_sipa_skb_sender(')
        self.assertLess(destroy.index('devm_release_action'),destroy.index('devm_kfree'))
        self.assertEqual(destroy.count('devm_kfree('),2)


if __name__=='__main__':unittest.main(verbosity=2)
