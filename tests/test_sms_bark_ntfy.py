import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest


HOOK = Path(__file__).resolve().parents[1] / 'tools/sms-forward/bark-ntfy.sh'


class BarkNtfyHook(unittest.TestCase):
    def test_call_and_sms_use_the_same_destinations(self):
        received = []

        class Receiver(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers['Content-Length'])).decode('utf-8')
                received.append((self.path, dict(self.headers), body))
                reply = {'code': 200} if self.path == '/bark' else {'event': 'message', 'id': 'fixture'}
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps(reply).encode())

            def log_message(self, *_):
                pass

        with ThreadingHTTPServer(('127.0.0.1', 0), Receiver) as server, tempfile.TemporaryDirectory() as folder:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                root = f'http://127.0.0.1:{server.server_port}'
                config = Path(folder) / 'test-targets.json'
                config.write_text(json.dumps({
                    'bark': {'enabled': True, 'url': root + '/bark'},
                    'ntfy': {'enabled': True, 'url': root + '/ntfy', 'token': 'fixture-token'},
                }))
                command = ['/bin/sh', str(HOOK), '--config', str(config)]
                for kind in ('call', 'sms', 'test'):
                    with self.subTest(kind=kind):
                        received.clear()
                        stamp = '2026-12-04 10:20:30'
                        detail = '外置卡1：+12345 来电了' if kind == 'call' else '测试内容'
                        event = dict(kind=kind, time=stamp, sim=2, text=detail)
                        event['from'] = '+12345'
                        subprocess.run(command, input=json.dumps(event), text=True, check=True,
                                       capture_output=True, timeout=10)
                        self.assertEqual(sorted(path for path, _, _ in received), ['/bark', '/ntfy'])
                        payloads = {path: (headers, body) for path, headers, body in received}
                        bark = json.loads(payloads['/bark'][1])
                        ntfy_headers, ntfy_body = payloads['/ntfy']
                        self.assertEqual(ntfy_headers['Authorization'], 'Bearer fixture-token')
                        self.assertEqual(bark['body'], ntfy_body)
                        if kind == 'call':
                            self.assertEqual(bark['title'], 'F50 Pro 来电 · +12345')
                            self.assertEqual(ntfy_headers['Title'], 'F50 Pro Incoming Call')
                            self.assertEqual(ntfy_body, detail + '\n时间：' + stamp)
                        else:
                            self.assertEqual(bark['title'], 'F50 Pro 短信 · +12345')
                            self.assertEqual(ntfy_headers['Title'], 'F50 Pro SMS')
                            self.assertTrue(ntfy_body.endswith('卡槽：SIM 2\n\n' + detail))
            finally:
                server.shutdown()
                worker.join()
