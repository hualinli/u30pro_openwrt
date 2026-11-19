'use strict';
'require view';
'require rpc';
'require poll';
'require ui';

const object = 'f50pro-bluetooth';
const status = rpc.declare({ object, method: 'status', reject: true });
const pairing = rpc.declare({ object, method: 'pairing', reject: true });
const command = rpc.declare({ object, method: 'command', params: ['action', 'address'], reject: true });
const reply = rpc.declare({ object, method: 'reply', params: ['id', 'accept', 'value'], reject: true });

const labels = {
	on: '开启蓝牙', off: '关闭蓝牙', scan: '扫描', stop_scan: '停止扫描',
	pair: '配对', connect: '连接', disconnect: '断开', forget: '取消配对'
};

const errors = {
	bluetooth_service_unavailable: '蓝牙服务暂不可用',
	bluetooth_busy: '蓝牙正在处理另一项操作',
	bluetooth_is_off: '请先开启蓝牙',
	bluetooth_uart_attachment_failed: '蓝牙控制器未能启动',
	bluetooth_uart_attachment_lost: '蓝牙控制器连接中断',
	bluetooth_uart_command_timed_out: '蓝牙控制器响应超时',
	device_not_found_scan_first: '设备已离开扫描结果，请重新扫描',
	pairing_request_expired: '配对请求已过期，请重新配对',
	pin_required: '请输入设备的 PIN',
	invalid_passkey: '配对码须为 1 到 6 位数字'
};

function success(result) {
	if (!result.ok)
		throw new Error(errors[result.error] || result.error || errors.bluetooth_service_unavailable);
	return result;
}

function notice(error) {
	ui.addNotification(null, E('p', {}, [error.message]), 'error');
}

function button(label, disabled, click) {
	return E('button', {
		'type': 'button',
		'class': 'cbi-button',
		'disabled': disabled ? '' : null,
		'click': ui.createHandlerFn(null, click)
	}, [label]);
}

function requestForm(request) {
	const display = request.kind === 'display_pin' || request.kind === 'display_passkey';
	const entry = request.kind === 'pin' || request.kind === 'passkey';
	const input = entry ? E('input', {
		'type': 'text', 'class': 'cbi-input-text', 'maxlength': request.kind === 'pin' ? 16 : 6,
		'inputmode': request.kind === 'passkey' ? 'numeric' : 'text',
		'aria-label': '蓝牙配对码', 'autocomplete': 'off'
	}) : null;
	let message = '是否允许此设备配对？';
	if (display)
		message = '请在对端设备输入配对码 ' + request.value;
	else if (entry)
		message = request.kind === 'pin' ? '请输入对端设备的 PIN' : '请输入对端设备显示的配对码';
	else if (request.kind === 'confirm')
		message = '请确认两台设备都显示配对码 ' + request.value;
	else if (request.kind === 'service')
		message = '是否允许此设备使用蓝牙服务 ' + request.value + '？';
	const respond = accept => reply(request.id, accept, input?.value || '').then(success).catch(notice);
	const content = [E('p', {}, [request.device + '　' + message])];
	if (input)
		content.push(input, ' ');
	if (!display)
		content.push(button('确认', false, () => respond(true)), ' ',
			button('拒绝', false, () => respond(false)));
	return E('div', { 'class': 'alert-message' }, content);
}

return view.extend({
	handleSave: null,
	handleSaveApply: null,
	handleReset: null,

	render() {
		const writable = L.hasViewPermission() === true;
		const controls = E('div');
		const requests = E('div');
		const devices = E('div');
		const root = E('div', {}, [E('h2', {}, ['蓝牙']), controls, requests, devices]);
		let snapshot = '';
		let pending = '';
		let sending = false;
		let latest;

		const run = async (action, mac) => {
			if (sending || latest.busy)
				return;
			sending = true;
			try {
				success(await command(action, mac || ''));
				latest.busy = action;
				update(latest);
			} catch (error) {
				notice(error);
			} finally {
				sending = false;
			}
		};

		const update = state => {
			latest = state;
			const key = JSON.stringify(state);
			if (key === snapshot)
				return;
			snapshot = key;
			const actions = [];
			const disabled = !writable || !!state.busy;
			if (writable) {
				const power = state.powered ? 'off' : 'on';
				const scan = state.scanning ? 'stop_scan' : 'scan';
				actions.push(button(labels[power], disabled, () => run(power)), ' ',
					button(labels[scan], disabled || !state.powered, () => run(scan)));
			}
			const statusText = state.busy ? labels[state.busy] + '中…'
				: state.scanning ? '正在扫描附近设备…'
				: state.powered ? '蓝牙已开启' : '蓝牙已关闭';
			controls.replaceChildren(E('p', { 'role': 'status' }, [statusText]), ...actions);
			if (state.error)
				controls.appendChild(E('p', { 'class': 'alert-message warning' }, [
					errors[state.error] || state.error
				]));
			if (!state.devices.length) {
				devices.replaceChildren(...(state.powered ? [E('p', {}, ['暂无设备'])] : []));
				return;
			}
			const columns = ['设备', '状态', '信号'];
			if (writable)
				columns.push('操作');
			const table = E('table', { 'class': 'table' }, [
				E('tr', { 'class': 'tr table-titles' }, columns.map(
					label => E('th', { 'class': 'th' }, [label])))
			]);
			for (const device of state.devices) {
				const name = device.Alias || device.Name;
				const paired = device.Paired;
				const connected = device.Connected;
				const columns = [
					name && name !== device.Address
						? [document.createTextNode(name), E('br'), E('small', {}, [device.Address])]
						: [device.Address],
					[connected ? '已连接' : paired ? '已配对' : '可配对'],
					[Number.isFinite(device.RSSI) ? device.RSSI + ' dBm' : '—']
				];
				if (writable) {
					const actions = [];
					if (!paired)
						actions.push('pair');
					actions.push(connected ? 'disconnect' : 'connect');
					if (paired)
						actions.push('forget');
					columns.push(actions.flatMap(action => [
						button(labels[action], disabled, () => run(action, device.Address)), ' '
					]));
				}
				table.appendChild(E('tr', { 'class': 'tr' }, columns.map(
					value => E('td', { 'class': 'td' }, value))));
			}
			devices.replaceChildren(table);
		};

		let mounted = false;
		const refresh = async () => {
			if (!root.isConnected) {
				if (mounted)
					poll.remove(refresh);
				return;
			}
			mounted = true;
			try {
				const state = success(await status());
				if (!sending)
					update(state);
				const active = writable && state.busy === 'pair'
					? success(await pairing()).requests : [];
				const key = JSON.stringify(active);
				if (key !== pending) {
					pending = key;
					requests.replaceChildren(...active.map(requestForm));
				}
			} catch (error) {
				snapshot = '';
				pending = '';
				controls.replaceChildren(E('p', { 'role': 'status' }, [error.message]));
				requests.replaceChildren();
				devices.replaceChildren();
			}
		};
		poll.add(refresh, 2);
		return root;
	}
});
