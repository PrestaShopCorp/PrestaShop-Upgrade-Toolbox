#!/usr/bin/env python3
"""Tests for scaffold_module.py — a temporary modules folder per test, no shop needed.

The PHP files are syntax-checked with `php -l` when a PHP 8 binary is found (the PHP_BIN
environment variable, then `php` on the PATH); the check is skipped otherwise, and says so.

Run: python3 -I test_scaffold_module.py
"""
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import scaffold_module  # noqa: E402


def php8():
    for candidate in (os.environ.get("PHP_BIN"), shutil.which("php")):
        if not candidate or not os.path.isfile(candidate):
            continue
        out = subprocess.run([candidate, "-r", "echo PHP_MAJOR_VERSION;"], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL).stdout.decode().strip()
        if out.isdigit() and int(out) >= 8:
            return candidate
    return None


def run(argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = scaffold_module.main(argv)
    return code, buf.getvalue()


class Scaffold(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def read(self, *parts):
        with open(os.path.join(self.tmp, *parts), encoding="utf-8") as fh:
            return fh.read()

    def scaffold(self, *extra):
        return run(["shopfeature", "Shop feature", "--dest", self.tmp] + list(extra))

    def test_target_9_with_admin_controller(self):
        code, out = self.scaffold("--admin-controller")
        self.assertEqual(code, 0, out)
        self.assertIn("STATUS: ok", out)
        main = self.read("shopfeature", "shopfeature.php")
        self.assertIn("class Shopfeature extends Module", main)
        self.assertIn("$this->name = 'shopfeature';", main)
        self.assertIn("['min' => '9.0.0', 'max' => _PS_VERSION_]", main)
        self.assertIn("require_once __DIR__ . '/vendor/autoload.php';", main)
        controller = self.read("shopfeature", "src", "Controller", "Admin", "ConfigController.php")
        self.assertIn("extends PrestaShopAdminController", controller)
        self.assertIn("#[AdminSecurity(", controller)
        self.assertIn("Security\\Attribute\\AdminSecurity", controller)
        self.assertIn("_legacy_controller: AdminShopfeatureConfig", self.read("shopfeature", "config",
                                                                              "routes.yml"))

    def test_every_folder_has_a_guard_and_every_php_its_version_check(self):
        self.scaffold("--admin-controller")
        root = os.path.join(self.tmp, "shopfeature")
        for folder, _, files in os.walk(root):
            self.assertIn("index.php", files, folder)
            for f in files:
                if f.endswith(".php") and f != "index.php":
                    with open(os.path.join(folder, f), encoding="utf-8") as fh:
                        self.assertIn("if (!defined('_PS_VERSION_'))", fh.read(), f)

    def test_without_admin_controller_no_route_no_src_controller(self):
        self.scaffold()
        root = os.path.join(self.tmp, "shopfeature")
        self.assertFalse(os.path.exists(os.path.join(root, "config", "routes.yml")))
        self.assertFalse(os.path.exists(os.path.join(root, "src")))

    def test_php_files_parse(self):
        binary = php8()
        if not binary:
            self.skipTest("no PHP 8 binary found: syntax not checked")
        code, out = self.scaffold("--admin-controller")
        self.assertEqual(code, 0, out)
        for folder, _, files in os.walk(self.tmp):
            for f in files:
                if f.endswith(".php"):
                    proc = subprocess.run([binary, "-l", os.path.join(folder, f)],
                                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                    self.assertEqual(proc.returncode, 0, proc.stdout.decode())

    def test_existing_module_is_never_overwritten(self):
        os.makedirs(os.path.join(self.tmp, "shopfeature"))
        with open(os.path.join(self.tmp, "shopfeature", "kept.txt"), "w") as fh:
            fh.write("someone's work")
        code, out = self.scaffold()
        self.assertEqual(code, 1)
        self.assertIn("STATUS: exists", out)
        self.assertEqual(os.listdir(os.path.join(self.tmp, "shopfeature")), ["kept.txt"])

    def test_bad_args(self):
        for argv in (["Shop", "x", "--dest", self.tmp],                       # upper case
                     ["sf", "x", "--dest", self.tmp],                         # too short
                     ["shop_feature", "x", "--dest", self.tmp],
                     ["shopfeature", "x", "--target", "9", "--dest", self.tmp],  # 9 only, no option
                     ["shopfeature", "x", "--dest", self.tmp + "/nope"],
                     ["shopfeature", "it's", "--dest", self.tmp],
                     ["shopfeature", "--dest", self.tmp]):
            code, out = run(argv)
            self.assertEqual((code, out.strip().splitlines()[-1][:16]), (1, "STATUS: bad-args"),
                             argv)


if __name__ == "__main__":
    unittest.main(verbosity=2)
