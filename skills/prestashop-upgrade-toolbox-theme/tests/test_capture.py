#!/usr/bin/env python3
"""Tests for capture.py and measure_page.py — a probe command stands in for the browser.

The probe reads, from the JSON file named by $FAKE_PAGES, what each URL renders: its status, its
measures and its identity, or a load error. No browser, no shop.

Run: python3 -I test_capture.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")

PROBE = r'''#!%s -I
import base64, json, os, sys
pages = json.load(open(os.environ["FAKE_PAGES"]))
url, width = sys.argv[1], sys.argv[2]
page = pages.get(url, {"status": 404, "measures": {"text_chars": 0}})
if page.get("login") and os.environ.get("MT_COOKIE") != "PrestaShop-x=1":
    page = {"status": 200, "measures": {"text_chars": 12}}
if "error" in page:
    print(json.dumps({"status": 0, "error": page["error"], "value": None, "png": None}))
    raise SystemExit(0)
value = {"measures": page.get("measures", {}), "identity": page.get("identity", {})}
print(json.dumps({"status": page.get("status", 200), "value": value,
                  "images_not_loaded": page.get("not_loaded", 0),
                  "png": base64.b64encode(("PNG " + width).encode()).decode()}))
''' % sys.executable

MEASURES = {"type_ratio": 3.2, "content_width": 1200, "rhythm_regularity": 80,
            "radius_main": 4, "radius_dominance": 90, "image_ratio_dominance": 70,
            "families": 2, "overflow_x": False, "h1": 1, "text_chars": 2400}
IDENTITY = {"background_by_area": [["rgb(255, 255, 255)", 900], ["rgb(31, 45, 61)", 120]],
            "text_by_chars": [["rgb(34, 34, 34)", 2000]],
            "fonts_by_chars": [["Lato", 2000]],
            "chrome": {"header": {"background": "rgb(31, 45, 61)", "color": "rgb(255, 255, 255)"}},
            "buttons": [{"background": "rgba(201, 168, 106, 1)", "color": "rgb(255, 255, 255)",
                         "radius": 4, "count": 3}]}


def slurp(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.probe = os.path.join(self.tmp, "probe")
        with open(self.probe, "w") as fh:
            fh.write(PROBE)
        os.chmod(self.probe, 0o755)
        self.site = {}

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def page(self, url, **kw):
        page = {"status": 200, "measures": dict(MEASURES), "identity": IDENTITY}
        page.update(kw)
        self.site[url] = page

    def run_script(self, name, *args):
        pages = os.path.join(self.tmp, "pages.json")
        with open(pages, "w") as fh:
            json.dump(self.site, fh)
        env = dict(os.environ, FAKE_PAGES=pages)
        proc = subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, name)] + list(args),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, timeout=60)
        return proc.returncode, proc.stdout.decode()

    def capture(self, out, *extra, base="http://old.test"):
        return self.run_script("capture.py", "--base", base, "--pages",
                               "home=/ product=/1-shirt.html", "--out", out,
                               "--probe-cmd", self.probe, *extra)


class Capture(Base):
    def test_every_page_and_viewport_is_captured(self):
        self.page("http://old.test/")
        self.page("http://old.test/1-shirt.html")
        out = os.path.join(self.tmp, "ref")
        code, text = self.capture(out)
        self.assertEqual(code, 0, text)
        self.assertIn("STATUS: captured", text)
        self.assertEqual(sorted(f for f in os.listdir(out) if f.endswith(".png")),
                         ["home-desktop.png", "home-mobile.png", "product-desktop.png",
                          "product-mobile.png"])
        with open(os.path.join(out, "home-mobile.png"), "rb") as fh:
            self.assertEqual(fh.read(), b"PNG 375")
        measures = json.loads(slurp(os.path.join(out, "measures.json")))
        self.assertTrue(measures["pages"]["product/desktop"]["ok"])
        identity = json.loads(slurp(os.path.join(out, "identity.json")))
        # Colours are read as hex, and weighted over the pages.
        self.assertEqual(identity["background_by_area"][1], ["#1f2d3d", 240])
        self.assertEqual(identity["pages"]["home"]["buttons"][0]["background"], "#c9a86a")
        self.assertIn("BACKGROUND #ffffff 1800", text)

    def test_a_page_answering_an_error_is_not_a_capture(self):
        self.page("http://old.test/")
        self.page("http://old.test/1-shirt.html", status=503)
        code, text = self.capture(os.path.join(self.tmp, "ref"))
        self.assertEqual(code, 1)
        self.assertIn("NOT-OK product/desktop", text)
        self.assertIn("STATUS: incomplete", text)

    def test_a_page_with_almost_no_text_is_not_a_capture(self):
        self.page("http://old.test/")
        self.page("http://old.test/1-shirt.html", measures=dict(MEASURES, text_chars=40))
        code, text = self.capture(os.path.join(self.tmp, "ref"))
        self.assertIn("only 40 characters", text)
        self.assertIn("STATUS: incomplete", text)

    def test_a_page_shot_before_its_images_loaded_is_not_a_capture(self):
        self.page("http://old.test/")
        self.page("http://old.test/1-shirt.html", not_loaded=6)
        out = os.path.join(self.tmp, "ref")
        code, text = self.capture(out)
        self.assertEqual(code, 1, text)
        self.assertIn("6 image(s) still loading", text)
        self.assertIn("STATUS: incomplete", text)
        measures = json.loads(slurp(os.path.join(out, "measures.json")))
        self.assertEqual(measures["pages"]["product/desktop"]["images_not_loaded"], 6)
        self.assertFalse(measures["pages"]["product/desktop"]["ok"])

    def test_a_page_that_did_not_load_is_not_a_capture(self):
        self.page("http://old.test/")
        self.site["http://old.test/1-shirt.html"] = {"error": "net::ERR_CONNECTION_REFUSED"}
        code, text = self.capture(os.path.join(self.tmp, "ref"))
        self.assertIn("did not load: net::ERR_CONNECTION_REFUSED", text)
        self.assertIn("STATUS: incomplete", text)

    def test_a_capture_is_never_written_over(self):
        self.page("http://old.test/")
        self.page("http://old.test/1-shirt.html")
        out = os.path.join(self.tmp, "ref")
        self.capture(out)
        before = slurp(os.path.join(out, "measures.json"))
        code, text = self.capture(out)
        self.assertIn("STATUS: exists", text)
        self.assertEqual(slurp(os.path.join(out, "measures.json")), before)
        open(os.path.join(out, "notes.md"), "w").close()
        code, text = self.run_script("capture.py", "--base", "http://old.test", "--pages",
                                     "home=/", "--out", out, "--probe-cmd", self.probe,
                                     "--replace")
        self.assertIn("STATUS: captured", text)
        # The page no longer captured leaves nothing behind; a file that is not a capture stays.
        self.assertEqual(sorted(os.listdir(out)), ["home-desktop.png", "home-mobile.png",
                                                    "identity.json", "measures.json", "notes.md"])

    def test_file_templates_have_no_status_and_are_judged_on_text(self):
        base = "file:///tmp/templates"
        self.page(base + "/home.html", status=0)
        self.page(base + "/product.html", status=0)
        code, text = self.run_script("capture.py", "--base", base, "--pages",
                                     "home=home.html product=product.html", "--out",
                                     os.path.join(self.tmp, "tpl"), "--probe-cmd", self.probe,
                                     "--viewports", "desktop")
        self.assertEqual(code, 0, text)
        self.assertIn("HTTP file", text)

    def test_a_page_seen_logged_in_is_captured_with_the_cookie(self):
        self.page("http://old.test/")
        self.page("http://old.test/1-shirt.html", login=True)
        out = os.path.join(self.tmp, "ref")
        code, text = self.capture(out)
        self.assertIn("STATUS: incomplete", text)
        cookie = os.path.join(self.tmp, "reference.cookie.local.txt")
        with open(cookie, "w") as fh:
            fh.write("PrestaShop-x=1\n")
        code, text = self.capture(out, "--replace", "--cookie-file", cookie)
        self.assertEqual(code, 0, text)
        self.assertIn("STATUS: captured", text)

    def test_malformed_pages_are_bad_args(self):
        for spec in ("home", "Home=/", "home=/ home=/x", ""):
            code, text = self.run_script("capture.py", "--base", "http://old.test", "--pages",
                                         spec, "--out", os.path.join(self.tmp, "x"),
                                         "--probe-cmd", self.probe)
            self.assertIn("STATUS: bad-args", text, spec)


class Compare(Base):
    def write(self, name, pages):
        path = os.path.join(self.tmp, name)
        with open(path, "w") as fh:
            json.dump({"pages": pages}, fh)
        return path

    def entry(self, ok=True, **measures):
        return {"ok": ok, "why": "" if ok else "HTTP 500", "measures": dict(MEASURES, **measures)}

    def compare(self, ref, tgt, *extra):
        return self.run_script("measure_page.py", "compare", "--reference", ref, "--target", tgt,
                               *extra)

    def test_the_same_form_is_close(self):
        ref = self.write("r.json", {"home/desktop": self.entry()})
        tgt = self.write("t.json", {"home/desktop": self.entry(type_ratio=3.5, rhythm_regularity=70)})
        code, text = self.compare(ref, tgt)
        self.assertEqual(code, 0, text)
        self.assertIn("STATUS: close", text)

    def test_a_flattened_hierarchy_drifts(self):
        ref = self.write("r.json", {"home/desktop": self.entry()})
        tgt = self.write("t.json", {"home/desktop": self.entry(type_ratio=1.8, radius_main=12)})
        code, text = self.compare(ref, tgt)
        self.assertIn("type_ratio 3.2→1.8", text)
        self.assertIn("radius_main 4px→12px", text)
        self.assertIn("STATUS: drift", text)

    def test_a_tolerance_can_be_widened(self):
        ref = self.write("r.json", {"home/desktop": self.entry()})
        tgt = self.write("t.json", {"home/desktop": self.entry(rhythm_regularity=60)})
        self.assertIn("STATUS: drift", self.compare(ref, tgt)[1])
        self.assertIn("STATUS: close", self.compare(ref, tgt, "--share-tolerance", "25")[1])

    def test_defects_drift_whatever_the_old_shop_did(self):
        ref = self.write("r.json", {"home/mobile": self.entry(overflow_x=True, h1=2)})
        tgt = self.write("t.json", {"home/mobile": self.entry(overflow_x=True, h1=2)})
        code, text = self.compare(ref, tgt)
        self.assertIn("DEFECT horizontal scroll", text)
        self.assertIn("DEFECT 2 <h1>", text)
        self.assertIn("STATUS: drift", text)

    def test_missing_images_are_a_content_gap_not_a_form_drift(self):
        ref = self.write("r.json", {"category/desktop": self.entry(images=12)})
        tgt = self.write("t.json", {"category/desktop": self.entry(
            images=2, rhythm_regularity=20, image_ratio_dominance=10)})
        code, text = self.compare(ref, tgt)
        self.assertEqual(code, 0, text)
        self.assertIn("CONTENT-GAP category/desktop", text)
        self.assertIn("CONTENT_GAPS=1", text)
        # The other measures still count.
        tgt = self.write("t.json", {"category/desktop": self.entry(images=2, type_ratio=1.5)})
        self.assertIn("STATUS: drift", self.compare(ref, tgt)[1])

    def test_images_present_on_both_sides_are_compared(self):
        ref = self.write("r.json", {"category/desktop": self.entry(images=12)})
        tgt = self.write("t.json", {"category/desktop": self.entry(images=11,
                                                                   image_ratio_dominance=10)})
        code, text = self.compare(ref, tgt)
        self.assertNotIn("CONTENT-GAP", text)
        self.assertIn("STATUS: drift", text)

    def test_a_hollow_side_is_refused(self):
        ref = self.write("r.json", {"home/desktop": self.entry(ok=False)})
        tgt = self.write("t.json", {"home/desktop": self.entry()})
        self.assertIn("STATUS: hollow", self.compare(ref, tgt)[1])

    def test_nothing_in_common_is_no_coverage(self):
        ref = self.write("r.json", {"home/desktop": self.entry()})
        tgt = self.write("t.json", {"home/mobile": self.entry()})
        self.assertIn("STATUS: no-coverage", self.compare(ref, tgt)[1])

    def test_a_file_that_is_not_a_capture_is_bad_args(self):
        bad = os.path.join(self.tmp, "bad.json")
        with open(bad, "w") as fh:
            fh.write("[1, 2]")
        ref = self.write("r.json", {"home/desktop": self.entry()})
        self.assertIn("STATUS: bad-args", self.compare(ref, bad)[1])


if __name__ == "__main__":
    unittest.main()
