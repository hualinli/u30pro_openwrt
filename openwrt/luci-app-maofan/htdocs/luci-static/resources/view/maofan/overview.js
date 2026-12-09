'use strict';
'require view';
'require rpc';
'require ui';
'require maofan.dashboard as dashboard';
'require maofan.core as core';
'require maofan.quick-controls as quickControls';
'require mu300.common as M';
'require mu300.home-panel as HomePanel';

var snapshot = rpc.declare({
	object: 'maofan',
	method: 'snapshot',
	params: ['history'],
	expect: {}
});

var cellularStatus = rpc.declare({
	object: 'mu300status', method: 'status', params: ['slot'], reject: true
});

async function homeStatus() {
	var [sim, home] = await Promise.all([M.callSimGet(), M.callHomeStatus()]);
	return { home: home, sim: sim };
}

function mountHomeDetails(publish) {
	var latest = null;
	var pending = new Map();

	function onStatus(result) {
		latest = result;
		if (!result) {
			publish(null);
			return;
		}
		var { sim, home } = result;
		var slot = quickControls.controlSlot(sim);
		if (slot == null || slot === home?.slot) {
			publish({ ...result, link: core.cellularLink(sim, home) });
			return;
		}

		// A manual selector affects the detailed view and RF controls. Fetch the
		// active slot for the KPI without making the native panel wait for it.
		publish(result);
		var request = pending.get(slot);
		if (!request) {
			request = cellularStatus(String(slot)).catch(function() { return null; })
				.finally(function() { pending.delete(slot); });
			pending.set(slot, request);
		}
		request.then(function(status) {
			if (latest === result)
				publish({ ...result, link: core.cellularLink(sim, status) });
		});
	}

	var panel = HomePanel.create({ embedded: true, requestStatus: homeStatus, onStatus: onStatus });
	var node = panel.render();
	node.classList.add('mf-native-details');
	panel.highRailNotice.classList.add('mf-high-rail-notice');
	return {
		node: node,
		notice: panel.highRailNotice,
		refresh: function() { panel.refreshStatus(); },
		unload: function() {
			latest = null;
			panel.unload();
		}
	};
}

var uplinkSet = rpc.declare({
	object: 'maofan', method: 'uplink_set', params: ['wan'], reject: true
});
var publicIPv4 = rpc.declare({
	object: 'maofan', method: 'public_ipv4', reject: true
});

var connections = rpc.declare({
	object: 'maofan',
	method: 'connections',
	params: ['ip', 'proto', 'state', 'q', 'limit'],
	expect: {}
});

var deviceSave = rpc.declare({
	object: 'maofan',
	method: 'device_save',
	params: ['mac', 'name', 'icon'],
	expect: {}
});

var staticIpGet = rpc.declare({
	object: 'maofan',
	method: 'static_ip_get',
	params: ['mac'],
	expect: {}
});

var staticIpSave = rpc.declare({
	object: 'maofan',
	method: 'static_ip_save',
	params: ['mac', 'action', 'ip', 'name', 'gateway_mode', 'dns_mode', 'dns'],
	expect: {}
});

var settingsSave = rpc.declare({
	object: 'maofan',
	method: 'settings_save',
	params: ['wan', 'nav_layout', 'temp_layout', 'brand_title', 'wallpaper_mode'],
	expect: {}
});

function hasMenuPath(tree, path) {
	if (!tree || typeof tree !== 'object' || !path)
		return false;
	var parts = String(path).split('/');
	var node = tree;
	for (var i = 0; i < parts.length; i++) {
		if (!node || !node.children || !node.children[parts[i]])
			return false;
		node = node.children[parts[i]];
	}
	return true;
}

function resolveMenuUrl(tree, candidates, fallback) {
	var picked = fallback;
	if (tree && Array.isArray(candidates)) {
		for (var i = 0; i < candidates.length; i++) {
			if (hasMenuPath(tree, candidates[i])) {
				picked = candidates[i];
				break;
			}
		}
	}
	return (typeof L !== 'undefined' && L.url) ? L.url(picked) : ('/cgi-bin/luci/' + picked);
}

return view.extend({
	load: function() {
		if (ui && ui.menu && typeof ui.menu.load === 'function') {
			return ui.menu.load().catch(function() { return null; });
		}
		return Promise.resolve(null);
	},
	render: function(menuTree) {
		var root = E('div', { 'id': 'maofan-root' });
		dashboard.mount(root, {
			mountHomeDetails: mountHomeDetails,
			createQuickControls: quickControls.create,
			uplinkSet: uplinkSet,
			publicIPv4: publicIPv4,
			snapshot: function(includeHistory) {
				return snapshot(!!includeHistory);
			},
			connections: function(opts) {
				opts = opts || {};
				return connections(
					opts.ip || '',
					opts.proto || '',
					opts.state || '',
					opts.q || '',
					opts.limit || 200
				);
			},
			deviceSave: function(mac, name, icon) {
				return deviceSave(mac || '', name || '', icon || 'auto');
			},
			staticIpGet: function(mac) {
				return staticIpGet(mac || '');
			},
			staticIpSave: function(opts) {
				opts = opts || {};
				return staticIpSave(
					opts.mac || '',
					opts.action || 'save',
					opts.ip || '',
					opts.name || '',
					opts.gateway_mode || 'inherit',
					opts.dns_mode || 'inherit',
					opts.dns || ''
				);
			},
			settingsSave: function(opts) {
				opts = opts || {};
				return settingsSave(
					null,
					opts.nav_layout === 'top' ? 'top' : 'side',
					opts.temp_layout === 'stack' ? 'stack' : 'grid',
					opts.brand_title != null ? String(opts.brand_title) : '',
					opts.wallpaper_mode != null ? String(opts.wallpaper_mode) : 'gradient'
				);
			},
			dhcpUrl: resolveMenuUrl(menuTree, ['admin/network/dhcp'], 'admin/network/dhcp'),
			deviceGatewayUrl: resolveMenuUrl(menuTree, ['admin/network/device-gateway'], 'admin/network/device-gateway')
		});
		return root;
	},
	handleSaveApply: null,
	handleSave: null,
	handleReset: null
});
