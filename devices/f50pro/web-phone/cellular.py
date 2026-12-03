#!/usr/bin/python3
"""Gate web-phone operations through the installed NR0 subscriber and AT owner."""
import argparse
import csv
import json
from pathlib import Path
import re
import runpy
import signal
import subprocess
import sys
import threading
import time

MODEM = '/usr/libexec/unisoc-modem'
OWNER = runpy.run_path(f'{MODEM}/call-notify')
ERRORS = (OSError, ValueError, RuntimeError, csv.Error, subprocess.SubprocessError)


def snapshot(owner, slot):
    rows = owner.snapshot(slot)
    return rows or owner.snapshot(slot)


def poll(owner, slot, match, *, attempts=12):
    for _ in range(attempts):
        rows = owner.snapshot(slot)
        matches = [row for row in rows if match(row)]
        if len(rows) == len(matches) == 1:
            return matches[0]
        if len(rows) > 1:
            break
        time.sleep(0.35)
    raise RuntimeError('The modem did not confirm the call')


def card_sources():
    switching = Path('/run/mu300/sim-sequence')
    if switching.exists():
        return [None, None]
    try:
        data = json.loads(subprocess.check_output(
            ['/opt/mu300/bin/mu300-physical-sim', 'status'], timeout=3))
    except ERRORS:
        return [None, None]
    sources = data.get('logical_cards')
    if (data.get('model') != 'f50pro' or not data.get('supported') or
            not isinstance(sources, list) or len(sources) != 2 or switching.exists()):
        return [None, None]
    return [card if type(card) is int and card in range(5) else None for card in sources]


def require_card(slot, source):
    if source is None or card_sources()[slot] != source:
        raise RuntimeError('Physical SIM changed or is unavailable')


def watch(owner):
    changed = threading.Event()
    stopped = threading.Event()
    with subprocess.Popen(['ucode', f'{MODEM}/call-notify-events.uc'], stdout=subprocess.PIPE,
                          text=True) as listener:
        def read():
            try:
                for obj in OWNER['event_objects'](listener.stdout):
                    if obj.get('ready') is True or OWNER['voice_hint'](obj):
                        changed.set()
            finally:
                stopped.set()
                changed.set()

        threading.Thread(target=read, daemon=True).start()
        previous_sources = [None, None]
        try:
            while True:
                event = changed.wait(4)
                if stopped.is_set():
                    raise RuntimeError('Modem event listener terminated')
                if event:
                    changed.clear()
                sources = card_sources()
                if not event and sources == previous_sources:
                    continue
                slots = [None, None]
                for slot, source in enumerate(sources):
                    if source is None:
                        continue
                    try:
                        slots[slot] = snapshot(owner, slot)
                    except ERRORS:
                        pass
                confirmed = card_sources()
                for slot, source in enumerate(sources):
                    if confirmed[slot] != source:
                        slots[slot] = None
                print(json.dumps({'sims': slots, 'sources': confirmed}), flush=True)
                previous_sources = sources
        finally:
            listener.terminate()


def command(owner, action, slot, source, target, number, direction):
    require_card(slot, source)
    rows = snapshot(owner, slot)
    require_card(slot, source)
    if action == 'dial':
        if rows or not re.fullmatch(r'\+?[0-9]{2,20}', number):
            raise ValueError('Number invalid or SIM busy')
        expected = OWNER['number_key'](number)
        owner.command(slot, 'D' + number + ';')
        return poll(owner, slot, lambda row: row['direction'] == 'outgoing' and
                    row['number'] and OWNER['number_key'](row['number']) == expected)
    if len(rows) != 1:
        raise RuntimeError('Call no longer uniquely identified')
    row = rows[0]
    if row['key'] != target or row['direction'] != direction or (
            number and OWNER['number_key'](row['number']) != OWNER['number_key'](number)):
        raise RuntimeError('Call changed')
    if action == 'answer':
        if row['direction'] != 'incoming' or row['state'] != 'ringing-in':
            raise RuntimeError('Call is no longer ringing')
        owner.command(slot, 'A')
        return poll(owner, slot, lambda current: current['key'] == target and
                    current['direction'] == 'incoming' and current['state'] == 'active')
    owner.command(slot, '+CHUP')
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('watch', 'dial', 'answer', 'hangup'))
    parser.add_argument('--slot', type=int, choices=(0, 1))
    parser.add_argument('--source', type=int, choices=range(5))
    parser.add_argument('--target', default='')
    parser.add_argument('--number', default='')
    parser.add_argument('--direction', default='', choices=('', 'incoming', 'outgoing'))
    args = parser.parse_args()
    if Path('/etc/mu300/model').read_text().strip() != 'f50pro':
        raise RuntimeError('F50 Pro required')
    owner = OWNER['ModemOwner'](True)
    if args.action == 'watch':
        watch(owner)
    else:
        if args.slot is None or args.source is None:
            parser.error('--slot and --source required')
        row = command(owner, args.action, args.slot, args.source, args.target, args.number, args.direction)
        require_card(args.slot, args.source)
        row['source'] = args.source
        print(json.dumps(row))


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        main()
    except ERRORS as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1)
