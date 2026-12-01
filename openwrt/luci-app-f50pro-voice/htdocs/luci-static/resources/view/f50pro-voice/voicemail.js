'use strict';
'require view';
'require fs';
'require rpc';
'require ui';

const messages = rpc.declare({ object: 'f50pro_voice', method: 'messages', expect: { '': {} } });
const remove = rpc.declare({ object: 'f50pro_voice', method: 'remove', params: ['id'], expect: { '': {} } });
const wav = '/usr/libexec/f50pro-voice/mailbox-audio';

return view.extend({
	handleSave: null,
	handleSaveApply: null,
	handleReset: null,

	load: function() {
		return L.resolveDefault(messages(), {});
	},

	render: function(initial) {
		const player = E('audio', { controls: true, preload: 'none', hidden: true });
		const table = E('table', { class: 'table' });
		const status = E('p', { role: 'status', 'aria-live': 'polite' });
		let clip = null;
		let current = null;
		let generation = 0;

		function stop() {
			generation++;
			if (clip !== null) {
				player.pause();
				player.removeAttribute('src');
				URL.revokeObjectURL(clip);
				clip = null;
			}
			current = null;
			player.hidden = true;
		}
		window.addEventListener('pagehide', stop, { once: true });

		async function play(id) {
			stop();
		current = id;
			const requested = generation;
			status.textContent = '正在读取留言…';
			try {
				const blob = await fs.exec_direct(wav, [id], 'blob');
				if (requested !== generation)
					return;
				clip = URL.createObjectURL(new Blob([blob], { type: 'audio/wav' }));
				player.src = clip;
				player.hidden = false;
				status.textContent = '';
				await player.play().catch(() => {});
			} catch (error) {
				if (requested === generation)
					status.textContent = '无法读取留言';
			}
		}

		function confirmRemoval(id) {
			const button = E('button', { class: 'btn cbi-button cbi-button-negative' }, '删除');
			button.addEventListener('click', async function() {
				button.disabled = true;
				try {
					if (!(await remove(id)).ok)
						throw new Error('remove');
					if (id === current)
						stop();
					ui.hideModal();
					await refresh();
				} catch (error) {
					ui.hideModal();
					status.textContent = '无法删除留言';
				}
			});
			ui.showModal('删除留言', [
				E('p', '删除后无法恢复。'),
				E('div', { class: 'right' }, [
					E('button', { class: 'btn cbi-button', click: () => ui.hideModal() }, '取消'), ' ', button
				])
			]);
		}

		function paint(result) {
			table.replaceChildren();
			if (!Array.isArray(result.messages)) {
				status.textContent = '暂时无法读取语音信箱';
				return;
			}
			if (!result.messages.length) {
				status.textContent = '暂无留言';
				return;
			}
			status.textContent = '';
			table.append(E('tr', { class: 'tr table-titles' }, ['来电号码', '时间', '时长', '操作']
				.map(label => E('th', { class: 'th' }, label))));
			for (const row of result.messages) {
				table.append(E('tr', { class: 'tr' }, [
					E('td', { class: 'td' }, row.caller === 'unknown' ? '未知' : row.caller),
					E('td', { class: 'td' }, new Date(row.time * 1000).toLocaleString()),
					E('td', { class: 'td' }, row.seconds ? row.seconds + ' 秒' : '不足 1 秒'),
					E('td', { class: 'td' }, [
						E('button', { class: 'btn cbi-button', click: () => play(row.id) }, '播放'), ' ',
						E('button', { class: 'btn cbi-button cbi-button-negative', click: () => confirmRemoval(row.id) }, '删除')
					])
				]));
			}
		}

		async function refresh() {
			paint(await L.resolveDefault(messages(), {}));
		}

		paint(initial);
		return E('div', [E('h2', '语音信箱'),
			E('button', { class: 'btn cbi-button', click: refresh }, '刷新'), status, table, player]);
	}
});
