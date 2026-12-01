#!/usr/bin/env python3
"""Tests for forbidden_values — no database, no server: the SQL client and the shell are fake
commands, robots.txt is served by a local HTTP server.

The cases that matter are the RED ones:

* `test_staging_domain_in_a_module_setting` — the carried configuration still links to staging.
* `test_test_value_in_a_theme_file` — found on disk, not only in the database.
* `test_values_are_never_printed` — a test bank account is still a bank account number.
* `test_robots_disallow_all` — the staging robots.txt takes the whole shop out of the engines.
* `test_sitemap_on_staging_host` — the sitemap declared on the wrong host.
* `test_no_text_column_is_an_error` — a wrong database must not read as "nothing found".

Run: python3 test_forbidden_values.py
"""
import http.server
import io
import os
import shutil
import stat
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import forbidden_values as fv  # noqa: E402

FAKE = """#!/bin/sh
q="$(cat)"
while IFS="$(printf '\\t')" read -r needle answer; do
  case "$q" in *"$needle"*) [ "$answer" = "ERROR" ] && { echo "ERROR 1146" >&2; exit 1; }
                            printf '%b\\n' "$answer"; exit 0 ;; esac
done < "$FAKE_TABLE"
exit 0
"""
ROBOTS = {"text": "User-agent: *\nDisallow: /cart\nSitemap: http://127.0.0.1/sitemap.xml\n"}


class Robots(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path == "/robots.txt" else 404)
        self.end_headers()
        self.wfile.write(ROBOTS["text"].encode())

    def log_message(self, *args):
        pass


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.HTTPServer(("127.0.0.1", 0), Robots)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cmd = os.path.join(self.tmp, "fake")
        with open(self.cmd, "w") as fh:
            fh.write(FAKE)
        os.chmod(self.cmd, os.stat(self.cmd).st_mode | stat.S_IEXEC)
        self.table = os.path.join(self.tmp, "answers.tsv")
        os.environ["FAKE_TABLE"] = self.table
        self.values = os.path.join(self.tmp, "forbidden.tsv")
        with open(self.values, "w") as fh:
            fh.write("# label\tvalue\nstaging domain\tstaging.example.test\n"
                     "test bank account\tFR7600000000000000000000000\n")
        ROBOTS["text"] = "User-agent: *\nDisallow: /cart\nSitemap: http://127.0.0.1/sitemap.xml\n"

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def answers(self, pairs):
        with open(self.table, "w") as fh:
            fh.write("".join("%s\t%s\n" % p for p in pairs))

    def columns(self, **extra):
        pairs = [("information_schema.COLUMNS",
                  "ps_configuration\\tvalue\\nps_cms_lang\\tcontent\\nps_cms_lang\\ttitle")]
        pairs += list(extra.items())
        pairs += [("FROM `ps_configuration`", "0\\t0"), ("FROM `ps_cms_lang`", "0\\t0"),
                  ("grep -rlIF", "")]
        self.answers(pairs)

    def run_main(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = fv.main(list(argv))
        return rc, buf.getvalue()

    def check(self, *extra):
        return self.run_main("--values", self.values, "--sql-cmd", self.cmd, *extra)


class TestForbiddenValues(Base):
    def test_clean(self):
        self.columns()
        rc, out = self.check("--shell-cmd", self.cmd, "--root", "/var/www/html", "--base",
                             self.base)
        self.assertEqual(rc, 0, out)
        self.assertIn("TABLES_SEARCHED=2", out)
        self.assertIn("STATUS: clean", out)

    def test_staging_domain_in_a_module_setting(self):
        self.columns(**{"FROM `ps_configuration`": "3\\t0"})
        rc, out = self.check()
        self.assertEqual(rc, 1)
        self.assertIn("FOUND staging domain in table ps_configuration (3 row(s))", out)
        self.assertIn("STATUS: found", out)

    def test_test_value_in_a_theme_file(self):
        self.columns(**{"FR7600000000000000000000000": "themes/child/templates/footer.tpl"})
        rc, out = self.check("--shell-cmd", self.cmd, "--root", "/var/www/html")
        self.assertIn("FOUND test bank account in file themes/child/templates/footer.tpl", out)
        self.assertIn("STATUS: found", out)

    def test_a_mail_template_generated_on_the_staging_is_found(self):
        self.columns(**{" mails ": "mails/fr/order_conf.html"})
        rc, out = self.check("--shell-cmd", self.cmd, "--root", "/var/www/html")
        self.assertIn("FOUND staging domain in file mails/fr/order_conf.html", out)
        self.assertIn("FILES_SEARCHED=themes,modules,mails,root", out)
        self.assertIn("STATUS: found", out)

    def test_values_are_never_printed(self):
        self.columns(**{"FROM `ps_configuration`": "1\\t1"})
        rc, out = self.check()
        self.assertNotIn("FR7600000000000000000000000", out)
        self.assertNotIn("staging.example.test", out)

    def test_robots_disallow_all(self):
        self.columns()
        ROBOTS["text"] = "User-agent: *\nDisallow: /\n"
        rc, out = self.check("--base", self.base)
        self.assertIn("ROBOTS disallows the whole site", out)
        self.assertIn("STATUS: robots-wrong", out)

    def test_sitemap_on_staging_host(self):
        self.columns()
        ROBOTS["text"] = "User-agent: *\nSitemap: https://staging.example.test/sitemap.xml\n"
        rc, out = self.check("--base", self.base)
        self.assertIn("STATUS: robots-wrong", out)

    def test_no_text_column_is_an_error(self):
        self.answers([("information_schema.COLUMNS", "")])
        rc, out = self.check()
        self.assertEqual(rc, 1)
        self.assertIn("STATUS: probe-error", out)

    def test_missing_table_is_an_error_not_zero(self):
        self.columns(**{"FROM `ps_cms_lang`": "ERROR"})
        rc, out = self.check()
        self.assertIn("STATUS: probe-error", out)

    def test_short_value_refused(self):
        with open(self.values, "w") as fh:
            fh.write("too short\tab\n")
        rc, out = self.check()
        self.assertIn("STATUS: bad-args", out)


if __name__ == "__main__":
    unittest.main(verbosity=1)
