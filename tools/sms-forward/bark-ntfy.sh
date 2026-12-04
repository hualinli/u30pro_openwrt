#!/bin/sh
exec python3 -c '
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, url):
        return None


def load_targets(path):
    config = json.loads(path.read_text(encoding="utf-8"))
    targets = []
    for name in ("bark", "ntfy"):
        target = config[name]
        if target["enabled"] is False:
            continue
        url = target["url"]
        parts = urlsplit(url)
        if (target["enabled"] is not True or parts.scheme not in ("http", "https")
                or not parts.hostname or parts.username is not None or parts.fragment
                or not parts.path.strip("/") or any(c.isspace() for c in url)):
            raise ValueError("Invalid URL")
        token = target.get("token", "") if name == "ntfy" else ""
        if not isinstance(token, str) or any(ord(c) < 32 or ord(c) >= 127 for c in token):
            raise ValueError("Invalid token")
        targets.append((name, url, token))
    if not targets:
        raise ValueError("No enabled target")
    return targets


def publish(target, bark_title, ntfy_title, body):
    name, url, token = target
    if name == "bark":
        payload = json.dumps({"title": bark_title, "body": body,
                              "group": "F50Pro"}, ensure_ascii=False)
        headers = {"Content-Type": "application/json; charset=utf-8"}
    else:
        payload = body
        headers = {"Content-Type": "text/plain; charset=utf-8", "Title": ntfy_title}
        if token:
            headers["Authorization"] = "Bearer " + token
    try:
        request = Request(url, data=payload.encode("utf-8"), headers=headers, method="POST")
        opener = build_opener(ProxyHandler({}), NoRedirect())
        with opener.open(request, timeout=4) as response:
            reply = json.loads(response.read(65536))
        if name == "bark" and reply.get("code") == 200:
            return True
        if name == "ntfy" and reply.get("event") == "message" and reply.get("id"):
            return True
    except (OSError, ValueError, AttributeError):
        pass
    print(f"{name}: delivery not confirmed", file=sys.stderr)
    return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--config", type=Path, default=Path("/etc/sms-forward.d/bark-ntfy.local.json"))
    args = parser.parse_args()
    try:
        targets = load_targets(args.config)
        if args.check:
            return 0
        event = json.load(sys.stdin)
        kind = event.get("kind")
        if kind not in ("sms", "test", "call"):
            return 0
        sender = str(event.get("from") or "未知")
        date = str(event.get("time") or "未知")
        if kind == "call":
            bark_title = "F50 Pro 来电 · " + sender
            ntfy_title = "F50 Pro Incoming Call"
            # The forwarding service already renders the physical SIM label.
            body = str(event.get("text") or f"{sender} 来电了") + f"\n时间：{date}"
        else:
            bark_title = "F50 Pro 短信 · " + sender
            ntfy_title = "F50 Pro SMS"
            sim = event.get("sim")
            slot = f"\n卡槽：SIM {sim}" if sim in (1, 2) else ""
            body = f"发件人：{sender}\n时间：{date}{slot}\n\n" + str(event.get("text", ""))
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        print("Invalid SMS forwarding configuration or input", file=sys.stderr)
        return 2
    with ThreadPoolExecutor(max_workers=len(targets)) as pool:
        jobs = [pool.submit(publish, target, bark_title, ntfy_title, body) for target in targets]
        results = [job.result() for job in jobs]
    return 0 if all(results) else 1


raise SystemExit(main())
' "$@"
