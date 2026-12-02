#!/usr/bin/env python3
"""Exercise the F50 Pro audio probe and call media flow without a modem."""
import asyncio
from contextlib import asynccontextmanager, redirect_stdout
import io
from pathlib import Path
import runpy
import signal
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch


AUDIO = Path(__file__).resolve().parents[2] / 'devices/f50pro/audio-trial/usr/libexec/f50pro-audio'
CHECK = runpy.run_path(str(AUDIO / 'check-audio'))
PREPARE = runpy.run_path(str(AUDIO / 'prepare-audio'))


class Writer:
    def __init__(self):
        self.data = bytearray()
        self.closed = False

    def write(self, payload):
        self.data.extend(payload)

    async def drain(self):
        pass

    def close(self):
        self.closed = True


class Process:
    def __init__(self, samples=b''):
        self.returncode = None
        self.stdin = Writer()
        self.stdout = asyncio.StreamReader()
        self.stdout.feed_data(samples)
        self.stdout.feed_eof()

    def terminate(self):
        self.returncode = -15

    async def wait(self):
        if self.returncode is None:
            assert self.stdin.closed
            self.returncode = 0
        return self.returncode


class AudioSetup(unittest.TestCase):
    def test_requires_dsp_reply_after_loading_modules(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model, ready = root/'model', root/'ready'
            model.write_text('f50pro\n')
            ready.write_text('0\n')
            with patch('subprocess.run') as run, patch('time.sleep'):
                with self.assertRaisesRegex(RuntimeError, 'No reply from the audio DSP'):
                    PREPARE['prepare_audio'](model, ready)
                self.assertEqual([call.args[0][1] for call in run.call_args_list],
                                 list(PREPARE['AUDIO_MODULES']))
                ready.write_text('1\n')
                PREPARE['prepare_audio'](model, ready)


    def test_pcm_registration_can_follow_dsp_reply(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def register(_seconds):
                for name in ('pcm5c', 'pcm5p', 'pcm9c', 'pcm18p'):
                    (root/'card0'/name).mkdir(parents=True)

            with patch('time.sleep', side_effect=register) as wait, redirect_stdout(io.StringIO()):
                CHECK['probe'](0, root)
            wait.assert_called_once()

    def test_pcm_registration_timeout_reports_missing_devices(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch('time.monotonic', side_effect=(0, 10)), patch('time.sleep') as sleep:
                with self.assertRaisesRegex(CHECK['AudioError'], 'pcm5c.*pcm18p'):
                    CHECK['probe'](0, Path(directory))
                sleep.assert_not_called()


class AudioFlow(unittest.IsolatedAsyncioTestCase):
    async def exercise(self, samples, failure=None):
        scene_route = CHECK['VOICE_SCENE_ROUTE']
        media_route = CHECK['VOICE_MEDIA_ROUTE']
        defaults = {name: 'off' if value == 'on' else '2'
                    for name, value in scene_route + media_route}
        values = defaults.copy()
        calls = []
        active = False
        capture, playback = Process(samples), Process()

        async def mixer(card, command, name, *args):
            self.assertEqual(card, '0')
            if command == 'cset':
                values[name] = args[0]
            return values[name]

        @asynccontextmanager
        async def scene(card):
            nonlocal active
            self.assertEqual(card, '0')
            self.assertEqual(tuple((name, values[name]) for name, _ in scene_route), scene_route)
            self.assertEqual(tuple(values[name] for name, _ in media_route),
                             tuple(defaults[name] for name, _ in media_route))
            active = True
            try:
                yield
            finally:
                active = False
                self.assertEqual(tuple(values[name] for name, _ in media_route),
                                 tuple(defaults[name] for name, _ in media_route))

        async def pcm(tool, device):
            self.assertTrue(active)
            self.assertEqual(tuple((name, values[name]) for name, _ in media_route), media_route)
            calls.append((tool, device))
            return capture if tool == 'arecord' else playback

        async def paced(out, frames):
            for frame in frames:
                out.stdin.write(frame)
                await out.stdin.drain()

        echo = CHECK['echo']
        with patch.dict(echo.__globals__, mixer=mixer, pcm_scene=scene, pcm_process=pcm,
                        paced_playback=paced):
            with redirect_stdout(io.StringIO()) as result:
                if failure is None:
                    await echo('0', 1)
                    self.assertIn('Captured 8000 samples', result.getvalue())
                else:
                    with self.assertRaisesRegex(CHECK['AudioError'], failure):
                        await echo('0', 1)
        self.assertEqual(calls, [('aplay', 'hw:CARD=0,DEV=18'), ('arecord', 'hw:CARD=0,DEV=9')])
        self.assertEqual(values, defaults)
        self.assertFalse(active)
        self.assertIsNotNone(capture.returncode)
        self.assertIsNotNone(playback.returncode)
        return playback.stdin.data

    async def test_tone_and_echo_preserve_pcm_samples(self):
        pattern = struct.pack('<2h', 1000, -1000)
        audio = await self.exercise(pattern * 4000)
        frame = 640
        self.assertEqual(audio[12 * frame:13 * frame], CHECK['tone_frame'](600))
        self.assertEqual(audio[55 * frame:56 * frame], CHECK['tone_frame'](900))
        self.assertEqual(audio[73 * frame:74 * frame], CHECK['tone_frame'](900))
        self.assertEqual(audio[92 * frame:117 * frame],
                         struct.pack('<4h', 1000, 1000, -1000, -1000) * 2000)
        self.assertEqual(audio[117 * frame:], bytes(25 * frame))


    async def test_short_capture_reports_total_bytes_and_restores_controls(self):
        for size in (2, 640, 642):
            with self.subTest(size=size):
                await self.exercise(bytes(size), f'capture ended after {size} bytes')

    async def test_silence_fails_and_restores_controls(self):
        await self.exercise(bytes(16000), 'Captured samples are silent')

    async def test_terminate_and_terminal_hangup_run_echo_cleanup(self):
        script = '''
import asyncio
import runpy
import sys

check = runpy.run_path(sys.argv[1])

async def echo(card, seconds):
    try:
        print('active', flush=True)
        await asyncio.Event().wait()
    finally:
        await asyncio.sleep(0)
        print('restored', flush=True)

wrapper = check['cancellable_echo']
wrapper.__globals__['echo'] = echo
try:
    asyncio.run(wrapper('0', 1))
except check['AudioError'] as error:
    print(error)
'''
        for signum in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=signum.name):
                process = await asyncio.create_subprocess_exec(
                    sys.executable, '-B', '-c', script, str(AUDIO / 'check-audio'),
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                try:
                    self.assertEqual(await asyncio.wait_for(process.stdout.readline(), 5), b'active\n')
                    process.send_signal(signum)
                    output, errors = await asyncio.wait_for(process.communicate(), 5)
                    self.assertEqual(process.returncode, 0, errors)
                    self.assertEqual(output, b'restored\nEcho interrupted\n')
                finally:
                    if process.returncode is None:
                        process.kill()
                        await process.wait()


if __name__ == '__main__':
    unittest.main()
