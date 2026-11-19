# SPDX-License-Identifier: MIT
"""Own the MU3356 AIC Bluetooth power request and UART attachment."""
import asyncio
import os
from pathlib import Path
import tempfile

from core import Invalid, address
from hci import aic_address

UART = '/dev/ttyS0'
BOARD = Path('/sys/devices/platform/aic-bt')
RFKILL = Path('/sys/class/rfkill')
STATE = Path('/etc/f50pro-bluetooth/address')


def controller_address():
    if STATE.is_file():
        return address(STATE.read_text().strip())
    raw = bytearray(os.urandom(6))
    raw[0] = (raw[0] | 2) & 0xfe
    mac = ':'.join(f'{part:02X}' for part in raw)
    STATE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', dir=STATE.parent, delete=False) as stream:
        try:
            stream.write(mac + '\n')
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(stream.name, STATE)
        finally:
            Path(stream.name).unlink(missing_ok=True)
    return mac


def set_blocked(entry, blocked):
    if not blocked and (entry/'hard').read_text().strip() != '0':
        raise Invalid('bluetooth_hard_blocked')
    soft = entry/'soft'
    wanted = '1' if blocked else '0'
    if soft.read_text().strip() != wanted:
        soft.write_text(wanted + '\n')
    if soft.read_text().strip() != wanted:
        raise Invalid('bluetooth_rfkill_transition_failed')


class Board:
    def __init__(self):
        self.entry = None
        self.attach = None

    async def load(self):
        proc = await asyncio.create_subprocess_exec('/sbin/modprobe', 'aic_bt_rfkill')
        try:
            if await asyncio.wait_for(proc.wait(), 12):
                raise Invalid('bluetooth_driver_load_failed')
        except (TimeoutError, asyncio.CancelledError):
            if proc.returncode is None:
                proc.kill()
            await proc.wait()
            raise
        candidates = [p for p in RFKILL.glob('rfkill*')
                      if p.resolve().is_relative_to(BOARD)
                      and (p/'type').read_text().strip() == 'bluetooth']
        if len(candidates) != 1:
            raise Invalid('board_bluetooth_rfkill_missing_or_ambiguous')
        self.entry = candidates[0]

    async def start(self):
        await self.load()
        try:
            if not Path(UART).is_char_device():
                raise Invalid('bluetooth_uart_missing')
            mac = controller_address()
            set_blocked(self.entry, False)
            # The bounded UART operation must finish before touching rfkill again.
            aic_address(UART, mac)
            self.attach = await asyncio.create_subprocess_exec(
                '/usr/bin/btattach', '-B', UART, '-P', 'h4', '-S', '1500000')
        except (OSError, ValueError, TimeoutError, asyncio.CancelledError):
            await self.stop()
            raise
        return self.attach

    async def stop(self):
        proc, self.attach = self.attach, None
        try:
            if proc and proc.returncode is None:
                try:
                    proc.terminate()
                except ProcessLookupError:
                    pass
                try:
                    await asyncio.wait_for(proc.wait(), 2)
                except TimeoutError:
                    if proc.returncode is None:
                        proc.kill()
                    await proc.wait()
        finally:
            if self.entry is not None:
                set_blocked(self.entry, True)
                self.entry = None


def unblock_adapter(name):
    for entry in (Path('/sys/class/bluetooth')/name).glob('rfkill*'):
        if (entry/'type').read_text().strip() == 'bluetooth':
            set_blocked(entry, False)
