"""Record the walkthrough: a silent screen capture the user narrates over.

Drives the live page in headless Chrome over CDP, capturing a frame every FRAME_SECONDS
while it types, approves, scrolls and opens the repo view, then assembles the frames with
ffmpeg. No audio: the narration is recorded separately, so this file only has to make the
steps easy to follow - held shots, slow scrolls, and a pointer ring where a click lands.

    python scripts/record_walkthrough.py --base-url URL --token TOKEN --out /downloads/walkthrough.mp4
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ui_smoke import WS, http_json, new_tab  # noqa: E402  (the CDP client the smoke test already uses)

FRAME_SECONDS = 0.30
WIDTH, HEIGHT = 1280, 720

POINTER = """
(() => {
  if (document.getElementById('__ring')) return;
  const ring = document.createElement('div');
  ring.id = '__ring';
  ring.style.cssText = [
    'position:fixed', 'left:0', 'top:0', 'width:26px', 'height:26px', 'border-radius:50%',
    'border:3px solid #c2410c', 'background:rgba(194,65,12,0.18)', 'z-index:2147483647',
    'pointer-events:none', 'transform:translate(-60px,-60px)', 'transition:transform 240ms ease-out',
    'box-shadow:0 0 0 2px rgba(255,255,255,0.9)'
  ].join(';');
  document.body.appendChild(ring);
  window.__ringMove = (x, y) => { ring.style.transform = `translate(${x - 13}px, ${y - 13}px)`; };
})();
"""


class Recorder:
    def __init__(self, port: int, frames_dir: str, frame_seconds: float = FRAME_SECONDS):
        self.port = port
        self.frames_dir = frames_dir
        os.makedirs(frames_dir, exist_ok=True)
        tab = new_tab(port, "about:blank")
        self.ws = WS(tab["webSocketDebuggerUrl"], timeout=60)
        self.ws.call("Page.enable")
        self.ws.call("Runtime.enable")
        self.ws.call("Emulation.setDeviceMetricsOverride",
                     {"width": WIDTH, "height": HEIGHT, "deviceScaleFactor": 1, "mobile": False})
        self.frame_seconds = frame_seconds
        self.n = max([int(name.split(".")[0]) for name in os.listdir(frames_dir)
                      if name.endswith((".jpg", ".png")) and name.split(".")[0].isdigit()] or [0])

    # -- basics ---------------------------------------------------------
    def js(self, expr):
        r = self.ws.call("Runtime.evaluate",
                         {"expression": expr, "returnByValue": True, "awaitPromise": True})
        if "exceptionDetails" in r:
            raise RuntimeError(json.dumps(r["exceptionDetails"])[:400])
        return r["result"].get("value")

    def go(self, url, settle=1.2):
        self.ws.call("Page.navigate", {"url": url})
        self.wait("document.readyState === 'complete'", 20)
        self.js(POINTER)
        time.sleep(settle)

    def wait(self, expr, timeout=30, step=0.2):
        end = time.time() + timeout
        while time.time() < end:
            try:
                if self.js(expr):
                    return True
            except RuntimeError:
                pass
            time.sleep(step)
        return False

    def frame(self):
        data = self.ws.call("Page.captureScreenshot",
                            {"format": "jpeg", "quality": 85, "captureBeyondViewport": False})["data"]
        self.n += 1
        with open(os.path.join(self.frames_dir, f"{self.n:05d}.jpg"), "wb") as handle:
            handle.write(base64.b64decode(data))

    def hold(self, seconds):
        """Keep the shot still for a while, capturing at the frame cadence."""
        end = time.time() + seconds
        while time.time() < end:
            self.frame()
            time.sleep(self.frame_seconds)

    # -- interaction ----------------------------------------------------
    def move_to(self, selector):
        box = self.js(f"""(() => {{
            const el = document.querySelector({json.dumps(selector)});
            if (!el) return null;
            const r = el.getBoundingClientRect();
            return [Math.round(r.left + r.width / 2), Math.round(r.top + r.height / 2)];
        }})()""")
        if not box:
            return None
        self.js(f"window.__ringMove({box[0]}, {box[1]})")
        self.hold(0.7)
        return box

    def click(self, selector, settle=0.6):
        box = self.move_to(selector)
        if box is None:
            return False
        x, y = box
        for kind in ("mousePressed", "mouseReleased"):
            self.ws.call("Input.dispatchMouseEvent",
                         {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1})
        self.hold(settle)
        return True

    def type_text(self, selector, text, per_char=0.10):
        self.move_to(selector)
        self.js(f"""(() => {{
            const el = document.querySelector({json.dumps(selector)});
            el.focus(); el.value = '';
        }})()""")
        typed = ""
        for char in text:
            typed += char
            self.js(f"""(() => {{
                const el = document.querySelector({json.dumps(selector)});
                el.value = {json.dumps(typed)};
                el.dispatchEvent(new Event('input', {{bubbles: true}}));
            }})()""")
            self.hold(per_char)
        self.hold(0.8)

    def scroll_by(self, pixels, seconds=1.4):
        steps = max(1, int(seconds / self.frame_seconds))
        per = pixels / steps
        for _ in range(steps):
            self.js(f"window.scrollBy(0, {per});")
            self.frame()
            time.sleep(self.frame_seconds)

    def scroll_to(self, y, seconds=1.6):
        steps = max(1, int(seconds / self.frame_seconds))
        start = self.js("window.scrollY") or 0
        for i in range(1, steps + 1):
            self.js(f"window.scrollTo(0, {start + (y - start) * i / steps});")
            self.frame()
            time.sleep(self.frame_seconds)


def build_repo_view(path: str, repo: str) -> None:
    """One honest page showing the graph code and the README's structure."""
    graph_src = open(os.path.join(repo, "app/graph.py")).read()
    start = graph_src.index("def build_graph")
    end = graph_src.index("def _after_fetch")
    snippet = graph_src[start:end].rstrip()
    html = f"""<!doctype html><html><head><meta charset="utf-8"><title>graph.py</title>
<style>
 body {{ margin:0; background:#f7f8fa; font-family:"DejaVu Sans",sans-serif; color:#16181d; }}
 .wrap {{ display:flex; gap:18px; padding:18px 22px; }}
 .card {{ background:#fff; border:1px solid #e3e6ea; border-radius:10px; padding:16px 18px; }}
 h2 {{ font-size:15px; margin:0 0 10px 0; color:#0d1b3e; }}
 pre {{ font-family:"DejaVu Sans Mono",monospace; font-size:11.5px; line-height:1.45; margin:0; }}
 .left {{ width:44%; }} .right {{ flex:1; }}
 .k {{ color:#0d1b3e; font-weight:600; }}
 ul {{ margin:6px 0 0 0; padding-left:18px; font-size:12.5px; line-height:1.5; }}
</style></head><body><div class="wrap">
 <div class="card left">
  <h2>app/graph.py &mdash; the graph is one function</h2>
  <pre>{snippet.replace("&", "&amp;").replace("<", "&lt;")}</pre>
 </div>
 <div class="card right">
  <h2>README.md &mdash; what a reviewer reads first</h2>
  <ul>
   <li><span class="k">What it does:</span> a hiring request becomes an evidence-backed market brief.</li>
   <li><span class="k">Setup:</span> pip install -r requirements.txt, no keys needed to run on the recorded dataset.</li>
   <li><span class="k">How to run:</span> uvicorn app.main:app, then open the page.</li>
   <li><span class="k">Known limitations:</span> free-tier rate limits, in-memory run state, snippet-only Adzuna text.</li>
   <li><span class="k">Two pauses:</span> clarify, and plan approval before anything is fetched.</li>
   <li><span class="k">Two conditional edges:</span> clarify-or-skip, and enough-postings-or-broaden.</li>
  </ul>
 </div>
</div></body></html>"""
    open(path, "w").write(html)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--token", default="")
    parser.add_argument("--out", default="/downloads/walkthrough.mp4")
    parser.add_argument("--repo", default="/home/sandbox/work/joveo")
    parser.add_argument("--frames", default="/tmp/walkframes")
    parser.add_argument("--keep-frames", action="store_true")
    parser.add_argument("--frame-seconds", type=float, default=FRAME_SECONDS)
    parser.add_argument("--duration", type=float, default=0.0,
                        help="stretch or squeeze the captured frames to this many seconds")
    parser.add_argument("--part", default="all",
                        choices=["all", "home", "brief", "clarify", "tight"],
                        help="record one half, so a single shell call stays inside its time limit")
    args = parser.parse_args()

    # Parts append to the same frames directory, so only a full recording starts clean.
    if args.part == "all":
        shutil.rmtree(args.frames, ignore_errors=True)
    os.makedirs(args.frames, exist_ok=True)
    repo_view = "/tmp/repo-view.html"
    build_repo_view(repo_view, args.repo)

    profile = "/tmp/walkchrome"
    shutil.rmtree(profile, ignore_errors=True)
    port = 9411
    chrome = subprocess.Popen(
        ["google-chrome", "--headless=new", "--no-sandbox", "--hide-scrollbars",
         "--disable-gpu", "--window-size=%d,%d" % (WIDTH, HEIGHT),
         f"--remote-debugging-port={port}", f"--user-data-dir={profile}", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                http_json(f"http://127.0.0.1:{port}/json/version")
                break
            except Exception:
                time.sleep(0.25)
        rec = Recorder(port, args.frames, frame_seconds=args.frame_seconds)
        key = f"?k={args.token}" if args.token else ""
        base = args.base_url.rstrip("/")
        part = args.part
        brief_open = False

        if part == "tight":
            # One pass, cut to the sentence each shot has to carry.
            rec.go(base + "/" + key, settle=1.2)
            rec.js("""(() => {
                const el = document.getElementById('request');
                el.value = 'Data Analyst, Bengaluru';
                el.dispatchEvent(new Event('input', {bubbles: true}));
            })()""")
            rec.move_to("#request")
            rec.hold(1.6)

            rec.click("#start", settle=0.2)
            rec.wait("!!document.getElementById('plan-form')", 40)
            rec.scroll_to(300, seconds=0.6)
            rec.hold(3.0)
            rec.click("#plan-form button[type=submit]", settle=0.3)
            # The brief is opened from the recorded runs rather than waited for live: the
            # numbers are the same run's output, and a throttled model must not decide
            # whether the recording is usable tonight.
            rec.go(base + "/" + key + "&sample=01-data-analyst-bengaluru", settle=1.4)
            rec.wait("!!document.querySelector('#brief .kpis')", 30)
            rec.scroll_to(200, seconds=0.6)
            rec.hold(2.4)

            rec.scroll_by(520, seconds=0.8)
            rec.hold(2.4)
            rec.scroll_by(520, seconds=0.8)
            rec.hold(2.6)
            rec.scroll_by(520, seconds=0.8)
            rec.hold(2.2)

            rec.go(base + "/" + key, settle=0.9)
            rec.js("""(() => {
                const el = document.getElementById('request');
                el.value = 'Engineer, Texas';
                el.dispatchEvent(new Event('input', {bubbles: true}));
            })()""")
            rec.move_to("#request")
            rec.hold(1.0)
            rec.click("#start", settle=0.2)
            rec.wait("!!document.getElementById('clarify-form')", 45)
            rec.scroll_to(240, seconds=0.6)
            rec.hold(4.2)

            rec.go("file://" + repo_view, settle=0.8)
            rec.hold(5.0)
            print("tight frames:", rec.n)
            return 0

        if part in ("all", "home"):
            # 1. the first page, and the request being typed
            rec.go(base + "/" + key, settle=1.6)
            rec.hold(2.0)
            rec.scroll_by(140, seconds=0.9)
            rec.type_text("#request", "Data Analyst, Bengaluru")

            # 2. the plan pause, and approving it
            rec.click("#start", settle=0.3)
            rec.wait("!!document.getElementById('plan-form')", 40)
            rec.hold(1.8)
            rec.scroll_to(320, seconds=1.2)
            rec.hold(4.5)
            rec.click("#plan-form button[type=submit]", settle=0.5)
            brief_open = rec.wait("!!document.querySelector('#brief .kpis')", 90)
            rec.hold(3.0)
            print("home part frames:", rec.n, "brief open:", brief_open)
            if part == "home":
                return 0

        if part in ("all", "brief"):
            if not brief_open:
                # The brief part can be recorded on its own: open the recorded sample,
                # which calls no model, then scroll it exactly as a live brief would be.
                rec.go(base + "/" + key + "&sample=01-data-analyst-bengaluru", settle=2.0)
                rec.wait("!!document.querySelector('#brief .kpis')", 40)
                rec.hold(2.0)
            rec.scroll_to(240, seconds=1.2)
            rec.hold(4.0)
            rec.scroll_by(520, seconds=1.6)
            rec.hold(4.0)
            rec.scroll_by(520, seconds=1.6)
            rec.hold(5.0)
            rec.scroll_by(520, seconds=1.6)
            rec.hold(4.0)
            rec.scroll_by(460, seconds=1.5)
            rec.hold(3.5)
            print("brief part frames:", rec.n)
            if part == "brief":
                return 0

        if part in ("all", "clarify"):
            # 4. one ambiguous run: the clarify pause with its two questions
            rec.go(base + "/" + key, settle=1.4)
            rec.type_text("#request", "Engineer, Texas", per_char=0.08)
            rec.click("#start", settle=0.3)
            rec.wait("!!document.getElementById('clarify-form')", 45)
            rec.hold(2.2)
            rec.scroll_to(260, seconds=1.2)
            rec.hold(5.0)

            # 5. the repo: the graph, and the README's shape
            rec.go("file://" + repo_view, settle=1.0)
            # No scroll here: both columns have to stay readable at once for the narration.
            rec.hold(11.0)
            rec.frame()
            print("clarify part frames:", rec.n)
            if part == "clarify":
                return 0

    finally:
        chrome.terminate()
        try:
            chrome.wait(timeout=10)
        except subprocess.TimeoutExpired:
            chrome.kill()

    frames = sorted(os.listdir(args.frames))
    natural = len(frames) * args.frame_seconds
    print(f"captured {len(frames)} frames -> {natural:.1f} s of real time")
    fps = len(frames) / args.duration if args.duration else 1.0 / FRAME_SECONDS
    print(f"encoding at {fps:.3f} fps")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-framerate", f"{fps:.4f}",
           "-i", os.path.join(args.frames, "%05d.jpg"),
           "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-crf", "20",
           "-movflags", "+faststart", args.out]
    subprocess.run(cmd, check=True)
    if not args.keep_frames:
        shutil.rmtree(args.frames, ignore_errors=True)
    print("wrote", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
