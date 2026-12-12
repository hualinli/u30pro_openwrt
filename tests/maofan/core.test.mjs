import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

const source = readFileSync(new URL('../../openwrt/luci-app-maofan/htdocs/luci-static/resources/maofan/core.js', import.meta.url), 'utf8');
const core = new Function('baseclass', source)({ extend: (module) => module });

for (const ip of ['8.8.8.8', '1.1.1.1', '223.5.5.5'])
	assert.equal(core.public4(ip), true, ip);

for (const ip of [
	'0.0.0.0', '10.0.0.1', '100.64.0.1', '100.127.255.254', '127.0.0.1',
	'169.254.1.1', '172.16.0.1', '192.168.1.1', '192.0.2.1', '198.18.0.1',
	'198.51.100.1', '203.0.113.1', '224.0.0.1', '255.255.255.255',
	'300.1.1.1', '::1', 'bad'
])
	assert.equal(core.public4(ip), false, ip);

const wan = { up: true, ip: '8.8.8.8', device: 'pppoe-wan' };
const nat = { time: 100, wan_ip: '8.8.8.8', device: 'pppoe-wan', public_ip: '8.8.8.8' };
assert.equal(core.ipStatus(wan, nat, 110).kind, 'ok');
assert.equal(core.ipStatus(wan, { ...nat, public_ip: '1.1.1.1' }, 110).kind, 'warn');
assert.equal(core.ipStatus(wan, nat, 90000).kind, 'muted');
assert.equal(core.ipStatus(wan, { ...nat, device: 'eth0' }, 110).kind, 'muted');
assert.equal(core.ipStatus(wan, null, 110).kind, 'muted');
assert.equal(
	core.ipStatus({ ...wan, ip: '192.168.1.1' }, { ...nat, wan_ip: '192.168.1.1', public_ip: '192.168.1.1' }, 110).kind,
	'muted'
);
assert.equal(core.ipStatus({ role: 'lan', up: false }, null, 110).text, 'LAN IPv4 未连接');

assert.deepEqual(core.freshCellSignal(null, undefined), { cell: null, latest: null });

const dataSim = { actual_sim: 1, physical: { model: 'f50pro', supported: true, logical_cards: [3, 4] } };
const cellular = {
	info: { modem: { data_sim: 1, sims: [{ slot: 1, state: 'ready' }] }, wan: { up: 1 } },
	cell: { card: 1, ts: 99, reg: { stat: 1, act: 7 }, operator: { plmn: '46011' },
		lte: { band: 3 }, nr: { band: 78 }, sig: { rsrp: -93.5 } },
	cell_age: 2,
	sig: { card: 1, ts: 100, partial: true, reg: { stat: 1, act: 7 } },
	sig_age: 1
};
assert.deepEqual(core.cellularLink(dataSim, cellular), {
	network: '5G NSA', details: '外置 SIM 1 · 中国电信 · -93.5 dBm'
});
assert.deepEqual(core.cellularLink({ ...dataSim, actual_sim: null }, cellular), {
	network: '上网卡待确认', details: ''
});
assert.deepEqual(core.cellularLink({ ...dataSim, actual_sim: 0 }, cellular), {
	network: '上网卡待确认', details: ''
});
assert.deepEqual(core.cellularLink(dataSim, { ...cellular, cell_age: 15, sig_age: 15 }), {
	network: '信号待更新', details: '外置 SIM 1'
});
assert.deepEqual(core.cellularLink(dataSim, {
	...cellular,
	info: { modem: { data_sim: 1, data_paused: 1 }, wan: { up: 0 } },
	sig: null,
	cell: { ...cellular.cell, nr: null }
}), { network: '4G', details: '外置 SIM 1 · 中国电信 · -93.5 dBm · 数据已暂停' });

// Uplink role labels: default WAN, LAN bypass router (旁路由), LAN without gateway
assert.deepEqual(
	((u) => ({ role: u.role, bypass: u.bypass, status: u.status, rxNote: u.rxNote, ipLabel: u.ipLabel }))(core.uplink(wan)),
	{ role: 'wan', bypass: false, status: '网络正常', rxNote: 'WAN 实际接收速率', ipLabel: 'WAN IPv4' }
);
assert.equal(core.uplink({ up: false }).status, 'WAN 未连接');
const bypass = core.uplink({ role: 'lan', bypass: true, up: true, ip: '192.168.1.2' });
assert.equal(bypass.status, '旁路由 · 已联网');
assert.equal(bypass.rxNote, 'LAN 实际接收速率');
assert.equal(bypass.txNote, 'LAN 实际发送速率');
assert.equal(bypass.ipLabel, 'LAN IPv4');
assert.equal(bypass.proto, '旁路由');
assert.equal(bypass.natTitle, '上游 NAT');
assert.equal(bypass.natNote, '上游');
assert.equal(core.uplink({ role: 'lan', up: true }).status, 'LAN 已连接');
assert.equal(core.uplink({ role: 'lan', up: false }).status, 'LAN 未连接');

assert.equal(core.delta(10, 20, 3), null);
assert.equal(core.delta(20, 10, 0), null);
assert.equal(core.delta(40, 10, 3), 10);
assert.equal(core.delta(400, 100, 60), null);
assert.equal(core.delta(400, 100, 60, 120), 5);

test('last seen recognizes the Unix epoch as a timestamp', () => {
	assert.equal(core.formatLastSeen(0, 0), '刚刚离线');
	assert.match(core.formatLastSeen(0, 300), /^5 分钟前/);
	for (const missing of [null, undefined, NaN, Infinity, '0'])
		assert.equal(core.formatLastSeen(missing, 300), '近期曾在线');
});

test('fallback client rates build a bounded history from real counter deltas', () => {
	const resolve = core.createDeviceRateTracker();
	const snapshot = (uptime, rx, tx, rates) => ({
		uptime,
		clients: [{ mac: 'client' }, { mac: 'uncounted' }],
		accounting: { source: 'conntrack', totals: { client: { rx, tx } }, rates }
	});

	assert.deepEqual(resolve(snapshot(0, 100, 20)), {});
	assert.deepEqual(resolve(snapshot(29, 680, 165)), {});
	assert.deepEqual(resolve(snapshot(30, 700, 170)).client, { rx: 20, tx: 5, h: [[20, 5]] });
	const next = resolve(snapshot(60, 1600, 470));
	assert.deepEqual(next.client, { rx: 30, tx: 10, h: [[20, 5], [30, 10]] });
	assert.deepEqual(next.uncounted, { rx: null, tx: null, h: [] });
	assert.deepEqual(resolve(snapshot(60, 1600, 470)), next);
	for (let i = 3; i <= 21; i++)
		resolve(snapshot(i * 30, 1600 + 900 * (i - 2), 470 + 300 * (i - 2)));
	assert.equal(resolve(snapshot(630, 18700, 6170)).client.h.length, 16);

	const onServer = { client: { rx: 3, tx: 4, h: [[1, 2], [3, 4]] } };
	assert.equal(resolve(snapshot(635, 18800, 6200, onServer)), onServer);
	assert.deepEqual(resolve(snapshot(640, 18900, 6240)), {});
	assert.deepEqual(resolve(snapshot(670, 19200, 6240)).client.h, [[10, 0]]);
	assert.deepEqual(resolve(snapshot(10, 100, 20)), {});
});

assert.equal(core.cpu([200, 0, 0, 100, 0], [100, 0, 0, 100, 0]), 100);
assert.equal(core.cpu([100, 0, 0, 200, 0], [100, 0, 0, 100, 0]), 0);
assert.equal(core.cpu([1, 0, 0, 1, 0], [2, 0, 0, 2, 0]), null);

// History merging: dedupe by timestamp, sort ascending, trim older than maxAge
const merged = core.mergeHistory(
	[{ time: 50, rx: 1, tx: 2 }, { time: 900, rx: 10, tx: 20 }],
	[[900, 15, 25], [903, 30, 40], [897, 5, 6]],
	1000,
	900
);
assert.deepEqual(merged, [
	{ time: 897, rx: 5, tx: 6 },
	{ time: 900, rx: 15, tx: 25 },
	{ time: 903, rx: 30, tx: 40 }
]);

assert.deepEqual(core.rateParts(null), { num: '—', unit: '' });
assert.deepEqual(core.rateParts(12500000), { num: '100.0', unit: 'Mbps' });
assert.deepEqual(core.rateParts(25000), { num: '200', unit: 'Kbps' });

assert.equal(core.compareVersion('v0.8.0', '0.7.4'), 1);
assert.equal(core.compareVersion('0.8.0', '0.8.0'), 0);
assert.equal(core.compareVersion('0.7.9', '0.8.0'), -1);
assert.equal(core.compareVersion('0.8.0-r2', '0.8.0-r1'), 1);
assert.equal(core.compareVersion('invalid', '0.8.0'), 0);

// Multi-WAN summarization & selection
const singleSummary = core.summarizeWans(null, { name: 'wan', up: true, ip: '1.2.3.4' });
assert.equal(singleSummary.total, 1);
assert.equal(singleSummary.online, 1);
assert.equal(singleSummary.state, 'ok');
assert.equal(singleSummary.primary.name, 'wan');

const dualAllUp = core.summarizeWans([
	{ name: 'wan1', label: 'WAN1', up: true },
	{ name: 'wan2', label: 'WAN2', up: true }
]);
assert.equal(dualAllUp.total, 2);
assert.equal(dualAllUp.online, 2);
assert.equal(dualAllUp.state, 'ok');
assert.deepEqual(dualAllUp.offlineNames, []);

const dualPartial = core.summarizeWans([
	{ name: 'wan1', label: 'WAN1', up: false },
	{ name: 'wan2', label: 'WAN2', up: true }
]);
assert.equal(dualPartial.total, 2);
assert.equal(dualPartial.online, 1);
assert.equal(dualPartial.state, 'partial');
assert.deepEqual(dualPartial.offlineNames, ['WAN1']);
assert.equal(dualPartial.primary.name, 'wan2');

const dualDown = core.summarizeWans([
	{ name: 'wan1', label: 'WAN1', up: false },
	{ name: 'wan2', label: 'WAN2', up: false }
]);
assert.equal(dualDown.state, 'down');
assert.equal(dualDown.online, 0);

assert.equal(core.pickActiveWan(dualPartial.list, 'wan1', null).name, 'wan1');
assert.equal(core.pickActiveWan(dualPartial.list, 'missing', null).name, 'wan2');
assert.equal(core.pickActiveWan(dualPartial.list, null, null).name, 'wan2');
assert.equal(core.pickActiveWan(null, null, { name: 'wan', up: true }).name, 'wan');

console.log('Passed public-address, freshness, WAN isolation, uplink role labels, counter reset, CPU, rateParts, version, multi-WAN and history merge checks');

test('switching uplinks starts a new RX and TX baseline without a chart spike', () => {
	const js = readFileSync(new URL('../../openwrt/luci-app-maofan/htdocs/luci-static/resources/maofan/dashboard.js', import.meta.url), 'utf8');
	const ingest = new Function('core', `
		var samples = [], needHistory = true;
		${js.slice(js.indexOf('function counterKey('), js.indexOf('function updateView(s)'))}
		return s => ({ rates: ingestSamples(s), samples });
	`)(core);
	let last = null;
	function tick(name, device, rx, tx) {
		const time = (last?.time || 100) + 3;
		const wan = { name, device, up: true };
		last = { time, uptime: time, wan, wans: [wan], counters: { rx, tx }, _previous: last };
		return ingest(last);
	}
	tick('wan', 'sipa_eth8', 12e9, 100);
	const relay = tick('wwan', 'wlan1', 1e8, 5e9);
	assert.deepEqual(relay.rates, { rx: null, tx: null });
	const cell = tick('wan', 'sipa_eth8', 12e9 + 3e6, 200);
	assert.deepEqual(cell.rates, { rx: null, tx: null });
	assert.ok(cell.samples.every(p => !p.rx && !p.tx));
	assert.deepEqual(tick('wan', 'sipa_eth8', 12e9 + 6e6, 3200).rates, { rx: 1e6, tx: 1000 });
	assert.deepEqual(tick('wan', 'sipa_eth9', 20e9, 10e9).rates, { rx: null, tx: null });
});
