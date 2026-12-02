#!/usr/bin/env python3
"""Tests for served_fingerprint — a local HTTP server stands in for production and for the copy.

The cases that matter are the RED ones:

* `test_copy_without_banner_and_tag_is_a_difference` — the defect this control exists for: the
  copy serves no consent banner module and no analytics id, production does. The two captures,
  compared with state_diff.py, must stop on it until someone explains it in writing.
* `test_page_not_200_is_incomplete` — a page that did not answer is not "nothing served".
* `test_capture_is_never_overwritten` — the capture taken at the freeze is a record.
* `test_shop_cookie_is_normalised` — two installs hash their cookie name differently; without
  normalisation every comparison would show a difference nobody can explain.

Run: python3 test_served_fingerprint.py
"""
import http.server
import io
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import served_fingerprint as sf  # noqa: E402

STATE_DIFF = os.path.join(HERE, "..", "..", "prestashop-upgrade-toolbox-integrity", "scripts",
                          "state_diff.py")

PROD_HOME = """<html><head>
<link rel="alternate" type="application/rss+xml" href="https://shop.test/modules/feeder/rss.php?id=1">
<meta property="og:title" content="Shop"><meta name="google-site-verification" content="x">
<script src="https://www.googletagmanager.com/gtag/js?id=G-ABC123XYZ"></script>
<link href="/modules/cookiebanner/views/css/banner.css" rel="stylesheet">
</head><body><script src="/modules/ps_searchbar/search.js"></script>
<form action="/fr/recherche?x=1"></form><img src="//cdn.partner.test/badge.png"></body></html>"""
COPY_HOME = """<html><head>
<link rel="alternate" type="application/rss+xml" href="/modules/feeder/rss.php">
<meta property="og:title" content="Shop"><meta name="google-site-verification" content="x">
</head><body><script src="/modules/ps_searchbar/search.js"></script>
<form action="/fr/recherche"></form><img src="//cdn.partner.test/badge.png"></body></html>"""


def serve(pages, cookie, hosts=None):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if hosts is not None:
                hosts.append(self.headers.get("Host"))
            if FORCE_HTTPS and self.headers.get("X-Forwarded-Proto") != "https":
                self.send_response(301)
                self.send_header("Location", "https://shop.invalid" + self.path)
                self.end_headers()
                return
            if self.path in REDIRECTS:
                self.send_response(301)
                self.send_header("Location", REDIRECTS[self.path])
                self.end_headers()
                return
            body = pages.get(self.path)
            if body is None:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Set-Cookie", "%s=abc; path=/" % cookie)
            self.send_header("Set-Cookie", "PHPSESSID=1; path=/")
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, "http://127.0.0.1:%d" % server.server_address[1]


REDIRECTS = {"/fr/moved": "https://shop.invalid/fr/"}
FORCE_HTTPS = False


def run(argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = sf.main(argv)
    return code, buf.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.servers = []
        self.pages = os.path.join(self.tmp, "pages.txt")
        with open(self.pages, "w") as fh:
            fh.write("# one per type\n/fr/\n")

    def tearDown(self):
        for s in self.servers:
            s.shutdown()
            s.server_close()
        shutil.rmtree(self.tmp)

    def site(self, pages, cookie="PrestaShop-0123456789abcdef0123456789abcdef", hosts=None):
        server, base = serve(pages, cookie, hosts)
        self.servers.append(server)
        return base

    def read(self, out, kind):
        with open(os.path.join(out, kind + ".set")) as fh:
            entries = fh.read().split("\n")
        self.assertIn(sf.CAPTURED, entries)
        return [e for e in entries if e and e != sf.CAPTURED]


class TestCapture(Base):
    def test_everything_served_is_recorded(self):
        out = os.path.join(self.tmp, "prod")
        code, text = run(["--base", self.site({"/fr/": PROD_HOME}), "--pages", self.pages,
                          "--out", out])
        self.assertEqual(code, 0, text)
        self.assertIn("STATUS: captured", text)
        self.assertEqual(self.read(out, "module"), ["cookiebanner", "feeder", "ps_searchbar"])
        self.assertEqual(self.read(out, "domain"),
                         ["cdn.partner.test", "shop.test", "www.googletagmanager.com"])
        self.assertEqual(self.read(out, "tag"), ["G-ABC123XYZ"])
        self.assertEqual(self.read(out, "feed"), ["/modules/feeder/rss.php"])
        self.assertEqual(self.read(out, "meta"), ["google-site-verification", "og:title"])
        self.assertEqual(self.read(out, "form"), ["/fr/recherche"])
        self.assertEqual(self.read(out, "page"), ["/fr/|200"])

    def test_shop_cookie_is_normalised(self):
        out = os.path.join(self.tmp, "prod")
        run(["--base", self.site({"/fr/": PROD_HOME}), "--pages", self.pages, "--out", out])
        self.assertEqual(self.read(out, "cookie"), ["PHPSESSID", "PrestaShop-*"])

    def test_page_not_200_is_incomplete(self):
        with open(self.pages, "a") as fh:
            fh.write("/fr/gone\n")
        out = os.path.join(self.tmp, "prod")
        code, text = run(["--base", self.site({"/fr/": PROD_HOME}), "--pages", self.pages,
                          "--out", out])
        self.assertEqual(code, 1)
        self.assertIn("NOT-200 /fr/gone (404)", text)
        self.assertIn("STATUS: incomplete", text)
        # Nothing written: a partial capture must never be compared as if it were complete.
        self.assertFalse(os.path.exists(out))

    def test_unreachable_site_is_incomplete(self):
        code, text = run(["--base", "http://127.0.0.1:9", "--pages", self.pages,
                          "--out", os.path.join(self.tmp, "prod")])
        self.assertEqual(code, 1)
        self.assertIn("NOT-200 /fr/ (no answer)", text)
        self.assertIn("STATUS: incomplete", text)

    def test_capture_is_never_overwritten(self):
        out = os.path.join(self.tmp, "prod")
        os.makedirs(out)
        code, text = run(["--base", self.site({"/fr/": PROD_HOME}), "--pages", self.pages,
                          "--out", out])
        self.assertEqual(code, 1)
        self.assertIn("STATUS: bad-args", text)

    def test_empty_page_list_is_refused(self):
        with open(self.pages, "w") as fh:
            fh.write("# nothing\n")
        code, text = run(["--base", "http://127.0.0.1:9", "--pages", self.pages,
                          "--out", os.path.join(self.tmp, "prod")])
        self.assertIn("STATUS: bad-args", text)


class TestThroughATunnel(Base):
    """Reading production from the server or through an SSH tunnel: the Host header is the shop's,
    the base is the local web server, and nothing may leave the tunnel."""

    def test_host_header_is_the_shop_and_domains_are_judged_against_it(self):
        hosts = []
        out = os.path.join(self.tmp, "prod")
        code, text = run(["--base", self.site({"/fr/": PROD_HOME}, hosts=hosts), "--pages",
                          self.pages, "--out", out, "--host", "shop.test"])
        self.assertEqual(code, 0, text)
        self.assertEqual(hosts, ["shop.test"])
        # shop.test is the shop itself once the Host is forced: not a third-party domain
        self.assertEqual(self.read(out, "domain"), ["cdn.partner.test", "www.googletagmanager.com"])

    def test_redirect_is_not_followed_out_of_the_tunnel(self):
        with open(self.pages, "w") as fh:
            fh.write("/fr/moved\n")
        out = os.path.join(self.tmp, "prod")
        code, text = run(["--base", self.site({"/fr/": PROD_HOME}), "--pages", self.pages,
                          "--out", out, "--host", "shop.test"])
        self.assertEqual(code, 1)
        self.assertIn("NOT-200 /fr/moved (301)", text)
        self.assertFalse(os.path.exists(out))

    def test_delay_spaces_the_pages(self):
        with open(self.pages, "a") as fh:
            fh.write("/fr/\n/fr/\n")
        out = os.path.join(self.tmp, "prod")
        import time as _t
        start = _t.monotonic()
        code, text = run(["--base", self.site({"/fr/": PROD_HOME}), "--pages", self.pages,
                          "--out", out, "--delay", "0.3"])
        self.assertEqual(code, 0, text)
        self.assertGreaterEqual(_t.monotonic() - start, 0.6)

    def test_https_shop_answers_behind_a_plain_http_tunnel(self):
        global FORCE_HTTPS
        FORCE_HTTPS = True
        try:
            base = self.site({"/fr/": PROD_HOME})
            code, text = run(["--base", base, "--pages", self.pages, "--out",
                              os.path.join(self.tmp, "a"), "--host", "shop.test"])
            self.assertIn("NOT-200 /fr/ (301)", text)
            code, text = run(["--base", base, "--pages", self.pages, "--out",
                              os.path.join(self.tmp, "b"), "--host", "shop.test",
                              "--forwarded-proto", "https"])
            self.assertEqual(code, 0, text)
        finally:
            FORCE_HTTPS = False

    def test_forwarded_proto_needs_host(self):
        code, text = run(["--base", "http://127.0.0.1:9", "--pages", self.pages,
                          "--out", os.path.join(self.tmp, "prod"), "--forwarded-proto", "https"])
        self.assertIn("STATUS: bad-args", text)

    def test_bad_delay_is_refused(self):
        code, text = run(["--base", "http://127.0.0.1:9", "--pages", self.pages,
                          "--out", os.path.join(self.tmp, "prod"), "--delay", "-1"])
        self.assertIn("STATUS: bad-args", text)

    def test_delay_that_is_not_a_finite_number_is_refused(self):
        for value in ("abc", "nan", "inf"):
            with self.subTest(delay=value):
                code, text = run(["--base", "http://127.0.0.1:9", "--pages", self.pages,
                                  "--out", os.path.join(self.tmp, "prod-" + value), "--delay", value])
                self.assertIn("STATUS: bad-args", text)
                self.assertNotIn("Traceback", text)

    def test_forwarded_proto_other_than_http_or_https_is_refused(self):
        code, text = run(["--base", "http://127.0.0.1:9", "--pages", self.pages,
                          "--out", os.path.join(self.tmp, "prod"), "--host", "www.example.test",
                          "--forwarded-proto", "ftp"])
        self.assertIn("STATUS: bad-args", text)


class TestComparedWithStateDiff(Base):
    def capture_both(self):
        prod, copy = os.path.join(self.tmp, "prod"), os.path.join(self.tmp, "copy")
        run(["--base", self.site({"/fr/": PROD_HOME}), "--pages", self.pages, "--out", prod])
        run(["--base", self.site({"/fr/": COPY_HOME},
                                 cookie="PrestaShop-fedcba9876543210fedcba9876543210"),
             "--pages", self.pages, "--out", copy])
        return prod, copy

    def state_diff(self, *args):
        res = subprocess.run([sys.executable, "-I", STATE_DIFF, "compare"] + list(args),
                             capture_output=True, text=True)
        return res.returncode, res.stdout

    def test_copy_without_banner_and_tag_is_a_difference(self):
        prod, copy = self.capture_both()
        code, out = self.state_diff(prod, copy)
        self.assertEqual(code, 1, out)
        self.assertIn("STATUS: undecided", out)
        for missing in ("cookiebanner", "G-ABC123XYZ", "www.googletagmanager.com"):
            self.assertIn(missing, out)

    def test_every_difference_explained_is_decided(self):
        prod, copy = self.capture_both()
        decisions = os.path.join(self.tmp, "served-differences.tsv")
        with open(decisions, "w") as fh:
            fh.write("module\t-\tcookiebanner\tgap of the copy: banner module off, "
                     "re-enabled 2026-11-14\tthe agency\n"
                     "tag\t-\tG-*\tguardrail of the copy: analytics cut (containment)\tthe agency\n"
                     "domain\t-\twww.googletagmanager.com\tsame guardrail\tthe agency\n"
                     "domain\t-\tshop.test\tfeed link absolute on production\tthe agency\n")
        code, out = self.state_diff(prod, copy, "--decisions", decisions)
        self.assertEqual(code, 0, out)
        self.assertIn("STATUS: decided", out)


if __name__ == "__main__":
    unittest.main(verbosity=1)
