"""Run an administrator-installed SMS hook with its event on standard input."""
import argparse
import grp
import os
from pathlib import Path
import pwd
import re
import signal
import stat
import subprocess


SCRIPTS = Path('/etc/sms-forward.d')
ACCOUNT = 'sms-forward'
TIMEOUT = 15


def hook(name):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\.sh', name):
        raise ValueError('Invalid hook name')
    account = pwd.getpwnam(ACCOUNT)
    group = grp.getgrnam(ACCOUNT)
    if not account.pw_uid or not group.gr_gid or account.pw_gid != group.gr_gid:
        raise ValueError('Invalid hook account')
    path = SCRIPTS / name
    directory = SCRIPTS.lstat()
    entry = path.lstat()
    for info, expected_type in ((directory, stat.S_ISDIR), (entry, stat.S_ISREG)):
        if not expected_type(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise ValueError('Unsafe hook permissions')
    traverse = stat.S_IXGRP if directory.st_gid == group.gr_gid else stat.S_IXOTH
    readable = stat.S_IRGRP if entry.st_gid == group.gr_gid else stat.S_IROTH
    if not directory.st_mode & traverse or not entry.st_mode & readable:
        raise ValueError('Hook account cannot access the file')
    return path, account


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('name')
    args = parser.parse_args()
    try:
        path, account = hook(args.name)
    except (OSError, ValueError, KeyError):
        return 2
    if args.check:
        return 0
    try:
        with subprocess.Popen(
            ['/bin/sh', path], cwd='/', env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin'},
            user=account.pw_uid, group=account.pw_gid, extra_groups=[],
            umask=0o077, start_new_session=True,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        ) as process:
            try:
                return 0 if process.wait(timeout=TIMEOUT) == 0 else 1
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                return 124
    except (OSError, subprocess.SubprocessError):
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
