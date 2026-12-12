'use strict';
// Require the match to cover the input: newer ucode may treat ^/$ as line anchors.
function whole(s, re) { let m = match(s, re); return m && m[0] === '' + s ? m : null; }

import * as fs from 'fs';
import { cursor } from 'uci';
import { connect } from 'ubus';
import { discover_wans } from './wan.uc';

function public_ipv4(value) {
	if (!whole(value ?? '', /^(0|[1-9][0-9]{0,2})(\.(0|[1-9][0-9]{0,2})){3}$/))
		return false;
	let parts = map(split(value, '.'), n => +n);
	if (length(filter(parts, n => n > 255)))
		return false;
	let a = parts[0], b = parts[1], c = parts[2];
	return !(a == 0 || a == 10 || a == 127 || a >= 224 ||
		(a == 100 && b >= 64 && b <= 127) || (a == 169 && b == 254) ||
		(a == 172 && b >= 16 && b <= 31) ||
		(a == 192 && (b == 168 || (b == 0 && (c == 0 || c == 2)))) ||
		(a == 198 && (b == 18 || b == 19 || (b == 51 && c == 100))) ||
		(a == 203 && b == 0 && c == 113));
}

function selected() {
	let bus = connect();
	let primary = discover_wans(cursor(), (obj, method, args) => bus.call(obj, method, args)).primary;
	bus.disconnect();
	return primary;
}

let wan = selected();
let result = { name: wan?.name, device: wan?.device, wan_ip: wan?.ip, public_ip: null };
if (wan?.up && whole(wan.ip ?? '', /^\d{1,3}(\.\d{1,3}){3}$/) &&
	whole(wan.device ?? '', /^[A-Za-z0-9_.:-]{1,32}$/)) {
	// Verify TLS and bind to both the selected device and its source address.
	let cmd = "/usr/bin/curl --ipv4 --noproxy '*' --interface 'ifhost!" + wan.device + "!" + wan.ip +
		"' --silent --fail --connect-timeout 3 --max-time 6 --max-filesize 128 https://ip.3322.net/ 2>/dev/null";
	let p = fs.popen(cmd, 'r');
	if (p) {
		let ip = trim(p.read(129) ?? '');
		if (p.close() == 0 && public_ipv4(ip)) {
			let current = selected();
			if (current?.up && current.name == wan.name && current.device == wan.device && current.ip == wan.ip)
				result.public_ip = ip;
		}
	}
}
if (!result.public_ip)
	result.error = wan?.up ? '查询失败' : '当前上联未连接';
print(sprintf('%J\n', result));
