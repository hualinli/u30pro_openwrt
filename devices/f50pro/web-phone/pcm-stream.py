#!/usr/bin/python3
"""Bridge an active cellular call to 8 kHz mono signed-16 PCM on stdin/stdout."""
import asyncio
from contextlib import suppress
import fcntl
from pathlib import Path
import runpy
import signal
import sys

DRIVERS = Path('/usr/libexec/f50pro-audio')
AUDIO = runpy.run_path(str(DRIVERS / 'check-audio'))


async def capture_pcm(process):
    while True:
        frame = await process.stdout.readexactly(AUDIO['CAPTURE_FRAME_BYTES'])
        sys.stdout.buffer.write(frame)
        sys.stdout.buffer.flush()


async def playback_pcm(process):
    reader = asyncio.StreamReader()
    transport, _ = await asyncio.get_running_loop().connect_read_pipe(
        lambda: asyncio.StreamReaderProtocol(reader), sys.stdin.buffer)
    try:
        while True:
            frame = await reader.readexactly(AUDIO['CAPTURE_FRAME_BYTES'])
            process.stdin.write(AUDIO['to_playback_rate'](frame))
            await process.stdin.drain()
    finally:
        transport.close()


async def bridge():
    async with AUDIO['voice_routes']('0'):
        launch = AUDIO['pcm_process']
        playback = await launch('aplay', 'hw:CARD=0,DEV=18')
        try:
            capture = await launch('arecord', 'hw:CARD=0,DEV=9')
            try:
                async with asyncio.TaskGroup() as tasks:
                    tasks.create_task(capture_pcm(capture))
                    tasks.create_task(playback_pcm(playback))
            finally:
                await AUDIO['stop_process'](capture)
        finally:
            await AUDIO['stop_process'](playback)


async def run():
    task = asyncio.create_task(bridge())
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        loop.add_signal_handler(signum, lambda: not task.cancelling() and task.cancel())
    with suppress(asyncio.CancelledError):
        await task


if __name__ == '__main__':
    with open('/run/f50pro-audio-check.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        asyncio.run(run())
