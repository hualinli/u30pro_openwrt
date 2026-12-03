'use strict';
'require view';
'require rpc';
'require mu300.common as M';

const getState = rpc.declare({
  object: 'f50pro-phone', method: 'state', params: ['session'], reject: true
});
const getHistory = rpc.declare({
  object: 'f50pro-phone', method: 'history', reject: true
});
const connectPeer = rpc.declare({
  object: 'f50pro-phone', method: 'connect', params: ['offer'], reject: true
});
const phoneAction = rpc.declare({
  object: 'f50pro-phone', method: 'action',
  params: ['session', 'action', 'source', 'key', 'number'], reject: true
});

const labels = ['', '', 'ABC', 'DEF', 'GHI', 'JKL', 'MNO', 'PQRS', 'TUV', 'WXYZ'];
const cardsByName = [0, 1, 2, 4, 3];
const validNumber = /^\+?[0-9]{2,20}$/;
const normalize = (value) => value.trim().replace(/[ ()-]/g, '');
const simName = (source) => M.physicalCardName(source, 'f50pro') || _('卡位未知');
const button = (text, attrs = {}) => E('button', {type: 'button', class: 'cbi-button', ...attrs}, text);

const css = `
.f50-phone{max-width:58rem;margin:0 auto}
.f50-phone header{display:flex;align-items:center;flex-wrap:wrap;gap:.65rem 1rem;margin:0 0 1rem}
.f50-phone header h2{flex:1 0 auto;margin:0}
.f50-phone .f50-status{font-size:.85rem;color:var(--text-muted,#68776f);margin:0}
.f50-phone-grid{display:grid;grid-template-columns:minmax(0,20rem) minmax(0,1fr);align-items:start;gap:1rem}
.f50-phone-panel{border:1px solid var(--hairline,var(--border-color,#d3dfd7));border-radius:1rem;padding:clamp(.8rem,3vw,1.2rem);min-width:0}
.f50-phone h3{font-size:1.05rem;margin:0 0 .8rem}
.f50-phone [hidden]{display:none!important}
.f50-phone-number{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:stretch;gap:.45rem;margin-bottom:.65rem}
.f50-phone-number input{width:100%;min-width:0;text-align:center;font-variant-numeric:tabular-nums;font-size:1.35rem;padding:.65rem .3rem}
.f50-phone-keypad{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:.5rem;margin:.75rem 0}
.f50-phone .f50-key{display:flex;flex-direction:column;justify-content:center;align-items:center;gap:.05rem;min-height:3.4rem;font-size:1.4rem;line-height:1.1;touch-action:manipulation}
.f50-phone .f50-key small{font-size:.59rem;letter-spacing:.1em;min-height:.7rem;color:var(--text-muted,#68776f)}
.f50-phone .f50-sims{display:flex;flex-wrap:wrap;gap:.4rem .75rem;margin:.1rem 0 .8rem;padding:0;border:0}
.f50-phone .f50-sims legend{padding:0;margin:0 0 .25rem;font-weight:600;font-size:.85rem}
.f50-phone .f50-sims label{display:flex;gap:.35rem;align-items:center;min-height:2.75rem;cursor:pointer}
.f50-phone .f50-sims input{margin:0}
.f50-phone .f50-call{width:100%;min-height:2.8rem}
.f50-phone-action{display:flex;flex-wrap:wrap;gap:.45rem;align-items:center}
.f50-phone .f50-alert:not(:empty),.f50-phone .f50-live:not(:empty){margin-bottom:.7rem}
.f50-phone .f50-alert p,.f50-phone .f50-live p{margin:0 0 .4rem;overflow-wrap:anywhere}
.f50-phone .f50-hint{margin:.5rem 0 0;font-size:.85rem;color:var(--text-muted,#68776f)}
.f50-phone .f50-problem{color:var(--danger,#a82d38);margin:.75rem 0 0}
.f50-phone :is(.f50-hint,.f50-problem):empty{display:none}
.f50-phone-history{list-style:none;padding:0;margin:0;max-height:32rem;overflow:auto}
.f50-phone-history li{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:.2rem .75rem;padding:.6rem 0;align-items:center;border-bottom:1px solid var(--hairline,var(--border-color,#d3dfd7))}
.f50-phone-history li:last-child{border-bottom:0}
.f50-phone-history strong{overflow-wrap:anywhere}
.f50-phone-history small,.f50-phone-history time{color:var(--text-muted,#68776f);font-size:.78rem}
.f50-phone-history small{overflow-wrap:anywhere}
.f50-phone-history time{white-space:nowrap}
.f50-phone-history .f50-missed{color:var(--danger,#a82d38)}
.f50-phone-history .f50-fill{justify-self:end;min-height:2rem}
@media(max-width:42rem){.f50-phone-grid{grid-template-columns:minmax(0,1fr)}}
`;

return view.extend({
  handleSave: null,
  handleSaveApply: null,
  handleReset: null,

  render() {
    const fields = {
      status: E('p', {class: 'f50-status', role: 'status'}, _('麦克风未连接')),
      connect: button(_('连接麦克风'), {class: 'cbi-button cbi-button-action'}),
      disconnect: button(_('断开音频'), {hidden: ''}),
      incoming: E('div', {class: 'f50-alert', 'aria-live': 'polite'}),
      live: E('div', {class: 'f50-live', role: 'status', hidden: ''}),
      callState: E('p'),
      mute: button(_('静音')),
      hangup: button(_('挂断'), {class: 'cbi-button cbi-button-negative'}),
      number: E('input', {type: 'tel', inputmode: 'none', autocomplete: 'off', maxlength: 24,
        class: 'cbi-input-text', placeholder: _('电话号码'), 'aria-label': _('电话号码')}),
      back: button(_('删除'), {'aria-label': _('删除最后一位')}),
      sims: E('div', {class: 'f50-sims'}),
      dial: button(_('拨打'), {type: 'submit', class: 'cbi-button cbi-button-apply f50-call', disabled: ''}),
      hint: E('p', {class: 'f50-hint', role: 'status'}),
      problem: E('p', {class: 'f50-problem', role: 'alert'}),
      records: E('ul', {class: 'f50-phone-history'}),
      recordStatus: E('p', {class: 'f50-hint'}, _('正在读取通话记录…')),
      received: E('audio', {autoplay: '', playsinline: ''})
    };
    fields.live.append(fields.callState, E('div', {class: 'f50-phone-action'}, [fields.mute, fields.hangup]));
    const keys = E('div', {class: 'f50-phone-keypad', role: 'group', 'aria-label': _('拨号键盘')});
    for (const key of '123456789*0#') {
      const caption = key === '0' ? '+' : labels[Number(key)] || '';
      keys.append(button([E('span', {}, key), E('small', {'aria-hidden': 'true'}, caption)], {
        'data-digit': key, class: 'cbi-button f50-key',
        'aria-label': key === '0' ? _('0，长按输入 +') : key
      }));
    }
    fields.form = E('form', {}, [
      E('div', {class: 'f50-phone-number'}, [fields.number, fields.back]), keys,
      fields.sims, fields.dial, fields.hint
    ]);
    const root = E('div', {class: 'f50-phone'}, [
      E('style', {}, css),
      E('header', {}, [E('h2', {}, _('电话')), fields.status, fields.connect, fields.disconnect]),
      fields.incoming, fields.live,
      E('div', {class: 'f50-phone-grid'}, [
        E('section', {class: 'f50-phone-panel', 'aria-label': _('拨号')}, fields.form),
        E('section', {class: 'f50-phone-panel'}, [E('h3', {}, _('通话记录')), fields.recordStatus, fields.records])
      ]),
      fields.problem, fields.received
    ]);
    mount(root, fields, keys);
    return root;
  }
});

function gather(connection) {
  if (connection.iceGatheringState === 'complete') return Promise.resolve();
  return new Promise((resolve, reject) => {
    const end = () => {
      clearTimeout(timeout);
      connection.removeEventListener('icegatheringstatechange', changed);
    };
    const changed = () => {
      if (connection.iceGatheringState === 'complete') {
        end();
        resolve();
      }
    };
    const timeout = setTimeout(() => {
      end();
      reject(new Error(_('收集网络地址超时')));
    }, 5000);
    connection.addEventListener('icegatheringstatechange', changed);
  });
}

function check(result) {
  if (!result || typeof result !== 'object') throw new Error(_('电话服务暂不可用。'));
  if (result.error) throw new Error(result.error);
  return result;
}

function mount(root, ui, keys) {
  let peer, microphone, session, timer, selected, revision, simSignature;
  let busy = false, polling = false;
  let data = {sims: [], sources: []};

  function fill(number, source) {
    ui.number.value = number;
    if (data.sources.includes(source) && ui.sims.querySelector('input[value="' + source + '"]:enabled')) {
      selected = source;
      paintSelection();
    }
    updateDial();
  }

  function editNumber(key) {
    if (key === '+') {
      if (!ui.number.value.startsWith('+')) ui.number.value = '+' + ui.number.value;
    } else {
      ui.number.value += key;
    }
    ui.number.value = ui.number.value.slice(0, ui.number.maxLength);
    updateDial();
  }

  for (const key of keys.querySelectorAll('button')) {
    const digit = key.dataset.digit;
    let press, long = false;
    if (digit === '0') {
      key.onpointerdown = () => {
        long = false;
        press = setTimeout(() => { long = true; editNumber('+'); }, 500);
      };
      for (const event of ['pointerup', 'pointercancel', 'pointerleave']) {
        key.addEventListener(event, () => clearTimeout(press));
      }
      key.oncontextmenu = event => event.preventDefault();
    }
    key.onclick = () => {
      if (!long) editNumber(digit);
      long = false;
    };
  }
  ui.back.onclick = () => {
    ui.number.value = ui.number.value.slice(0, -1);
    updateDial();
  };
  ui.number.oninput = updateDial;

  function paintSelection() {
    for (const choice of ui.sims.querySelectorAll('input')) choice.checked = Number(choice.value) === selected;
  }

  function paintSims() {
    const choices = cardsByName.flatMap(source => {
      const slot = data.sources.indexOf(source);
      return slot < 0 ? [] : [[source, Array.isArray(data.sims[slot]) && data.sims[slot].length === 0]];
    });
    const signature = JSON.stringify(choices);
    if (signature === simSignature) return;
    simSignature = signature;
    if (selected !== undefined && !choices.some(([id]) => id === selected)) selected = undefined;
    const available = choices.filter(([, ready]) => ready);
    if (selected === undefined && available.length === 1) selected = available[0][0];
    if (!choices.length) {
      ui.sims.replaceChildren(E('p', {class: 'f50-hint'}, _('正在确认实际 SIM 卡位…')));
      return;
    }
    const group = E('fieldset', {class: 'f50-sims'}, E('legend', {}, _('拨号 SIM')));
    for (const [source, ready] of choices) {
      const radio = E('input', {type: 'radio', name: 'f50-phone-sim', value: source,
        disabled: ready ? null : ''});
      radio.disabled = !ready;
      radio.checked = selected === source;
      radio.onchange = () => { selected = source; updateDial(); };
      group.append(E('label', {}, [radio, simName(source)]));
    }
    ui.sims.replaceChildren(group);
  }

  function updateDial() {
    const number = normalize(ui.number.value);
    const slot = data.sources.indexOf(selected);
    ui.back.disabled = !ui.number.value;
    ui.dial.disabled = busy || data.pending || !data.connected || Boolean(data.call) ||
      slot < 0 || !Array.isArray(data.sims[slot]) || data.sims.some(rows => rows?.length) ||
      !validNumber.test(number);
    ui.hint.textContent = /[*#]/.test(number) ? _('仅支持语音号码。') : '';
  }

  function describe(call) {
    const states = {
      active: _('通话中'), dialing: _('正在拨号'), 'ringing-out': _('等待对方接听'),
      'ringing-in': _('来电'), held: _('通话保持'), waiting: _('呼叫等待')
    };
    return [states[call.state] || _('通话'), simName(call.source), call.number || _('未知号码')].join(' · ');
  }

  function render(state) {
    data = state;
    ui.status.textContent = state.connected ? _('已连接麦克风') : session ? _('正在连接') : _('麦克风未连接');
    ui.connect.hidden = Boolean(session);
    ui.disconnect.hidden = !session;
    const locked = busy || state.pending;
    ui.incoming.replaceChildren();
    for (const call of state.sims.flatMap(rows => rows || []).filter(c => c.state === 'ringing-in')) {
      const label = E('p', {}, describe(call));
      const answer = button(_('接听'), {class: 'cbi-button cbi-button-apply'});
      answer.disabled = locked || !state.connected || Boolean(state.call);
      answer.onclick = () => act('answer', {source: call.source, key: call.key});
      ui.incoming.append(label, answer);
    }
    ui.live.hidden = !state.call;
    ui.hangup.disabled = locked;
    ui.callState.textContent = state.call ? describe(state.call) : '';
    if (state.audio_failed) ui.problem.textContent = _('音频接入失败，请挂断后重试。');
    else if (state.action_error) ui.problem.textContent = state.action_error;
    paintSims();
    updateDial();
  }

  function renderHistory(history) {
    const kinds = {incoming: _('呼入'), outgoing: _('呼出'), missed: _('未接')};
    const formatter = new Intl.DateTimeFormat(undefined, {
      month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'
    });
    const records = history.records || [];
    ui.recordStatus.textContent = history.warning || (records.length ? '' : _('暂无通话记录'));
    ui.records.replaceChildren(...records.map(entry => {
      const start = new Date(entry.started);
      const number = entry.number || _('未知号码');
      const meta = [kinds[entry.kind] || '', simName(entry.source)];
      if (entry.answered) {
        const seconds = entry.seconds || 0;
        meta.push(Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0'));
      }
      const reuse = entry.number && validNumber.test(entry.number) ?
        button(_('填入号码'), {class: 'cbi-button f50-fill',
          click: () => fill(entry.number, entry.source)}) : E('span');
      return E('li', [
        E('strong', {class: entry.kind === 'missed' ? 'f50-missed' : null}, number),
        E('time', {datetime: entry.started}, Number.isNaN(+start) ? '—' : formatter.format(start)),
        E('small', {}, meta.filter(Boolean).join(' · ')), reuse
      ]);
    }));
  }

  function schedule(delay) {
    clearTimeout(timer);
    timer = setTimeout(refresh, delay);
  }

  async function refresh() {
    if (!root.isConnected || polling) return;
    polling = true;
    const current = session;
    try {
      const state = check(await getState(current || ''));
      if (!root.isConnected || session !== current) return;
      render(state);
      const nextRevision = state.history_revision ?? 0;
      if (nextRevision !== revision) {
        renderHistory(check(await getHistory()));
        revision = nextRevision;
      }
    } catch (err) {
      if (root.isConnected && session === current) ui.problem.textContent = err.message;
    } finally {
      polling = false;
      if (root.isConnected) schedule(session ? 800 : 3000);
    }
  }

  function clearClient() {
    const previous = peer;
    peer = null;
    previous?.close();
    microphone?.getTracks().forEach(track => track.stop());
    microphone = null;
    session = null;
    ui.received.srcObject = null;
    ui.mute.textContent = _('静音');
    ui.mute.setAttribute('aria-pressed', 'false');
    render({...data, connected: false, call: null, pending: false, action_error: null, audio_failed: false});
    schedule(0);
  }

  async function act(action, values = {}) {
    if (busy || !session) return;
    busy = true;
    ui.problem.textContent = '';
    updateDial();
    try {
      check(await phoneAction(session, action, values.source ?? 0, values.key || '', values.number || ''));
      if (action === 'disconnect') clearClient();
    } catch (err) {
      ui.problem.textContent = err.message;
    } finally {
      busy = false;
      updateDial();
    }
  }

  ui.connect.onclick = async () => {
    if (busy) return;
    busy = true;
    ui.connect.disabled = true;
    ui.problem.textContent = '';
    try {
      if (!window.isSecureContext || !navigator.mediaDevices) {
        throw new Error(_('请使用受信任的 HTTPS 打开 LuCI。'));
      }
      microphone = await navigator.mediaDevices.getUserMedia({audio: true});
      const connection = new RTCPeerConnection({iceServers: []});
      peer = connection;
      connection.addEventListener('track', event => {
        ui.received.srcObject = new MediaStream([event.track]);
        ui.received.play().catch(() => { ui.received.controls = true; });
      });
      connection.addEventListener('connectionstatechange', () => {
        if (peer === connection && ['failed', 'closed'].includes(connection.connectionState)) {
          clearClient();
          ui.problem.textContent = _('WebRTC 已断开。');
        }
      });
      for (const track of microphone.getAudioTracks()) connection.addTrack(track, microphone);
      await connection.setLocalDescription(await connection.createOffer());
      await gather(connection);
      const result = check(await connectPeer(connection.localDescription.toJSON()));
      session = result.session;
      revision = undefined;
      await connection.setRemoteDescription(result.answer);
      render({...data, connected: false});
      schedule(0);
    } catch (err) {
      if (session) await phoneAction(session, 'disconnect', 0, '', '').catch(() => {});
      clearClient();
      ui.problem.textContent = err.message;
    } finally {
      busy = false;
      ui.connect.disabled = false;
    }
  };
  ui.form.onsubmit = event => {
    event.preventDefault();
    if (!ui.dial.disabled) act('dial', {source: selected, number: normalize(ui.number.value)});
  };
  ui.hangup.onclick = () => act('hangup');
  ui.disconnect.onclick = () => act('disconnect');
  ui.mute.onclick = () => {
    const [track] = microphone?.getAudioTracks() || [];
    if (!track) return;
    track.enabled = !track.enabled;
    ui.mute.textContent = track.enabled ? _('静音') : _('取消静音');
    ui.mute.setAttribute('aria-pressed', String(!track.enabled));
  };
  schedule(0);
}
