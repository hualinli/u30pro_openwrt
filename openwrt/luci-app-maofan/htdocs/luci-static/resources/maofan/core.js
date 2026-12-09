'use strict';
'require baseclass';

const DEVICE_HISTORY_POINTS = 16;

function public4(ip) {
	if (typeof ip !== 'string' || !/^\d+\.\d+\.\d+\.\d+$/.test(ip))
		return false;
	var a = ip.split('.').map(Number);
	if (a.some(function(n) { return n > 255; }))
		return false;
	var n = ((a[0] * 16777216) + (a[1] * 65536) + (a[2] * 256) + a[3]) >>> 0;
	var reserved = [
		[0, 8],
		[0x0a000000, 8],
		[0x64400000, 10],
		[0x7f000000, 8],
		[0xa9fe0000, 16],
		[0xac100000, 12],
		[0xc0000000, 24],
		[0xc0000200, 24],
		[0xc0586300, 24],
		[0xc0a80000, 16],
		[0xc6120000, 15],
		[0xc6336400, 24],
		[0xcb007100, 24],
		[0xe0000000, 3]
	];
	return !reserved.some(function(r) {
		return (n >>> (32 - r[1])) === (r[0] >>> (32 - r[1]));
	});
}

function ipStatus(wan, nat, now) {
	var name = wan && wan.role === 'lan' ? 'LAN' : 'WAN';
	if (!wan || !wan.up || !wan.ip)
		return { kind: 'muted', text: name + ' IPv4 未连接' };
	if (!nat || !nat.public_ip)
		return { kind: 'muted', text: '尚未检测公网 IPv4' };
	if (nat.wan_ip !== wan.ip || nat.device !== wan.device || now - nat.time > 86400)
		return { kind: 'muted', text: '检测结果已过期，请重新检测' };
	if (wan.ip === nat.public_ip && public4(wan.ip))
		return { kind: 'ok', text: '拥有公网 IPv4' };
	if (wan.ip !== nat.public_ip && public4(nat.public_ip))
		return { kind: 'warn', text: '上游可能还有一层 NAT' };
	return { kind: 'muted', text: '公网 IPv4 结果无法确认' };
}

// A bypass router (旁路由) has no WAN link; the LAN interface carries the
// uplink instead. Keep every WAN-labelled string in one place so the
// dashboard can follow the effective uplink role.
function uplink(wan) {
	var w = wan || {};
	var role = w.role === 'lan' ? 'lan' : 'wan';
	var bypass = role === 'lan' && !!w.bypass;
	var name = role === 'lan' ? 'LAN' : 'WAN';
	var up = !!w.up;
	return {
		role: role,
		bypass: bypass,
		up: up,
		name: name,
		status: up
			? (bypass ? '旁路由 · 已联网' : (role === 'lan' ? 'LAN 已连接' : '网络正常'))
			: (role === 'lan' ? 'LAN 未连接' : 'WAN 未连接'),
		rxNote: name + ' 实际接收速率',
		txNote: name + ' 实际发送速率',
		ipLabel: name + ' IPv4',
		proto: bypass ? '旁路由' : (role === 'lan' ? 'LAN 接入' : null),
		natTitle: bypass ? '上游 NAT' : 'NAT 类型',
		natNote: bypass ? '上游' : 'WAN 口'
	};
}

function delta(now, before, seconds, maxWindow) {
	var limit = maxWindow == null ? 35 : maxWindow;
	if (!Number.isFinite(now) || !Number.isFinite(before) || seconds <= 0 || seconds > limit || now < before)
		return null;
	return (now - before) / seconds;
}

function createDeviceRateTracker() {
	var baseline = null;
	var rates = {};
	return function(snapshot) {
		var accounting = snapshot.accounting || {};
		var cached = accounting.rates;
		if (cached && typeof cached === 'object' && Object.keys(cached).length > 0) {
			baseline = null;
			rates = {};
			return cached;
		}

		if (!baseline || snapshot.uptime < baseline.uptime || accounting.source !== baseline.source) {
			baseline = { uptime: snapshot.uptime, totals: accounting.totals || {}, source: accounting.source };
			rates = {};
			return rates;
		}

		var seconds = snapshot.uptime - baseline.uptime;
		if (seconds < 30)
			return rates;

		var totals = accounting.totals || {};
		var nextRates = {};
		(snapshot.clients || []).forEach(function(client) {
			var mac = client.mac;
			var total = totals[mac];
			var previous = baseline.totals[mac];
			var rx = delta(total?.rx, previous?.rx, seconds, 120);
			var tx = delta(total?.tx, previous?.tx, seconds, 120);
			var history = seconds <= 120 ? (rates[mac]?.h || []) : [];
			if (rx != null && tx != null)
				history = history.concat([[rx, tx]]).slice(-DEVICE_HISTORY_POINTS);
			nextRates[mac] = { rx: rx, tx: tx, h: history };
		});

		baseline = { uptime: snapshot.uptime, totals: totals, source: accounting.source };
		rates = nextRates;
		return rates;
	};
}

function formatLastSeen(ts, nowSec) {
	if (ts == null || !Number.isFinite(ts))
		return '近期曾在线';
	var now = Number.isFinite(nowSec) ? nowSec : Math.floor(Date.now() / 1000);
	var diff = Math.max(0, now - ts);
	var d = new Date(ts * 1000);
	var hh = String(d.getHours()).padStart(2, '0');
	var mm = String(d.getMinutes()).padStart(2, '0');
	if (diff < 120)
		return '刚刚离线';
	if (diff < 3600)
		return Math.floor(diff / 60) + ' 分钟前 · ' + hh + ':' + mm;
	if (diff < 86400)
		return Math.floor(diff / 3600) + ' 小时前 · ' + hh + ':' + mm;
	var days = Math.floor(diff / 86400);
	if (days === 1)
		return '昨天 ' + hh + ':' + mm;
	return days + ' 天前 · ' + (d.getMonth() + 1) + '-' + d.getDate();
}

function cpu(now, before) {
	if (!now || !before || now.length !== before.length)
		return null;
	var d = now.map(function(v, i) { return v - before[i]; });
	if (d.some(function(v) { return v < 0; }))
		return null;
	var total = d.slice(0, 8).reduce(function(a, b) { return a + b; }, 0);
	return total > 0 ? 100 * (1 - (d[3] + (d[4] || 0)) / total) : null;
}

function normalizeSample(pt) {
	if (Array.isArray(pt) && pt.length >= 3) {
		var t = Number(pt[0]);
		var rx = pt[1] == null ? null : Number(pt[1]);
		var tx = pt[2] == null ? null : Number(pt[2]);
		if (!Number.isFinite(t))
			return null;
		return {
			time: t,
			rx: Number.isFinite(rx) ? rx : null,
			tx: Number.isFinite(tx) ? tx : null
		};
	}
	if (pt && typeof pt === 'object' && Number.isFinite(Number(pt.time))) {
		return {
			time: Number(pt.time),
			rx: pt.rx == null || !Number.isFinite(Number(pt.rx)) ? null : Number(pt.rx),
			tx: pt.tx == null || !Number.isFinite(Number(pt.tx)) ? null : Number(pt.tx)
		};
	}
	return null;
}

function mergeHistory(existing, incoming, now, maxAge) {
	var age = maxAge == null ? 900 : maxAge;
	var cutoff = now - age;
	var byTime = Object.create(null);

	(existing || []).forEach(function(item) {
		var s = normalizeSample(item);
		if (s && s.time >= cutoff && s.time <= now + 10)
			byTime[s.time] = s;
	});

	(incoming || []).forEach(function(item) {
		var s = normalizeSample(item);
		if (s && s.time >= cutoff && s.time <= now + 10)
			byTime[s.time] = s;
	});

	return Object.keys(byTime)
		.map(Number)
		.sort(function(a, b) { return a - b; })
		.map(function(k) { return byTime[k]; });
}

function rateParts(v) {
	if (v == null || !Number.isFinite(v))
		return { num: '—', unit: '' };
	var n = v * 8;
	if (n >= 1e9)
		return { num: (n / 1e9).toFixed(2), unit: 'Gbps' };
	if (n >= 1e6)
		return { num: (n / 1e6).toFixed(1), unit: 'Mbps' };
	if (n >= 1e3)
		return { num: (n / 1e3).toFixed(0), unit: 'Kbps' };
	return { num: n.toFixed(0), unit: 'bps' };
}

function rate(v) {
	var p = rateParts(v);
	return p.unit ? (p.num + ' ' + p.unit) : p.num;
}

function bytes(v) {
	if (v == null || !Number.isFinite(v))
		return '—';
	if (v >= 1073741824)
		return (v / 1073741824).toFixed(1) + ' GB';
	if (v >= 1048576)
		return (v / 1048576).toFixed(1) + ' MB';
	return (v / 1024).toFixed(0) + ' KB';
}

function parseVersion(v) {
	if (typeof v !== 'string')
		return null;
	var m = v.trim().match(/^v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:-r?(\d+))?/i);
	if (!m)
		return null;
	return [
		Number(m[1] || 0),
		Number(m[2] || 0),
		Number(m[3] || 0),
		Number(m[4] || 0)
	];
}

function compareVersion(a, b) {
	var pa = parseVersion(a);
	var pb = parseVersion(b);
	if (!pa || !pb)
		return 0;
	for (var i = 0; i < 4; i++) {
		if (pa[i] !== pb[i])
			return pa[i] > pb[i] ? 1 : -1;
	}
	return 0;
}

function summarizeWans(wans, fallbackWan) {
	var list = Array.isArray(wans) && wans.length
		? wans
		: (fallbackWan ? [fallbackWan] : []);
	var online = 0;
	var offlineNames = [];
	var primary = null;
	list.forEach(function(w) {
		if (!w)
			return;
		if (w.up) {
			online++;
			if (!primary)
				primary = w;
		} else {
			offlineNames.push(w.label || w.name || 'WAN');
		}
	});
	if (!primary && list.length)
		primary = list[0];
	var total = list.length;
	var state = 'down';
	if (online > 0)
		state = (total > 1 && online < total) ? 'partial' : 'ok';
	return {
		list: list,
		total: total,
		online: online,
		offlineNames: offlineNames,
		state: state,
		primary: primary
	};
}

function pickActiveWan(wans, selectedName, fallbackWan) {
	var list = Array.isArray(wans) && wans.length
		? wans
		: (fallbackWan ? [fallbackWan] : []);
	if (!list.length)
		return fallbackWan || null;
	if (selectedName) {
		for (var i = 0; i < list.length; i++) {
			if (list[i] && list[i].name === selectedName)
				return list[i];
		}
	}
	for (var j = 0; j < list.length; j++) {
		if (list[j] && list[j].up)
			return list[j];
	}
	return list[0];
}

// Match the mainland PLMN labels used by the F50 Pro status dashboard.
var operatorNames = {
	'46000': '中国移动', '46002': '中国移动', '46004': '中国移动', '46007': '中国移动', '46008': '中国移动',
	'46001': '中国联通', '46006': '中国联通', '46009': '中国联通',
	'46003': '中国电信', '46005': '中国电信', '46011': '中国电信', '46012': '中国电信',
	'46015': '中国广电', '46020': '中国铁通'
};

function freshCellSignal(status, slot) {
	if (!status || (slot !== 0 && slot !== 1))
		return { cell: null, latest: null };
	var cell = status.cell?.card === slot && Number.isFinite(status.cell_age) &&
		status.cell_age >= 0 && status.cell_age < 15 ? status.cell : null;
	var signal = status.sig?.card === slot && Number.isFinite(status.sig_age) &&
		status.sig_age >= 0 && status.sig_age < 15 ? status.sig : null;
	var latest = signal && (!cell || (signal.ts || 0) >= (cell.ts || 0)) ? signal : cell;
	return { cell: cell, latest: latest };
}

function cellularLink(sim, status) {
	var slot = sim?.actual_sim;
	if (slot !== 0 && slot !== 1)
		return { network: '上网卡待确认', details: '' };
	var modem = status?.info?.modem;
	if (!modem || modem.data_sim !== slot)
		return { network: '上网卡待确认', details: '' };

	var physical = sim.physical;
	var card = physical?.model === 'f50pro' && physical.supported !== false
		? ['内置 SIM 1', '内置 SIM 2', '内置 SIM 3', '外置 SIM 2', '外置 SIM 1'][physical.logical_cards?.[slot]] : null;
	var state = modem.sims?.find(function(row) { return row.slot === slot; })?.state;
	if (state === 'absent' || state === 'locked')
		return { network: state === 'absent' ? '未插卡' : 'SIM 已锁定', details: card || '' };

	var { cell, latest } = freshCellSignal(status, slot);
	if (!latest || latest.error)
		return { network: '信号待更新', details: card || '' };
	if ([0, 2, 4].includes(latest.cfun))
		return { network: '无线电已关闭', details: card || '' };

	var measurements = latest.partial && cell && !cell.error ? cell : latest;
	var operator = latest.operator || cell?.operator;
	var registered = [latest.reg, latest.reg5g].filter(function(reg) {
		return reg && [1, 5, 9, 10].includes(reg.stat);
	});
	var act = operator?.act ?? registered[registered.length - 1]?.act;
	var network;
	if (!registered.length)
		network = latest.reg || latest.reg5g ? '未驻网' : '驻网待确认';
	else if (measurements.nr?.band)
		network = measurements.lte?.band ? '5G NSA' : '5G SA';
	else if (act === 13)
		network = '5G NSA';
	else if ([11, 18, 19].includes(act))
		network = '5G';
	else if (measurements.lte?.band || [7, 10].includes(act))
		network = '4G';
	else if (act >= 2 && act <= 6)
		network = '3G';
	else if (act === 0 || act === 1)
		network = '2G';
	else
		network = '已驻网';

	var rsrp = registered.length ? measurements.sig?.rsrp : null;
	var carrier = operator?.name || operator?.plmn;
	var details = [card, /^[0-9]{5,6}$/.test(carrier) ? (operatorNames[carrier] || carrier) : carrier,
		Number.isFinite(rsrp) ? rsrp.toFixed(1) + ' dBm' : null,
		modem.data_paused ? '数据已暂停' : (status.info.wan?.up === 0 ? '数据未连接' : null)];
	return { network: network, details: details.filter(Boolean).join(' · ') };
}

return baseclass.extend({
	public4: public4,
	ipStatus: ipStatus,
	uplink: uplink,
	delta: delta,
	createDeviceRateTracker: createDeviceRateTracker,
	formatLastSeen: formatLastSeen,
	cpu: cpu,
	mergeHistory: mergeHistory,
	rateParts: rateParts,
	rate: rate,
	bytes: bytes,
	compareVersion: compareVersion,
	summarizeWans: summarizeWans,
	pickActiveWan: pickActiveWan,
	freshCellSignal: freshCellSignal,
	cellularLink: cellularLink
});
