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
* `test_override_statuses` — NEW / EXTEND / REPLACE / IDENTICAL on a crafted override, plus the
  three flags a file listing never shows (silent core replacement, module block, orphan block).
* `OverrideSharedStatements` — EXTEND or REPLACE decided on the statements shared with the core
  method, not on length, in both directions: a long wrapper is not a copy, and a short partial copy
  that calls parent:: in one branch is not a wrapper, even when it shares little with the core. And
  an override that adds only a constant is flagged, not invisible.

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
        rc, st, _ = run("core-diff.py", "--vanilla", self.v, "--shop", self.s)
        self.assertEqual((rc, st), (1, "no-version"))
        rc, st, _ = run("core-diff.py", "--vanilla", self.v, "--shop", self.s, "--expect-version", "1.6.1.24")
        self.assertEqual(st, "diffed")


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


# A core method long enough for both rules to be told apart: under the length rule, any override
# method shorter than 60 % of it that calls parent:: was EXTEND.
CORE_TOTAL = """
<?php
class BasketCore
{
    public function total($withTax = true)
    {
        $sum = 0;
        $count = 0;
        foreach ($this->lines as $line) {
            $price = $line['price'] * $line['qty'];
            if ($withTax) {
                $price = $price * (1 + $line['rate']);
            }
            if ($line['discount']) {
                $price = $price - $line['discount'];
            }
            $sum += $price;
            $count++;
        }
        if ($count === 0) {
            return 0;
        }
        if ($this->free) {
            $sum = 0;
        }
        $sum = round($sum, 2);
        Hook::exec('actionTotal', ['sum' => &$sum]);
        $this->cache['total'] = $sum;
        return $sum;
    }
}
"""


class OverrideSharedStatements(unittest.TestCase):
    """EXTEND / REPLACE on the statements shared with the core method. Every test below failed on
    the length rule (EXTEND = calls parent:: and shorter than 60 % of the core method), except
    `test_full_copy_with_parent_stays_replace`, `test_guard_repeating_the_core_arguments_is_replace`,
    `test_parent_in_one_branch_sharing_nothing_stays_extend`, the three tests on early returns
    that stay EXTEND and `test_a_closed_block_still_ends_the_branch`, which pin what the new rule
    must not change."""

    def map(self, core_rel, core, ovr_rel, ovr, core_in_shop=False):
        self.assertTrue(PHP, "no PHP CLI found: set PHP=/path/to/php (this test does not skip)")
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        v, s = os.path.join(tmp, "v"), os.path.join(tmp, "s")
        os.makedirs(v)
        write(s if core_in_shop else v, core_rel, core)
        write(s, ovr_rel, ovr)
        m, f = os.path.join(tmp, "m.tsv"), os.path.join(tmp, "f.tsv")
        rc, st, kv = run("override-map.py", "--vanilla", v, "--shop", s, "--php", PHP,
                         "--methods-out", m, "--files-out", f)
        self.assertEqual((rc, st), (0, "mapped"))
        with open(m, encoding="utf-8") as fh:
            methods = {l.split("\t")[3]: l.split("\t")[4] for l in fh.read().splitlines()[1:]}
        with open(f, encoding="utf-8") as fh:
            head, row = [l.split("\t") for l in fh.read().splitlines()[:2]]
        return methods, dict(zip(head, row)), "\n".join(kv.get("FLAG", []))

    def basket(self, body):
        return self.map("classes/Basket.php", CORE_TOTAL, "override/classes/Basket.php",
                        "<?php\nclass Basket extends BasketCore\n{\n"
                        "    public function total($withTax = true)\n" + body + "}\n")

    def test_override_with_only_a_constant_is_flagged(self):
        _, row, flags = self.map(
            "classes/pdf/PDF.php", "<?php\nclass PDFCore { public function render() { return 1; } }\n",
            "override/classes/pdf/PDF.php", "<?php\nclass PDF extends PDFCore { const TEMPLATE_X = 'X'; }\n")
        self.assertIn("NO_METHOD\toverride/classes/pdf/PDF.php\tconstants: TEMPLATE_X", flags)
        self.assertEqual((row["methods"], row["constants"]), ("0", "1"))

    def test_empty_override_is_flagged_too(self):
        _, _, flags = self.map(
            "classes/pdf/PDF.php", "<?php\nclass PDFCore { public function render() { return 1; } }\n",
            "override/classes/pdf/PDF.php", "<?php\nclass PDF extends PDFCore { }\n")
        self.assertIn("NO_METHOD\toverride/classes/pdf/PDF.php\tconstants: none; properties: none", flags)

    def test_long_wrapper_sharing_almost_nothing_is_extend(self):
        # Calls the parent, then enriches its rows at length; shares only `return $rows;` with the
        # core method. Also the shape of a real wrapper that adds a column to invoice rows.
        core = """
        <?php
        class InvoiceCore {
            public function getRows($a = false) {
                $rows = Db::getInstance()->executeS('SELECT 1');
                foreach ($rows as &$r) { $r['x'] = 1; }
                return $rows;
            }
        }
        """
        extra = "".join("        $extra%d = Db::getInstance()->getValue('SELECT %d');\n"
                        "        $rows[0]['k%d'] = $extra%d;\n" % (i, i, i, i) for i in range(1, 7))
        ovr = ("<?php\nclass Invoice extends InvoiceCore {\n    public function getRows($a = false) {\n"
               "        $rows = parent::getRows($a);\n" + extra + "        return $rows;\n    }\n}\n")
        methods, _, _ = self.map("classes/Invoice.php", core, "override/classes/Invoice.php", ovr)
        self.assertEqual(methods, {"getRows": "EXTEND"})

    def test_full_copy_with_parent_stays_replace(self):
        copy = CORE_TOTAL.split("public function total($withTax = true)\n", 1)[1].rsplit("}", 1)[0]
        copy = copy.replace("$line['rate']", "$line['rate'] * 2").replace(
            "Hook::exec('actionTotal', ['sum' => &$sum]);", "parent::notify($sum);")
        methods, _, _ = self.basket(copy)
        self.assertEqual(methods, {"total": "REPLACE"})

    def test_trimmed_copy_with_parent_is_replace(self):
        methods, _, _ = self.basket("""
    {
        $sum = 0;
        $count = 0;
        foreach ($this->lines as $line) {
            $price = $line['price'] * $line['qty'];
            $sum += $price;
            $count++;
        }
        $sum = round($sum, 2) + parent::shippingTotal();
        $this->cache['total'] = $sum;
        return $sum;
    }
""")
        self.assertEqual(methods, {"total": "REPLACE"})

    def test_partial_copy_with_parent_in_one_branch_is_not_extend(self):
        methods, _, _ = self.basket("""
    {
        if (!$withTax) {
            return parent::total($withTax);
        }
        $sum = 0;
        $count = 0;
        foreach ($this->lines as $line) {
            $price = $line['price'] * $line['qty'];
            $sum += $price * 1.2;
            $count++;
        }
        $sum = round($sum, 2);
        return $sum;
    }
""")
        self.assertEqual(methods, {"total": "REPLACE"})

    def test_short_partial_copy_with_parent_in_one_branch_is_replace(self):
        # 🔴 Shares only 17 % of the core's statements, under the threshold: the share alone said
        # EXTEND. parent:: is called in one branch only, so the other paths run a partial copy.
        methods, _, _ = self.basket("""
    {
        if (!$withTax) {
            return parent::total($withTax);
        }
        $sum = 0;
        foreach ($this->lines as $line) {
            $price = $line['price'] * $line['qty'];
            $sum += $price * 1.2;
        }
        return round($sum, 2);
    }
""")
        self.assertEqual(methods, {"total": "REPLACE"})

    def test_parent_in_a_braceless_branch_is_a_branch(self):
        methods, _, _ = self.basket("""
    {
        if (!$withTax) return parent::total($withTax);
        $sum = 0;
        foreach ($this->lines as $line) {
            $sum += $line['price'] * $line['qty'] * 1.2;
        }
        return $sum;
    }
""")
        self.assertEqual(methods, {"total": "REPLACE"})

    def test_parent_in_one_branch_sharing_nothing_stays_extend(self):
        # The other branch is the override's own code, not a copy of the core: nothing to drift.
        methods, _, _ = self.basket("""
    {
        if (!$this->custom) {
            return parent::total($withTax);
        }
        return $this->customTotal($withTax);
    }
""")
        self.assertEqual(methods, {"total": "EXTEND"})

    def test_partial_copy_that_returns_before_parent_is_replace(self):
        # 🔴 The mirror of the one-branch case: parent:: is at the top level, but the first path
        # returns a partial copy (17 % of the core, under the threshold) before reaching it.
        methods, _, _ = self.basket("""
    {
        if ($withTax) {
            $sum = 0;
            foreach ($this->lines as $line) {
                $price = $line['price'] * $line['qty'];
                $sum += $price * 1.2;
            }
            return round($sum, 2);
        }
        return parent::total($withTax);
    }
""")
        self.assertEqual(methods, {"total": "REPLACE"})

    def test_parent_in_a_nested_branch_does_not_cover_the_return_after_it(self):
        methods, _, _ = self.basket("""
    {
        if ($withTax) {
            if ($this->free) {
                return parent::total($withTax);
            }
            $sum = 0;
            foreach ($this->lines as $line) {
                $sum += $line['price'] * $line['qty'] * 1.2;
            }
            return $sum;
        }
        return parent::total($withTax);
    }
""")
        self.assertEqual(methods, {"total": "REPLACE"})

    def test_early_return_sharing_nothing_stays_extend(self):
        methods, _, _ = self.basket("""
    {
        if ($this->custom) {
            return $this->customTotal($withTax);
        }
        return parent::total($withTax);
    }
""")
        self.assertEqual(methods, {"total": "EXTEND"})

    def test_early_returns_that_call_parent_stay_extend(self):
        # Every path calls parent::, in the return itself or before it. `return $sum;` is shared
        # with the core, so the share alone does not settle it.
        methods, _, _ = self.basket("""
    {
        if ($this->guest) {
            return parent::total(false);
        }
        if (!$withTax) {
            $sum = parent::total(false);
            $this->log($sum);
            return $sum;
        }
        $sum = parent::total(true);
        $this->log($sum);
        return $sum;
    }
""")
        self.assertEqual(methods, {"total": "EXTEND"})

    def test_return_of_a_closure_is_not_an_early_return(self):
        methods, _, _ = self.basket("""
    {
        if ($withTax) {
            usort($this->lines, function ($a, $b) {
                return $a['qty'] - $b['qty'];
            });
        }
        $sum = parent::total($withTax);
        $this->log($sum);
        return $sum;
    }
""")
        self.assertEqual(methods, {"total": "EXTEND"})

    def test_plain_returns_are_not_a_copy(self):
        # A guard that returns `false`, then calls parent::, on a core method that also has
        # `return false;` (and the same for the other plain returns): nothing is copied.
        for ret in ("return;", "return false;", "return TRUE;", "return null;"):
            core = """<?php
class BasketCore
{
    public function check($id)
    {
        if (!$id) {
            %s
        }
        $this->load($id);
        $this->touch();
        return $this->valid;
    }
}
""" % ret
            ovr = """<?php
class Basket extends BasketCore
{
    public function check($id)
    {
        if ($this->locked) {
            %s
        }
        return parent::check($id);
    }
}
""" % ret
            with self.subTest(ret):
                methods, _, _ = self.map("classes/Basket.php", core, "override/classes/Basket.php", ovr)
                self.assertEqual(methods, {"check": "EXTEND"})

    def test_a_brace_inside_a_condition_does_not_end_the_branch(self):
        # 🔴 The `}` of a closure or of "{$x}" is not the end of a statement: what follows is still
        # the branch, and the other path is a partial copy.
        for cond in ("if ($this->any(function ($l) { return $l['free']; })) { return parent::total($withTax); }",
                     "if ($this->mode == \"{$this->free}\") return parent::total($withTax);",
                     "if ($this->mode == \"${mode}\") return parent::total($withTax);",
                     "if ($withTax) $this->label = \"{$this->free}\" . parent::total($withTax);",
                     "if ($withTax) $this->label = new class { public $a; } . parent::total($withTax);"):
            with self.subTest(cond):
                methods, _, _ = self.basket("""
    {
        %s
        $sum = 0;
        foreach ($this->lines as $line) {
            $sum += $line['price'] * $line['qty'] * 1.2;
        }
        return $sum;
    }
""" % cond)
                self.assertEqual(methods, {"total": "REPLACE"})

    def test_a_closed_block_still_ends_the_branch(self):
        # The counterpart: after the `}` of a real block, parent:: is on every path again.
        methods, _, _ = self.basket("""
    {
        if ($this->mode == "{$this->free}") {
            $this->names = array_map(function ($l) { return $l['name']; }, $this->lines);
        }
        $sum = parent::total($withTax);
        $this->log($sum);
        return $sum;
    }
""")
        self.assertEqual(methods, {"total": "EXTEND"})

    def test_a_property_named_parent_is_not_a_parent_call(self):
        # 🔴 `$c->parent` reads a property: this method never calls the core.
        for read in ("$this->log($this->parent);", "$this->log($this->parent->id);", "$this->log(self::parent);"):
            with self.subTest(read):
                methods, _, _ = self.basket("""
    {
        %s
        $sum = 0;
        foreach ($this->lines as $line) {
            $sum += $line['price'] * $line['qty'] * 1.2;
        }
        return $sum;
    }
""" % read)
                self.assertEqual(methods, {"total": "REPLACE"})

    def test_a_property_named_parent_does_not_cover_an_early_return(self):
        methods, _, _ = self.basket("""
    {
        if ($withTax) {
            $this->log($this->parent);
            $sum = 0;
            foreach ($this->lines as $line) {
                $sum += $line['price'] * $line['qty'] * 1.2;
            }
            return $sum;
        }
        return parent :: total($withTax);
    }
""")
        self.assertEqual(methods, {"total": "REPLACE"})

    def test_constructor_that_adds_a_field_then_calls_parent_is_extend(self):
        # Real shape: the core constructor sets a default then calls its own parent; the override
        # declares one more field, then calls the core. `parent::__construct($id);` reads the same
        # on both sides and means two different methods: it is not a shared statement.
        core = """
        <?php
        class MemberCore extends ObjectModel {
            public function __construct($id = null) {
                $this->id_group = (int) Settings::get('DEFAULT_GROUP');
                parent::__construct($id);
            }
        }
        """
        ovr = """
        <?php
        class Member extends MemberCore {
            public function __construct($id = null) {
                static::$definition['fields']['note'] = ['type' => self::TYPE_STRING, 'size' => 250];
                parent::__construct($id);
            }
        }
        """
        methods, _, _ = self.map("classes/Member.php", core, "override/classes/Member.php", ovr)
        self.assertEqual(methods, {"__construct": "EXTEND"})

    def test_form_wrapper_that_reworks_the_parent_result_is_extend(self):
        # Real shape: takes the form built by the core, removes two fields outside one flow, inserts
        # one after a given field, moves a group of fields.
        core = """
        <?php
        class SignupFormCore {
            public function getFormat() {
                $format = [];
                $format['id'] = $this->field('id');
                $format['firstname'] = $this->field('firstname');
                $format['lastname'] = $this->field('lastname');
                $format['email'] = $this->field('email');
                if ($this->b2b) {
                    $format['company'] = $this->field('company');
                    $format['vat'] = $this->field('vat');
                }
                return $this->addConstraints($format);
            }
        }
        """
        ovr = """
        <?php
        class SignupForm extends SignupFormCore {
            public function getFormat() {
                $format = parent::getFormat();
                if (!Tools::getValue('pro')) {
                    unset($format['company'], $format['vat']);
                }
                $note = (new FormField())->setName('note');
                $position = array_search('email', array_keys($format));
                if ($position === false) {
                    $format['note'] = $note;
                } else {
                    $format = array_slice($format, 0, $position, true) + ['note' => $note]
                        + array_slice($format, $position, null, true);
                }
                $moved = [];
                foreach (array_keys($format) as $key) {
                    if (strpos($key, 'extra_') === 0) {
                        $moved[$key] = $format[$key];
                        unset($format[$key]);
                    }
                }
                return $format + $moved;
            }
        }
        """
        methods, _, _ = self.map("classes/form/SignupForm.php", core,
                                 "override/classes/form/SignupForm.php", ovr)
        self.assertEqual(methods, {"getFormat": "EXTEND"})

    def test_guard_repeating_the_core_arguments_is_replace(self):
        # Real shape, and the limit of the rule: a guard that blocks a case, then calls the parent,
        # but first reads the hook's arguments and loads the model exactly as the core method does.
        # It shares more than 30 % of the core's statements, which a partial copy does too: it stays
        # REPLACE, read by hand. A wrapper read as REPLACE costs a reading; a copy read as EXTEND
        # would drift silently.
        core = """
        <?php
        class Carrierx extends Module {
            public function hookActionValidateStep($params) {
                $cart = $params['cart'];
                $cookie = $params['cookie'];
                $model = CarrierxCart::load((int) $cart->id);
                if ($model !== null) {
                    $res = $model->check();
                    $params['completed'] = !isset($res['error']);
                    if (isset($res['error'])) {
                        $cookie->carrierxError = $res['error'];
                    }
                }
                return true;
            }
        }
        """
        ovr = """
        <?php
        class CarrierxOverride extends Carrierx {
            public function hookActionValidateStep($params) {
                $cart = $params['cart'];
                $cookie = $params['cookie'];
                if (CarrierxCarrier::isOurs((int) $cart->id_carrier)) {
                    $model = CarrierxCart::load((int) $cart->id);
                    if ($model !== null && $model->weight() > self::MAX_KG) {
                        $params['completed'] = false;
                        $cookie->carrierxError = 'too heavy';
                        return true;
                    }
                }
                return parent::hookActionValidateStep($params);
            }
        }
        """
        methods, _, _ = self.map("modules/carrierx/carrierx.php", core,
                                 "override/modules/carrierx/carrierx.php", ovr, core_in_shop=True)
        self.assertEqual(methods, {"hookActionValidateStep": "REPLACE"})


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
