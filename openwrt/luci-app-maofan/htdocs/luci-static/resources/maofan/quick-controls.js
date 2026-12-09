'use strict';
'require baseclass';
'require maofan.core as core';
'require mu300.common as M';
'require mu300.sim-radio as SimRadio';

function controlSlot(sim) {
	if (sim?.actual_sim === 0 || sim?.actual_sim === 1)
		return sim.actual_sim;
	if (sim?.saved_sim === 0 || sim?.saved_sim === 1)
		return sim.saved_sim;
	return sim?.slots === 1 ? 0 : null;
}

function create(active, refresh) {
	M.injectCss();
	var node = document.createElement('section');
	node.className = 'mf-hw-controls';
	node.setAttribute('aria-label', '快捷控制');
	var heading = document.createElement('h4');
	heading.textContent = '快捷控制';
	var grid = document.createElement('div');
	grid.className = 'mf-hw-controls-grid';
	node.append(heading, grid);

	var sim, status, pending = false;
	var buttons = {};
	var toggles = {};

	function add(key, label, action, danger) {
		var button = document.createElement('button');
		button.type = 'button';
		button.className = 'mf-btn' + (danger ? ' mf-btn-danger-soft' : '');
		button.textContent = label;
		button.onclick = action;
		buttons[key] = button;
		grid.appendChild(button);
	}

	function paint() {
		var slot = status?.slot;
		var info = status?.info;
		var signal = core.freshCellSignal(status, slot).latest;
		var cfun = signal?.error ? null : signal?.cfun;
		toggles = {
			data: [0, 1].includes(info?.wan?.up) && controlSlot(sim) != null ? info.wan.up === 1 : null,
			radio: slot != null && [0, 1, 2, 4].includes(cfun) ? cfun === 1 : null,
			wifi: info?.wifi?.available === 1 && !info.wifi.pending ? info.wifi.up === 1 : null
		};
		Object.keys(toggles).forEach(function(key) {
			var value = toggles[key];
			buttons[key].disabled = pending || value == null;
			if (value == null)
				buttons[key].removeAttribute('aria-pressed');
			else
				buttons[key].setAttribute('aria-pressed', String(value));
		});
		buttons.modem.disabled = pending || slot == null;
		buttons.power.disabled = pending;
		buttons.android.hidden = !info?.capabilities?.dualboot;
		buttons.android.disabled = pending;
	}

	async function run(key, choose, scope) {
		if (pending || buttons[key].disabled || !active())
			return;
		var target = sim;
		var slot = scope === 'view' ? status?.slot : controlSlot(target);
		pending = true;
		paint();
		var notice;
		try {
			var action = await choose();
			if (!action || !active())
				return;
			if (scope) {
				var current = await M.callSimGet();
				if (!active())
					return;
				var currentSlot = scope === 'view' ? Number(M.selectedSlot(true)) : controlSlot(current);
				if (currentSlot !== slot || (scope === 'data' && current.saved_sim !== target?.saved_sim) ||
					current.physical?.logical_cards?.[slot] !== target?.physical?.logical_cards?.[slot])
					throw new Error('SIM 卡源已改变，请重新确认操作');
			}
			M.busy(buttons[key], true);
			notice = M.toast('正在执行…', { type: 'busy', timeout: 0 });
			var op = action[0], arg = action[1];
			var result = scope === 'data' ? await M.callDataAct(op, arg, String(slot)) :
				await M.callAct(op, arg, true, scope === 'view' ? slot : null);
			if (op === 'radio' && result?.ok && result.id)
				result = await SimRadio.wait(result, active);
			if (!active())
				return;
			if (op === 'wifi' && result?.ok == null)
				M.toast('热点连接可能已中断，请重新连接后确认状态', { type: 'info' });
			else if (!result?.ok)
				throw new Error(result?.error || '操作失败');
			else
				M.toast(result.pending ? '热点配置已保存，正在应用' :
					(result.started || op === 'os' ? '已提交操作' : '操作已完成'), { type: 'success' });
			refresh();
		} catch (error) {
			if (active())
				M.toast(error.message || '调用失败', { type: 'error' });
		} finally {
			if (notice)
				notice.close();
			M.busy(buttons[key], false);
			pending = false;
			paint();
		}
	}

	function confirm(title, body, options, op, arg) {
		return M.confirmBox(title, body, options).then(function(yes) {
			return yes ? [op, arg] : null;
		});
	}

	add('data', '数据连接', function() {
		var on = toggles.data;
		return run('data', function() {
			return confirm(on ? '断开数据连接' : '建立数据连接',
				on ? '依赖蜂窝数据的设备将暂时无法上网。' : '将建立蜂窝数据连接，可能产生流量费用。',
				{ danger: on }, 'data', on ? 'down' : 'up');
		}, 'data');
	});
	add('radio', '蜂窝射频', function() {
		var on = toggles.radio;
		var name = M.slotName(status?.slot, sim);
		return run('radio', function() {
			return confirm(name + ' · ' + (on ? '关闭蜂窝射频' : '打开蜂窝射频'),
				on ? '关闭后该卡无法通话、收发短信或上网，设置会在重启后保留。' :
					'将开启这张卡的射频，设置会在重启后保留。',
				{ danger: on }, 'radio', on ? 'off' : 'on');
		}, 'view');
	});
	add('wifi', 'Wi-Fi 热点', function() {
		var on = toggles.wifi;
		return run('wifi', function() {
			return confirm(on ? '关闭 Wi-Fi 热点' : '打开 Wi-Fi 热点',
				on ? '所有热点客户端将断开，包括经热点访问的管理页面。' : '将使用已保存的配置开启 Wi-Fi 热点。',
				{ danger: on }, 'wifi', on ? 'off' : 'on');
		});
	});
	add('modem', '重启调制解调器', function() {
		return run('modem', function() {
			return confirm('重启调制解调器', '蜂窝连接会中断 1-2 分钟。', { danger: true }, 'modem-reset', null);
		}, 'view');
	}, true);
	add('power', '关机或重启', function() {
		return run('power', async function() {
			var op = await M.choiceBox('关机或重启', '执行后所有连接都会断开。', [
				{ label: '取消' },
				{ label: '关机', value: 'poweroff', danger: true },
				{ label: '重启', value: 'reboot', danger: true }
			]);
			return op ? [op, null] : null;
		});
	}, true);
	add('android', '切换到 Android', function() {
		return run('android', function() {
			return confirm('切换到 Android 系统', '设备将立即重启进入 Android，当前管理连接和蜂窝共享都会断开。',
				{ danger: true, okText: '切换并重启' }, 'os', 'android');
		});
	}, true);

	paint();
	return {
		node: node,
		update: function(nextSim, nextStatus) {
			sim = nextSim;
			status = nextStatus;
			paint();
		}
	};
}

return baseclass.extend({ controlSlot: controlSlot, create: create });
