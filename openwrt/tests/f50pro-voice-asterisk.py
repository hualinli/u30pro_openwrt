#!/usr/bin/env python3
"""Run in a disposable OpenWrt container with the voice app’s Asterisk dependencies."""
import asyncio
from pathlib import Path
import runpy
import tempfile
import wave as wav

root = Path(__file__).resolve().parents[1] / 'luci-app-f50pro-voice/root'
mod = runpy.run_path(str(root / 'usr/libexec/f50pro-voice/gateway'))
store = runpy.run_path(str(root / 'usr/libexec/f50pro-voice/mailbox.py'))
sample = root / 'usr/share/f50pro-voice/asterisk'
key = b'a' * 64
number = '+15551234567'
wave = b'\x18\x00\x20\x00\x28\x00\x20\x00' * 40


class Modem:
    def __init__(self):
        self.row = None
        self.commands = []

    def snapshot(self, slot):
        assert slot == 1
        return [self.row.copy()] if self.row else []

    def command(self, slot, cmd):
        assert slot == 1
        self.commands.append(cmd)
        if cmd == 'D' + number + ';':
            self.row = dict(index=1, direction='outgoing', state='active', number=number)
        elif cmd == 'A' and self.row['state'] == 'ringing-in':
            self.row['state'] = 'active'
        elif cmd == '+CHUP':
            self.row = None
        else:
            raise AssertionError(cmd)
        return 'OK'


class FakeProcess:
    def __init__(self, playback):
        self.returncode = None
        self.stdout = asyncio.StreamReader()
        self.stdin = self
        self.playback = playback

    def write(self, data):
        self.playback.append(data)

    async def drain(self):
        pass

    def terminate(self):
        self.returncode = 0

    async def wait(self):
        return self.returncode


def config(stage, peer=False):
    stage.mkdir()
    (stage/'run').mkdir()
    conf = stage/'asterisk.conf'
    conf.write_text(f'''[directories]
astetcdir={stage}
astmoddir=/usr/lib/asterisk/modules
astvarlibdir={stage}
astspooldir={stage}
astrundir={stage}/run
astlogdir={stage}
[options]
nofork=yes
verbose=3
''')
    (stage/'modules.conf').write_text('[modules]\nautoload=yes\n')
    (stage/'logger.conf').write_text('[logfiles]\nconsole => debug,error,warning,notice,verbose\n')
    (stage/'rtp.conf').write_text('[general]\nrtpstart=%d\nrtpend=%d\n' %
                                 ((11200, 11298) if peer else (11000, 11098)))
    if peer:
        (stage/'pjsip.conf').write_text('''[f50-peer]
type=transport
protocol=udp
bind=127.0.0.1:5061
[main]
type=endpoint
transport=f50-peer
context=peer
disallow=all
allow=ulaw
direct_media=no
from_user=f50-sip
outbound_auth=main-auth
aors=main
[main-auth]
type=auth
auth_type=userpass
username=f50-sip
password=test-only-pass-sip
[main]
type=aor
contact=sip:127.0.0.1:5060
[main]
type=identify
endpoint=main
match=127.0.0.1
''')
        (stage/'extensions.conf').write_text('[peer]\nexten => echo,1,Answer()\n same => n,Echo()\n')
    else:
        pjsip = (sample/'pjsip.conf.example').read_text().replace('@LAN_OR_TAILNET_IP@','127.0.0.1')
        pjsip = pjsip.replace('@SIP_PASSWORD@','test-only-pass-sip')
        pjsip = pjsip.replace('[f50-sip]\ntype=aor\nmax_contacts=1',
                              '[f50-sip]\ntype=aor\nmax_contacts=1\ncontact=sip:echo@127.0.0.1:5061')
        (stage/'pjsip.conf').write_text(pjsip)
        (stage/'extensions.conf').write_text(f'[globals]\nF50_AGI_KEY={key.decode()}\n\n' +
                                            (sample/'extensions.conf').read_text())
    return conf


async def cli(conf, command):
    process = await asyncio.create_subprocess_exec('asterisk', '-C', str(conf), '-rx', command,
              stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    out, _ = await asyncio.wait_for(process.communicate(), 45)
    return out.decode()


async def main(base):
    instances = [(base/'main', False), (base/'peer', True)]
    processes, logs, configs = [], [], []
    modem = Modem()
    playback, invite_jobs = [], set()

    async def launch(command):
        process = FakeProcess(playback)
        if command == 'arecord':
            def source():
                if process.returncode is None:
                    process.stdout.feed_data(wave)
                    asyncio.get_running_loop().call_later(0.02, source)
            source()
        return process

    async def invite(token):
        job = asyncio.create_task(cli(configs[0], f'channel originate Local/{token}@f50-invite/n extension {token}@f50-incoming'))
        invite_jobs.add(job)
        job.add_done_callback(invite_jobs.discard)

    async def cancel(channel):
        await cli(configs[0], f'channel request hangup {channel}')

    gw = mod['Gateway'](1, modem, lambda n:n, invite, cancel, lambda:True)
    agi = await asyncio.start_server(lambda r, w: mod['fastagi'](r, w, gw, key), '127.0.0.1', 4574)
    audio = await asyncio.start_server(lambda r, w: mod['media_socket'](r, w, gw, launch), '127.0.0.1', 9019)

    async def until(predicate, duration=10):
        for _ in range(duration*20):
            if predicate():
                return
            await asyncio.sleep(0.05)
        raise AssertionError((modem.commands, gw.current, len(playback)))

    watcher = asyncio.create_task(gw.monitor())
    try:
        for stage, peer in instances:
            conf = config(stage, peer)
            configs.append(conf)
            log = (stage/'test.log').open('w+')
            logs.append(log)
            processes.append(await asyncio.create_subprocess_exec('asterisk', '-C', str(conf), '-f', '-g',
                                                                    stdout=log, stderr=asyncio.subprocess.STDOUT))
            ready = stage/'run/asterisk.ctl'
            await until(ready.exists)
            for _ in range(100):
                result = await cli(conf, 'core show uptime')
                if 'System uptime:' in result: break
                await asyncio.sleep(0.05)
            await asyncio.sleep(0.25)

        for cmd, expect in [('dialplan show f50-outgoing','AudioSocket'), ('pjsip show endpoints','f50-sip'),
                            ('core show application AGI',"Application 'AGI'")]:
            out = await cli(configs[0], cmd)
            assert expect in out, (cmd, out)

        outgoing = asyncio.create_task(cli(configs[1], f'channel originate PJSIP/{number}@main application Echo'))
        await until(lambda: bool(playback))
        assert any(any(m) for m in playback), playback[:3]
        assert modem.commands == ['D' + number + ';'], modem.commands
        modem.row = None
        gw.refresh.set()
        await until(lambda: gw.current is None)
        await asyncio.wait_for(outgoing, 4)
        print('Authenticated SIP outgoing: ATD → answered → AudioSocket PCM round trip → remote hangup', flush=True)

        playback.clear()
        modem.row = dict(index=2, direction='incoming', state='ringing-in', number=number)
        gw.refresh.set()
        await until(lambda: bool(playback))
        assert modem.commands[-1] == 'A', modem.commands
        assert any(any(m) for m in playback), playback[:3]
        modem.row = None
        gw.refresh.set()
        await until(lambda: gw.current is None)
        print('Asterisk incoming: SIP endpoint answered → ATA → bidirectional PCM → remote hangup', flush=True)

        (base/'peer/extensions.conf').write_text('[peer]\nexten => echo,1,Ringing()\n same => n,Wait(8)\n')
        await cli(configs[1], 'dialplan reload')
        gw.ring_seconds = 1
        gw.mailbox = store['Mailbox'](base/'mailbox')
        playback.clear()
        modem.row = dict(index=3, direction='incoming', state='ringing-in', number=number)
        gw.refresh.set()
        await until(lambda: gw.current is not None and gw.current.media_claimed)
        assert gw.current.voicemail
        await asyncio.sleep(1.25)
        assert any(any(frame) for frame in playback), 'No prompt played'
        modem.row = None
        gw.refresh.set()
        await until(lambda: len(gw.mailbox.messages()) == 1)
        message = gw.mailbox.messages()[0]
        assert message['caller'] == number
        with wav.open(str(gw.mailbox.directory/message['id']), 'rb') as recording:
            assert recording.getnchannels() == 1 and recording.getframerate() == 8000
            assert recording.getnframes() >= 1600 and any(recording.readframes(1600))
        assert gw.mailbox.delete(message['id']) and not gw.mailbox.messages()
        print('Unanswered SIP call: voicemail prompt, persisted WAV, and deletion verified', flush=True)

    except Exception:
        for log in logs:
            log.seek(0)
            print(log.read()[-6500:].replace(key.decode(), '<fixture-key>'), flush=True)
        raise
    finally:
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)
        for p in processes:
            if p.returncode is None:
                p.terminate()
        await asyncio.gather(*(p.wait() for p in processes))
        for log in logs:
            log.close()
        agi.close()
        audio.close()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='f50-voice-') as directory:
        asyncio.run(main(Path(directory)))
