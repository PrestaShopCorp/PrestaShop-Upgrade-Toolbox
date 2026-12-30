#!/usr/bin/env python3
"""Tests for browser.py — a fake Chrome speaks the DevTools protocol on fds 3 and 4.

The fake is a small Python program launched exactly as Chrome would be (--chrome <path>), so the
pipe wiring, the message framing, the events and the error paths are the real ones.

Run: python3 -I test_browser.py
"""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "scripts", "browser.py")
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import browser  # noqa: E402

FAKE = r'''#!%s -I
import base64, json, os
mode = os.environ.get("FAKE_MODE", "")
if mode == "mute":
    raise SystemExit(0)
inp, out = os.fdopen(3, "rb", buffering=0), os.fdopen(4, "wb", buffering=0)
buf = b""
def send(msg):
    out.write(json.dumps(msg).encode() + b"\0")
while True:
    while b"\0" not in buf:
        chunk = inp.read(65536)
        if not chunk:
            raise SystemExit(0)
        buf += chunk
    raw, _, buf = buf.partition(b"\0")
    msg = json.loads(raw)
    method, sid, res = msg["method"], msg.get("sessionId"), {}
    if os.environ.get("FAKE_LOG"):
        with open(os.environ["FAKE_LOG"], "a") as log:
            log.write(json.dumps({"method": method, "params": msg.get("params")}) + "\n")
    if method == "Target.createTarget":
        res = {"targetId": "t1"}
    elif method == "Target.attachToTarget":
        res = {"sessionId": "s1"}
    elif method == "Page.navigate":
        if mode == "nav-error":
            res = {"errorText": "net::ERR_CONNECTION_REFUSED"}
        else:
            send({"method": "Page.frameStartedLoading", "sessionId": sid, "params": {}})
            send({"msg": "noise"} if False else {"method": "Page.loadEventFired", "sessionId": sid, "params": {}})
    elif method == "Runtime.evaluate":
        expr = msg["params"]["expression"]
        if "responseStatus" in expr:
            res = {"result": {"value": {"status": int(os.environ.get("FAKE_STATUS", "200")),
                                        "not_loaded": int(os.environ.get("FAKE_NOT_LOADED", "0"))}}}
        elif mode == "js-error":
            res = {"result": {}, "exceptionDetails": {"text": "Uncaught", "exception": {"description": "ReferenceError: boom"}}}
        else:
            res = {"result": {"value": {"answer": 42}}}
    elif method == "Page.getLayoutMetrics":
        res = {"cssContentSize": {"width": 1440, "height": 3000}}
    elif method == "Page.captureScreenshot":
        res = {"data": base64.b64encode(b"PNGDATA").decode()}
    send({"id": msg["id"], "result": res})
''' % sys.executable


class Browser(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.fake = os.path.join(self.tmp, "fake-chrome")
        with open(self.fake, "w") as fh:
            fh.write(FAKE)
        os.chmod(self.fake, 0o755)
        self.env = dict(os.environ)

    def tearDown(self):
        shutil.rmtree(self.tmp)
        os.environ.clear()
        os.environ.update(self.env)

    def cli(self, *args):
        proc = subprocess.run([sys.executable, "-I", SCRIPT] + list(args), stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=60)
        return proc.returncode, proc.stdout.decode()

    def test_check_finds_a_browser_that_answers(self):
        code, out = self.cli("check", "--chrome", self.fake)
        self.assertEqual(code, 0, out)
        self.assertIn("STATUS: ready", out)

    def test_shot_writes_the_png_and_prints_the_status(self):
        png = os.path.join(self.tmp, "x.png")
        code, out = self.cli("shot", "--url", "http://shop.test/", "--out", png, "--mobile",
                             "--chrome", self.fake)
        self.assertEqual(code, 0, out)
        self.assertIn("HTTP=200", out)
        with open(png, "rb") as fh:
            self.assertEqual(fh.read(), b"PNGDATA")

    def test_a_missing_browser_is_no_browser(self):
        code, out = self.cli("check", "--chrome", os.path.join(self.tmp, "nope"))
        self.assertEqual(code, 1)
        self.assertIn("STATUS: no-browser", out)

    def test_a_browser_that_never_answers_is_no_browser(self):
        os.environ["FAKE_MODE"] = "mute"
        code, out = self.cli("check", "--chrome", self.fake)
        self.assertEqual(code, 1)
        self.assertIn("STATUS: no-browser", out)

    def test_a_page_that_does_not_load_is_reported_not_rendered(self):
        os.environ["FAKE_MODE"] = "nav-error"
        with browser.Renderer(self.fake) as r:
            res = r.render("http://down.test/", browser.DESKTOP, "1", png=True)
        self.assertEqual(res["status"], 0)
        self.assertIn("ERR_CONNECTION_REFUSED", res["error"])
        self.assertIsNone(res["png"])

    def test_the_status_and_the_value_come_back(self):
        os.environ["FAKE_STATUS"] = "503"
        with browser.Renderer(self.fake) as r:
            res = r.render("http://shop.test/", browser.MOBILE, "facts()", png=True)
        self.assertEqual(res["status"], 503)
        self.assertEqual(res["value"], {"answer": 42})
        self.assertEqual(res["png"], b"PNGDATA")

    def test_images_still_loading_are_counted(self):
        os.environ["FAKE_NOT_LOADED"] = "6"
        try:
            with browser.Renderer(self.fake) as r:
                res = r.render("http://shop.test/", browser.DESKTOP, "facts()", png=True)
        finally:
            del os.environ["FAKE_NOT_LOADED"]
        self.assertEqual(res["status"], 200)
        self.assertEqual(res["images_not_loaded"], 6)

    def test_settle_awaits_the_images_it_scrolls_to(self):
        # The fake cannot load an image: the script itself must wait for them and count them.
        self.assertIn("!i.complete", browser.SETTLE)
        self.assertIn("not_loaded", browser.SETTLE)

    def test_settle_scrolls_at_once_whatever_the_theme_says(self):
        # Under `scroll-behavior: smooth`, a plain scrollTo(0, y) reads the images before it moved.
        self.assertIn("behavior: 'instant'", browser.SETTLE)
        self.assertNotIn("scrollTo(0", browser.SETTLE)

    def test_settle_leaves_out_the_images_outside_the_viewport_sideways(self):
        # A carousel's off-screen images never load by scrolling down: awaited or counted, they
        # would keep the page incomplete on every run.
        self.assertIn("r.right > 0 && r.left < innerWidth", browser.SETTLE)
        for use in ("inView", "inShot"):
            body = browser.SETTLE.split("const %s = " % use, 1)[1].split("};", 1)[0]
            self.assertIn("across(r)", body)

    def test_a_page_script_error_fails_loudly(self):
        os.environ["FAKE_MODE"] = "js-error"
        with browser.Renderer(self.fake) as r:
            with self.assertRaises(browser.BrowserError) as ctx:
                r.render("http://shop.test/", browser.DESKTOP, "boom()")
        self.assertIn("ReferenceError", ctx.exception.reason)

    def test_a_cookie_is_set_for_the_shop_host_only_before_the_page_loads(self):
        log = os.path.join(self.tmp, "calls.log")
        os.environ["FAKE_LOG"] = log
        with browser.Renderer(self.fake, cookie="PrestaShop-abc=123; lang=fr") as r:
            r.render("http://shop.test/fr/", browser.DESKTOP)
        with open(log) as fh:
            calls = [json.loads(l) for l in fh]
        methods = [c["method"] for c in calls]
        cookies = calls[methods.index("Network.setCookies")]["params"]["cookies"]
        self.assertEqual(cookies, [
            {"name": "PrestaShop-abc", "value": "123", "url": "http://shop.test/fr/"},
            {"name": "lang", "value": "fr", "url": "http://shop.test/fr/"}])
        self.assertLess(methods.index("Network.setCookies"), methods.index("Page.navigate"))
        # Never a header: every request of the page, to any host, would carry it.
        self.assertNotIn("Network.setExtraHTTPHeaders", methods)

    def test_without_a_cookie_no_header_is_set(self):
        log = os.path.join(self.tmp, "calls.log")
        os.environ["FAKE_LOG"] = log
        with browser.Renderer(self.fake) as r:
            r.render("http://shop.test/", browser.DESKTOP)
        with open(log) as fh:
            self.assertNotIn("Network.setCookies", fh.read())

    def test_the_cookie_file_is_read_and_checked(self):
        path = os.path.join(self.tmp, "staging.cookie.local.txt")
        with open(path, "w") as fh:
            fh.write("# test customer of the staging\nCookie: PrestaShop-abc=123; lang=fr\n")
        self.assertEqual(browser.read_cookie(path), "PrestaShop-abc=123; lang=fr")
        with open(path, "w") as fh:
            fh.write("# nothing here\n")
        with self.assertRaises(browser.BrowserError) as ctx:
            browser.read_cookie(path)
        self.assertEqual(ctx.exception.status, "bad-args")

    def test_a_probe_command_stands_in_for_the_browser(self):
        probe = os.path.join(self.tmp, "probe")
        with open(probe, "w") as fh:
            fh.write("#!%s -I\nimport json, sys\nprint(json.dumps({'status': 200, 'value': "
                     "sys.argv[1:5], 'png': %r}))\n" % (sys.executable,
                                                        base64.b64encode(b"P").decode()))
        os.chmod(probe, 0o755)
        with browser.Renderer(probe_cmd=probe) as r:
            res = r.render("http://shop.test/", browser.MOBILE, "x", png=True)
        self.assertEqual(res["value"], ["http://shop.test/", "375", "812", "mobile"])
        self.assertEqual(res["png"], b"P")

    def test_unknown_command_is_bad_args(self):
        code, out = self.cli("render")
        self.assertIn("STATUS: bad-args", out)


if __name__ == "__main__":
    unittest.main()
