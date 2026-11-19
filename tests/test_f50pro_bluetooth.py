import asyncio
import contextlib
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

TOP = Path(__file__).resolve().parents[1]
SOURCE = TOP/'devices/f50pro/overlay/usr/lib/f50pro-bluetooth'
spec = importlib.util.spec_from_file_location('f50pro_bluetooth_daemon', SOURCE/'daemon.py')
daemon = importlib.util.module_from_spec(spec)
sys.path.insert(0, str(SOURCE))
try:
    spec.loader.exec_module(daemon)
finally:
    sys.path.remove(str(SOURCE))

from bluez import Bluez
import board


class BoardPower(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.rfkill = Path(folder.name)
        (self.rfkill/'soft').write_text('1\n')
        (self.rfkill/'hard').write_text('0\n')
        self.board = board.Board()

    @contextlib.contextmanager
    def transport(self, *, initialize=None, attach=None):
        async def load():
            self.board.entry = self.rfkill
        with (mock.patch.object(self.board, 'load', side_effect=load),
              mock.patch.object(board.Path, 'is_char_device', return_value=True),
              mock.patch.object(board, 'controller_address', return_value='02:00:00:00:00:01'),
              mock.patch.object(board, 'aic_address', side_effect=initialize),
              mock.patch.object(board.asyncio, 'create_subprocess_exec', return_value=attach)):
            yield

    async def test_uart_failure_releases_board_power(self):
        def fail(*args):
            self.assertEqual((self.rfkill/'soft').read_text().strip(), '0')
            raise board.Invalid('uart failed')
        with self.transport(initialize=fail), self.assertRaisesRegex(board.Invalid, 'uart failed'):
            await self.board.start()
        self.assertEqual((self.rfkill/'soft').read_text().strip(), '1')
        self.assertIsNone(self.board.entry)

    async def test_turning_off_detaches_uart_before_releasing_board_power(self):
        proc = mock.Mock(returncode=None)
        async def exited():
            self.assertEqual((self.rfkill/'soft').read_text().strip(), '0')
            proc.returncode = 0
            return 0
        proc.wait = mock.AsyncMock(side_effect=exited)
        with self.transport(attach=proc):
            self.assertIs(await self.board.start(), proc)
            await self.board.stop()
        proc.terminate.assert_called_once()
        self.assertEqual((self.rfkill/'soft').read_text().strip(), '1')
        self.assertIsNone(self.board.attach)


class ControllerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bluez = Bluez()
        self.bluez.adapter = 'hci0'
        self.bluez.objects = {'/org/bluez/hci0': {daemon.ADAPTER: {'Powered': True}}}
        self.board = mock.Mock(stop=mock.AsyncMock())
        self.controller = daemon.Controller(self.bluez, self.board)

    async def test_failed_bluez_shutdown_still_releases_board(self):
        self.bluez.stop_scan = mock.AsyncMock(side_effect=TimeoutError)
        self.bluez.power = mock.AsyncMock()
        with self.assertRaises(TimeoutError):
            await self.controller.disable()
        self.bluez.power.assert_awaited_once_with(False)
        self.board.stop.assert_awaited_once()

    async def test_pair_prompt_only_available_to_pairing_endpoint(self):
        path = '/org/bluez/hci0/dev_02_00_00_00_00_02'
        self.bluez.pairing_device = path
        prompt = asyncio.create_task(self.bluez.prompt(path, 'passkey'))
        await asyncio.sleep(0)
        self.assertNotIn('pairing', self.controller.dispatch({'method': 'status'}))
        request, = self.controller.dispatch({'method': 'pairing'})['requests']
        self.controller.dispatch({'method': 'reply', 'id': request['id'],
                                  'accept': True, 'value': '012345'})
        self.assertEqual(await prompt, 12345)
        self.assertEqual(self.controller.dispatch({'method': 'pairing'}), {'requests': []})

    async def test_command_allowlist_and_serialization(self):
        self.bluez.device_action = mock.AsyncMock()
        self.controller.dispatch({'method': 'command', 'action': 'connect',
                                  'address': '02:00:00:00:00:02'})
        with self.assertRaisesRegex(ValueError, 'bluetooth_busy'):
            self.controller.dispatch({'method': 'command', 'action': 'off'})
        await self.controller.operation
        self.bluez.device_action.assert_awaited_once_with('02:00:00:00:00:02', 'connect')
        with self.assertRaisesRegex(ValueError, 'invalid_bluetooth_action'):
            self.controller.dispatch({'method': 'command', 'action': 'raw_hci'})
