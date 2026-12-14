"""UI smoke test: drive the real page in headless Chrome and assert what renders.

Why this exists: the pytest suite proves the graph, and the eval harness proves the
brief, but neither touches the browser. Two bugs reached the screenshots this way -
a resume that re-rendered the pause it had just left, and a failed sample load that
left a blank page - so the flows are now clicked at phone and laptop widths.

    python scripts/ui_smoke.py --base-url http://127.0.0.1:8000
    python scripts/ui_smoke.py --base-url http://127.0.0.1:8000 --screenshots docs/screenshots

It starts its own Chrome (headless, remote debugging) and needs nothing beyond the
standard library and a Chrome binary. Every state is checked: no horizontal overflow
at 390px, no console errors, and download links only on a run that produced them.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request


import base64, json, os, socket, struct, time, urllib.request


class WS:
    def __init__(self, url, timeout=30):
        assert url.startswith("ws://")
        rest = url[5:]
        host_port, path = rest.split("/", 1)
        host, port = host_port.split(":")
        self.sock = socket.create_connection((host, int(port)), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET /{path} HTTP/1.1\r\nHost: {host_port}\r\nUpgrade: websocket\r\n"
               f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("handshake closed")
            buf += chunk
        head, _, self.buf = buf.partition(b"\r\n\r\n")
        if b"101" not in head.split(b"\r\n")[0]:
            raise RuntimeError("handshake failed: " + head[:200].decode("latin1"))
        self.next_id = 0

    def _recv_exact(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise RuntimeError("socket closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def recv(self):
        b1, b2 = self._recv_exact(2)
        fin = b1 & 0x80
        opcode = b1 & 0x0F
        length = b2 & 0x7F
        if length == 126:
            length = struct.unpack(">H", self._recv_exact(2))[0]
        elif length == 127:
            length = struct.unpack(">Q", self._recv_exact(8))[0]
        payload = self._recv_exact(length)
        if opcode == 0x8:
            raise RuntimeError("closed by peer")
        if opcode == 0x9:            # ping -> pong
            self.send_raw(0xA, payload)
            return self.recv()
        if not fin:                  # continuation frames
            while True:
                b1, b2 = self._recv_exact(2)
                fin = b1 & 0x80
                ln = b2 & 0x7F
                if ln == 126:
                    ln = struct.unpack(">H", self._recv_exact(2))[0]
                elif ln == 127:
                    ln = struct.unpack(">Q", self._recv_exact(8))[0]
                payload += self._recv_exact(ln)
                if fin:
                    break
        return json.loads(payload.decode())

    def send_raw(self, opcode, payload):
        mask = os.urandom(4)
        header = bytes([0x80 | opcode])
        n = len(payload)
        if n < 126:
            header += bytes([0x80 | n])
        elif n < 65536:
            header += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            header += bytes([0x80 | 127]) + struct.pack(">Q", n)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(header + mask + masked)

    def call(self, method, params=None, timeout=30):
        self.next_id += 1
        mid = self.next_id
        self.send_raw(0x1, json.dumps({"id": mid, "method": method, "params": params or {}}).encode())
        deadline = time.time() + timeout
        while time.time() < deadline:
            msg = self.recv()
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})
        raise TimeoutError(method)

    def events(self, seconds):
        """Drain events for a while, returning the ones seen."""
        seen, deadline = [], time.time() + seconds
        self.sock.settimeout(0.25)
        while time.time() < deadline:
            try:
                seen.append(self.recv())
            except (socket.timeout, TimeoutError):
                continue
        self.sock.settimeout(30)
        return seen


def http_json(url, method="GET"):
    req = urllib.request.Request(url, method=method)
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode())


def new_tab(port, url="about:blank"):
    try:
        return http_json(f"http://127.0.0.1:{port}/json/new?{url}", method="PUT")
    except Exception:
        return http_json(f"http://127.0.0.1:{port}/json/new?{url}")



PORT = 0
APP = ""
OUT = ""
TOKEN = ""
results, console_errors = [], []

def check(name, ok, detail=""):
    results.append({"check": name, "ok": bool(ok), "detail": str(detail)[:200]})
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))

class Page:
    def __init__(self, width, height, label):
        self.label = label
        tab = new_tab(PORT, "about:blank")
        self.ws = WS(tab["webSocketDebuggerUrl"])
        self.ws.call("Page.enable"); self.ws.call("Runtime.enable"); self.ws.call("Log.enable")
        self.ws.call("Emulation.setDeviceMetricsOverride",
                     {"width": width, "height": height, "deviceScaleFactor": 2, "mobile": width < 600})

    def js(self, expr):
        r = self.ws.call("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
        if "exceptionDetails" in r:
            raise RuntimeError(json.dumps(r["exceptionDetails"])[:300])
        return r["result"].get("value")

    def go(self, url):
        self.ws.call("Page.navigate", {"url": url})
        self.wait("document.readyState === 'complete'", 15)

    def wait(self, expr, timeout=20, step=0.2):
        end = time.time() + timeout
        while time.time() < end:
            try:
                if self.js(expr):
                    return True
            except RuntimeError:
                pass
            time.sleep(step)
        return False

    def shot(self, name):
        m = self.ws.call("Page.getLayoutMetrics")
        params = {"format": "png", "captureBeyondViewport": True,
                  "clip": {"x": 0, "y": 0, "width": m["cssContentSize"]["width"],
                           "height": int(m["cssContentSize"]["height"]), "scale": 1}}
        data = self.ws.call("Page.captureScreenshot", params)["data"]
        path = f"{OUT}/{self.label}-{name}.png"
        open(path, "wb").write(__import__("base64").b64decode(data))
        return path

    def drain(self):
        for ev in self.ws.events(0.4):
            if ev.get("method") == "Runtime.exceptionThrown":
                console_errors.append(ev["params"]["exceptionDetails"].get("text", "")[:200])
            elif ev.get("method") == "Runtime.consoleAPICalled" and ev["params"].get("type") == "error":
                console_errors.append("console.error: " + str(ev["params"].get("args", [{}])[0].get("value"))[:200])
            elif ev.get("method") == "Log.entryAdded":
                e = ev["params"]["entry"]
                if e.get("level") == "error":
                    console_errors.append(f"log: {e.get('text','')[:160]} {e.get('url','')}")


def u(query=""):
    """APP + path + query, plus the demo token when one was passed."""
    url = APP + "/" + ("?" + query if query else "")
    if TOKEN:
        url += ("&" if query else "?") + "k=" + TOKEN
    return url


def overflow(p):
    return p.js("document.documentElement.scrollWidth - window.innerWidth")


def run(width, height, label):
    p = Page(width, height, label)
    p.go(u())
    p.wait("document.getElementById('badges').children.length > 0")
    mode_text = p.js("(document.getElementById('mode-card') || {}).textContent || ''")
    check(f"{label} home: mode card explains which mode is running",
          bool(p.js("!document.getElementById('mode-card').classList.contains('hidden')")) and
          ("no-key demo" in mode_text or "recorded postings" in mode_text or "Everything live" in mode_text),
          mode_text[:80])
    # The samples arrive from /api/samples, so wait for them rather than racing the fetch:
    # this check failed on the live URL only because a wider viewport loaded slower.
    check(f"{label} home: samples listed",
          p.wait("document.querySelectorAll('#samples .sample').length >= 2", 20))
    check(f"{label} home: no horizontal overflow", overflow(p) <= 0, overflow(p))
    p.shot("home")

    p.js("[...document.querySelectorAll('.chip')].find(c => c.dataset.example === 'Engineer, Texas').click()")
    check(f"{label} chip fills input", p.js("document.getElementById('request').value") == "Engineer, Texas")

    p.js("document.getElementById('start').click()")
    check(f"{label} clarify card appears", p.wait("!document.getElementById('pause-card').classList.contains('hidden') && !!document.getElementById('clarify-form')", 30))
    qs = p.js("document.querySelectorAll('#clarify-form input').length") or 0
    check(f"{label} clarify asks questions", qs >= 1, qs)
    check(f"{label} clarify: no horizontal overflow", overflow(p) <= 0, overflow(p))
    p.shot("clarify")
    p.js("""[...document.querySelectorAll('#clarify-form input')].forEach((el, i) => { el.value = ['Software engineer, backend', 'Austin'][i] || 'Austin'; });
           document.querySelector('#clarify-form button[type=submit]').click();""")
    check(f"{label} plan card appears after answers", p.wait("!!document.getElementById('plan-form')", 30))
    titles = p.js("(document.querySelector('input[name=titles]') || {}).value || ''")
    check(f"{label} plan carries titles", bool(titles) and len(titles) > 3, titles)
    check(f"{label} plan: no horizontal overflow", overflow(p) <= 0, overflow(p))
    p.shot("plan")
    # The brief checks run on the clear request. The recorded US postings behind the Texas
    # sample carry no pay and few recognisable skills, so that brief is honest but sparse:
    # checking the skills table against it measured the fixture, not the page.
    p.go(u("request=Data%20Analyst%2C%20Bengaluru&auto=1"))
    check(f"{label} clear request reaches the plan", p.wait("!!document.getElementById('plan-form')", 75))
    p.js("document.querySelector('#plan-form button[type=submit]').click()")
    check(f"{label} brief renders", p.wait("!!document.querySelector('#brief .kpis')", 75))
    tables = p.js("document.querySelectorAll('#brief table').length") or 0
    # Select the skills table by its class, not by position: a brief with no disclosed pay
    # replaces the pay table with a sentence, which used to shift this index onto employers.
    rows = p.js("document.querySelectorAll('#brief table.skills tr').length") or 0
    check(f"{label} brief shows skills rows", rows >= 2, f"tables={tables} rows={rows}")
    check(f"{label} brief shows insights", (p.js("document.querySelectorAll('#brief .insight').length") or 0) >= 1)
    check(f"{label} brief has run notes", bool(p.js("!!document.querySelector('#brief details')")))
    check(f"{label} brief: no horizontal overflow", overflow(p) <= 0, overflow(p))
    p.shot("brief")

    p.go(u())
    p.wait("document.querySelectorAll('#samples button').length > 0")
    p.js("document.querySelector('#samples button').click()")
    check(f"{label} sample opens", p.wait("!!document.querySelector('#brief .kpis')", 20))
    check(f"{label} sample hides download links", not p.js("!!document.querySelector('#brief .actions')"))
    p.go(u("request=Data%20Analyst%2C%20Bengaluru&auto=1"))
    # A live model takes longer to reach the plan than a stub, so wait properly and
    # never click a button that is not there: a missing pause is a failed check, not a crash.
    paused = p.wait("!!document.getElementById('reject')", 75)
    check(f"{label} direct plan pause", paused)
    if paused:
        p.js("document.getElementById('reject').click()")
        check(f"{label} rejected plan still finishes", p.wait("!!document.querySelector('#brief .kpis')", 75))
    check(f"{label} brief has download links", bool(p.js("!!document.querySelector('#brief .actions a')")))
    p.go(u("sample=does-not-exist"))
    ok = p.wait("(document.getElementById('status-line').textContent || '').includes('could not be loaded')", 15)
    check(f"{label} bad sample shows a readable error", ok, p.js("document.getElementById('status-line').textContent"))
    p.drain()
    return p


def main() -> int:
    global PORT, APP, OUT, TOKEN
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--token", default="", help="demo access token; appended as ?k= so the same checks can run against a gated deployment")
    parser.add_argument("--chrome", default=shutil.which("google-chrome") or shutil.which("chromium") or "")
    parser.add_argument("--screenshots", default="", help="copy the four canonical shots into this folder")
    parser.add_argument("--widths", default="phone,laptop", help="comma list of phone,laptop to run")
    args = parser.parse_args()
    global TOKEN
    TOKEN = args.token.strip()
    if not args.chrome:
        print("no Chrome binary found; pass --chrome", file=sys.stderr)
        return 2

    APP = args.base_url.rstrip("/")
    PORT = 9511
    OUT = tempfile.mkdtemp(prefix="ui-smoke-")
    profile = tempfile.mkdtemp(prefix="ui-smoke-profile-")
    chrome = subprocess.Popen(
        [args.chrome, "--headless=new", "--disable-gpu", "--no-sandbox",
         f"--remote-debugging-port={PORT}", f"--user-data-dir={profile}", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(80):
            try:
                http_json(f"http://127.0.0.1:{PORT}/json/version")
                break
            except Exception:
                time.sleep(0.25)
        wanted = {w.strip() for w in args.widths.split(",") if w.strip()}
        for width, height, label in ((390, 844, "phone"), (1280, 800, "laptop")):
            if label in wanted:
                run(width, height, label)
    finally:
        chrome.terminate()

    fails = [row for row in results if not row["ok"]]
    print("\n=== console errors ===")
    print(json.dumps(console_errors, indent=1) if console_errors else "none")
    print(f"\n{len(results) - len(fails)}/{len(results)} checks passed, screenshots in {OUT}")
    if args.screenshots:
        for name in ("phone-brief", "laptop-brief", "phone-clarify", "laptop-plan"):
            source = os.path.join(OUT, f"{name}.png")
            if os.path.exists(source):
                shutil.copy(source, os.path.join(args.screenshots, f"{name}.png"))
        print(f"copied the four canonical screenshots to {args.screenshots}")
    return 0 if not fails and not console_errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
