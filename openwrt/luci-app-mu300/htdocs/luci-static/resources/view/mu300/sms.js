'use strict';
'require view';
'require poll';
'require mu300.common as M';

/* 短信 -- 聊天式界面。数据在设备本地池（mu300-smsd 与 SIM 同步）：
 *   左列会话列表（按联系人分组，最新时间排序，未读徽标）
 *   右侧对话区：气泡（收到的左侧灰底 / 发出的右侧品牌底）+ 时间戳
 *   底部输入栏：号码 + 内容，Enter 发送、Shift+Enter 换行
 * 打开会话时逐条取全文（sms_show 顺带把未读标记已读）。列表/取文都是纯文件读，
 * 发送与 SIM 同步走 AT（后者后台执行）。删除单条：气泡上右键或长按。 */

var MAX_PAGES = 5;   /* 每张卡保留既有的 5 页显示窗口 */

function messageKey(message) { return message.slot + ':' + message.id; }

function newerFirst(a, b) {
	return (Number(b.received) || 0) - (Number(a.received) || 0) ||
		String(b.time || '').localeCompare(String(a.time || '')) ||
		Number(b.id) - Number(a.id) || a.slot.localeCompare(b.slot);
}

function dataSlot(info) {
	var actual = String(info.actual_sim);
	return actual === '0' || actual === '1' ? actual : String(Number(info.saved_sim) === 1 ? 1 : 0);
}

return view.extend({
	load: function() { return M.callSimGet(); },

	render: function(info) {
		M.injectCss();
		var root = document.createElement('div');
		M.watchSms(root);
		root.className = 'mud mud-sms';
		root.innerHTML = `
<div class="mud-sec" style="margin-top:0">
  <div class="mud-sms-heading"><h2>短信</h2><span id="mud-sms-stat"></span></div>
  <div class="mud-note" id="mud-sms-capacity" style="display:none;margin-bottom:10px"></div>
  <div class="mud-sms-toolbar">
    <button class="mud-btn" id="mud-sms-refresh">刷新</button>
    <button class="mud-btn" id="mud-sms-sync">从 SIM 同步</button>
    <button type="button" class="mud-btn warn" id="mud-sms-delete-conversation" disabled>删除会话</button>
    <button class="mud-btn warn" id="mud-sms-clear">清空本地池</button>
  </div>
  <div class="mud-chat">
    <div class="mud-sms-sidebar">
      <div class="mud-sms-pane-title">会话</div>
      <div class="mud-convs" id="mud-sms-convs"><div class="mud-note">加载中…</div></div>
    </div>
    <div class="mud-thread">
      <div class="mud-msgs" id="mud-sms-msgs"><div class="mud-note" style="margin:8px 2px">选择左侧会话，或直接在下方输入号码发送。</div></div>
      <div class="mud-sms-compose">
        <div class="mud-sms-address"><label><span>收件人</span>
          <input id="mud-sms-num" placeholder="收件人：号码，如 10086 或 +86..." spellcheck="false" inputmode="tel"/>
        </label><label id="mud-sms-send-card" hidden><span>发送卡</span>
          <select id="mud-sms-send-slot"></select>
        </label></div>
      <div class="mud-comp">
        <textarea id="mud-sms-text" placeholder="短信内容（Enter 发送，Shift+Enter 换行）" rows="1"></textarea>
        <button class="mud-btn" id="mud-sms-send">发送</button>
      </div>
      </div>
    </div>
  </div>
  <div class="mud-note" id="mud-sms-note">发送走 AT+CMGS（PDU 模式）；通道忙会提示重试。删除单条：在气泡上右键（手机长按）。</div>
</div>`;
		root.prepend(E('link', { rel: 'stylesheet', href: L.resource('view/mu300/sms.css') }));
		M.localize(root);
		this.Q = function(id) { return root.querySelector('#mud-' + id); };
		this.sel = null;          /* 当前会话的 peer */
		this.convs = Object.create(null);
		this.cache = Object.create(null);
		this.inbox = Object.create(null);
		this._simKey = this._sig = null;
		this.updateSIMs(info || {});
		this.wire(root);
		this.reload();
		this.resumeJob();
		return root;
	},

	updateSIMs: function(info) {
		this.info = info;
		this.slots = info.slots === 2 ? ['0', '1'] : ['0'];
		var labels = this.slots.map(function(slot) { return M.slotName(slot, info); });
		var defaultSlot = this.slots.length === 1 ? '0' : dataSlot(info);
		var key = JSON.stringify([defaultSlot, labels]);
		if (key === this._simKey) return;
		this._simKey = key;
		var select = this.Q('sms-send-slot'), previous = select.value;
		// A background refresh must not turn an explicit SIM2 choice into Auto.
		var unavailable = previous === '1' && this.slots.length === 1;
		this.Q('sms-send-card').hidden = this.slots.length === 1 && !unavailable;
		select.replaceChildren(E('option', { value: 'auto' },
			M.translate('默认发送卡') + ' · ' + labels[Number(defaultSlot)]));
		this.slots.forEach(function(slot) {
			select.appendChild(E('option', { value: slot }, labels[Number(slot)]));
		});
		if (unavailable)
			select.appendChild(E('option', { value: previous, disabled: true },
				M.slotName(previous, info) + ' · ' + M.translate('SIM 卡槽不可用')));
		select.value = unavailable || this.slots.includes(previous) ? previous : 'auto';
	},

	wire: function(root) {
		var self = this;

		this.Q('sms-delete-conversation').onclick = () => this.delConversation();
		this.Q('sms-refresh').onclick = function() { self.reload(); };
		/* 每 5 s 自动刷新（纯本地池读）；打开中的会话随 build() 重渲染，滚动位置保持 */
		function update() {
			if (!root.isConnected) { poll.remove(update); return; }
			return self.reload(true);
		}
		poll.add(update, 5);
		this.Q('sms-sync').onclick = function() {
			var btn = this;
			M.busy(btn, true);
			M.toast('正在后台从 SIM 同步（AT+CMGL）…', { type: 'busy' });
			Promise.all(self.slots.map(function(slot) { return L.resolveDefault(M.callSmsSync(slot), {}); })).then(function(results) {
				M.busy(btn, false);
				if (results.every(function(r) { return r && r.started; }))
					M.toast('SIM 同步已开始，几秒后自动刷新。', { type: 'success' });
				else self.note('部分卡槽未能启动同步。', 'error');
				setTimeout(function() { self.reload(); }, 8000);
			});
		};
		this.Q('sms-clear').onclick = function() {
			if (self._deleting) return;
			M.confirmBox('清空本地短信池', self.slots.length === 2 ? '清空两张卡的本地短信，SIM 卡上的短信会保留。' :
				'只删本地文件，SIM 上的不动。', { danger: true, okText: '清空' })
				.then(function(go) {
					if (!go) return;
					Promise.all(self.slots.map(function(slot) { return L.resolveDefault(M.callSmsDel('all', '0', slot), {}); })).then(function(results) {
						if (results.some(function(r) { return !r || !r.ok; })) self.note('删除失败', 'error');
						self.cache = Object.create(null);
						self.sel = null;
						self.Q('sms-msgs').replaceChildren();
						self.reload();
					});
				});
		};
		this.Q('sms-send').onclick = function() { self.send(); };
		var txt = this.Q('sms-text');
		txt.addEventListener('keydown', function(ev) {
			if (ev.key == 'Enter' && !ev.shiftKey) { ev.preventDefault(); self.send(); }
		});
		txt.addEventListener('input', function() {
			this.style.height = 'auto';
			this.style.height = Math.min(120, this.scrollHeight) + 'px';
		});
	},

	conversationButton: function() {
		this.Q('sms-delete-conversation').disabled = !!this._deleting || !this.sel ||
			this.sel === '?' || !this.convs[this.sel];
	},

	// Fetch every page independently of the merged inbox display window.
	conversationIds: async function(peer, slot) {
		var seen = new Set(), ids = [], pages, total;
		for (var page = 1; ; page++) {
			var r = await M.callSmsList(String(page), slot);
			if (!r || r.error || r.ok === false || r.ok === 0 || !Array.isArray(r.msgs) ||
				Number(r.page) !== page || !Number.isSafeInteger(r.pages) || r.pages < page ||
				!Number.isSafeInteger(r.total) || r.total < 0 || (r.pages > 1 && !r.msgs.length) ||
				(page > 1 && (r.pages !== pages || r.total !== total)))
				throw new Error(M.translate('短信列表读取失败'));
			pages = r.pages;
			total = r.total;
			for (var msg of r.msgs) {
				var id = String(msg.id);
				if (!/^[0-9]+$/.test(id) || seen.has(id)) throw new Error(M.translate('短信编号无效'));
				seen.add(id);
				if (msg.peer === peer) ids.push({ slot: slot, id: id });
			}
			if (page === pages) break;
		}
		if (seen.size !== total) throw new Error(M.translate('短信列表读取失败'));
		return ids;
	},

	delConversation: async function() {
		var peer = this.sel, slots = this.slots.slice(), button = this.Q('sms-delete-conversation');
		if (button.disabled || this._deleting || !peer || peer === '?' || !this.convs[peer]) return;
		this._deleting = true;
		this.conversationButton();
		var done = 0, items = [], started = false;
		var info = this.info;
		try {
			for (var slot of slots) items.push(...await this.conversationIds(peer, slot));
			if (!items.length) return this.note('会话已无可删除的短信。');
			var groups = slots.map(slot => ({
				slot: slot, count: items.filter(m => m.slot === slot).length
			})).filter(g => g.count);
			var label = g => M.slotName(g.slot, info) + ' (' + g.count + ')';
			if (groups.length > 1) {
				var scope = await M.choiceBox('删除会话', peer, [
					{ label: '取消', value: null },
					...groups.map(g => ({ label: label(g), value: g.slot })),
					{ label: '两张卡', value: 'both' }
				]);
				if (scope !== 'both') {
					if (!slots.includes(scope)) return;
					items = items.filter(m => m.slot === scope);
					groups = groups.filter(g => g.slot === scope);
				}
			}
			var choice = await M.choiceBox('删除整个会话', peer + '\n' + groups.map(label).join(' · ') +
				'\n' + M.translate('将删除') + ' ' + items.length + ' ' + M.translate('条短信，删除后不可恢复。'),
				[{ label: '取消', value: null }, { label: '仅删本地', value: 'local' },
				 { label: '本地 + SIM', value: 'sim', danger: true }]);
			if (choice !== 'local' && choice !== 'sim') return;
			// Do not send a SIM deletion to a different physical source after confirmation.
			var current = await M.callSimGet();
			if (!current || ![1, 2].includes(current.slots) || groups.some(g =>
				Number(g.slot) >= current.slots ||
				info.physical?.logical_cards?.[g.slot] !== current.physical?.logical_cards?.[g.slot]))
				throw new Error(M.translate('查看卡槽已改变，请重新确认操作'));
			this.note('正在删除会话…', 'busy');
			for (var item of items) {
				if (!button.isConnected || !this.slots.includes(item.slot))
					throw new Error(M.translate('SIM 卡槽不可用'));
				started = true;
				var result = await M.callSmsDel(item.id, choice === 'sim' ? '1' : '0', item.slot);
				if (!result || (result.ok !== 1 && result.ok !== true))
					throw new Error(result?.error || M.translate('删除失败'));
				delete this.cache[messageKey(item)];
				done++;
			}
			this.note(M.translate('会话删除完成') + ' · ' + done, 'success');
		} catch (error) {
			this.note(M.translate('会话删除未完成') + ' · ' + done + '/' + items.length + ' · ' + error.message, 'error');
		} finally {
			this._deleting = false;
			this.conversationButton();
			if (started && button.isConnected) {
				if (this._loading) await this._loading;
				this._sig = null;
				await this.reload();
			}
		}
	},

	/* 删除走气泡右上角的垃圾桶图标，多选对话框区分「仅本地 / 本地+SIM」 */
	delMsg: function(message) {
			if (this._deleting) return;
			var self = this;
			M.choiceBox('删除这条短信', '删除后不可恢复。',
				[ { label: '取消', value: null },
				  { label: '仅删本地', value: 'local' },
				  { label: '本地 + SIM', value: 'sim', danger: true } ])
				.then(function(choice) {
					if (!choice) return;
					L.resolveDefault(M.callSmsDel(message.id, choice === 'sim' ? '1' : '0', message.slot)).then(function(r) {
						r = r || {};
						if (!r.ok) { self.note(M.translate('删除失败') + (r.error ? ': ' + r.error : ''), 'error'); return; }
						delete self.cache[messageKey(message)];
						self.note(choice === 'sim' ? '已删除（本地 + SIM）' : '已删除（仅本地）', 'success');
						self.reload();
					});
				});
		},

	/* 动态提示统一走顶部 toast；页面底部那行只保留静态帮助文案 */
	note: function(t, type) { M.toast(t, { type: type || 'info' }); },

	resumeJob: function() {
		var self = this;
		this._resuming = true;
		Promise.all(this.slots.map(function(slot) {
			return L.resolveDefault(M.callSmsJob(slot), {}).then(function(status) {
				return status && status.running ? slot : null;
			});
		})).then(function(slots) {
			var running = slots.find(function(slot) { return slot !== null; });
			if (running != null) {
				self.note('发送中…', 'busy');
				self.watchJob(running);
			}
		}).finally(function() { self._resuming = false; });
	},

	watchJob: function(slot) {
		if (this._jobWatch) return;
		this._jobWatch = true;
		var self = this, btn = this.Q('sms-send');
		var started = Date.now();
		var stop = function() { self._jobWatch = false; M.busy(btn, false); };
		M.busy(btn, true);
		var tick = function() {
			if (!btn.isConnected) { stop(); return; }
			M.callSmsJob(slot).then(function(j) {
				if (!btn.isConnected) { stop(); return; }
				if (j && j.running && Date.now() - started < 120000) {
					setTimeout(tick, 1000); return;
				}
				stop();
				if (j && j.done) self.sent(j);
				else self.note('调用失败', 'error');
			}, function() { stop(); self.note('调用失败', 'error'); });
		};
		tick();
	},

	sent: function(r) {
		if (r.ok) {
			this.note('已发送，稍后自动刷新。', 'success');
			this.Q('sms-text').value = '';
			setTimeout(L.bind(this.reload, this), 2500);
		} else {
			this.note(M.translate('发送失败：') + M.translate(r.error || '未知错误') +
				(r.busy ? M.translate('（AT 通道正忙，稍后重试）') : ''), 'error');
		}
	},

	send: function() {
		if (this._sending || this._jobWatch || this._resuming) return;
		var self = this;
		var num = (this.Q('sms-num').value || '').trim();
		var text = (this.Q('sms-text').value || '').replace(/\s+$/, '');
		if (!num || !text) { this.note('号码和内容都要填。', 'error'); return; }
		var btn = this.Q('sms-send');
		this._sending = true;
		M.busy(btn, true);
		this.note('发送中…', 'busy');
		var selection = this.Q('sms-send-slot').value;
		var slot;
		M.callSimGet().then(function(info) {
			if (!info || (info.slots !== 1 && info.slots !== 2)) throw new Error('SIM status unavailable');
			var allowed = info.slots === 2 ? ['0', '1'] : ['0'];
			slot = selection === 'auto' ? (info.slots === 1 ? '0' : dataSlot(info)) : selection;
			if (!allowed.includes(slot)) return { ok: 0, error: 'SIM 卡槽不可用' };
			return M.callSmsSend(num, text, slot);
		}).then(function(r) {
			self._sending = false;
			r = r || {};
			if (r.ok && r.job) { self.watchJob(slot); return; }
			M.busy(btn, false);
			self.sent(r);
		}, function() { self._sending = false; M.busy(btn, false); self.note('调用失败', 'error'); });
	},

	/* Automatic polls reuse each native pool independently. Manual refresh and
	 * local writes bypass the cache, including same-second directory changes. */
	reload: function(polling) {
		if (!polling) this.inbox = Object.create(null);
		if (this._loading) return this._loading;
		var self = this, inbox = this.inbox;
		async function readSlot(slot) {
			try {
				var head = await M.callInboxHead(slot);
				if (!head || head.error || (!head.adapter && head.count == null))
					throw new Error('Unable to read SMS state');
				var signature = JSON.stringify([head.source, head.next_id, head.count, head.mtime]);
				if (!head.adapter && inbox[slot]?.signature === signature) {
					// CPMS timestamps refresh independently of the message pool.
					Object.assign(inbox[slot].stat, head.storage);
					return inbox[slot];
				}

				var result = { slot: slot, messages: [], signature: signature };
				// External adapters own their pagination and have no native signature.
				for (var page = 1; page <= MAX_PAGES; page++) {
					var r = head.adapter ? await M.callSmsList(String(page), slot) :
						await M.callInboxList('1', '50', slot);
					if (!r || r.error || !Array.isArray(r.msgs)) throw new Error('Unable to read SMS');
					if (page === 1) result.stat = r;
					r.msgs.forEach(function(m) { result.messages.push(Object.assign({}, m, { slot: slot })); });
					if (!head.adapter || !(page < r.pages)) break;
				}
				if (!head.adapter) inbox[slot] = result;
				return result;
			} catch (e) {
				delete inbox[slot];
				return { slot: slot, messages: [], error: true };
			}
		}
		this._loading = L.resolveDefault(M.callSimGet(), this.info).then(function(info) {
			self.updateSIMs(info);
			if (self.slots.length === 1) delete inbox['1'];
			return Promise.all(self.slots.map(readSlot));
		}).then(function(results) {
			self.stats = results;
			results.forEach(function(r) {
				if (!r.error) M.observeSms(Number(r.slot), { msgs: r.messages });
			});
			self.build(results.reduce(function(messages, result) {
				return messages.concat(result.messages);
			}, []).sort(newerFirst));
		}).finally(function() { self._loading = null; });
		return this._loading;
	},

	build: function(all) {
		var self = this;
		/* 5 秒轮询的防闪烁：数据签名没变（无新消息、无未读状态翻转）就完全
		 * 不重绘——整块 innerHTML 重建 + 全文异步回填会产生肉眼可见的闪烁 */
		var capacity = [], full = false;
		var total = 0, unread = 0;
		this.stats.forEach(function(result) {
			var name = M.slotName(result.slot, self.info);
			var st = result.stat;
			if (result.error) capacity.push(name + ' · ' + M.translate('短信服务暂不可用'));
			if (!st) return;
			total += st.total || 0;
			unread += st.unread || 0;
			if (st.sim_total > 0 && st.sim_seen && Date.now() / 1000 - st.sim_seen < 120) {
				full = full || st.sim_used >= st.sim_total;
				capacity.push(name + ' · ' + M.translate('SIM 存储') + ' ' + st.sim_used + '/' + st.sim_total);
			}
		});
		if (full) capacity.push(M.translate('SIM 存储已满；自动归档尚未释放空间，请检查短信服务。'));
		var sig = [this._simKey, total, unread, capacity.join('|'), all.map(function(m) {
			return messageKey(m) + ':' + m.status;
		}).join(',')].join('|');
		if (sig === this._sig) return;
		this._sig = sig;
		this.convs = Object.create(null);
		all.forEach(function(m) {
			var peer = m.peer || '?';
			if (!self.convs[peer]) self.convs[peer] = { msgs: [], unread: 0 };
			self.convs[peer].msgs.push(m);
			if (m.status === 'unread') self.convs[peer].unread++;
		});
		var peers = Object.keys(this.convs).sort(function(a, b) {
			return newerFirst(self.convs[a].msgs[0], self.convs[b].msgs[0]);
		});
		this.Q('sms-stat').textContent = M.translate('· ' + total + ' 条' +
			(unread ? '，' + unread + ' 条未读' : '') + ' · ' + peers.length + ' 个会话');
		var cap = this.Q('sms-capacity');
		cap.style.display = capacity.length ? '' : 'none';
		cap.textContent = capacity.join(' · ');
		cap.style.color = full ? 'var(--error,#c93636)' : '';
		var box = this.Q('sms-convs');
		if (this.sel && !this.convs[this.sel]) {
			this.sel = null;
			this.Q('sms-msgs').replaceChildren();
		}
		this.conversationButton();
		if (!peers.length) {
			box.innerHTML = '<div class="mud-note" style="margin:6px">' + M.esc(M.translate('池子是空的：收到/发出的短信会出现在这里，或点「从 SIM 同步」。')) + '</div>';
			return;
		}
		box.innerHTML = peers.map(function(p) {
			var cv = self.convs[p];
			var last = cv.msgs[0];
			return '<div class="mud-conv' + (p === self.sel ? ' sel' : '') + '" data-peer="' + M.esc(p) + '">' +
				'<div class="n"><span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' + M.esc(p) + '</span>' +
				(cv.unread ? '<span class="mud-badge">' + cv.unread + '</span>' : '') + '</div>' +
				'<div class="p">' + M.esc((last.dir === 'mo' ? M.translate('我: ') : '') + (last.preview || '')) + '</div>' +
				'<div class="p mud-sms-meta">' + self.simTag(last.slot) + M.esc(last.time || '') + '</div></div>';
		}).join('');
		box.querySelectorAll('.mud-conv').forEach(function(el) {
			el.onclick = function() { self.open(el.getAttribute('data-peer')); };
		});
		if (this.sel) this.open(this.sel, true);
	},

	simTag: function(slot) {
		return '<span class="mud-sms-sim" data-slot="' + slot + '">' + M.esc(M.slotName(slot, this.info)) + '</span>';
	},

	/* 全文缓存以卡槽与 ID 联合定位。 */
	open: function(peer, refresh) {
		var self = this;
		var keepScroll = this.Q('sms-msgs') ? this.Q('sms-msgs').scrollTop : 0;
		this.sel = peer;
		this.conversationButton();
		this.cache = this.cache || {};
		if (!refresh) this.Q('sms-num').value = peer.replace(/[^+0-9]/g, '');
		this.Q('sms-convs').querySelectorAll('.mud-conv').forEach(function(el) {
			el.className = (el.getAttribute('data-peer') === peer ? 'mud-conv sel' : 'mud-conv');
		});
		var cv = this.convs[peer];
		var msgsEl = this.Q('sms-msgs');
		msgsEl.innerHTML = '';
		cv.msgs.slice().reverse().forEach(function(m) {   /* 旧 -> 新 */
			var div = document.createElement('div');
			div.className = 'mud-bub' + (m.dir === 'mo' ? ' out' : '');
			var key = messageKey(m);
			div.setAttribute('data-id', key);
			var full = self.cache[key];
			div.innerHTML = '<span class="bd">' + M.esc(full || m.preview || '') +
				(!full && m.preview && m.preview.length >= 44 ? '…' : '') + '</span>' +
				'<span class="tm mud-sms-meta">' + self.simTag(m.slot) + M.esc((m.time || '').split(' ').pop() || '') + '</span>';
			msgsEl.appendChild(div);
			if (!full && m.status === 'unread') div.querySelector('.bd').style.fontWeight = '600';
			msgsEl.scrollTop = keepScroll;
			/* 没缓存的才拉全文（本地池读）：拉到后缓存，重绘直接用 */
			if (!full) {
				L.resolveDefault(M.callSmsShow(m.id, m.slot)).then(function(r) {
					r = r || {};
					if (!r.ok) return;
					if (m.status === 'unread') delete self.inbox[m.slot];
					/* show 的输出是头部 + "---" + 正文（单换行，无空行）：
					 * 按 \n\n 切分会取到空串——气泡被清空的根源 */
					var body = (r.text || '').split('\n---\n').slice(1).join('\n---\n').trim();
					if (!body) return;
					self.cache[key] = body;
					var bd = div.querySelector('.bd');
					if (bd && document.contains(div)) {
						bd.textContent = body;
						bd.style.fontWeight = '';
						bd.classList.add('fadein');   /* 预览 -> 全文的淡入过渡 */
					}
				});
			}
			/* 垃圾桶删除按钮：气泡右上角，悬停显形（触屏常显由 opacity 常开保证） */
			var del = document.createElement('button');
			del.className = 'mud-del';
			del.title = M.translate('删除');
			del.innerHTML = '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
				'<path d="M3 6h18"/><path d="M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2"/>' +
				'<path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6M14 11v6"/></svg>';
			del.onclick = function(ev) { ev.stopPropagation(); self.delMsg(m); };
			div.appendChild(del);
		});
		msgsEl.scrollTop = msgsEl.scrollHeight;
	}
});
