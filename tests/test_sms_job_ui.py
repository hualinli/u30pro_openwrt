"""Exercise the actual LuCI view's asynchronous SMS job handling without a browser."""
import subprocess
import unittest

from helpers import TOP


class SmsJobUI(unittest.TestCase):
    def test_job_polling_and_duplicate_protection(self):
        source = TOP / 'openwrt/luci-app-mu300/htdocs/luci-static/resources/view/mu300/sms.js'
        code = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert');
let timers = [], slot = 1, replies = [], slots = [], notes = [], sends = [];
let button = { isConnected: true }, draft = { value: 'test' }, card = {}, count = 2;
let select = { value: 'auto', replaceChildren(o) { this.options = [o]; this.value = o.value; },
    appendChild(o) { this.options.push(o); } };
const M = {
    callSimGet: async () => ({ slots: count, actual_sim: slot }),
    slotName: s => 'SIM ' + (Number(s) + 1),
    callSmsJob: async (s) => { slots.push(s); return replies.shift(); },
    callSmsSend: async (number, text, sendSlot) => { sends.push(sendSlot); return { ok: 1, job: 1 }; },
    busy: (b, value) => { b.busy = value; }, translate: x => x
};
const view = vm.runInNewContext('(function(){' + fs.readFileSync(process.argv[1], 'utf8') + '})()', {
    view: { extend: o => o }, M, Promise, Date, E: (tag, attrs) => attrs,
    L: { resolveDefault: p => p.catch(() => null), bind: (f, obj) => f.bind(obj) },
    setTimeout: f => { timers.push(f); }
});
view.slots = ['0', '1'];
view.Q = id => id === 'sms-send' ? button : id === 'sms-num' ? { value: '10010' } :
    id === 'sms-send-slot' ? select : id === 'sms-send-card' ? card : draft;
view.note = (text, kind) => { notes.push([text, kind]); };
view.reload = () => {};
const flush = async () => { for (let i=0; i<18; i++) await Promise.resolve(); };
(async () => {
    // A reload resumes an active SIM2 job, and fixes its slot for the entire poll.
    replies = [{ none: 1 }, { running: 1 }, { running: 1 }, { done: 1, ok: 1 }];
    view.resumeJob(); await flush();
    assert(button.busy); assert.strictEqual(view._jobWatch, true);
    view.send(); assert.strictEqual(sends.length, 0);
    slot = 0; timers.shift()(); await flush();
    assert.deepStrictEqual(slots, ['0', '1', '1', '1']);
    assert.strictEqual(view._jobWatch, false); assert(!button.busy);
    assert(notes.some(n => n[1] === 'success'));
    // An old completed job is not announced again on page reload.
    notes = []; timers = []; replies = [{ done: 1, ok: 1 }, { none: 1 }];
    view.resumeJob(); await flush(); assert.strictEqual(notes.length, 0);
    // Double Enter/click is not a second submission.
    replies = [{ running: 1 }, { done: 1, ok: 0, error: 'refused' }];
    draft.value = 'test'; view.send(); view.send(); await flush();
    assert.deepStrictEqual(sends, ['0']);
    timers.shift()(); await flush(); assert(!button.busy);
    assert.strictEqual(draft.value, 'test'); // failure preserves the draft
    // An uncertain outcome stops, never retries the send automatically.
    notes = []; replies = [null]; view.watchJob('0'); await flush();
    assert.strictEqual(sends.length, 1); assert(!button.busy);
    assert(notes.some(n => n[1] === 'error'));
    // Losing SIM2 during submit or during a background refresh must not send via SIM1.
    select.value = '1'; count = 1;
    view.send(); await flush();
    assert.deepStrictEqual(sends, ['0']);
    assert(notes.at(-1)[0].includes('SIM 卡槽不可用'));
    assert(!button.busy && !view._sending);
    view.updateSIMs(await M.callSimGet());
    assert(!card.hidden && select.value === '1' && select.options.at(-1).disabled);
    view.send(); await flush();
    assert.deepStrictEqual(sends, ['0']);
    assert.strictEqual(draft.value, 'test');
    // A restored explicit choice beats the default. Auto still works on a single slot.
    count = 2; view.updateSIMs(await M.callSimGet());
    replies = [{ done: 1, ok: 0 }]; view.send(); await flush();
    assert.deepStrictEqual(sends, ['0', '1']);
    count = 1; slot = 1; select.value = 'auto';
    replies = [{ done: 1, ok: 0 }]; view.send(); await flush();
    assert.deepStrictEqual(sends, ['0', '1', '0']);
    // Navigation stops polling, including an outstanding callback.
    replies = [{ running: 1 }]; view.watchJob('0'); await flush();
    button.isConnected = false; timers.shift()(); await flush();
    assert.strictEqual(view._jobWatch, false); assert(!button.busy);
    console.log('SMS view: resume, slot isolation, dedupe, uncertainty and navigation OK');
})().catch(e => { console.error(e); process.exitCode = 1; });
'''
        result = subprocess.run(['node', '-e', code, str(source)],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
