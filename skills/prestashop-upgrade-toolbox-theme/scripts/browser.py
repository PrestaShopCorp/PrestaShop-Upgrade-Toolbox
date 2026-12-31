#!/usr/bin/env python3
"""Render a page in a local headless Chrome and read it back — the eyes of the theme skill.

The capture of the old storefront, the render of each HTML template, the measures of the polish
loops and the computed checks of the gate all need a real browser: a layout, a cascade, fonts and
lazy images exist only once a page is rendered. This module drives the Chrome (or Chromium) of the
operator's machine through the DevTools protocol over a PIPE (--remote-debugging-pipe): no port is
opened, no WebSocket library is needed, nothing leaves the machine. Python standard library only.

The other scripts import it (Renderer); run alone, it checks that a browser is there, or takes one
screenshot.

🔴 A page that did not answer 200 is reported, never rendered as if it were the page: an error
   page, a maintenance page or a login wall makes a perfect screenshot of the wrong thing. Every
   render returns the HTTP status of the document (0 for a file:// page, which has none).

Usage:
  browser.py check [--chrome <path>]
  browser.py shot  --url <url> --out <file.png> [--width <px>] [--height <px>] [--mobile]
                   [--chrome <path>]

  --chrome  the browser binary. Default: $CHROME, then Google Chrome or Chromium on the PATH
            (Linux), then their application bundles wherever macOS has them installed.
  --width / --height  the viewport, 1440 x 900 by default; --mobile sets 375 x 812 and touch.

STATUS values:
  bad-args    — missing or unknown argument
  no-browser  — no Chrome or Chromium found, or it did not start (the path tried is printed)
  failed      — the page could not be loaded or read (reason printed)
  ready       — check: the browser starts and renders a page
  shot        — shot: the screenshot was written (its HTTP status printed)
"""
import base64
import fcntl
import json
import os
import select
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

DESKTOP = (1440, 900, False)
MOBILE = (375, 812, True)
CANDIDATES = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")
# macOS: the application bundles, by identifier.
BUNDLES = (("com.google.Chrome", "Google Chrome"), ("org.chromium.Chromium", "Chromium"))
# Scroll the page down and back, so lazy images and blocks load before anything is read. Scrolling
# only STARTS a lazy image: at each step the images in view are awaited (STEP_WAIT_MS each step,
# SETTLE_WAIT_MS in all), and the rendered images still loading at the end are counted, so that a
# page shot with empty image blocks is reported instead of passing for complete. The scroll is
# instant whatever the theme says: under `scroll-behavior: smooth` the page has not moved yet when
# its images are read. An image outside the viewport sideways (a carousel) never loads by scrolling
# down and is not in the shot: it is neither awaited nor counted.
# The budget is global on purpose: SETTLE_WAIT_MS bounds the whole page, STEP_WAIT_MS one step. A
# slow image early on can use up the budget, and the later steps are then not awaited — the
# not_loaded count reports what is still loading at the end, so a page cut short is never read as
# complete; a per-step budget alone would let a long page take minutes.
STEP_WAIT_MS, SETTLE_WAIT_MS = 3000, 15000
SETTLE = """(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const end = Date.now() + %d;
  const h = Math.min(document.documentElement.scrollHeight, 24000);
  const rendered = i => i.getClientRects().length > 0 && (i.currentSrc || i.src);
  const pending = i => rendered(i) && !i.complete;
  const loading = top => [...document.images].filter(i => pending(i) && top(i));
  const anyLoading = top => [...document.images].some(i => pending(i) && top(i));
  const go = y => window.scrollTo({top: y, left: 0, behavior: 'instant'});
  const across = r => r.right > 0 && r.left < innerWidth;
  const inView = i => { const r = i.getBoundingClientRect();
    return across(r) && r.bottom > 0 && r.top < innerHeight; };
  const inShot = i => { const r = i.getBoundingClientRect(); return across(r) && r.top + scrollY < h; };
  const settle = async () => { const stop = Math.min(end, Date.now() + %d);
    while (Date.now() < stop && anyLoading(inView)) { await sleep(100); } };
  for (let y = 0; y < h; y += 700) { go(y); await sleep(60); await settle(); }
  go(0);
  await settle();
  if (document.fonts && document.fonts.ready) { await document.fonts.ready; }
  await sleep(400);
  const nav = performance.getEntriesByType('navigation')[0];
  return {status: nav && nav.responseStatus ? nav.responseStatus : 0,
          not_loaded: loading(inShot).length};
})()""" % (SETTLE_WAIT_MS, STEP_WAIT_MS)
MAX_SHOT_HEIGHT = 16000


class BrowserError(Exception):
    def __init__(self, status, reason):
        super().__init__(reason)
        self.status, self.reason = status, reason


def mac_bundles():
    """macOS: the application bundles, resolved by LaunchServices wherever they are installed."""
    if sys.platform != "darwin":
        return []
    found = []
    for bundle_id, binary in BUNDLES:
        try:
            out = subprocess.run(["osascript", "-e", 'POSIX path of (path to application id "%s")'
                                  % bundle_id], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 timeout=10).stdout.decode("utf-8", "replace").strip()
        except (OSError, subprocess.TimeoutExpired):
            continue
        if out.rstrip("/").endswith(".app"):
            found.append(os.path.join(out, "Contents", "MacOS", binary))
    return found


def find_chrome(explicit=""):
    for cand in [explicit, os.environ.get("CHROME", "")] + list(CANDIDATES) + mac_bundles():
        if not cand:
            continue
        path = cand if os.path.isabs(cand) else shutil.which(cand)
        if path and os.path.isfile(path) and os.access(path, os.X_OK):
            return path
        if cand == explicit:
            raise BrowserError("no-browser", "%s is not an executable browser" % explicit)
    raise BrowserError("no-browser", "no Chrome or Chromium found — give --chrome <path> or set "
                       "$CHROME")


class Chrome:
    """One headless browser, spoken to over fds 3 (commands) and 4 (replies), \\0-terminated JSON."""

    def __init__(self, path, timeout=60):
        self.path, self.timeout = path, timeout
        self.proc = None
        self.next_id = 0
        self.buffer = b""
        self.events = []

    def __enter__(self):
        self.profile = tempfile.mkdtemp(prefix="theme-chrome-")
        cmd_r, self.cmd_w = os.pipe()
        self.res_r, res_w = os.pipe()

        def wire():
            # Move both ends out of the way first, so placing one on 3 cannot clobber the other.
            a = fcntl.fcntl(cmd_r, fcntl.F_DUPFD, 10)
            b = fcntl.fcntl(res_w, fcntl.F_DUPFD, 10)
            os.dup2(a, 3)
            os.dup2(b, 4)

        args = [self.path, "--headless=new", "--remote-debugging-pipe", "--no-first-run",
                "--no-default-browser-check", "--disable-gpu", "--hide-scrollbars",
                "--mute-audio", "--disable-extensions", "--user-data-dir=" + self.profile,
                "about:blank"]
        try:
            self.proc = subprocess.Popen(args, stdin=subprocess.DEVNULL,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         preexec_fn=wire, pass_fds=(3, 4))
        except OSError as exc:
            raise BrowserError("no-browser", "%s did not start: %s" % (self.path, exc))
        finally:
            os.close(cmd_r)
            os.close(res_w)
        try:
            self.send("Target.getTargets")
        except BrowserError as exc:
            self.__exit__(None, None, None)
            raise BrowserError("no-browser", "%s started but does not answer the DevTools "
                               "protocol (%s)" % (self.path, exc.reason))
        return self

    def __exit__(self, *exc):
        for fd in ("cmd_w", "res_r"):
            try:
                os.close(getattr(self, fd))
            except (OSError, AttributeError):
                pass
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        shutil.rmtree(getattr(self, "profile", ""), ignore_errors=True)
        return False

    def _read_message(self, deadline):
        while b"\0" not in self.buffer:
            left = deadline - time.time()
            if left <= 0:
                raise BrowserError("failed", "the browser did not answer within %ds" % self.timeout)
            ready, _, _ = select.select([self.res_r], [], [], left)
            if not ready:
                continue
            chunk = os.read(self.res_r, 1 << 20)
            if not chunk:
                raise BrowserError("failed", "the browser closed its pipe")
            self.buffer += chunk
        raw, _, self.buffer = self.buffer.partition(b"\0")
        return json.loads(raw.decode("utf-8"))

    def send(self, method, params=None, session=None):
        self.next_id += 1
        msg = {"id": self.next_id, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        data = json.dumps(msg).encode("utf-8") + b"\0"
        try:
            while data:
                data = data[os.write(self.cmd_w, data):]
        except OSError as exc:
            raise BrowserError("failed", "cannot write to the browser: %s" % exc)
        deadline = time.time() + self.timeout
        while True:
            msg = self._read_message(deadline)
            if msg.get("id") == self.next_id:
                if "error" in msg:
                    raise BrowserError("failed", "%s: %s" % (method, msg["error"].get("message")))
                return msg.get("result", {})
            if "method" in msg:
                self.events.append(msg)

    def wait_event(self, name, session):
        deadline = time.time() + self.timeout
        while True:
            for i, ev in enumerate(self.events):
                if ev.get("method") == name and ev.get("sessionId") == session:
                    del self.events[i]
                    return ev
            self.events.append(self._read_message(deadline))

    def evaluate(self, session, expression):
        res = self.send("Runtime.evaluate", {"expression": expression, "returnByValue": True,
                                             "awaitPromise": True}, session)
        if "exceptionDetails" in res:
            detail = res["exceptionDetails"]
            text = (detail.get("exception") or {}).get("description") or detail.get("text")
            raise BrowserError("failed", "page script failed: %s" % text)
        return res.get("result", {}).get("value")

    def render(self, url, viewport=DESKTOP, expression=None, png=False, cookie=""):
        """{status, images_not_loaded, value, png[, error]}: the document's HTTP status, the number
        of rendered images still loading once the page was scrolled and awaited, the expression's
        value, a full page PNG; `error` when the page did not load at all (status 0, nothing else
        read)."""
        width, height, mobile = viewport
        target = self.send("Target.createTarget", {"url": "about:blank"})["targetId"]
        session = self.send("Target.attachToTarget", {"targetId": target,
                                                      "flatten": True})["sessionId"]
        try:
            self.send("Emulation.setDeviceMetricsOverride", {
                "width": width, "height": height, "deviceScaleFactor": 1, "mobile": mobile},
                session)
            if mobile:
                self.send("Emulation.setTouchEmulationEnabled", {"enabled": True}, session)
            self.send("Page.enable", {}, session)
            if cookie and url.startswith(("http://", "https://")):
                # A logged-in customer's session: pages a visitor does not see (prices, the
                # add-to-cart button of a shop for professionals). Set in the browser's cookie jar
                # for the page's own host only — never as a header, which every request of the
                # page would carry to fonts, CDNs and trackers on other hosts.
                self.send("Network.enable", {}, session)
                self.send("Network.setCookies", {"cookies": cookie_list(cookie, url)}, session)
            nav = self.send("Page.navigate", {"url": url}, session)
            if nav.get("errorText"):
                # An error page with no body (a bare 404, a refused connection): reported as a
                # page that did not load, for the caller to judge — never rendered as the page.
                return {"status": 0, "error": nav["errorText"], "value": None, "png": None}
            self.wait_event("Page.loadEventFired", session)
            settled = self.evaluate(session, SETTLE) or {}
            out = {"status": settled.get("status") or 0,
                   "images_not_loaded": settled.get("not_loaded") or 0, "value": None, "png": None}
            if expression:
                out["value"] = self.evaluate(session, expression)
            if png:
                size = self.send("Page.getLayoutMetrics", {}, session).get("cssContentSize", {})
                clip = {"x": 0, "y": 0, "scale": 1, "width": max(int(size.get("width", width)), 1),
                        "height": max(min(int(size.get("height", height)), MAX_SHOT_HEIGHT), 1)}
                shot = self.send("Page.captureScreenshot", {
                    "format": "png", "captureBeyondViewport": True, "clip": clip}, session)
                out["png"] = base64.b64decode(shot["data"])
            return out
        finally:
            try:
                self.send("Target.closeTarget", {"targetId": target})
            except BrowserError:
                pass


class Renderer:
    """What the other scripts use: the local browser, or a --probe-cmd standing in for it.

    A probe command receives <url> <width> <height> <mobile|desktop> <expression file or -> <png 0|1>
    (and the session cookie, if any, in $MT_COOKIE)
    and prints {"status": …, "value": …, "png": <base64 or null>[, "images_not_loaded": n][, "error": …]}. It makes every check that
    needs a browser testable without one, and lets an operator plug another renderer in.
    """

    def __init__(self, chrome="", probe_cmd="", cookie=""):
        self.chrome_path, self.probe_cmd, self.cookie = chrome, probe_cmd, cookie
        self.chrome = None

    def __enter__(self):
        if not self.probe_cmd:
            self.chrome = Chrome(find_chrome(self.chrome_path)).__enter__()
        return self

    def __exit__(self, *exc):
        if self.chrome:
            self.chrome.__exit__(*exc)
        return False

    def render(self, url, viewport=DESKTOP, expression=None, png=False):
        if self.chrome:
            return self.chrome.render(url, viewport, expression, png, self.cookie)
        width, height, mobile = viewport
        fd, script = tempfile.mkstemp(suffix=".js")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(expression or "")
        try:
            out = subprocess.run(shlex.split(self.probe_cmd) + [
                url, str(width), str(height), "mobile" if mobile else "desktop",
                script if expression else "-", "1" if png else "0"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                env=dict(os.environ, MT_COOKIE=self.cookie)).stdout
        except OSError as exc:
            raise BrowserError("failed", "probe command failed: %s" % exc)
        finally:
            os.remove(script)
        try:
            data = json.loads(out.decode("utf-8"))
        except ValueError:
            raise BrowserError("failed", "probe command printed no JSON for %s" % url)
        data["png"] = base64.b64decode(data["png"]) if data.get("png") else None
        return data


def cookie_list(cookie, url):
    """'a=1; b=2' → the DevTools cookies, bound to the URL's host (and only it)."""
    out = []
    for pair in cookie.split(";"):
        name, sep, value = pair.strip().partition("=")
        if sep and name:
            out.append({"name": name, "value": value, "url": url})
    return out


def read_cookie(path):
    """The Cookie header value held in a local file: its first line that is not a comment."""
    try:
        with open(path, encoding="utf-8") as fh:
            lines = [l.strip() for l in fh if l.strip() and not l.lstrip().startswith("#")]
    except OSError as exc:
        raise BrowserError("bad-args", "cannot read the cookie file %s: %s" % (path, exc))
    value = lines[0] if lines else ""
    if value.lower().startswith("cookie:"):
        value = value[7:].strip()
    if "=" not in value:
        raise BrowserError("bad-args", "%s holds no cookie (name=value; …)" % path)
    return value


def parse(argv, flags=(), options=()):
    opts, i = {}, 0
    while i < len(argv):
        if argv[i] in flags:
            opts[argv[i]] = True
            i += 1
        elif argv[i] in options and i + 1 < len(argv):
            opts[argv[i]] = argv[i + 1]
            i += 2
        else:
            raise BrowserError("bad-args", "unexpected argument %s" % argv[i])
    return opts


def main(argv):
    if not argv or argv[0] not in ("check", "shot"):
        raise BrowserError("bad-args", "give a command: check or shot")
    if argv[0] == "check":
        opts = parse(argv[1:], options=("--chrome",))
        path = find_chrome(opts.get("--chrome", ""))
        with Chrome(path) as chrome:
            chrome.render("data:text/html,<h1>ok</h1>")
        print("CHROME=%s" % path)
        return "ready"
    opts = parse(argv[1:], flags=("--mobile",),
                 options=("--url", "--out", "--width", "--height", "--chrome"))
    if not opts.get("--url") or not opts.get("--out"):
        raise BrowserError("bad-args", "shot needs --url and --out")
    width, height, mobile = MOBILE if opts.get("--mobile") else DESKTOP
    try:
        width = int(opts.get("--width", width))
        height = int(opts.get("--height", height))
    except ValueError:
        raise BrowserError("bad-args", "--width and --height are numbers of pixels")
    with Renderer(opts.get("--chrome", "")) as renderer:
        out = renderer.render(opts["--url"], (width, height, mobile), png=True)
    with open(opts["--out"], "wb") as fh:
        fh.write(out["png"])
    print("HTTP=%s OUT=%s" % (out["status"], opts["--out"]))
    return "shot"


if __name__ == "__main__":
    try:
        status = main(sys.argv[1:])
    except BrowserError as err:
        print("STATUS: %s (%s)" % (err.status, err.reason))
        sys.exit(1)
    print("STATUS: %s" % status)
    sys.exit(0)
