'use strict';
'require view';
'require mu300.home-panel as HomePanel';

return view.extend({
	render: function() {
		this.panel = HomePanel.create();
		return this.panel.render();
	},
	unload: function() {
		this.panel?.unload();
	}
});
