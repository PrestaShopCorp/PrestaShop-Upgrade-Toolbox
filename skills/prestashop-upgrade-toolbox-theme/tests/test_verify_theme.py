#!/usr/bin/env python3
"""Tests for verify_theme.py — a fake site behind --http-cmd, a fake browser behind --probe-cmd.

Each test starts from a healthy staging and breaks one thing, so every check is shown to fire.

Run: python3 -I test_verify_theme.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "scripts", "verify_theme.py")

HTTP = r'''#!%s -I
import json, os, sys
site = json.load(open(os.environ["FAKE_SITE"]))
if os.environ.get("FAKE_HTTP_LOG"):
    with open(os.environ["FAKE_HTTP_LOG"], "a") as log:
        log.write(sys.argv[1] + "\t" + os.environ.get("MT_COOKIE", "") + "\n")
code, body = site.get(sys.argv[1], ["404", "not found"])
if os.environ.get("MT_COOKIE") == "PrestaShop-x=1" and sys.argv[1] + "|logged" in site:
    code, body = site[sys.argv[1] + "|logged"]
sys.stdout.write(code + "\n" + body)
''' % sys.executable
PROBE = r'''#!%s -I
import json, os, sys
probe = json.load(open(os.environ["FAKE_PROBE"]))
key = sys.argv[1] + "|" + sys.argv[4]
if os.environ.get("MT_COOKIE") == "PrestaShop-x=1" and key + "|logged" in probe:
    key += "|logged"
value = probe.get(key, probe.get("*"))
print(json.dumps({"status": 200, "value": value, "png": None}))
''' % sys.executable

BASE = "http://staging.test/"


def page(name, extra=""):
    return ('<html><head><link rel="stylesheet" href="/themes/maison/assets/cache/theme-1.css">'
            '<link rel="icon" type="image/vnd.microsoft.icon" href="/img/favicon.ico?17">'
            '</head><body><a href="/"><img class="logo img-fluid" src="/img/shop-logo.jpg"></a>'
            '<h1>%s</h1><div data-mt-page="%s"></div>'
            '<a href="https://www.old.example/fr/content/1-cgv">old link in content</a>%s'
            '</body></html>' % (name, name, extra))


class VerifyTheme(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        for name, body in (("http", HTTP), ("probe", PROBE)):
            path = os.path.join(self.tmp, name)
            with open(path, "w") as fh:
                fh.write(body)
            os.chmod(path, 0o755)
        self.site = {BASE: ["200", page("home")],
                     BASE + "2-shoes": ["200", page("category")],
                     BASE + "1-shoe.html": ["200", page("product")],
                     BASE + "themes/maison/assets/cache/theme-1.css":
                         ["200", ":root{--v-primary:#1F2D3D}.btn-primary{--bs-btn-bg:#c9a86a}"],
                     BASE + "img/shop-logo.jpg": ["200", "OWN LOGO"],
                     BASE + "img/favicon.ico?17": ["200", "OWN ICON"],
                     "http://vanilla.test/": ["200", '<link rel="icon" href="/img/favicon.ico">'
                                              '<img class="logo" src="/img/logo.png">'],
                     "http://vanilla.test/img/logo.png": ["200", "DEFAULT LOGO"],
                     "http://vanilla.test/img/favicon.ico": ["200", "DEFAULT ICON"]}
        self.probe = {"*": {"overflow_x": False, "button": "rgb(201, 168, 106)"}}

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_gate(self, *extra, pages="home=/ category=/2-shoes product=/1-shoe.html",
                 forbid="www.old.example http://reference.test:8888"):
        files = {}
        for name, data in (("site", self.site), ("probe-data", self.probe)):
            files[name] = os.path.join(self.tmp, name + ".json")
            with open(files[name], "w") as fh:
                json.dump(data, fh)
        env = dict(os.environ, FAKE_SITE=files["site"], FAKE_PROBE=files["probe-data"])
        args = ["--base", BASE, "--theme", "maison", "--pages", pages, "--palette",
                "#1f2d3d,#c9a86a", "--forbid", forbid, "--http-cmd",
                os.path.join(self.tmp, "http"), "--probe-cmd", os.path.join(self.tmp, "probe")]
        proc = subprocess.run([sys.executable, "-I", SCRIPT] + args + list(extra),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, timeout=60)
        return proc.returncode, proc.stdout.decode()

    def assert_fails(self, needle, *extra):
        code, out = self.run_gate(*extra)
        self.assertEqual(code, 1, out)
        self.assertIn(needle, out)
        self.assertIn("STATUS: failures", out)

    def test_a_healthy_staging_passes(self):
        code, out = self.run_gate("--vanilla-base", "http://vanilla.test")
        self.assertEqual(code, 0, out)
        self.assertIn("DEFAULT_ASSET_GUARD=on", out)
        self.assertIn("STATUS: ok", out)

    def test_without_a_vanilla_the_default_asset_guard_says_it_is_off(self):
        code, out = self.run_gate()
        self.assertIn("DEFAULT_ASSET_GUARD=off", out)
        self.assertIn("STATUS: ok", out)

    def test_the_parent_theme_left_active_fails(self):
        self.site[BASE + "2-shoes"][1] = self.site[BASE + "2-shoes"][1].replace(
            "/themes/maison/", "/themes/hummingbird/")
        self.assert_fails("the theme served is not maison")

    def test_a_page_rendered_by_the_parent_template_fails(self):
        self.site[BASE + "1-shoe.html"][1] = self.site[BASE + "1-shoe.html"][1].replace(
            'data-mt-page="product"', "")
        self.assert_fails('marker data-mt-page="product" absent')

    def test_two_h1_fail(self):
        self.site[BASE][1] = self.site[BASE][1].replace("</body>", "<h1 class=x>Logo</h1></body>")
        self.assert_fails("2 <h1>")

    def test_an_error_page_fails(self):
        self.site[BASE + "2-shoes"][0] = "500"
        self.assert_fails("HTTP 500")

    def test_an_image_from_the_old_domain_fails_but_a_link_does_not(self):
        self.site[BASE][1] = page("home", '<img src="https://www.old.example/img/banner.jpg">')
        self.assert_fails("1 asset(s) loaded from www.old.example /img/")

    def test_failures_name_the_folder_assets_come_from(self):
        self.site[BASE][1] = page("home", '<img src="https://www.old.example/blog/a.jpg">'
                                  '<img src="https://www.old.example/blog/b.jpg">')
        self.assert_fails("2 asset(s) loaded from www.old.example /blog/")

    def test_a_decided_content_folder_is_allowed_and_listed(self):
        self.site[BASE][1] = page("home", '<img src="https://www.old.example/blog/a.jpg">')
        code, out = self.run_gate("--allow-asset", "https://www.old.example/blog/")
        self.assertEqual(code, 0, out)
        self.assertIn("ALLOWED_ASSETS home       https://www.old.example/blog/ x1", out)

    def test_an_allowed_folder_does_not_cover_another_one(self):
        self.site[BASE][1] = page("home", '<img src="https://www.old.example/blog/a.jpg">'
                                  '<img src="https://www.old.example/themes/old/b.jpg">')
        self.assert_fails("1 asset(s) loaded from www.old.example /themes/",
                          "--allow-asset", "https://www.old.example/blog/")

    def test_an_allowed_folder_never_covers_the_theme_css(self):
        css = BASE + "themes/maison/assets/cache/theme-1.css"
        self.site[css][1] += ".x{background:url(https://www.old.example/blog/bg.jpg)}"
        self.assert_fails("1 asset(s) loaded from www.old.example /blog/",
                          "--allow-asset", "https://www.old.example/blog/")

    def test_an_allow_asset_that_names_a_whole_host_is_refused(self):
        for prefix in ("https://www.old.example/", "https://www.old.example", "https://",
                       "https://elsewhere.example/blog/", "https://www.old.example/b",
                       "https://www.old.example/blog/?x=1"):
            self.assertIn("STATUS: bad-args", self.run_gate("--allow-asset", prefix)[1], prefix)

    def test_a_css_url_to_the_reference_copy_fails(self):
        css = BASE + "themes/maison/assets/cache/theme-1.css"
        self.site[css][1] += ".hero{background:url('http://reference.test:8888/img/hero.jpg')}"
        self.assert_fails("asset(s) loaded from reference.test")

    def test_a_srcset_from_the_old_domain_fails(self):
        self.site[BASE][1] = page("home", '<img srcset="/a.jpg 1x, //www.old.example/b.jpg 2x">')
        self.assert_fails("loaded from www.old.example")

    def test_a_palette_colour_missing_from_the_served_css_fails(self):
        self.site[BASE + "themes/maison/assets/cache/theme-1.css"][1] = ".btn-primary{--bs-btn-bg:#c9a86a}"
        self.assert_fails("palette colour(s) #1f2d3d absent")

    def test_the_parent_blue_on_the_add_to_cart_button_fails(self):
        self.probe[BASE + "1-shoe.html|desktop"] = {"overflow_x": False,
                                                   "button": "rgb(11, 105, 246)"}
        self.assert_fails("(the parent's blue)")

    def test_no_add_to_cart_button_fails(self):
        self.probe[BASE + "1-shoe.html|desktop"] = {"overflow_x": False, "button": None}
        self.assert_fails("no add-to-cart button found")

    def test_a_sideways_scroll_on_a_phone_fails(self):
        self.probe[BASE + "2-shoes|mobile"] = {"overflow_x": True, "button": None}
        self.assert_fails("category   scrolls sideways at 375 px")

    def test_a_missing_logo_file_fails(self):
        del self.site[BASE + "img/shop-logo.jpg"]
        self.assert_fails("logo %simg/shop-logo.jpg answers 404" % BASE)

    def test_the_default_logo_fails_when_compared_with_a_vanilla(self):
        self.site[BASE + "img/shop-logo.jpg"][1] = "DEFAULT LOGO"
        self.assert_fails("the logo is the target's default one", "--vanilla-base",
                          "http://vanilla.test")

    def test_a_buy_button_shown_only_to_customers_is_checked_logged_in(self):
        self.probe[BASE + "1-shoe.html|desktop"] = {"overflow_x": False, "button": None}
        self.probe[BASE + "1-shoe.html|desktop|logged"] = {"overflow_x": False,
                                                            "button": "rgb(201, 168, 106)"}
        self.assert_fails("no add-to-cart button found")
        cookie = os.path.join(self.tmp, "staging.cookie.local.txt")
        with open(cookie, "w") as fh:
            fh.write("Cookie: PrestaShop-x=1\n")
        code, out = self.run_gate("--cookie-file", cookie)
        self.assertEqual(code, 0, out)

    def test_the_cookie_never_leaves_the_staging_host(self):
        self.site[BASE][1] = self.site[BASE][1].replace('src="/img/shop-logo.jpg"',
                                                        'src="http://cdn.test/logo.jpg"')
        self.site["http://cdn.test/logo.jpg"] = ["200", "OWN LOGO"]
        cookie = os.path.join(self.tmp, "staging.cookie.local.txt")
        with open(cookie, "w") as fh:
            fh.write("PrestaShop-x=1\n")
        log = os.path.join(self.tmp, "http.log")
        os.environ["FAKE_HTTP_LOG"] = log
        try:
            self.run_gate("--cookie-file", cookie, "--vanilla-base", "http://vanilla.test")
        finally:
            del os.environ["FAKE_HTTP_LOG"]
        with open(log) as fh:
            sent = dict(l.rstrip("\n").split("\t") for l in fh)
        self.assertEqual(sent[BASE], "PrestaShop-x=1")
        self.assertEqual(sent["http://cdn.test/logo.jpg"], "")
        self.assertEqual(sent["http://vanilla.test/"], "")

    def test_an_empty_cookie_file_is_bad_args(self):
        cookie = os.path.join(self.tmp, "empty.local.txt")
        open(cookie, "w").close()
        self.assertIn("STATUS: bad-args", self.run_gate("--cookie-file", cookie)[1])

    def test_a_product_page_is_required(self):
        code, out = self.run_gate(pages="home=/ category=/2-shoes")
        self.assertIn("STATUS: bad-args", out)

    def test_a_forbidden_host_is_required_and_cannot_be_the_one_under_test(self):
        self.assertIn("STATUS: bad-args", self.run_gate(forbid=" ")[1])
        self.assertIn("STATUS: bad-args", self.run_gate(forbid="staging.test")[1])

    def test_a_reference_on_another_port_of_the_same_host_is_told_apart(self):
        self.site[BASE][1] = page("home", '<img src="http://staging.test:8888/img/a.jpg">')
        code, out = self.run_gate(forbid="http://staging.test:8888")
        self.assertIn("1 asset(s) loaded from staging.test:8888 /img/", out)
        self.assertIn("STATUS: failures", out)


if __name__ == "__main__":
    unittest.main()
