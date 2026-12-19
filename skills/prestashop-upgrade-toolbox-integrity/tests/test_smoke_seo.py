#!/usr/bin/env python3
"""Stubbed tests for smoke.py and seo-inventory.py — no server, no database, no container.

The HTTP transport and the SQL client are fakes, which is the only way to force the cases that
matter: an unreachable site, a derivation that returns nothing, an empty inventory, a SOFT 404.
All four were silent passes (prestashop-upgrade-toolbox-core/references/control-self-audit.md) — and the
soft 404 was worse than silent: nothing could express the assertion at all.

Run: python3 -I test_smoke_seo.py
"""
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")
SMOKE = os.path.join(SCRIPTS, "smoke.py")
SEO = os.path.join(SCRIPTS, "seo-inventory.py")
sys.path.insert(0, SCRIPTS)

import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location("smoke", SMOKE)
smoke = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(smoke)

# Prints a status code then a body, from a routing table "path|code|body" named by FAKE_ROUTES.
# Unlisted paths answer 404; "DOWN" means the transport itself failed (code 000, no body).
FAKE_HTTP = r'''
import os, sys
path = sys.argv[1][len("http://site"):]
for line in open(os.environ["FAKE_ROUTES"]).read().splitlines():
    p, code, body = (line.split("|", 2) + ["", ""])[:3]
    if p == path:
        print("000" if code == "DOWN" else code)
        if code != "DOWN":
            print(body)
        break
else:
    print("404")
    print("Not Found")
'''
# Produces paths for derived routes, or URLs for an inventory.
FAKE_SQL = r'''
import sys
q = sys.stdin.read()
if "NO_ROWS" in q:
    sys.exit(0)
print("/p/1-one\n/p/2-two" if "products" in q else "/legal")
'''


def status_of(out):
    found = re.findall(r"^STATUS: ([a-z0-9-]+)", out, re.M)
    return found[-1] if found else None


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = dict(os.environ, FAKE_ROUTES=self.p("routes.world"))
        self.http = self.fake("fake-http", FAKE_HTTP)
        self.sql = self.fake("fake-sql", FAKE_SQL)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def p(self, *parts):
        return os.path.join(self.tmp, *parts)

    def write(self, name, text):
        with open(self.p(name), "w", encoding="utf-8") as fh:
            fh.write(text)
        return self.p(name)

    def fake(self, name, source):
        return shlex.quote(sys.executable) + " " + shlex.quote(self.write(name + ".py", source))

    def run_script(self, script, *args):
        proc = subprocess.run([sys.executable, script] + list(args), stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, env=self.env)
        return proc.returncode, proc.stdout.decode("utf-8", "replace")

    def expect(self, status, rc, script, *args):
        code, out = self.run_script(script, *args)
        self.assertEqual((status_of(out), code), (status, rc), out)
        return out


class TestSmoke(Base):
    def smoke(self, routes, *args):
        return [SMOKE, "--base", "http://site", "--routes", routes, "--http-cmd", self.http] + list(args)

    def setUp(self):
        super().setUp()
        self.routes = self.write("routes.tsv", "/\t200\twelcome to the shop\n/legal\t200\n")

    def test_declared_routes_pass(self):
        self.write("routes.world", "/|200|<html>Welcome to the shop</html>\n"
                   "/legal|200|<html>Legal notice</html>\n")
        self.expect("ok", 0, *self.smoke(self.routes))

    def test_unreachable_site_fails(self):
        # 🔴 Transport BEFORE body: a dead site used to pass every "must not contain".
        self.write("routes.world", "/|DOWN|\n")
        self.expect("failures", 1, *self.smoke(self.routes))

    def test_matching_ignores_case(self):
        self.write("routes.world", "/|200|<DIV>WELCOME TO THE SHOP</DIV><div>welcome to the shop"
                   "</div>\n/legal|200|x\n")
        self.expect("ok", 0, *self.smoke(self.routes))

    def test_missing_body_marker_fails(self):
        self.write("routes.world", "/|200|<html>a different page entirely</html>\n/legal|200|x\n")
        self.expect("failures", 1, *self.smoke(self.routes))

    def test_soft_404_caught_in_every_language(self):
        # 🔴 HTTP 200 with a "page not found" body; needles are "|"-separated per language.
        routes = self.write("soft404.tsv", "/gone\t200\t\tpage not found|page introuvable\n")
        self.write("routes.world", "/gone|200|<html><body><h1>Page not found</h1></body></html>\n")
        self.expect("failures", 1, *self.smoke(routes))
        self.write("routes.world", "/gone|200|<html><body><h1>Page introuvable</h1></body></html>\n")
        self.expect("failures", 1, *self.smoke(routes))
        self.write("routes.world", "/gone|200|<html><body><h1>Delivery terms</h1><p>Everything is "
                   "fine here.</p></body></html>\n")
        self.expect("ok", 0, *self.smoke(routes))

    def test_text_served_as_html_entities_is_read_decoded(self):
        # 🔴 Accented text served as entities: a plain-text needle must still be found, and above
        # all a soft-404 wording must still be caught — on the raw body it never was.
        routes = self.write("entities.tsv", "/account\t200\tPrénom\n"
                            "/gone\t200,404\t\tpas été trouvée\n")
        self.write("routes.world", "/account|200|<label>Pr&eacute;nom</label>\n"
                   "/gone|200|<h1>Cette page n&#039;a pas &#233;t&eacute; trouv&eacute;e</h1>\n")
        out = self.expect("failures", 1, *self.smoke(routes))
        self.assertNotIn("lacks", out)
        self.assertIn("SOFT 404", out)

    def test_text_floor_reads_visible_text_only(self):
        # The empty middle column must stay a column: "40" is a floor, not a body needle.
        routes = self.write("floor.tsv", "/thin\t200\t\t\t40\n")
        self.write("routes.world", "/thin|200|<html><head><title>x</title><style>body{color:red;"
                   "font-size:12px;margin:0}</style><script>var a=1;var b=2;var c=3;var d=4;"
                   "</script></head><body><div></div></body></html>\n")
        self.expect("failures", 1, *self.smoke(routes))
        self.write("routes.world", "/thin|200|<html><head><script>var a=1;</script></head><body>"
                   "<p>This page really does have a decent amount of visible text in it.</p>"
                   "</body></html>\n")
        self.expect("ok", 0, *self.smoke(routes))

    def test_guard_is_announced(self):
        self.write("routes.world", "/|200|<html>Welcome to the shop</html>\n"
                   "/legal|200|<html>Legal notice</html>\n")
        self.assertIn("SOFT404_GUARD=off", self.expect("ok", 0, *self.smoke(self.routes)))
        out = self.expect("ok", 0, *self.smoke(self.routes, "--min-text-bytes", "5"))
        self.assertIn("SOFT404_GUARD=on", out)

    def test_expected_redirect_passes(self):
        self.write("routes.world", "/old|301|\n")
        self.expect("ok", 0, *self.smoke(self.write("redir.tsv", "/old\t301,302\n")))

    def test_derived_routes(self):
        self.write("routes.world", "/p/1-one|200|x\n/p/2-two|200|x\n")
        derived = self.write("derived.tsv", 'products\tSELECT CONCAT("/p/",id) FROM @P@products\n')
        self.expect("ok", 0, SMOKE, "--base", "http://site", "--derived", derived, "--sql-cmd",
                    self.sql, "--http-cmd", self.http)

    def test_sole_empty_derivation_is_no_coverage(self):
        derived = self.write("empty.tsv", "empty\tSELECT NO_ROWS\n")
        self.expect("no-coverage", 1, SMOKE, "--base", "http://site", "--derived", derived,
                    "--sql-cmd", self.sql, "--http-cmd", self.http)

    def test_one_empty_family_among_others_fails(self):
        self.write("routes.world", "/p/1-one|200|x\n/p/2-two|200|x\n")
        derived = self.write("mixed.tsv", "products\tSELECT /*products*/ 1\nempty\tSELECT NO_ROWS\n")
        self.expect("failures", 1, SMOKE, "--base", "http://site", "--derived", derived,
                    "--sql-cmd", self.sql, "--http-cmd", self.http)

    def test_route_file_declaring_nothing_is_no_coverage(self):
        self.expect("no-coverage", 1, *self.smoke(self.write("none.tsv", "# only comments\n\n")))

    def test_bad_args(self):
        self.expect("bad-args", 1, SMOKE, "--base", "http://site")
        self.expect("bad-args", 1, SMOKE, "--base", "http://site", "--derived",
                    self.write("d.tsv", "x\tSELECT 1\n"))
        self.expect("bad-args", 1, *self.smoke(self.routes, "--min-text-bytes", "lots"))


class TestTextBytes(unittest.TestCase):
    """The visible-text measure, on the cases that decide a soft 404."""

    def test_head_script_and_style_do_not_count(self):
        self.assertEqual(smoke.text_bytes(b"<html><head><title>t</title></head><body>"
                                          b"<script>var a=1;</script><style>p{}</style>"
                                          b"<p>Hi there</p></body></html>"), len("hithere"))

    def test_header_is_not_the_head(self):
        self.assertEqual(smoke.text_bytes(b"<header>Menu</header><p>x</p>"), len("menux"))

    def test_spaces_and_line_breaks_do_not_count(self):
        self.assertEqual(smoke.text_bytes(b"<p>a b\r\n\tc</p>"), 3)

    def test_unclosed_script_hides_the_rest(self):
        self.assertEqual(smoke.text_bytes(b"<p>seen</p><script>var x;<p>lost</p>"), len("seen"))


class TestSeoInventory(Base):
    def setUp(self):
        super().setUp()
        self.before = self.write("before.xml", "<urlset>\n"
                                 " <url><loc>https://ref.example/en/</loc></url>\n"
                                 " <url><loc>https://ref.example/en/legal</loc></url>\n"
                                 " <url><loc>https://ref.example/en/gone</loc></url>\n</urlset>\n")
        self.after = self.write("after.xml", "<urlset>\n"
                                " <url><loc>http://localhost:8080/en/</loc></url>\n"
                                " <url><loc>http://localhost:8080/en/legal</loc></url>\n"
                                " <url><loc>http://localhost:8080/en/brand-new</loc></url>\n"
                                "</urlset>\n")

    def build(self, out, sitemap):
        return self.expect("ok", 0, SEO, "build", "--out", self.p(out), "--from-sitemap", sitemap)

    def test_build_keeps_the_path_only(self):
        self.build("before.txt", self.before)
        with open(self.p("before.txt")) as fh:
            self.assertEqual(fh.read().splitlines(), ["/en/", "/en/gone", "/en/legal"])

    def test_bare_host_is_the_home_page(self):
        self.build("home.txt", self.write("home.xml", "<loc>https://ref.example</loc>"))
        with open(self.p("home.txt")) as fh:
            self.assertEqual(fh.read(), "/\n")

    def test_lost_url_fails_and_additions_do_not(self):
        self.build("before.txt", self.before)
        self.build("after.txt", self.after)
        self.expect("lost-urls", 1, SEO, "compare", self.p("before.txt"), self.p("after.txt"))
        with open(self.p("before.txt")) as fh:
            kept = [l for l in fh if "/en/gone" not in l]
        self.write("trimmed.txt", "".join(kept))
        self.expect("equivalent", 0, SEO, "compare", self.p("trimmed.txt"), self.p("after.txt"))

    def test_expected_losses_pass_and_stale_ones_fail(self):
        self.build("before.txt", self.before)
        self.build("after.txt", self.after)
        expected = self.write("expected.txt", "# decided before the day\n/en/gone\n")
        self.expect("equivalent", 0, SEO, "compare", self.p("before.txt"), self.p("after.txt"),
                    "--expected", expected)
        # A listed loss that did not happen: the list was written for another state of the shop.
        stale = self.write("stale.txt", "/en/gone\n/en/legal\n")
        self.expect("stale-expected", 1, SEO, "compare", self.p("before.txt"), self.p("after.txt"),
                    "--expected", stale)
        # A loss the list does not name still fails.
        self.expect("lost-urls", 1, SEO, "compare", self.p("before.txt"), self.p("after.txt"),
                    "--expected", self.write("other.txt", "/en/other\n"))

    def test_empty_sitemap_refuses_and_leaves_nothing(self):
        # 🔴 An empty inventory must never compare as equivalent to another empty one.
        self.expect("empty-set", 1, SEO, "build", "--out", self.p("empty.txt"), "--from-sitemap",
                    self.write("empty.xml", "<urlset></urlset>\n"))
        self.assertFalse(os.path.exists(self.p("empty.txt")))

    def test_one_empty_family_among_others(self):
        # 🔴 Coverage is not zero, so the run looks healthy while a section went unmeasured.
        queries = self.write("mixed.tsv", "products\tSELECT /*products*/ 1\nempty\tSELECT NO_ROWS\n")
        args = ["build", "--out", self.p("mixed.txt"), "--from-db", "--sql-cmd", self.sql,
                "--queries", queries]
        self.expect("empty-set", 1, SEO, *args)
        out = self.expect("ok", 0, SEO, *(args + ["--allow-empty-set"]))
        self.assertRegex(out, r"EMPTY_SETS_ALLOWED=.*empty")

    def test_two_empty_inventories_refuse(self):
        self.expect("empty", 1, SEO, "compare", self.write("e1.txt", ""), self.write("e2.txt", ""))

    def test_bad_args(self):
        self.expect("bad-args", 1, SEO, "build", "--out", self.p("x.txt"))
        self.expect("bad-args", 1, SEO, "frobnicate")


if __name__ == "__main__":
    unittest.main(verbosity=2)
