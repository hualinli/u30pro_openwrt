"""Bounded, persistent storage for completed cellular voicemail recordings."""
from contextlib import contextmanager
from pathlib import Path
import re
import shutil
import tempfile
import time
import wave

DIRECTORY = Path('/etc/f50pro-voice/mailbox')
MAX_MESSAGES = 50
NAME = re.compile(r'([0-9]{1,12})-([0-9a-f]{32})-(\+?[0-9]{1,20}|unknown)\.wav')


class Mailbox:
    def __init__(self, directory=DIRECTORY):
        self.directory = directory

    def messages(self):
        messages = []
        if self.directory.is_symlink() or not self.directory.is_dir():
            return messages
        for path in self.directory.iterdir():
            match = NAME.fullmatch(path.name)
            if not match or path.is_symlink():
                continue
            try:
                if not path.is_file():
                    continue
                size = path.stat().st_size
            except FileNotFoundError:
                continue
            messages.append({'id': path.name, 'time': int(match[1]), 'caller': match[3],
                             'seconds': max(0, (size - 44) // 16000)})
        return sorted(messages, key=lambda entry: (entry['time'], entry['id']), reverse=True)

    def can_record(self):
        try:
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            return (not self.directory.is_symlink() and len(self.messages()) < MAX_MESSAGES
                    and shutil.disk_usage(self.directory).free > 2 * 1024 * 1024)
        except OSError:
            return False

    def delete(self, identifier):
        if self.directory.is_symlink() or not NAME.fullmatch(identifier):
            return False
        path = self.directory / identifier
        if path.is_symlink() or not path.is_file():
            return False
        try:
            path.unlink()
        except FileNotFoundError:
            return False
        return True

    @contextmanager
    def record(self, call):
        caller = call.number if re.fullmatch(r'\+?[0-9]{1,20}', call.number) else 'unknown'
        target = self.directory / f'{int(time.time())}-{call.token.hex}-{caller}.wav'
        with tempfile.NamedTemporaryFile(dir=self.directory, prefix='.recording-', delete=False) as temporary:
            path = Path(temporary.name)
            try:
                with wave.open(temporary, 'wb') as recording:
                    recording.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
                    yield recording
                    frames = recording.getnframes()
                if frames >= 1600:
                    temporary.flush()
                    path.replace(target)
            finally:
                path.unlink(missing_ok=True)
