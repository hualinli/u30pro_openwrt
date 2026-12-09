'use strict';
import * as fs from 'fs';
import { cursor } from 'uci';
import { monitor_name } from './wan.uc';

function reply(obj) {
	print(sprintf('%J\n', obj));
	exit(0);
}

let raw = '';
try {
	if (fs.stdin && !fs.stdin.isatty())
		raw = fs.stdin.read(4096) ?? '';
} catch (e) {}

let req = null;
try {
	req = length(trim(raw)) ? json(raw) : {};
} catch (e) {
	reply({ ok: false, error: '请求格式无效' });
}

if (type(req) != 'object')
	reply({ ok: false, error: '请求参数无效' });

let cfg = cursor();
function restart_collector() {
	if (!fs.access('/etc/init.d/maofan-collector', 'x'))
		return false;
	system('/bin/sh -c \'(/etc/init.d/maofan-collector restart >/dev/null 2>&1) </dev/null >/dev/null 2>&1 &\'');
	return true;
}

let prev_wan = monitor_name(cfg.get('maofan', 'main', 'wan'));
let wan_val = req.wan ?? prev_wan;
if (!(wan_val in ['wan', 'wwan']))
	reply({ ok: false, error: '请选择蜂窝或 Wi-Fi 中继' });

if (ARGV[0] == 'uplink') {
	if (!cfg.get('maofan', 'main'))
		cfg.set('maofan', 'main', 'main');
	cfg.set('maofan', 'main', 'wan', wan_val);
	if (!cfg.commit('maofan'))
		reply({ ok: false, error: '无法保存上联选择' });
	if (prev_wan != wan_val)
		restart_collector();
	reply({ ok: true, wan: wan_val });
}

// Validate nav_layout ('side' or 'top')
let nav_layout = lc(trim('' + (req.nav_layout ?? 'side')));
if (nav_layout != 'top')
	nav_layout = 'side';

// Validate temp_layout ('grid' or 'stack')
let temp_layout = lc(trim('' + (req.temp_layout ?? 'grid')));
if (temp_layout != 'stack')
	temp_layout = 'grid';

// Validate brand_title (plain text, max 32 chars, no control chars)
let raw_brand = trim('' + (req.brand_title ?? ''));
raw_brand = replace(raw_brand, /[\r\n\t<>]/g, '');
if (length(raw_brand) > 48)
	raw_brand = substr(raw_brand, 0, 48);

// Validate wallpaper_mode
let wp_mode = lc(trim('' + (req.wallpaper_mode ?? 'gradient')));
if (!(wp_mode in ['bing', 'local', 'gradient']))
	wp_mode = 'gradient';

let prev_wp = lc(trim('' + (cfg.get('maofan', 'main', 'wallpaper_mode') ?? 'gradient')));

if (!cfg.get('maofan', 'main'))
	cfg.set('maofan', 'main', 'main');

if (req.wan != null)
	cfg.set('maofan', 'main', 'wan', wan_val);
cfg.set('maofan', 'main', 'nav_layout', nav_layout);
cfg.set('maofan', 'main', 'temp_layout', temp_layout);
cfg.set('maofan', 'main', 'brand_title', raw_brand);
cfg.set('maofan', 'main', 'wallpaper_mode', wp_mode);

if (!cfg.commit('maofan'))
	reply({ ok: false, error: '保存配置失败，请检查只读文件系统或权限' });

// Reload the collector when its uplink or wallpaper setting changes
let need_restart = (prev_wan != wan_val || prev_wp != wp_mode);
let restarted = need_restart && restart_collector();

reply({
	ok: true,
	restarted,
	settings: {
		wan: wan_val,
		nav_layout: nav_layout,
		temp_layout: temp_layout,
		brand_title: raw_brand,
		wallpaper_mode: wp_mode
	}
});
