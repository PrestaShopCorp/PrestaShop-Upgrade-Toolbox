#!/usr/bin/env python3
"""Tests for child_theme.py — a temporary theme folder and a temporary shop root, no shop needed.

deploy runs its real shell script through `sh -s` against a folder laid out like a shop; enable
runs against a fake PHP that answers like bin/console and like the ThemeManager fallback.

Run: python3 -I test_child_theme.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "scripts", "child_theme.py")

# A fake `php`: as the console it prints what $FAKE_CONSOLE says; reading a script on stdin (the
# fallback), it prints what $FAKE_FALLBACK says, and saves the script for inspection.
FAKE_PHP = r'''#!%s -I
import os, sys
if len(sys.argv) > 1:
    print(os.environ.get("FAKE_CONSOLE", "[OK] Theme enabled"))
else:
    code = sys.stdin.read()
    open(os.environ["FAKE_SAVE"], "w").write(code)
    print(os.environ.get("FAKE_FALLBACK", "ENABLED"))
''' % sys.executable


def slurp(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class ChildTheme(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.theme = os.path.join(self.tmp, "src", "maison")
        self.env = {}

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def cli(self, *args):
        proc = subprocess.run([sys.executable, "-I", SCRIPT] + list(args), stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, env=dict(os.environ, **self.env), timeout=60)
        return proc.returncode, proc.stdout.decode()

    def scaffold_filled(self):
        self.cli("scaffold", "--dir", self.theme)
        css = os.path.join(self.theme, "assets", "css", "custom.css")
        text = slurp(css).replace("--v-primary: #000000;", "--v-primary: #1f2d3d;").replace(
            "--v-accent: #000000;", "--v-accent: #c9a86a;")
        with open(css, "w", encoding="utf-8") as fh:
            fh.write(text)

    def write(self, rel, body):
        path = os.path.join(self.theme, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(body)

    # scaffold
    def test_scaffold_writes_a_child_with_top_level_keys_and_page_markers(self):
        code, out = self.cli("scaffold", "--dir", self.theme, "--display-name", "Maison")
        self.assertEqual(code, 0, out)
        yml = slurp(os.path.join(self.theme, "config", "theme.yml"))
        self.assertIn("parent: hummingbird", yml)
        self.assertIn("name: maison", yml)
        self.assertNotIn("\nmeta:", yml)
        for rel, page in (("index.tpl", "home"), ("catalog/listing/category.tpl", "category"),
                          ("catalog/product.tpl", "product"), ("cms/page.tpl", "cms")):
            self.assertIn('data-mt-page="%s"' % page,
                          slurp(os.path.join(self.theme, "templates", rel)))

    def test_scaffold_never_writes_over_a_theme(self):
        self.cli("scaffold", "--dir", self.theme)
        self.write("assets/css/custom.css", "authored")
        code, out = self.cli("scaffold", "--dir", self.theme)
        self.assertIn("STATUS: exists", out)
        self.assertEqual(slurp(os.path.join(self.theme, "assets/css/custom.css")), "authored")

    def test_scaffold_refuses_a_name_that_is_not_a_slug(self):
        code, out = self.cli("scaffold", "--dir", os.path.join(self.tmp, "Maison Léa"))
        self.assertIn("STATUS: bad-args", out)

    # lint
    def test_a_filled_skeleton_is_clean(self):
        self.scaffold_filled()
        code, out = self.cli("lint", "--dir", self.theme, "--palette", "#1F2D3D,#c9a86a")
        self.assertEqual(code, 0, out)
        self.assertIn("STATUS: clean", out)

    def test_a_palette_colour_not_carried_verbatim_is_an_issue(self):
        self.cli("scaffold", "--dir", self.theme)
        code, out = self.cli("lint", "--dir", self.theme, "--palette", "#1f2d3d")
        self.assertIn("does not carry #1f2d3d", out)
        self.assertIn("STATUS: issues", out)

    def test_an_absolute_url_to_another_host_is_an_issue(self):
        self.scaffold_filled()
        self.write("templates/_partials/header.tpl", '<img src="https://www.old-shop.example/img/a.jpg">\n')
        self.write("assets/css/fonts.css", "@font-face{src:url(//localhost:8888/f.woff2)}\n")
        code, out = self.cli("lint", "--dir", self.theme, "--palette", "#1f2d3d")
        self.assertIn("header.tpl:1 absolute URL to www.old-shop.example", out)
        self.assertIn("fonts.css:1 absolute URL to localhost", out)
        self.assertIn("STATUS: issues", out)
        code, out = self.cli("lint", "--dir", self.theme, "--palette", "#1f2d3d", "--allow",
                             "www.old-shop.example localhost")
        self.assertIn("STATUS: clean", out)

    def test_svg_namespaces_are_not_urls_to_flag(self):
        self.scaffold_filled()
        self.write("templates/_partials/icon.tpl", '<svg xmlns="http://www.w3.org/2000/svg"></svg>\n')
        self.assertIn("STATUS: clean", self.cli("lint", "--dir", self.theme, "--palette",
                                                "#1f2d3d")[1])

    def test_a_root_only_recolour_is_an_issue(self):
        self.cli("scaffold", "--dir", self.theme)
        self.write("assets/css/custom.css", ":root{--bs-primary:#1f2d3d}\n")
        code, out = self.cli("lint", "--dir", self.theme, "--palette", "#1f2d3d")
        self.assertIn("no --bs-btn-bg on .btn-primary", out)

    def test_lint_needs_a_palette(self):
        self.cli("scaffold", "--dir", self.theme)
        self.assertIn("STATUS: bad-args", self.cli("lint", "--dir", self.theme)[1])
        self.assertIn("STATUS: bad-args", self.cli("lint", "--dir", self.theme, "--palette",
                                                   "navy")[1])

    # deploy
    def shop(self):
        root = os.path.join(self.tmp, "shop")
        os.makedirs(os.path.join(root, "themes", "hummingbird"))
        with open(os.path.join(root, "themes", "hummingbird", "preview.png"), "wb") as fh:
            fh.write(b"PREVIEW")
        os.makedirs(os.path.join(root, "var", "cache", "prod", "smarty", "compile"))
        open(os.path.join(root, "var", "cache", "prod", "smarty", "compile", "x.php"), "w").close()
        return root

    def test_deploy_replaces_the_theme_and_purges_smarty(self):
        self.scaffold_filled()
        self.write("templates/_partials/old.tpl", "gone soon")
        root = self.shop()
        code, out = self.cli("deploy", "--dir", self.theme, "--root", root)
        self.assertEqual(code, 0, out)
        target = os.path.join(root, "themes", "maison")
        self.assertTrue(os.path.isfile(os.path.join(target, "templates", "_partials", "old.tpl")))
        with open(os.path.join(target, "preview.png"), "rb") as fh:
            self.assertEqual(fh.read(), b"PREVIEW")
        self.assertEqual(os.listdir(os.path.join(root, "var/cache/prod/smarty/compile")), [])
        # A file removed from the source is gone from the shop after the next deploy.
        os.remove(os.path.join(self.theme, "templates", "_partials", "old.tpl"))
        self.cli("deploy", "--dir", self.theme, "--root", root)
        self.assertFalse(os.path.exists(os.path.join(target, "templates", "_partials", "old.tpl")))
        self.assertIn("STATUS: deployed", out)

    def test_deploy_without_a_themes_folder_fails(self):
        self.scaffold_filled()
        code, out = self.cli("deploy", "--dir", self.theme, "--root", os.path.join(self.tmp, "x"))
        self.assertIn("NO_THEMES_DIR", out)
        self.assertIn("STATUS: failed", out)

    def test_deploy_needs_a_theme_folder(self):
        os.makedirs(self.theme)
        code, out = self.cli("deploy", "--dir", self.theme, "--root", self.shop())
        self.assertIn("STATUS: bad-args", out)

    # enable
    def fake_php(self):
        php = os.path.join(self.tmp, "php")
        with open(php, "w") as fh:
            fh.write(FAKE_PHP)
        os.chmod(php, 0o755)
        self.env["FAKE_SAVE"] = os.path.join(self.tmp, "fallback.php")
        return php

    def test_enable_by_the_console(self):
        code, out = self.cli("enable", "--name", "maison", "--php-cmd", self.fake_php(),
                             "--root", "/var/www/html")
        self.assertEqual(code, 0, out)
        self.assertIn("ENABLED_BY=console", out)

    def test_enable_falls_back_on_the_language_context_gap(self):
        php = self.fake_php()
        self.env["FAKE_CONSOLE"] = "In ContextBuilder: Cannot build Language context"
        code, out = self.cli("enable", "--name", "maison", "--php-cmd", php, "--root",
                             "/var/www/html")
        self.assertEqual(code, 0, out)
        self.assertIn("ENABLED_BY=theme-manager", out)
        script = slurp(self.env["FAKE_SAVE"])
        self.assertIn("'maison', true)", script)
        self.assertIn("'/var/www/html'", script)

    def test_a_fallback_that_refuses_fails(self):
        php = self.fake_php()
        self.env.update(FAKE_CONSOLE="Cannot build Language context", FAKE_FALLBACK="REFUSED")
        self.assertIn("STATUS: failed", self.cli("enable", "--name", "maison", "--php-cmd", php,
                                                 "--root", "/srv")[1])

    def test_a_fallback_that_got_no_stdin_says_so(self):
        # docker exec without -i: the console's arguments reach PHP, the fallback script does not.
        php = self.fake_php()
        self.env.update(FAKE_CONSOLE="Cannot build Language context", FAKE_FALLBACK="")
        code, out = self.cli("enable", "--name", "maison", "--php-cmd", php, "--root", "/srv")
        self.assertEqual(code, 1, out)
        self.assertIn("STATUS: failed", out)
        self.assertIn("docker exec needs -i", out)

    def test_another_console_error_fails_without_fallback(self):
        php = self.fake_php()
        self.env["FAKE_CONSOLE"] = "[ERROR] The theme is invalid"
        code, out = self.cli("enable", "--name", "maison", "--php-cmd", php, "--root", "/srv")
        self.assertIn("STATUS: failed", out)
        self.assertFalse(os.path.exists(self.env["FAKE_SAVE"]))


if __name__ == "__main__":
    unittest.main()
