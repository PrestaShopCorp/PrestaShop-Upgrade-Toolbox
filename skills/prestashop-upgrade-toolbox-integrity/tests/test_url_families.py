#!/usr/bin/env python3
"""Tests for url_families — no network, no server, no container.

The HTTP transport is a dictionary (or, for the CLI case, a fake command), which is the only way to
force the cases that matter:

* `test_second_url_shape_is_lost` — the defect this control exists for. The theme links a
  supplier page under one shape, which the target serves; the old sitemap advertised the
  version's default shape, which the target answers 404. A control that starts from the theme
  sees nothing; this one starts from the sitemap.
* `test_redirect_to_home_is_a_loss` — a 301 to the home page is a lost URL, not an answer.
* `test_temporary_redirect_fails` — a 302 on a legacy URL keeps the old URL in the index.
* `test_redirect_leaving_the_host_fails` — typically a redirect back to the old domain.
* `test_unclassified_path_fails` — a family nobody declared is the gap, not a detail.
* `test_empty_family_fails` — a declared family fed by no source was never measured.

Run: python3 test_url_families.py
"""
import io
import os
import shutil
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

import url_families as uf  # noqa: E402

BASE = "https://target.example"
FAMILIES = [
    ("product", uf.re.compile(r"^/[a-z]{2}/[a-z0-9-]+/\d+-[a-z0-9-]+\.html$")),
    ("supplier", uf.re.compile(r"^/[a-z]{2}/(supplier/)?\d+(__|-)[a-z0-9-]+$")),
    ("cms", uf.re.compile(r"^/[a-z]{2}/content/\d+-")),
]


def fake(world):
    def fetch(url):
        return world.get(url, (404, None))
    return fetch


class UrlFamiliesTest(unittest.TestCase):
    def run_check(self, paths, world, **kw):
        status, out = uf.check(paths, FAMILIES, BASE, fake(world), **kw)
        return status, "\n".join(out)

    def test_reachable(self):
        paths = ["/en/books/12-a-book.html", "/en/supplier/7-acme", "/en/content/1-delivery"]
        world = {BASE + p: (200, None) for p in paths}
        status, _ = self.run_check(paths, world)
        self.assertEqual(status, "reachable")

    def test_second_url_shape_is_lost(self):
        # The sitemap advertised the default shape; only the theme's shape was rebuilt.
        paths = ["/en/books/12-a-book.html", "/en/7__acme", "/en/content/1-delivery"]
        world = {BASE + "/en/books/12-a-book.html": (200, None),
                 BASE + "/en/supplier/7-acme": (200, None),
                 BASE + "/en/content/1-delivery": (200, None)}
        status, out = self.run_check(paths, world)
        self.assertEqual(status, "failures")
        self.assertIn("LOST supplier: /en/7__acme — answers 404", out)

    def test_permanent_redirect_is_an_answer(self):
        paths = ["/en/books/12-a-book.html", "/en/7__acme", "/en/content/1-delivery"]
        world = {BASE + "/en/books/12-a-book.html": (200, None),
                 BASE + "/en/7__acme": (301, "/en/supplier/7-acme"),
                 BASE + "/en/supplier/7-acme": (200, None),
                 BASE + "/en/content/1-delivery": (200, None)}
        status, _ = self.run_check(paths, world)
        self.assertEqual(status, "reachable")

    def test_redirect_to_home_is_a_loss(self):
        paths = ["/en/books/12-a-book.html", "/en/supplier/7-acme", "/en/content/1-delivery"]
        world = {BASE + p: (200, None) for p in paths}
        world[BASE + "/en/supplier/7-acme"] = (301, "/en/")
        world[BASE + "/en/"] = (200, None)
        status, out = self.run_check(paths, world, homes=("/", "/en/"))
        self.assertEqual(status, "failures")
        self.assertIn("redirected to the home page", out)

    def test_redirect_to_a_language_root_is_a_loss_by_default(self):
        # No --home given: a product redirected to /fr/ on a multilingual shop is still lost.
        paths = ["/en/books/12-a-book.html", "/en/supplier/7-acme", "/en/content/1-delivery"]
        world = {BASE + p: (200, None) for p in paths}
        world[BASE + "/en/books/12-a-book.html"] = (301, "/fr/")
        world[BASE + "/fr/"] = (200, None)
        status, out = self.run_check(paths, world)
        self.assertEqual(status, "failures")
        self.assertIn("redirected to the home page", out)

    def test_everything_ignored_is_no_coverage(self):
        # A family `ignore` that swallows every path: nothing was requested, nothing is proven.
        families = [("ignore", uf.re.compile(r"."))] + FAMILIES
        status, out = uf.check(["/en/books/12-a-book.html"], families, BASE, fake({}),
                               allow_empty=("product", "supplier", "cms"))
        self.assertEqual(status, "no-coverage")
        self.assertIn("TESTED=0", "\n".join(out))

    def test_temporary_redirect_fails(self):
        paths = ["/en/books/12-a-book.html", "/en/supplier/7-acme", "/en/content/1-delivery"]
        world = {BASE + p: (200, None) for p in paths}
        world[BASE + "/en/content/1-delivery"] = (302, "/en/content/1-shipping")
        status, out = self.run_check(paths, world)
        self.assertEqual(status, "failures")
        self.assertIn("temporary redirect 302", out)

    def test_redirect_leaving_the_host_fails(self):
        paths = ["/en/books/12-a-book.html", "/en/supplier/7-acme", "/en/content/1-delivery"]
        world = {BASE + p: (200, None) for p in paths}
        world[BASE + "/en/supplier/7-acme"] = (301, "https://old.example/en/supplier/7-acme")
        world["https://old.example/en/supplier/7-acme"] = (200, None)
        status, out = self.run_check(paths, world)
        self.assertEqual(status, "failures")
        self.assertIn("left the target host", out)

    def test_transport_failure_fails(self):
        paths = ["/en/books/12-a-book.html", "/en/supplier/7-acme", "/en/content/1-delivery"]
        world = {BASE + p: (0, None) for p in paths}
        status, out = self.run_check(paths, world)
        self.assertEqual(status, "failures")
        self.assertIn("no HTTP answer", out)

    def test_unclassified_path_fails(self):
        paths = ["/en/books/12-a-book.html", "/en/supplier/7-acme", "/en/content/1-delivery",
                 "/module/blog/sitemap"]
        status, out = self.run_check(paths, {})
        self.assertEqual(status, "unclassified")
        self.assertIn("/module/blog/sitemap", out)

    def test_empty_family_fails(self):
        paths = ["/en/books/12-a-book.html", "/en/content/1-delivery"]
        status, out = self.run_check(paths, {})
        self.assertEqual(status, "empty-family")
        self.assertIn("supplier", out)

    def test_no_coverage(self):
        status, _ = self.run_check([], {})
        self.assertEqual(status, "no-coverage")

    def test_sampling_is_spread_and_bounded(self):
        picked = uf.sample(["/%02d" % i for i in range(20)], 5)
        self.assertEqual(len(picked), 5)
        self.assertEqual(picked[0], "/00")
        self.assertEqual(picked[-1], "/19")


class CliTest(unittest.TestCase):
    """End to end through the command line: sitemap parsing, families file, injected transport."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write(self, name, text, executable=False):
        path = os.path.join(self.tmp, name)
        with open(path, "w") as fh:
            fh.write(text)
        if executable:
            os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
        return path

    def run_main(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = uf.main(list(argv))
        out = buf.getvalue()
        return [l for l in out.splitlines() if l.startswith("STATUS: ")][-1].split()[1], rc, out

    def test_cli_sitemap_with_lost_family(self):
        sitemap = self.write("sitemap.xml",
                             "<urlset><url><loc>https://old.example/en/books/12-a-book.html</loc>"
                             "</url><url><loc>https://old.example/en/7__acme</loc></url>"
                             "<url><loc>https://old.example/en/content/1-delivery?x=1&amp;y=2</loc>"
                             "</url></urlset>")
        families = self.write("families.tsv",
                              "# family\tregex\nproduct\t\\.html$\nsupplier\t^/en/\\d+__\n"
                              "cms\t^/en/content/\n")
        http = self.write("fake-http", "#!/bin/sh\ncase \"$1\" in\n"
                          "  *7__acme) echo '404 -' ;;\n  *) echo '200 -' ;;\nesac\n", True)
        status, rc, out = self.run_main("check", "--families", families, "--base", BASE,
                                        "--from-sitemap", sitemap, "--http-cmd", http)
        self.assertEqual((status, rc), ("failures", 1))
        self.assertIn("FAMILY=supplier PATHS=1 SAMPLED=1 LOST=1", out)

    def test_cli_bad_args(self):
        status, rc, _ = self.run_main("check", "--base", BASE)
        self.assertEqual((status, rc), ("bad-args", 1))


if __name__ == "__main__":
    unittest.main(verbosity=1)
