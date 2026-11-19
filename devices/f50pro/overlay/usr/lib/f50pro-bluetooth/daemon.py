#!/usr/bin/python3
# SPDX-License-Identifier: MIT
import asyncio
import json
import os
from pathlib import Path
import signal
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE/'vendor/dbus_next-0.2.3-py3-none-any.whl'))

from bluez import ADAPTER, Bluez
from board import Board, unblock_adapter
from core import Invalid, address

SOCKET = Path('/run/f50pro-bluetooth/control.sock')
DEVICE_ACTIONS = ('pair', 'connect', 'disconnect', 'forget')
ACTIONS = ('on', 'off', 'scan', 'stop_scan', *DEVICE_ACTIONS)
REQUEST_LIMIT = 4096
ERRORS = (OSError, ValueError, TimeoutError, EOFError)
START_ERRORS = (*ERRORS, asyncio.CancelledError)


class Controller:
    def __init__(self, bluez, board):
        self.bluez = bluez
        self.board = board
        self.operation = None
        self.watcher = None
        self.busy = None
        self.error = None
        self.closing = False

    def adapters(self):
        return {path.rsplit('/', 1)[-1] for path, interfaces in self.bluez.objects.items()
                if ADAPTER in interfaces}

    async def wait_for_adapter(self, proc, previous):
        deadline = asyncio.get_running_loop().time() + 8
        while proc.returncode is None:
            candidates = self.adapters() - previous
            if len(candidates) == 1:
                return candidates.pop()
            if len(candidates) > 1:
                raise Invalid('bluetooth_adapter_ambiguous')
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                break
            try:
                await asyncio.wait_for(self.bluez.state_changed.wait(), min(remaining, .25))
            except TimeoutError:
                pass
        raise Invalid('bluetooth_uart_attachment_failed')

    async def enable(self):
        if self.board.attach is not None and self.board.attach.returncode is None and self.bluez.snapshot()['powered']:
            return
        if self.board.entry is not None:
            await self.disable()
        await self.bluez.refresh()
        previous = self.adapters()
        try:
            proc = await self.board.start()
            self.bluez.select(await self.wait_for_adapter(proc, previous))
            unblock_adapter(self.bluez.adapter)
            await self.bluez.power(True)
        except START_ERRORS:
            await self.disable()
            raise
        self.watcher = asyncio.create_task(self.watch_attachment(proc))

    async def disable(self):
        try:
            if self.bluez.adapter in self.adapters():
                try:
                    await self.bluez.stop_scan()
                finally:
                    await self.bluez.power(False)
        finally:
            try:
                await self.board.stop()
            finally:
                self.bluez.adapter = ''

    async def watch_attachment(self, proc):
        await proc.wait()
        if self.board.attach is not proc or self.closing:
            return
        if self.operation and not self.operation.done():
            self.bluez.cancel_pairing()
            self.operation.cancel()
            await asyncio.gather(self.operation, return_exceptions=True)
        self.busy = 'off'
        self.error = 'bluetooth_uart_attachment_lost'
        try:
            await self.disable()
        except ERRORS as error:
            self.error = str(error)
        finally:
            self.busy = None

    async def execute(self, action, mac):
        self.error = None
        try:
            if action == 'on':
                await self.enable()
            elif action == 'off':
                await self.disable()
            elif not self.bluez.snapshot()['powered']:
                raise Invalid('bluetooth_is_off')
            elif action == 'scan':
                await self.bluez.scan('auto')
            elif action == 'stop_scan':
                await self.bluez.stop_scan()
            else:
                await self.bluez.device_action(mac, action)
        except ERRORS as error:
            self.error = str(error) or 'bluetooth_operation_timed_out'
            print(f'Bluetooth {action}: {self.error}', file=sys.stderr)
        finally:
            self.busy = None

    def dispatch(self, request):
        method = request.get('method')
        if method == 'status':
            state = self.bluez.snapshot()
            del state['pairing']
            return dict(state, busy=self.busy, error=self.error)
        if method == 'pairing':
            return {'requests': self.bluez.snapshot()['pairing']}
        if method == 'reply':
            return self.bluez.reply(request.get('id'), request.get('accept'), request.get('value', ''))
        if method == 'command':
            action = request.get('action')
            if action not in ACTIONS:
                raise Invalid('invalid_bluetooth_action')
            if self.closing or self.busy:
                raise Invalid('bluetooth_busy')
            mac = address(request.get('address')) if action in DEVICE_ACTIONS else None
            self.busy = action
            self.operation = asyncio.create_task(self.execute(action, mac))
            return {}
        raise Invalid('invalid_bluetooth_method')

    async def close(self):
        self.closing = True
        self.bluez.cancel_pairing()
        if self.operation and not self.operation.done():
            if self.busy not in ('on', 'off'):
                self.operation.cancel()
            await asyncio.gather(self.operation, return_exceptions=True)
        if self.watcher is not None:
            self.watcher.cancel()
            await asyncio.gather(self.watcher, return_exceptions=True)
        await self.disable()


async def serve(reader, writer, controller):
    try:
        try:
            raw = await asyncio.wait_for(reader.readline(), 3)
            request = json.loads(raw)
            if not isinstance(request, dict):
                raise Invalid('invalid_request')
            result = {'ok': True, **controller.dispatch(request)}
        except ERRORS as error:
            result = {'ok': False, 'error': str(error) or 'invalid_request'}
        writer.write(json.dumps(result).encode() + b'\n')
        await asyncio.wait_for(writer.drain(), 3)
    except (OSError, TimeoutError):
        pass
    finally:
        writer.close()


async def main():
    os.umask(0o077)
    SOCKET.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    SOCKET.unlink(missing_ok=True)
    bluez = Bluez()
    controller = Controller(bluez, Board())
    await bluez.start()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(signum, stop.set)
    server = await asyncio.start_unix_server(
        lambda reader, writer: serve(reader, writer, controller),
        path=SOCKET, limit=REQUEST_LIMIT)
    shutdown = asyncio.create_task(stop.wait())
    disconnect = asyncio.create_task(bluez.bus.wait_for_disconnect())
    try:
        async with server:
            await asyncio.wait((shutdown, disconnect), return_when=asyncio.FIRST_COMPLETED)
    finally:
        try:
            await controller.close()
        finally:
            bluez.bus.disconnect()
            SOCKET.unlink(missing_ok=True)
            for task in (shutdown, disconnect):
                task.cancel()
            await asyncio.gather(shutdown, disconnect, return_exceptions=True)


if __name__ == '__main__':
    asyncio.run(main())
