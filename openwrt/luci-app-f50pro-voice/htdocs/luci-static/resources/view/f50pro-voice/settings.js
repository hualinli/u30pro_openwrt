'use strict';
'require view';
'require form';
'require rpc';

const status = rpc.declare({ object: 'f50pro_voice', method: 'status', expect: { '': {} } });

return view.extend({
	load: function() {
		return L.resolveDefault(status(), {});
	},

	render: function(state) {
		const map = new form.Map('f50pro_voice', '电话设置');
		const gateway = map.section(form.NamedSection, 'gateway', 'gateway');
		let option = gateway.option(form.Flag, 'enabled', '启用电话网关');
		option.rmempty = false;
		option.default = '0';

		option = gateway.option(form.ListValue, 'slot', '通话卡源（按 IMEI）',
			'外置 SIM 1 对应 IMEI 2，外置 SIM 2 对应 IMEI 1。也可在 SIM 卡管理中查看每个 IMEI 当前使用的卡源。');
		option.value('0', 'IMEI 1');
		option.value('1', 'IMEI 2');
		option.default = '0';
		option.rmempty = false;

		option = gateway.option(form.Value, 'ring_seconds', '来电响铃时间（秒）');
		option.datatype = 'range(10,25)';
		option.default = '25';
		option.rmempty = false;

		option = gateway.option(form.Flag, 'voicemail', '无人接听时转入语音信箱',
			'启用后，无人接听的来电会在提示音后录制留言，最长 60 秒。');
		option.default = '0';
		option.rmempty = false;

		const gatewayState = typeof state.running === 'boolean' ? (state.running ? '运行中' : '已停止') : '暂不可读';
		const sipState = typeof state.configured !== 'boolean' ? '暂不可读' :
			!state.configured ? 'Asterisk 分机未就绪' : state.contacts ? '已注册' : '未注册';
		return map.render().then(content => E('div', [
			content,
			E('div', { class: 'cbi-section' }, [
				E('p', '电话网关：' + gatewayState),
				E('p', 'SIP 分机 f50-sip：' + sipState),
				E('p', '客户端使用 SIP/UDP 5060，编码选择 G.711 μ-law（PCMU）。分机密码由 Asterisk 配置。')
			])
		]));
	}
});
