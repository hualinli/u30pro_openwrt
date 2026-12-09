'use strict';
'require baseclass';
'require ui';

function includesPath(current, segments) {
	return segments.every(function(part, index) { return current[index] === part; });
}

return baseclass.extend({
	__init__: function() {
		ui.menu.load().then(L.bind(this.render, this));
	},

	render: function(tree) {
		var requested = L.env.requestpath || [];
		var dispatched = L.env.dispatchpath || [];
		var current = dispatched.length ? dispatched : requested;
		var tabmenu = document.getElementById('tabmenu');

		this.renderModeMenu(tree, current);
		if (!tabmenu)
			return;

		tabmenu.replaceChildren();
		tabmenu.style.display = 'none';
		var path = current.slice(0, 3);
		var node = path.reduce(function(parent, name) {
			return parent && ui.menu.getChildren(parent).find(function(child) { return child.name === name; });
		}, tree);
		if (path.length === 3 && node)
			this.renderTabMenu(tabmenu, node, path, current);
	},

	renderTabMenu: function(container, node, path, current) {
		var tabs = E('ul', { 'class': 'tabs' });
		var active;
		ui.menu.getChildren(node).forEach(function(child) {
			var childPath = path.concat(child.name);
			var selected = includesPath(current, childPath);
			var attributes = { href: L.url(...childPath) };
			if (selected) {
				active = child;
				attributes['aria-current'] = current.length === childPath.length ? 'page' : 'location';
			}
			tabs.appendChild(E('li', { 'class': 'tabmenu-item-' + child.name + (selected ? ' active' : '') }, [
				E('a', attributes, [ _(child.title) ])
			]));
		});

		if (!tabs.children.length)
			return;
		container.appendChild(tabs);
		container.style.display = '';
		if (active)
			this.renderTabMenu(container, active, path.concat(active.name), current);
	},

	renderMainMenu: function(container, tree, path, current, level) {
		ui.menu.getChildren(tree).forEach(L.bind(function(child) {
			var childPath = path.concat(child.name);
			var branch = level === 0 && ui.menu.getChildren(child).length > 0;
			var selected = includesPath(current, childPath);
			var classes = branch ? 'dropdown' : '';
			var attributes = { href: branch ? '#' : L.url(...childPath) };
			if (branch)
				attributes['class'] = 'menu';
			if (selected) {
				classes += branch ? ' mf-current-branch' : ' mf-current';
				if (!branch)
					attributes['aria-current'] = current.length === childPath.length ? 'page' : 'location';
			}
			var li = E('li', { 'class': classes.trim(), 'data-menu-id': child.name }, [
				E('a', attributes, [ _(child.title) ])
			]);
			if (branch) {
				var submenu = E('ul', { 'class': 'dropdown-menu' });
				this.renderMainMenu(submenu, child, childPath, current, level + 1);
				li.appendChild(submenu);
			}
			container.appendChild(li);
		}, this));
	},

	renderModeMenu: function(tree, current) {
		var modeMenu = document.getElementById('modemenu');
		var nav = document.getElementById('topmenu');
		var settings = document.getElementById('mf-settings-trigger');
		var modes = ui.menu.getChildren(tree);
		var active = modes.find(function(mode) { return mode.name === current[0]; }) || modes[0];

		if (modeMenu) {
			modeMenu.replaceChildren();
			modes.forEach(function(mode) {
				modeMenu.appendChild(E('li', { 'class': mode === active ? 'active' : '' }, [
					E('a', { href: L.url(mode.name) }, [ _(mode.title) ])
				]));
			});
			modeMenu.style.display = modes.length > 1 ? '' : 'none';
		}

		if (nav) {
			nav.replaceChildren();
			if (active)
				this.renderMainMenu(nav, active, [active.name], current, 0);
			nav.style.display = nav.children.length ? '' : 'none';
		}

		if (settings) {
			var dashboard = active?.name === 'admin' && ui.menu.getChildren(active).some(function(child) {
				return child.name === 'dashboard' && child.action?.path === 'maofan/overview';
			});
			settings.hidden = !dashboard;
			if (dashboard)
				settings.dataset.homeUrl = L.url('admin/dashboard');
			else
				delete settings.dataset.homeUrl;
		}
	}
});
