#!/usr/bin/env python3
"""Tests for access_surfaces — no server, no network: the access logs are written by hand.

The cases that matter are the RED ones:

* `test_feed_without_inventory_fails` — the defect this control exists for: a product feed a
  shopping platform downloads every night, called by no page, absent from every list people
  remembered. It must surface, and stop the run until someone owns it.
* `test_module_controller_is_a_surface` — a module front controller polled by a partner, through
  index.php: the code-selecting query values make it its own endpoint.
* `test_cron_line_is_a_surface` — a scheduled job is a surface too.
* `test_unseen_kept_surface_fails` — an inventory line to keep that the logs never showed: the
  window is too short or the caller already stopped.
* `test_incomplete_inventory_fails` — an owner-less line is not an inventory.
* `test_bad_format_fails` — logs in an unexpected format must not read as "nothing called".
* `test_log_with_no_readable_line_is_bad_format` — a log of which not one line is read is a
  format problem, not an empty window.
* `test_vhost_combined_reads_as_its_combined_twin` — Apache's vhost_combined (the Debian/Ubuntu
  default for virtual hosts) is the combined line after a `vhost:port ` prefix.
* `test_vhost_file_next_to_combined_one_is_read` — a folder holding a combined `access.log` and a
  vhost_combined file: the vhost lines stay under the one-in-five tolerance, so a surface called
  only through them must still be listed, not lost behind an `inventoried`.
* `test_ips_are_never_printed` — callers are counted, not listed.
* `test_catch_all_line_does_not_cover_redirects` / `test_answered_once_in_2xx_stays_http` — on a
  shop that redirects unknown paths, the scanner probes are keyed apart, so one `redirect *` line
  covers them and the only other way out, `http /*`, no longer does: a real surface that answered
  2xx even once can never fall into the line written for the probes.
* `test_module_controller_that_only_redirects_stays_http` — a payment validation answers with a
  redirect to the order confirmation: `redirect *` must not drop it with the probes.

Run: python3 test_access_surfaces.py
"""
import gzip
import io
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

import access_surfaces as acs  # noqa: E402


def log(ip, day, target, status=200, ua="Mozilla/5.0"):
    return ('%s - - [%s/Oct/2026:03:00:00 +0200] "GET %s HTTP/1.1" %d 512 "-" "%s"\n'
            % (ip, day, target, status, ua))


LOG = "".join([
    log("192.0.2.10", "01", "/en/books/12-a-book.html"),
    log("192.0.2.11", "02", "/en/books/12-a-book.html"),
    log("192.0.2.10", "01", "/themes/x/assets/app.css"),
    log("198.51.100.7", "01", "/modules/feedexport/feed.xml?lang=en", ua="FeedFetcher"),
    log("198.51.100.7", "08", "/modules/feedexport/feed.xml?lang=fr", ua="FeedFetcher"),
    log("203.0.113.5", "03", "/index.php?fc=module&module=shipbridge&controller=status&id=4"),
    log("203.0.113.5", "04", "/index.php?fc=module&module=shipbridge&controller=status&id=9"),
    log("192.0.2.99", "05", "/wp-login.php", status=404),
    log("192.0.2.99", "06", "/wp-login.php", status=404),
])

FAMILIES = "product\t\\.html$\n"

# A shop that answers unknown paths with a redirect to the home page: every probe is a 302.
REDIRECTING = "".join(log("203.0.113.%d" % h, "%02d" % d, p, status=302, ua="Scanner")
                      for d in range(1, 9) for h in (10, 11)
                      for p in ("/wp-login.php", "/.env", "/admin/login"))


class AccessSurfacesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write(self, name, text, gz=False):
        path = os.path.join(self.tmp, name)
        if gz:
            with gzip.open(path, "wt") as fh:
                fh.write(text)
        else:
            with open(path, "w") as fh:
                fh.write(text)
        return path

    def run_main(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = acs.main(list(argv))
        out = buf.getvalue()
        return [l for l in out.splitlines() if l.startswith("STATUS: ")][-1].split()[1], rc, out

    def base_args(self):
        return ["scan", "--log", self.write("access.log.gz", LOG, gz=True),
                "--families", self.write("families.tsv", FAMILIES)]

    def test_feed_without_inventory_fails(self):
        status, rc, out = self.run_main(*self.base_args())
        self.assertEqual((status, rc), ("uninventoried", 1))
        self.assertIn("http /modules/feedexport/feed.xml?lang", out)
        # pages, static assets and 404 scans are not surfaces
        self.assertNotIn("a-book", out)
        self.assertNotIn("app.css", out)
        self.assertNotIn("wp-login", out)

    def test_module_controller_is_a_surface(self):
        _, _, out = self.run_main(*self.base_args())
        self.assertIn("http /index.php?controller=status&fc=module&id&module=shipbridge", out)

    def test_cron_line_is_a_surface(self):
        cron = self.write("crontab", "MAILTO=\"\"\n# nightly export\n"
                          "15 2 * * * php /var/www/shop/export.php > /dev/null 2>&1\n")
        inv = self.write("inventory.tsv",
                         "http /modules/feedexport/*\tmarketing\treplace\tplatform reads the new feed\n"
                         "http /index.php?*module=shipbridge*\tlogistics\tkeep\tpartner polls OK\n")
        status, _, out = self.run_main(*self.base_args(), "--crontab", cron, "--inventory", inv)
        self.assertEqual(status, "uninventoried")
        self.assertIn("cron php /var/www/shop/export.php", out)

    def redirecting(self, extra="", inventory=None):
        args = ["scan", "--log", self.write("redir.log", REDIRECTING + extra)]
        if inventory is not None:
            args += ["--inventory", self.write("inventory.tsv", inventory)]
        return self.run_main(*args)

    def test_redirect_only_probes_are_keyed_apart(self):
        status, rc, out = self.redirecting(
            inventory="redirect *\tnobody\tdrop\tunknown paths answer 302 to the home page\n")
        self.assertEqual((status, rc), ("inventoried", 0), out)
        self.assertIn("SURFACES=3 (http=0 redirect=3 cron=0)", out)
        self.assertIn("redirect /wp-login.php", out)

    def test_answered_once_in_2xx_stays_http(self):
        feed = "".join(log("198.51.100.7", "%02d" % d, "/feed.xml", status=302 if d > 1 else 200)
                       for d in range(1, 9))
        status, _, out = self.redirecting(
            extra=feed,
            inventory="redirect *\tnobody\tdrop\tunknown paths answer 302 to the home page\n")
        self.assertEqual(status, "uninventoried")
        self.assertIn("SURFACES=4 (http=1 redirect=3 cron=0)", out)
        self.assertIn("http /feed.xml", out)

    def test_module_controller_that_only_redirects_stays_http(self):
        # A friendly URL, one with a language prefix, and the same controller without friendly URLs.
        paths = ("/module/samplepay/validation", "/fr/module/samplepay/validation?id_cart=7",
                 "/index.php?fc=module&module=samplepay&controller=validation")
        extra = "".join(log("198.51.100.7", "%02d" % d, p, status=302) for d in range(1, 9) for p in paths)
        # A script under /modules/ is where scanners probe: it stays with the redirects.
        extra += "".join(log("203.0.113.10", "%02d" % d, "/modules/samplepay/validation.php", status=302)
                         for d in range(1, 9))
        status, _, out = self.redirecting(
            extra=extra,
            inventory="redirect *\tnobody\tdrop\tunknown paths answer 302 to the home page\n")
        self.assertEqual(status, "uninventoried")
        self.assertIn("SURFACES=7 (http=3 redirect=4 cron=0)", out)
        for key in ("http /module/samplepay/validation", "http /fr/module/samplepay/validation?id_cart",
                    "http /index.php?controller=validation&fc=module&module=samplepay",
                    "redirect /modules/samplepay/validation.php"):
            self.assertIn(key, out, msg="missing: %s" % key)

    def test_catch_all_line_does_not_cover_redirects(self):
        status, _, out = self.redirecting(inventory="http /*\tnobody\tdrop\tnoise\n")
        self.assertEqual(status, "uninventoried")
        self.assertIn("redirect /.env", out)

    def test_inventoried(self):
        inv = self.write("inventory.tsv",
                         "# surface\towner\tfate\tcheck\n"
                         "http /modules/feedexport/*\tmarketing\treplace\tplatform reads the new feed\n"
                         "http /index.php?*module=shipbridge*\tlogistics\tkeep\tpartner polls OK\n"
                         "http /old-export.php*\taccounting\tdrop\treplaced by the BO export\n")
        status, rc, _ = self.run_main(*self.base_args(), "--inventory", inv)
        self.assertEqual((status, rc), ("inventoried", 0))

    def test_unseen_kept_surface_fails(self):
        inv = self.write("inventory.tsv",
                         "http /modules/feedexport/*\tmarketing\treplace\tplatform reads the new feed\n"
                         "http /index.php?*module=shipbridge*\tlogistics\tkeep\tpartner polls OK\n"
                         "http /modules/reviews/export*\tmarketing\tkeep\treviews widget fed\n")
        status, rc, out = self.run_main(*self.base_args(), "--inventory", inv)
        self.assertEqual((status, rc), ("unseen-inventory", 1))
        self.assertIn("/modules/reviews/export*", out)

    def test_incomplete_inventory_fails(self):
        inv = self.write("inventory.tsv", "http /modules/feedexport/*\t\treplace\tsomething\n")
        status, rc, _ = self.run_main(*self.base_args(), "--inventory", inv)
        self.assertEqual((status, rc), ("incomplete-inventory", 1))

    def test_include_errors_shows_what_callers_still_hit(self):
        status, _, out = self.run_main(*self.base_args(), "--include-errors",
                                       "--skip", r"^/index\.php", "--skip", "feedexport")
        self.assertEqual(status, "uninventoried")
        self.assertIn("http /wp-login.php", out)

    def test_bad_format_fails(self):
        path = self.write("odd.log", "this is not an access log\n" * 5 + LOG)
        status, rc, _ = self.run_main("scan", "--log", path)
        self.assertEqual((status, rc), ("bad-format", 1))

    def test_log_with_no_readable_line_is_bad_format(self):
        path = self.write("odd.log", "this is not an access log\n" * 5)
        status, rc, out = self.run_main("scan", "--log", path)
        self.assertEqual((status, rc), ("bad-format", 1))
        self.assertIn("LOG_LINES=0 UNPARSED=5", out)

    def test_vhost_combined_reads_as_its_combined_twin(self):
        vhost = "".join("www.example.test:443 " + line for line in LOG.splitlines(True))
        families = self.write("families.tsv", FAMILIES)
        combined = self.run_main("scan", "--log", self.write("access.log", LOG),
                                 "--families", families)
        status, rc, out = self.run_main("scan", "--log", self.write("vhost.log", vhost),
                                        "--families", families)
        self.assertEqual((status, rc, out), combined)
        self.assertIn("LOG_LINES=%d UNPARSED=0" % len(LOG.splitlines()), out)

    def test_vhost_file_next_to_combined_one_is_read(self):
        os.makedirs(os.path.join(self.tmp, "logs"))
        self.write("logs/access.log", LOG)
        self.write("logs/other_vhosts_access.log",
                   "www.example.test:443 " + log("203.0.113.20", "02", "/module/partnersync/pull?token=a")
                   + "www.example.test:443 " + log("203.0.113.20", "05", "/module/partnersync/pull?token=b"))
        inv = self.write("inventory.tsv",
                         "http /modules/feedexport/*\tmarketing\treplace\tplatform reads the new feed\n"
                         "http /index.php?*module=shipbridge*\tlogistics\tkeep\tpartner polls OK\n")
        status, rc, out = self.run_main("scan", "--log", os.path.join(self.tmp, "logs"),
                                        "--families", self.write("families.tsv", FAMILIES),
                                        "--inventory", inv)
        self.assertEqual((status, rc), ("uninventoried", 1))
        self.assertIn("http /module/partnersync/pull?token", out)

    def test_one_day_of_logs_is_no_coverage(self):
        # A partner called 50 times in one day: one day of logs cannot show a weekly caller, and
        # an empty window is not a clean one.
        one_day = "".join(log("203.0.113.9", "03", "/erp/sync.php?id=%d" % i) for i in range(50))
        status, rc, out = self.run_main("scan", "--log", self.write("day.log", one_day),
                                        "--families", self.write("families.tsv", FAMILIES))
        self.assertEqual((status, rc), ("no-coverage", 1))
        self.assertIn("LOG_DAYS=1", out)

    def test_a_directory_of_rotated_logs_is_read(self):
        os.makedirs(os.path.join(self.tmp, "logs"))
        half = len(LOG.splitlines()) // 2
        lines = LOG.splitlines(True)
        self.write("logs/access.log.1", "".join(lines[:half]))
        self.write("logs/access.log.2.gz", "".join(lines[half:]), gz=True)
        status, rc, out = self.run_main("scan", "--log", os.path.join(self.tmp, "logs"),
                                        "--families", self.write("families.tsv", FAMILIES))
        self.assertIn("LOG_LINES=%d" % len(lines), out)
        self.assertEqual(status, "uninventoried")

    def test_no_coverage(self):
        path = self.write("empty.log", "\n")
        status, rc, _ = self.run_main("scan", "--log", path)
        self.assertEqual((status, rc), ("no-coverage", 1))

    def test_ips_are_never_printed(self):
        _, _, out = self.run_main(*self.base_args())
        self.assertNotIn("198.51.100.7", out)
        self.assertNotIn("203.0.113.5", out)

    def test_bad_args(self):
        status, rc, _ = self.run_main("scan")
        self.assertEqual((status, rc), ("bad-args", 1))


if __name__ == "__main__":
    unittest.main(verbosity=1)
