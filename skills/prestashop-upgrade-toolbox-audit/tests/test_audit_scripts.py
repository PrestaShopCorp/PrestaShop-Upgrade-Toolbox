#!/usr/bin/env python3
"""Tests for core-diff.py and override-map.py — built trees in a temp dir, no shop, no network.

Every control in this ecosystem ships with its proven failure case
(prestashop-upgrade-toolbox-core/references/control-self-audit.md). The cases that matter:

* `test_reformatting_is_not_a_change` — the defect these scripts exist for. A file whose braces
  moved and whose comments changed counted hundreds of "modified lines" with `diff -w`; it must
  count ZERO statements here, or the size of the customisation is inflated again.
* `test_real_change_is_counted` — the other side: a changed condition buried in a reformatted
  file must still be found. A normaliser that hides real changes is worse than none.
* `test_version_mismatch_refuses` / `test_unknown_version_refuses` — a diff against the wrong
  release looks perfectly plausible; the script must refuse rather than measure.
* `test_17_default_dirs_read_src` / `test_admin_folders_are_paired` — the 1.6 directory list on a
  1.7+ tree, or a renamed admin folder, left real core changes unmeasured under a `diffed` status.
* `test_unknown_dir_refuses` / `test_nothing_compared_refuses` / `test_ambiguous_admin_refuses` —
  a run that compared nothing, or the wrong admin folder, must not end `diffed`.
* `test_override_statuses` — NEW / EXTEND / REPLACE / IDENTICAL on a crafted override, plus the
  three flags a file listing never shows (silent core replacement, module block, orphan block).

override-map needs a PHP CLI with the tokenizer: set PHP=/path/to/php if `php` is not on PATH.
Without one, the override test FAILS (it does not skip): a skipped control is a control that cannot
fail.

Run: python3 test_audit_scripts.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")
PHP = os.environ.get("PHP") or shutil.which("php")


def write(root, rel, text):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(textwrap.dedent(text))


def run(script, *args):
    r = subprocess.run([sys.executable, os.path.join(SCRIPTS, script)] + list(args), capture_output=True, text=True)
    kv = {}
    for line in r.stdout.splitlines():
        if "=" in line and not line.startswith("STATUS"):
            k, v = line.split("=", 1)
            kv.setdefault(k, []).append(v)
    status = [l for l in r.stdout.splitlines() if l.startswith("STATUS: ")]
    return r.returncode, (status[-1].split()[1] if status else None), kv


VANILLA_FILE = """
<?php
/* licence header 2007-2017 */
class Foo
{
    public function bar($a)
    {
        if ($a > 1) {
            return $a;
        }
        return 0;
    }
}
"""
REFORMATTED = """
<?php
/* licence header 2007-2018, rewritten */
class Foo {
    public function bar($a) {
        // a new comment
        if ($a > 1) { return $a; }
        return 0;
    }
}
"""
CHANGED = REFORMATTED.replace("$a > 1", "$a > 2")


class CoreDiff(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.v, self.s = os.path.join(self.tmp, "v"), os.path.join(self.tmp, "s")
        write(self.v, "install/install_version.php", "<?php define('_PS_INSTALL_VERSION_', '1.6.1.24');")
        write(self.s, "config/settings.inc.php", "<?php define('_PS_VERSION_', '1.6.1.24');")
        write(self.v, "classes/Foo.php", VANILLA_FILE)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_reformatting_is_not_a_change(self):
        write(self.s, "classes/Foo.php", REFORMATTED)
        rc, st, kv = run("core-diff.py", "--vanilla", self.v, "--shop", self.s)
        self.assertEqual((rc, st), (0, "diffed"))
        self.assertEqual(kv["FILES_DIFFERENT_BYTES"], ["1"])
        self.assertEqual(kv["FILES_COMMENT_OR_FORMAT_ONLY"], ["1"])
        self.assertEqual(kv["STATEMENTS_CHANGED"], ["0"])

    def test_real_change_is_counted(self):
        write(self.s, "classes/Foo.php", CHANGED)
        rc, st, kv = run("core-diff.py", "--vanilla", self.v, "--shop", self.s)
        self.assertEqual(st, "diffed")
        self.assertEqual(kv["FILES_CHANGED"], ["1"])
        self.assertEqual(kv["STATEMENTS_CHANGED"], ["2"])  # one statement removed, one added

    def test_version_mismatch_refuses(self):
        write(self.s, "config/settings.inc.php", "<?php define('_PS_VERSION_', '1.6.1.20');")
        write(self.s, "classes/Foo.php", CHANGED)
        rc, st, _ = run("core-diff.py", "--vanilla", self.v, "--shop", self.s)
        self.assertEqual((rc, st), (1, "version-mismatch"))

    def test_unknown_version_refuses(self):
        os.remove(os.path.join(self.s, "config/settings.inc.php"))
        write(self.s, "classes/Foo.php", CHANGED)
        rc, st, _ = run("core-diff.py", "--vanilla", self.v, "--shop", self.s)
        self.assertEqual((rc, st), (1, "no-version"))
        rc, st, _ = run("core-diff.py", "--vanilla", self.v, "--shop", self.s, "--expect-version", "1.6.1.24")
        self.assertEqual(st, "diffed")

    def test_unknown_dir_refuses(self):
        write(self.s, "classes/Foo.php", CHANGED)
        rc, st, kv = run("core-diff.py", "--vanilla", self.v, "--shop", self.s, "--dirs", "clases")
        self.assertEqual((rc, st), (1, "nothing-compared"))
        self.assertEqual(kv["MISSING_DIR"], ["clases"])

    def test_nothing_compared_refuses(self):
        os.remove(os.path.join(self.v, "classes/Foo.php"))
        write(self.v, "controllers/X.php", VANILLA_FILE)
        write(self.s, "classes/Foo.php", CHANGED)
        rc, st, _ = run("core-diff.py", "--vanilla", self.v, "--shop", self.s)
        self.assertEqual((rc, st), (1, "nothing-compared"))


def admin(root, name, page):
    write(root, name + "/index.php", "<?php")
    write(root, name + "/init.php", "<?php")
    write(root, name + "/themes/default/template/page.tpl", page)


class CoreDiff17(unittest.TestCase):
    """A 1.7+ tree: Core/ and Adapter/ live under src/, the admin folder is renamed."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.v, self.s = os.path.join(self.tmp, "v"), os.path.join(self.tmp, "s")
        for t in (self.v, self.s):
            write(t, "app/AppKernel.php", "<?php class AppKernel { const VERSION = '1.7.8.11'; }")
            write(t, "classes/C.php", "<?php class C {}")
            write(t, "src/Adapter/A.php", VANILLA_FILE)
        write(self.v, "install/install_version.php", "<?php define('_PS_INSTALL_VERSION_', '1.7.8.11');")
        # the install folder, renamed or not, has index.php and init.php too: not an admin folder
        write(self.s, "install_done/index.php", "<?php")
        write(self.s, "install_done/init.php", "<?php")
        write(self.s, "install_done/theme/view.php", "<?php")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_17_default_dirs_read_src(self):
        write(self.s, "src/Adapter/A.php", CHANGED)
        rc, st, kv = run("core-diff.py", "--vanilla", self.v, "--shop", self.s)
        self.assertEqual((rc, st), (0, "diffed"))
        self.assertIn("src", kv["DIRS"][0].split(","))
        self.assertEqual(kv["FILES_CHANGED"], ["1"])
        self.assertTrue(kv["FILE"][0].endswith("src/Adapter/A.php"))

    def test_admin_folders_are_paired(self):
        admin(self.v, "admin", "<div>{$a}</div>")
        admin(self.s, "admin123abc", "<div>{$a}{$b}</div>")
        rc, st, kv = run("core-diff.py", "--vanilla", self.v, "--shop", self.s)
        self.assertEqual((rc, st), (0, "diffed"))
        self.assertEqual(kv["ADMIN_DIR"], ["admin123abc -> admin"])
        self.assertEqual(kv["FILES_CHANGED"], ["1"])
        self.assertTrue(kv["FILE"][0].endswith("admin123abc/themes/default/template/page.tpl"))
        self.assertNotIn("ADDED", kv)

    def test_ambiguous_admin_refuses(self):
        admin(self.v, "admin", "<div>{$a}</div>")
        admin(self.s, "admin123abc", "<div>{$a}{$b}</div>")
        admin(self.s, "admin_old", "<div>{$a}</div>")
        rc, st, _ = run("core-diff.py", "--vanilla", self.v, "--shop", self.s)
        self.assertEqual((rc, st), (1, "admin-unknown"))
        rc, st, kv = run("core-diff.py", "--vanilla", self.v, "--shop", self.s, "--admin-dir", "admin123abc")
        self.assertEqual((rc, st), (0, "diffed"))
        self.assertEqual(kv["FILES_CHANGED"], ["1"])


CORE_CART = """
<?php
class CartCore
{
    public function a() { $x = 1; $y = 2; $z = 3; $w = 4; return $x + $y + $z + $w; }
    public function b() { return 1; }
    public function c() { $x = 1; return $x; }
}
"""
OVR_CART = """
<?php
/*
* module: somemodule
*/
/*
* module: goneaway
*/
class Cart extends CartCore
{
    public function a() { return parent::a() + 1; }
    public function b() { return 1; }
    public function c() { $x = 2; return $x; }
    public function d() { return 'new'; }
}
"""


class OverrideMap(unittest.TestCase):
    def test_override_statuses(self):
        self.assertTrue(PHP, "no PHP CLI found: set PHP=/path/to/php (this test does not skip)")
        tmp = tempfile.mkdtemp()
        try:
            v, s = os.path.join(tmp, "v"), os.path.join(tmp, "s")
            write(v, "classes/Cart.php", CORE_CART)
            write(s, "override/classes/Cart.php", OVR_CART)
            write(s, "override/classes/Silent.php", "<?php\nclass SilentCore extends ObjectModel { public function f() { return 1; } }\n")
            write(s, "modules/somemodule/somemodule.php", "<?php class SomeModule {}")
            out = os.path.join(tmp, "m.tsv")
            rc, st, kv = run("override-map.py", "--vanilla", v, "--shop", s, "--php", PHP, "--methods-out", out)
            self.assertEqual((rc, st), (0, "mapped"))
            with open(out, encoding="utf-8") as fh:
                lines = fh.read().splitlines()[1:]
            status = {l.split("\t")[3]: l.split("\t")[4] for l in lines if "/Cart.php" in l}
            self.assertEqual(status, {"a": "EXTEND", "b": "IDENTICAL", "c": "REPLACE", "d": "NEW"})
            flags = "\n".join(kv.get("FLAG", []))
            self.assertIn("SILENT_CORE_REPLACEMENT\toverride/classes/Silent.php", flags)
            self.assertIn("MODULE_BLOCK\toverride/classes/Cart.php\tmodule somemodule", flags)
            self.assertIn("ORPHAN_MODULE_BLOCK\toverride/classes/Cart.php\tmodule goneaway", flags)
        finally:
            shutil.rmtree(tmp)

    def test_no_php_refuses(self):
        tmp = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(tmp, "s", "override")); os.makedirs(os.path.join(tmp, "v"))
            rc, st, _ = run("override-map.py", "--vanilla", os.path.join(tmp, "v"), "--shop", os.path.join(tmp, "s"), "--php", "/nonexistent/php")
            self.assertEqual((rc, st), (1, "no-php"))
        finally:
            shutil.rmtree(tmp)


class CoverageCheck(unittest.TestCase):
    """coverage-check.py: an item cited by no report must be listed; a cited one must not."""

    def _shop(self, tmp):
        shop = os.path.join(tmp, "shop")
        for d in ("modules/acmepay", "modules/acmestock", "modules/cart", "override/classes",
                  "docs", "scripts/php", "scripts/sql/migrate"):
            os.makedirs(os.path.join(shop, d), exist_ok=True)
        write(shop, "override/classes/Order.php", "<?php class Order extends OrderCore {}")
        write(shop, "docs/release.md", "how we deploy")
        write(shop, "scripts/php/purge_old_rules.php", "<?php")
        write(shop, "scripts/sql/migrate/2024-01-01.sql", "-- history, not a job")
        write(shop, "PATCHES.md", "patched modules")
        write(shop, "config/config.inc.php", "<?php")      # a PrestaShop tree, not an empty folder
        return shop

    def test_uncited_item_is_listed(self):
        tmp = tempfile.mkdtemp()
        try:
            shop = self._shop(tmp)
            rep = os.path.join(tmp, "rep")
            # cites everything EXCEPT the docs file and the acmestock module; `cartrule` must not cite `cart`
            write(rep, "a.md", "acmepay Order purge_old_rules PATCHES cartrule modules override docs scripts shop")
            rc, st, out = run("coverage-check.py", "--shop", shop, "--reports", rep)
            self.assertEqual((rc, st), (1, "gaps"))           # gaps is a failure, exit 1
            self.assertIn("modules\tacmestock", out["UNCITED"])
            self.assertIn("modules\tcart", out["UNCITED"])
            self.assertIn("docs\trelease.md", out["UNCITED"])
            self.assertNotIn("modules\tacmepay", out["UNCITED"])
            self.assertFalse(any("2024-01-01" in u for u in out["UNCITED"]))  # migration history is skipped
        finally:
            shutil.rmtree(tmp)

    def test_empty_tree_is_not_covered(self):
        # An empty or wrong tree has nothing uncited — which is not "covered".
        tmp = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(tmp, "empty"))
            write(os.path.join(tmp, "rep"), "a.md", "anything")
            rc, st, out = run("coverage-check.py", "--shop", os.path.join(tmp, "empty"),
                              "--reports", os.path.join(tmp, "rep"))
            self.assertEqual((rc, st), (1, "no-coverage"))
        finally:
            shutil.rmtree(tmp)

    def test_all_cited_is_covered(self):
        tmp = tempfile.mkdtemp()
        try:
            shop = self._shop(tmp)
            rep = os.path.join(tmp, "rep")
            write(rep, "a.md", "acmepay acmestock cart Order release purge_old_rules PATCHES "
                               "modules override docs scripts config")
            tables = os.path.join(tmp, "tables.txt")
            write(tmp, "tables.txt", "supplier_stock\t194376\n")
            write(rep, "b.md", "the supplier_stock table")
            rc, st, out = run("coverage-check.py", "--shop", shop, "--reports", rep, "--items", f"tables={tables}")
            self.assertEqual((rc, st), (0, "covered"), out)
            self.assertEqual(out["ITEMS_TABLES"], ["1"])
        finally:
            shutil.rmtree(tmp)

    def test_strip_prefix_accepts_unprefixed_table(self):
        tmp = tempfile.mkdtemp()
        try:
            shop = self._shop(tmp)
            rep = os.path.join(tmp, "rep")
            write(rep, "a.md", "the orders table; the Db override")
            write(tmp, "tables.txt", "px_orders\n")
            tables = os.path.join(tmp, "tables.txt")
            write(shop, "override/classes/db/Db.php", "<?php class Db extends DbCore {}")
            _, _, out = run("coverage-check.py", "--shop", shop, "--reports", rep, "--items", f"tables={tables}")
            self.assertIn("tables\tpx_orders", out["UNCITED"])
            self.assertNotIn("overrides\tDb", out["UNCITED"])  # two-letter names are matched too
            _, _, out = run("coverage-check.py", "--shop", shop, "--reports", rep, "--items", f"tables={tables}",
                            "--strip-prefix", "px_")
            self.assertEqual(out["UNCITED_TABLES"], ["0"])
        finally:
            shutil.rmtree(tmp)

    def test_an_items_list_kept_with_the_reports_does_not_cite_itself(self):
        tmp = tempfile.mkdtemp()
        try:
            shop = self._shop(tmp)
            rep = os.path.join(tmp, "rep")
            write(rep, "a.md", "acmepay acmestock cart Order release purge_old_rules PATCHES "
                               "modules override docs scripts config")
            write(rep, "config_keys.txt", "PS_SECRET_FLAG\n")
            keys = os.path.join(rep, "config_keys.txt")
            rc, st, out = run("coverage-check.py", "--shop", shop, "--reports", rep,
                              "--items", f"config={keys}")
            self.assertEqual((rc, st), (1, "gaps"))
            self.assertIn("config\tPS_SECRET_FLAG", out["UNCITED"])
        finally:
            shutil.rmtree(tmp)

    def test_a_numeric_name_is_never_cited_by_a_number(self):
        tmp = tempfile.mkdtemp()
        try:
            shop = self._shop(tmp)
            rep = os.path.join(tmp, "rep")
            write(rep, "a.md", "acmepay acmestock cart Order release purge_old_rules PATCHES "
                               "modules override docs scripts config — 12 modules reviewed")
            write(tmp, "keys.txt", "12\n")
            rc, st, out = run("coverage-check.py", "--shop", shop, "--reports", rep,
                              "--items", f"config={os.path.join(tmp, 'keys.txt')}")
            self.assertEqual((rc, st), (1, "gaps"))
            self.assertIn("config\t12", out["UNCITED"])
        finally:
            shutil.rmtree(tmp)

    def test_no_reports_refuses(self):
        tmp = tempfile.mkdtemp()
        try:
            shop = self._shop(tmp)
            rep = os.path.join(tmp, "empty"); os.makedirs(rep)
            rc, st, _ = run("coverage-check.py", "--shop", shop, "--reports", rep)
            self.assertEqual((rc, st), (1, "no-reports"))
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main(verbosity=2)
