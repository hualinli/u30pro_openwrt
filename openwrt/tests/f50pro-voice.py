#!/usr/bin/env python3
import asyncio
from contextlib import asynccontextmanager
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
import runpy
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

TOP = Path(__file__).resolve().parents[2]
GATEWAY = TOP / 'openwrt/luci-app-f50pro-voice/root/usr/libexec/f50pro-voice/gateway'
loader = SourceFileLoader('f50pro_voice_gateway', str(GATEWAY))
spec = spec_from_loader(loader.name, loader)
module = module_from_spec(spec)
sys.modules[loader.name] = module
loader.exec_module(module)
MODULE = vars(module)
KEY = b'a' * 64
AUDIO_SETUP = runpy.run_path(str(GATEWAY.with_name('prepare-audio')))
MAILBOX = runpy.run_path(str(GATEWAY.with_name('mailbox.py')))


def row(index=1, number='+15551234567', direction='outgoing', state='active'):
    return dict(index=index, number=number, direction=direction, state=state)


class Modem:
    def __init__(self):
        self.rows = []
        self.commands = []
        self.replies = []

    def snapshot(self, slot):
        if slot != 1:
            raise AssertionError('wrong SIM')
        if self.replies:
            return self.replies.pop(0)
        return self.rows.copy()

    def command(self, slot, command):
        self.commands.append((slot, command))
        if command == '+CHUP':
            self.rows = []
        return 'OK'


class Writer:
    def __init__(self, reader=None):
        self.data = []
        self.closed = False
        self.reader = reader
        self.written = asyncio.Event()

    def write(self, data):
        self.data.append(data)
        self.written.set()
        if self.reader is not None:
            self.reader.feed_data(b'200 result=1\n')

    async def drain(self):
        pass

    def is_closing(self):
        return self.closed

    def close(self):
        self.closed = True

    async def wait_closed(self):
        pass


class Pcm:
    def __init__(self):
        self.stdin = Writer()
        self.stdout = asyncio.StreamReader()
        self.returncode = None

    def terminate(self):
        self.returncode = 0

    async def wait(self):
        return self.returncode


class AudioSetupTest(unittest.TestCase):
    def test_blocks_until_dsp_responds(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            model, ready = path / 'model', path / 'ipc_ready'
            model.write_text('f50pro\n')
            ready.write_text('0\n')
            with patch('subprocess.run') as modprobe, patch('time.sleep'):
                with self.assertRaisesRegex(RuntimeError, 'No reply'):
                    AUDIO_SETUP['prepare_audio'](model, ready)
                self.assertEqual(
                    [call.args[0] for call in modprobe.call_args_list],
                    [['modprobe', module] for module in AUDIO_SETUP['AUDIO_MODULES']])
                ready.write_text('1\n')
                AUDIO_SETUP['prepare_audio'](model, ready)

    def test_other_products_cannot_load_audio_modules(self):
        with tempfile.TemporaryDirectory() as directory:
            model = Path(directory) / 'model'
            model.write_text('u30pro\n')
            with patch('subprocess.run') as modprobe:
                with self.assertRaisesRegex(ValueError, 'F50 Pro'):
                    AUDIO_SETUP['prepare_audio'](model)
                modprobe.assert_not_called()


class GatewayTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.modem = Modem()
        self.calls = []
        self.canceled = []
        self.ready = True

        async def invite(token):
            self.calls.append(token)

        async def cancel(channel):
            self.canceled.append(channel)

        self.gw = MODULE['Gateway'](1, self.modem, lambda n: n, invite, cancel, lambda: self.ready)

    async def test_voicemail_only_for_the_pending_invite_and_when_enabled(self):
        self.modem.rows = [row(direction='incoming', state='ringing-in')]
        await self.gw.reconcile()
        call = self.gw.current
        token = call.token.hex
        channel = f'Local/{token}@f50-invite-00000001;2'
        await self.gw.caller(token, channel)
        self.assertFalse(await self.gw.select_voicemail(token, channel))
        with tempfile.TemporaryDirectory() as directory:
            self.gw.mailbox = MAILBOX['Mailbox'](Path(directory))
            self.assertFalse(await self.gw.select_voicemail(token, channel.replace(';2', ';1')))
            self.assertTrue(await self.gw.select_voicemail(token, channel))
            self.assertTrue(call.voicemail)
            self.assertEqual(self.modem.commands, [])
            self.modem.rows = []
            with self.assertRaisesRegex(MODULE['CallError'], 'gone'):
                await self.gw.start('answer', token, '1.2')
            self.assertEqual(self.modem.commands, [])

    def test_voicemail_publishes_only_completed_audio_and_restricts_deletion(self):
        with tempfile.TemporaryDirectory() as directory:
            mailbox = MAILBOX['Mailbox'](Path(directory)/'mailbox')
            self.assertTrue(mailbox.can_record())
            call = MODULE['Call']('incoming', '+15551234567')
            with mailbox.record(call) as recording:
                recording.writeframesraw(b'\x01\x02' * 8000)
                self.assertFalse(mailbox.messages())
            message, = mailbox.messages()
            self.assertEqual((message['caller'], message['seconds']), (call.number, 1))
            with wave.open(str(mailbox.directory/message['id'])) as recording:
                self.assertEqual((recording.getframerate(), recording.getnframes()), (8000, 8000))
            self.assertFalse(mailbox.delete('../' + message['id']))
            self.assertTrue(mailbox.delete(message['id']))
            with mailbox.record(call) as recording:
                recording.writeframesraw(b'\x00\x01' * 160)
            self.assertFalse(mailbox.messages())

    def test_pcm_registration_requires_a_dsp_reply(self):
        with tempfile.TemporaryDirectory() as directory:
            card = Path(directory)
            for pcm in ('pcm9c', 'pcm18p'):
                (card / pcm).mkdir()
                (card / pcm / 'info').touch()
            ready = card / 'ipc_ready'
            self.assertFalse(MODULE['call_pcm_ready'](card, 9, 18, ready))
            ready.write_text('0\n')
            self.assertFalse(MODULE['call_pcm_ready'](card, 9, 18, ready))
            ready.write_text('1\n')
            self.assertFalse(MODULE['call_pcm_ready'](card, 9, 18, ready))
            for pcm in ('pcm5c', 'pcm5p'):
                (card / pcm).mkdir()
                (card / pcm / 'info').touch()
            self.assertTrue(MODULE['call_pcm_ready'](card, 9, 18, ready))
            self.assertFalse(MODULE['call_pcm_ready'](card, 9, 17, ready))

    async def test_mixer_restore_after_partial_setup_failure(self):
        routes = MODULE['voice_routes']
        scene_controls = MODULE['VOICE_SCENE_ROUTE']
        media_controls = MODULE['VOICE_MEDIA_ROUTE']
        controls = {name: ('0' if value.isdigit() else 'off') for name, value in scene_controls + media_controls}
        original = controls.copy()
        last, enabled = media_controls[-1]
        scene_running = False

        @asynccontextmanager
        async def scene(_card):
            nonlocal scene_running
            self.assertTrue(all(controls[name] == value for name, value in scene_controls))
            scene_running = True
            try:
                yield
            finally:
                self.assertTrue(all(controls[name] == original[name] for name, _ in media_controls))
                self.assertTrue(all(controls[name] == value for name, value in scene_controls))
                scene_running = False

        async def set_control(card, operation, name, *values):
            if operation == 'cset':
                controls[name] = values[0]
                if name == last and values[0] == enabled:
                    self.assertTrue(scene_running)
                    raise MODULE['CallError']('test write failed after setting control')
            return controls[name]

        with patch.dict(routes.__wrapped__.__globals__, {'mixer': set_control, 'pcm_scene': scene}):
            with self.assertLogs('f50pro-voice', level='WARNING'):
                with self.assertRaises(MODULE['CallError']):
                    async with routes('sprdphonesc2730', asyncio.Lock()):
                        self.fail('admitted media after mixer failure')
        self.assertEqual(controls, original)

    async def test_invalid_number_and_missing_audio_do_not_send_at(self):
        with self.assertRaisesRegex(MODULE['CallError'], 'number'):
            await self.gw.start('dial', '123;+CHUP', '19.1')
        self.ready = False
        with self.assertRaisesRegex(MODULE['CallError'], 'audio'):
            await self.gw.start('dial', '+15551234567', '19.1')
        self.assertEqual(self.modem.commands, [])

    async def test_dial_waits_for_active_and_matches_owned_hangup(self):
        call = await self.gw.start('dial', '+15551234567', '123.1')
        self.modem.rows = [row(state='ringing-out')]
        await self.gw.reconcile()
        self.assertFalse(call.connected.is_set())
        self.modem.rows = [row()]
        await self.gw.reconcile()
        self.assertTrue(call.connected.is_set())
        await self.gw.release('different-call')
        await self.gw.reconcile()
        self.assertFalse(call.ended.is_set())
        await self.gw.release('123.1')
        await self.gw.reconcile()
        await self.gw.reconcile()
        self.assertEqual(self.modem.commands, [(1, 'D+15551234567;'), (1, '+CHUP')])
        self.assertIsNone(self.gw.current)

    async def test_unrelated_calls_are_never_hung_up(self):
        await self.gw.start('dial', '+15551234567', '123.1')
        self.modem.rows = [row(), row(index=2, direction='incoming', number='1234')]
        await self.gw.reconcile()
        await self.gw.release('123.1')
        await self.gw.reconcile()
        self.assertEqual(self.modem.commands, [(1, 'D+15551234567;')])

    async def test_incoming_events_offer_once_and_remote_hangup_cancels_ringing(self):
        self.modem.rows = [row(direction='incoming', state='ringing-in')]
        await self.gw.reconcile()
        await self.gw.reconcile()
        self.assertEqual(len(self.calls), 1)
        token = self.calls[0]
        channel = f'Local/{token}@f50-invite-00000001;2'
        self.assertEqual(await self.gw.caller(token, channel), '+15551234567')
        self.modem.rows = []
        await self.gw.reconcile()
        self.assertEqual(self.canceled, [channel])
        self.assertEqual(self.modem.commands, [])

    async def test_answer_only_the_matching_current_incoming_call(self):
        self.modem.rows = [row(direction='incoming', state='ringing-in')]
        await self.gw.reconcile()
        with self.assertRaisesRegex(MODULE['CallError'], 'gone'):
            await self.gw.start('answer', 'wrong', '123.1')
        call = await self.gw.start('answer', self.calls[0], '123.1')
        self.modem.rows = [row(direction='incoming')]
        await self.gw.reconcile()
        self.assertTrue(call.connected.is_set())
        token = call.token.bytes
        self.assertIs(await self.gw.claim_media(token), call)
        with self.assertRaisesRegex(MODULE['CallError'], 'media'):
            await self.gw.claim_media(token)
        self.assertEqual(self.modem.commands, [(1, 'A')])

    async def test_snapshot_verifies_transient_empty_response(self):
        call = await self.gw.start('dial', '+15551234567', '123.1')
        self.modem.rows = [row()]
        await self.gw.reconcile()
        self.modem.replies = [[], [row()]]
        await self.gw.reconcile()
        self.assertIs(self.gw.current, call)
        self.assertFalse(call.ended.is_set())

    async def test_fastagi_requires_local_key_and_replies_after_connect(self):
        reader = asyncio.StreamReader()
        writer = Writer(reader)
        req = (b'agi_network: yes\nagi_network_script: dial\nagi_uniqueid: 123.1\n'
               b'agi_arg_1: %s\nagi_extension: +15551234567\n\n')
        reader.feed_data(req % (b'bad',))
        await MODULE['fastagi'](reader, writer, self.gw, KEY)
        self.assertFalse(self.modem.commands)

        reader = asyncio.StreamReader()
        writer = Writer(reader)
        reader.feed_data(req % (KEY,))
        connection = asyncio.create_task(MODULE['fastagi'](reader, writer, self.gw, KEY))
        await asyncio.wait_for(self.gw.refresh.wait(), 1)
        self.assertFalse(writer.data)
        self.modem.rows = [row()]
        await self.gw.reconcile()
        await asyncio.wait_for(connection, 1)
        self.assertEqual(writer.data, [f'SET VARIABLE F50_MEDIA {self.gw.current.token}\n'.encode()])

    async def test_fastagi_peer_hangup_during_dial_releases_owned_call(self):
        reader = asyncio.StreamReader()
        writer = Writer(reader)
        reader.feed_data(b'agi_network_script: dial\nagi_uniqueid: 123.1\nagi_arg_1: '
                         + KEY + b'\nagi_extension: +15551234567\n\n')
        connection = asyncio.create_task(MODULE['fastagi'](reader, writer, self.gw, KEY))
        await asyncio.wait_for(self.gw.refresh.wait(), 1)
        reader.feed_data(b'HANGUP\n')
        await asyncio.wait_for(connection, 1)
        self.modem.rows = [row(state='ringing-out')]
        await self.gw.reconcile()
        self.assertEqual(self.modem.commands, [(1, 'D+15551234567;'), (1, '+CHUP')])

    async def test_audio_socket_bridges_both_directions_and_closes(self):
        call = await self.gw.start('dial', '+15551234567', '123.1')
        self.modem.rows = [row()]
        await self.gw.reconcile()
        reader, writer = asyncio.StreamReader(), Writer()
        capture, playback = Pcm(), Pcm()

        async def launch(name):
            return capture if name == 'arecord' else playback

        downlink, uplink = bytes(range(32)) * 10, b'\x18\x00' * 160
        reader.feed_data(b'\x01\x00\x10' + call.token.bytes)
        reader.feed_data(struct.pack('!BH', 0x10, len(uplink)) + uplink)
        capture.stdout.feed_data(downlink)
        connection = asyncio.create_task(MODULE['media_socket'](reader, writer, self.gw, launch))
        await asyncio.wait_for(playback.stdin.written.wait(), 1)
        await asyncio.wait_for(writer.written.wait(), 1)
        self.assertEqual(playback.stdin.data, [uplink * 2])
        self.assertEqual(writer.data, [b'\x10\x01\x40' + downlink])
        boundary = struct.pack('<hh', 56, 88)
        reader.feed_data(struct.pack('!BH', 0x10, len(boundary)) + boundary)
        reader.feed_data(MODULE['END'])
        await asyncio.wait_for(connection, 1)
        self.assertEqual(playback.stdin.data[-1], struct.pack('<hhhh', 40, 56, 72, 88))
        self.assertTrue(call.release_requested)
        self.assertTrue(writer.closed)
        self.assertEqual((capture.returncode, playback.returncode), (0, 0))


if __name__ == '__main__':
    unittest.main()
