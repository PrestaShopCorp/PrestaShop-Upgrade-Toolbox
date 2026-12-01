#!/usr/bin/env python3
"""Stubbed tests for capture-metrics.py / compare-captures.py and capture-sets.py /
compare-sets.py — no database, no container.

The SQL client is a fake executable reading stdin, so the failures that matter can be forced: a
query that returns nothing, and two captures that do not declare the same metrics. Both used to
be SILENT PASSES (prestashop-upgrade-toolbox-core/references/control-self-audit.md), which is the whole
reason capture and compare are separate scripts and why each of them refuses rather than warns.

Run: python3 -I test_capture_compare.py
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
CAPTURE = os.path.join(SCRIPTS, "capture-metrics.py")
COMPARE = os.path.join(SCRIPTS, "compare-captures.py")
CAPTURE_SETS = os.path.join(SCRIPTS, "capture-sets.py")
COMPARE_SETS = os.path.join(SCRIPTS, "compare-sets.py")

# Prints a deterministic value per query, or nothing when the query mentions the sentinel.
FAKE_SQL = r'''
import sys, zlib
q = sys.stdin.read()
if "RETURNS_NOTHING" not in q:
    print(zlib.crc32(q.encode()))
'''
# Echoes the query it received on one line, so a capture holds the SQL as executed.
ECHO_SQL = r'''
import sys
print(sys.stdin.read().replace("\n", " "))
'''
# Fails three named queries with the client's own message on stderr.
MULTI_SQL = r'''
import sys
q = sys.stdin.read()
for key, msg in (("BROKEN_A", "ERROR 1054: Unknown column 'locale'"),
                 ("BROKEN_B", "ERROR 1146: Table 'x.translation' doesn't exist"),
                 ("BROKEN_C", "ERROR 1146: Table 'x.feature_flag' doesn't exist")):
    if key in q:
        sys.stderr.write(msg + "\n")
        sys.exit(1)
print(42)
'''
# Returns MANY rows, read from the files named by the environment, so each case picks its world.
FAKE_ROWS = r'''
import os, sys
q = sys.stdin.read()
if "EMPTY" in q:
    sys.exit(0)
for word, var in (("tables", "FAKE_TABLES"), ("columns", "FAKE_COLUMNS")):
    if word in q:
        sys.stdout.write(open(os.environ[var]).read())
        break
'''


def status_of(out):
    found = re.findall(r"^STATUS: ([a-z0-9-]+)", out, re.M)
    return found[-1] if found else None


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = dict(os.environ)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def p(self, *parts):
        return os.path.join(self.tmp, *parts)

    def write(self, name, text):
        with open(self.p(name), "w", encoding="utf-8") as fh:
            fh.write(text)
        return self.p(name)

    def read(self, name):
        with open(self.p(name), encoding="utf-8") as fh:
            return fh.read()

    def fake(self, name, source):
        """A fake client, as a command line for --sql-cmd."""
        return shlex.quote(sys.executable) + " " + shlex.quote(self.write(name + ".py", source))

    def run_script(self, script, *args):
        proc = subprocess.run([sys.executable, script] + list(args), stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, env=self.env)
        return proc.returncode, proc.stdout.decode("utf-8", "replace")

    def expect(self, status, rc, script, *args):
        code, out = self.run_script(script, *args)
        self.assertEqual((status_of(out), code), (status, rc), out)
        return out

    def metrics_ok(self, name):
        return self.write(name, "# a comment line\n\n"
                          "orders_total\tSELECT COUNT(*) FROM @P@orders\n"
                          "customers\tSELECT COUNT(*) FROM @P@customer\n"
                          "tables_nb\tSELECT COUNT(*) FROM information_schema.tables "
                          "WHERE table_schema=@SCHEMA@\n")


class TestCaptureMetrics(Base):
    def setUp(self):
        super().setUp()
        self.sql = self.fake("fake-sql", FAKE_SQL)
        self.metrics = self.metrics_ok("metrics.tsv")

    def capture(self, *args):
        return [CAPTURE, "--metrics", self.metrics, "--sql-cmd", self.sql] + list(args)

    def test_captures_a_declared_set(self):
        out = self.expect("ok", 0, *self.capture("--out", self.p("a.tsv"), "--prefix", "shop_",
                                                 "--schema", "shopdb", "--label", "reference"))
        rows = [l for l in self.read("a.tsv").splitlines() if not l.startswith("#")]
        self.assertEqual(len(rows), 3)
        self.assertNotIn("Warning", out)          # nothing on stderr but the client's own words
        self.assertRegex(self.read("a.tsv"), r"# capture\t\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ\n")

    def test_placeholders_are_substituted_in_what_is_sent(self):
        echo = self.fake("echo-sql", ECHO_SQL)
        self.expect("ok", 0, CAPTURE, "--metrics", self.metrics, "--sql-cmd", echo,
                    "--out", self.p("subst.tsv"), "--prefix", "shop_", "--schema", "shopdb")
        sent = self.read("subst.tsv")
        self.assertIn("shop_orders", sent)
        self.assertIn("shopdb", sent)
        self.assertNotRegex(sent, "@P@|@SCHEMA@")

    def test_unresolved_marker_is_refused(self):
        # 🔴 A marker left in place sends a query that fails, read as missing DATA.
        decl = self.write("marker.tsv", "newsletter\tSELECT COUNT(*) FROM @NLTABLE@\n")
        out = self.expect("unresolved-marker", 1, CAPTURE, "--metrics", decl, "--sql-cmd",
                          self.sql, "--out", self.p("m.tsv"))
        self.assertIn("@NLTABLE@", out)
        self.assertFalse(os.path.exists(self.p("m.tsv")))

    def test_every_marker_option_substitutes(self):
        decl = self.write("markers.tsv", "newsletter\tSELECT COUNT(*) FROM @NLTABLE@\n"
                          "sample\tSELECT 1 WHERE id MOD @SAMPLE_MOD@ = 0\n"
                          "scoped\tSELECT 1 WHERE id_shop=@SHOP@\n")
        self.expect("ok", 0, CAPTURE, "--metrics", decl, "--sql-cmd",
                    self.fake("echo-sql", ECHO_SQL), "--out", self.p("mk.tsv"),
                    "--nl-table", "shop_emailsubscription", "--sample-mod", "250", "--shop", "2")
        sent = self.read("mk.tsv")
        for needle in ("shop_emailsubscription", "MOD 250", "id_shop=2"):
            self.assertIn(needle, sent)

    def test_state_modules_are_excluded_by_name(self):
        decl = self.write("states.tsv", "states\tSELECT COUNT(*) FROM s WHERE IFNULL(module_name,'') "
                          "NOT IN (@STATE_MODULES@)\n")
        echo = self.fake("echo-sql", ECHO_SQL)
        self.expect("ok", 0, CAPTURE, "--metrics", decl, "--sql-cmd", echo, "--out", self.p("s1.tsv"),
                    "--exclude-state-modules", "ps_checkout, scalapay")
        self.assertIn("NOT IN ('ps_checkout','scalapay')", self.read("s1.tsv"))
        # `none` must exclude nothing: not an empty list (syntax error), not NULL (excludes all).
        self.expect("ok", 0, CAPTURE, "--metrics", decl, "--sql-cmd", echo, "--out", self.p("s2.tsv"),
                    "--exclude-state-modules", "none")
        self.assertIn("NOT IN ('(none)')", self.read("s2.tsv"))
        # Left unset, the marker is refused rather than guessed.
        self.expect("unresolved-marker", 1, CAPTURE, "--metrics", decl, "--sql-cmd", echo,
                    "--out", self.p("s3.tsv"))
        # A value that is not a module name never reaches the SQL.
        self.expect("bad-args", 1, CAPTURE, "--metrics", decl, "--sql-cmd", echo,
                    "--out", self.p("s4.tsv"), "--exclude-state-modules", "x') OR ('1")

    def test_anon_domain(self):
        decl = self.write("mails.tsv", "real\tSELECT COUNT(*) FROM c WHERE email NOT LIKE "
                          "'%@@ANON_DOMAIN@'\n")
        echo = self.fake("echo-sql", ECHO_SQL)
        self.expect("ok", 0, CAPTURE, "--metrics", decl, "--sql-cmd", echo, "--out", self.p("m.tsv"),
                    "--anon-domain", "@example.test")
        self.assertIn("NOT LIKE '%@example.test'", self.read("m.tsv"))
        self.expect("bad-args", 1, CAPTURE, "--metrics", decl, "--sql-cmd", echo,
                    "--out", self.p("m2.tsv"), "--anon-domain", "x' OR '1")

    def test_shipped_declarations_use_the_new_markers(self):
        with open(os.path.join(SCRIPTS, "metrics", "accounting.tsv"), encoding="utf-8") as fh:
            accounting = fh.read()
        self.assertEqual(accounting.count("NOT IN (@STATE_MODULES@)"), 3)
        self.assertIn("product_slugs_per_language\t", accounting)
        with open(os.path.join(SCRIPTS, "metrics", "emails.tsv"), encoding="utf-8") as fh:
            self.assertIn("@ANON_DOMAIN@", fh.read())

    def test_shell_interpreter_with_no_prelude(self):
        # metrics/files.tsv runs against a SHELL inside the target, not a database.
        os.makedirs(self.p("root", "img", "p", "1"))
        for name in ("1.jpg", "1-home_default.jpg"):
            open(self.p("root", "img", "p", "1", name), "w").close()
        decl = self.write("files.tsv", 'img_all\tfind @ROOT@/img/p -type f -name "*.jpg" '
                          '| wc -l | tr -d " "\n')
        self.expect("ok", 0, CAPTURE, "--metrics", decl, "--no-prelude", "--root", self.p("root"),
                    "--sql-cmd", "sh -s", "--out", self.p("files.cap"))
        self.assertIn("img_all\t2\n", self.read("files.cap"))

    def test_wrong_root_aborts_instead_of_zeroing(self):
        # 🔴 `find` on a missing path prints 0: a mistyped --root would be a GREEN capture of zeros.
        decl = self.write("guarded.tsv", "root_is_prestashop\ttest -f @ROOT@/config/config.inc.php"
                          " && test -d @ROOT@/img/p && echo prestashop-root\n"
                          'img_all\tfind @ROOT@/img/p -type f | wc -l | tr -d " "\n')
        self.expect("empty-metric", 1, CAPTURE, "--metrics", decl, "--no-prelude", "--root",
                    self.p("not-a-shop"), "--sql-cmd", "sh -s", "--out", self.p("hollow.tsv"))
        self.assertFalse(os.path.exists(self.p("hollow.tsv")))
        os.makedirs(self.p("root", "config"))
        os.makedirs(self.p("root", "img", "p"))
        open(self.p("root", "config", "config.inc.php"), "w").close()
        self.expect("ok", 0, CAPTURE, "--metrics", decl, "--no-prelude", "--root", self.p("root"),
                    "--sql-cmd", "sh -s", "--out", self.p("guarded.cap"))

    def test_empty_metric_aborts_and_removes_the_partial_capture(self):
        decl = self.write("bad.tsv", "good\tSELECT 1\nbad\tSELECT RETURNS_NOTHING\n")
        self.expect("empty-metric", 1, CAPTURE, "--metrics", decl, "--sql-cmd", self.sql,
                    "--out", self.p("bad.cap"))
        self.assertFalse(os.path.exists(self.p("bad.cap")))

    def test_empty_declaration_is_no_metrics(self):
        decl = self.write("empty.tsv", "# nothing but comments\n\n")
        self.expect("no-metrics", 1, CAPTURE, "--metrics", decl, "--sql-cmd", self.sql,
                    "--out", self.p("e.tsv"))

    def test_bad_args(self):
        self.expect("bad-args", 1, CAPTURE, "--metrics", self.metrics)
        self.expect("bad-args", 1, CAPTURE, "--metrics", self.p("nope.tsv"), "--sql-cmd",
                    self.sql, "--out", self.p("x.tsv"))
        self.expect("bad-args", 1, CAPTURE, "--nope")

    def test_last_line_without_newline_is_read(self):
        decl = self.write("nonl.tsv", "a\tSELECT 1\nb\tSELECT 2")
        out = self.expect("ok", 0, CAPTURE, "--metrics", decl, "--sql-cmd", self.sql,
                          "--out", self.p("nonl.cap"))
        self.assertIn("METRICS_DECLARED=2", out)


class TestDiagnose(Base):
    def setUp(self):
        super().setUp()
        self.sql = self.fake("multi-sql", MULTI_SQL)
        self.decl = self.write("multi.tsv", "ok_1\tSELECT 1\nbroken_a\tSELECT BROKEN_A\n"
                               "ok_2\tSELECT 2\nbroken_b\tSELECT BROKEN_B\n"
                               "broken_c\tSELECT BROKEN_C\n")

    def test_every_failure_in_one_run(self):
        # 🔴 Aborting on the FIRST empty metric is wrong when setting up.
        out = self.expect("diagnose-failures", 1, CAPTURE, "--metrics", self.decl, "--sql-cmd",
                          self.sql, "--diagnose")
        self.assertEqual(len(re.findall(r"^  FAIL", out, re.M)), 3)
        self.assertIn("EVALUATED=5 OK=2 FAILED=3", out)
        self.assertIn("Unknown column 'locale'", out)
        self.assertIn("NO_CAPTURE_WRITTEN=1", out)

    def test_diagnose_never_writes_even_a_requested_out(self):
        self.run_script(CAPTURE, "--metrics", self.decl, "--sql-cmd", self.sql, "--diagnose",
                        "--out", self.p("must-not-exist.tsv"))
        self.assertFalse(os.path.exists(self.p("must-not-exist.tsv")))

    def test_diagnose_on_a_healthy_set(self):
        self.expect("diagnose-clean", 0, CAPTURE, "--metrics", self.metrics_ok("healthy.tsv"),
                    "--sql-cmd", self.fake("fake-sql", FAKE_SQL), "--diagnose",
                    "--prefix", "shop_", "--schema", "shopdb")


class TestScope(Base):
    def setUp(self):
        super().setUp()
        self.sql = self.fake("fake-sql", FAKE_SQL)
        self.target = self.write("scoped-target.tsv", "# Format: <name><TAB><SQL>\n#\n"
                                 "#!scope target-only\n#!min-version 1.7.0\nm\tSELECT 1\n")
        self.both = self.write("scoped-both.tsv", "# Format\n#\n#!scope source-and-target\n"
                               "m\tSELECT 1\n")
        self.any = self.write("scoped-any.tsv", "# Format\n#\n#!scope any\nm\tSELECT 1\n")

    def cap(self, decl, out, *args):
        return [CAPTURE, "--metrics", decl, "--sql-cmd", self.sql, "--out", self.p(out)] + list(args)

    def test_target_only_refused_on_the_source(self):
        out = self.expect("wrong-side", 1, *self.cap(self.target, "w.tsv", "--side", "source"))
        self.assertIn("1.7.0", out)
        self.assertFalse(os.path.exists(self.p("w.tsv")))

    def test_declared_scope_requires_side(self):
        self.expect("wrong-side", 1, *self.cap(self.target, "w.tsv"))
        self.assertFalse(os.path.exists(self.p("w.tsv")))

    def test_allowed_sides(self):
        self.expect("ok", 0, *self.cap(self.target, "s1.tsv", "--side", "target"))
        self.assertIn("# side\ttarget", self.read("s1.tsv"))
        self.expect("ok", 0, *self.cap(self.both, "s2.tsv", "--side", "source"))
        self.expect("ok", 0, *self.cap(self.any, "s3.tsv"))

    def test_bogus_side(self):
        self.expect("bad-args", 1, *self.cap(self.any, "s4.tsv", "--side", "sideways"))

    def test_shipped_declarations_carry_their_scope(self):
        # A scope that is not declared cannot be enforced; this keeps the two in step.
        shipped = os.path.join(SCRIPTS, "metrics")
        for name, scope in (("config", "target-only"), ("access", "target-only"),
                            ("environment", "target-only"), ("accounting", "source-and-target"),
                            ("config-crossversion", "source-and-target"),
                            ("shop", "source-and-target"), ("files", "source-and-target")):
            with open(os.path.join(shipped, name + ".tsv"), encoding="utf-8") as fh:
                self.assertRegex(fh.read(), r"(?m)^#!scope %s" % scope, name)


class TestCompareCaptures(Base):
    def setUp(self):
        super().setUp()
        sql, decl = self.fake("fake-sql", FAKE_SQL), self.metrics_ok("metrics.tsv")
        for name in ("a.tsv", "b.tsv"):
            self.expect("ok", 0, CAPTURE, "--metrics", decl, "--sql-cmd", sql, "--out",
                        self.p(name), "--prefix", "shop_", "--schema", "shopdb")
        self.a, self.b = self.p("a.tsv"), self.p("b.tsv")

    def variant(self, name, fn):
        return self.write(name, "".join(fn(l) for l in self.read("b.tsv").splitlines(True)))

    def test_identical_captures_are_equivalent(self):
        self.expect("equivalent", 0, COMPARE, self.a, self.b, "--quiet")

    def test_changed_value_is_a_difference(self):
        c = self.variant("c.tsv", lambda l: "customers\t999999\n" if l.startswith("customers\t") else l)
        self.expect("differences", 1, COMPARE, self.a, c, "--quiet")

    def test_unequal_metric_sets_refuse_both_ways(self):
        # 🔴 Comparing the intersection and reporting success is exactly what must NOT happen.
        short = self.variant("short.tsv", lambda l: "" if l.startswith("tables_nb") else l)
        self.expect("metric-sets-differ", 1, COMPARE, self.a, short)
        self.expect("metric-sets-differ", 1, COMPARE, short, self.a)

    def test_empty_value_refuses(self):
        hollow = self.variant("hollow.tsv", lambda l: "customers\t\n" if l.startswith("customers\t") else l)
        self.expect("empty-value", 1, COMPARE, self.a, hollow)
        self.expect("empty-value", 1, COMPARE, hollow, self.write("hollow2.tsv", self.read("hollow.tsv")))

    def test_same_file_twice_is_refused(self):
        self.expect("bad-args", 1, COMPARE, self.a, self.a)

    def test_sides_are_read_from_the_headers(self):
        ref = self.write("ref.tsv", "# side\tsource\nm\t1\n")
        cand = self.write("cand.tsv", "# side\ttarget\nm\t1\n")
        self.expect("equivalent", 0, COMPARE, ref, cand, "--sides", "source:target")
        # A "reference" taken on the target: a profile copied without being repointed.
        twin = self.write("twin.tsv", "# side\ttarget\nm\t1\n")
        self.expect("bad-args", 1, COMPARE, twin, cand, "--sides", "source:target")

    def test_hollow_captures_are_refused(self):
        # What an empty database answers: counts at 0, hashes of nothing. Identical, not equivalent.
        empty = "a\t0\nb\tNULL\nc\td41d8cd98f00b204e9800998ecf8427e\n"
        self.expect("hollow", 1, COMPARE, self.write("e1.tsv", empty), self.write("e2.tsv", empty))

    def test_capture_without_metrics(self):
        self.expect("no-metrics", 1, COMPARE, self.a, self.write("none.tsv", "# header only\n"))

    def test_bad_args(self):
        self.expect("bad-args", 1, COMPARE, self.a)
        self.expect("bad-args", 1, COMPARE, self.a, self.p("nope.tsv"))

    def test_metric_name_is_matched_exactly(self):
        # A name is not a pattern: "a.b" must not read the value of "axb".
        ref = self.write("r.tsv", "axb\t1\na.b\t2\n")
        cand = self.write("c.tsv", "a.b\t2\naxb\t1\n")
        self.expect("equivalent", 0, COMPARE, ref, cand)


class TestSets(Base):
    def setUp(self):
        super().setUp()
        self.sql = self.fake("fake-rows", FAKE_ROWS)
        self.env.update(FAKE_TABLES=self.p("tables.rows"), FAKE_COLUMNS=self.p("columns.rows"))
        self.decl = self.write("sets.tsv", "tables\tSELECT table_name FROM tables\n"
                               "columns\tSELECT c FROM columns\n")
        self.world(["ps_hook", "ps_orders", "ps_product"],
                   ["ps_hook.name:varchar(191):NO", "ps_orders.total_paid:decimal(20,6):NO",
                    "ps_product.reference:varchar(64):YES"])
        out = self.expect("ok", 0, CAPTURE_SETS, "--sets", self.decl, "--sql-cmd", self.sql,
                          "--out", self.p("ref.sets"), "--label", "vanilla")
        self.assertNotIn("Warning", out)

    def world(self, tables, columns):
        self.write("tables.rows", "\n".join(tables) + "\n")
        self.write("columns.rows", "\n".join(columns) + "\n")

    def capture(self, out):
        self.expect("ok", 0, CAPTURE_SETS, "--sets", self.decl, "--sql-cmd", self.sql,
                    "--out", self.p(out))
        return self.p(out)

    def test_reference_capture(self):
        self.assertEqual(len(self.read("ref.sets/tables.set").splitlines()), 3)
        self.assertIn("tables\t3", self.read("ref.sets/manifest.tsv"))

    def test_module_tables_are_extras_not_failures(self):
        self.world(["ps_hook", "ps_orders", "ps_product", "ps_mymodule_log"],
                   ["ps_hook.name:varchar(191):NO", "ps_orders.total_paid:decimal(20,6):NO",
                    "ps_product.reference:varchar(64):YES", "ps_mymodule_log.id:int(11):NO"])
        self.expect("covered", 0, COMPARE_SETS, self.p("ref.sets"), self.capture("cand.sets"),
                    "--restrict-to-common", "tables", "--quiet")

    def test_lost_core_column_fails_and_is_named(self):
        # 🔴 The finding this pair exists for.
        self.world(["ps_hook", "ps_orders", "ps_product"],
                   ["ps_orders.total_paid:decimal(20,6):NO", "ps_product.reference:varchar(64):YES"])
        out = self.expect("missing", 1, COMPARE_SETS, self.p("ref.sets"), self.capture("cand.sets"),
                          "--restrict-to-common", "tables", "--quiet")
        self.assertIn("MISSING: ps_hook.name", out)

    def test_empty_set_aborts_and_removes_its_directory(self):
        decl = self.write("sets-empty.tsv", "tables\tSELECT EMPTY\n")
        self.expect("empty-set", 1, CAPTURE_SETS, "--sets", decl, "--sql-cmd", self.sql,
                    "--out", self.p("empty.sets"))
        self.assertFalse(os.path.exists(self.p("empty.sets")))

    def test_empty_set_never_deletes_a_directory_it_did_not_create(self):
        os.makedirs(self.p("kept"))
        self.write("kept/notes.txt", "not ours")
        decl = self.write("sets-empty.tsv", "tables\tSELECT EMPTY\n")
        self.expect("empty-set", 1, CAPTURE_SETS, "--sets", decl, "--sql-cmd", self.sql,
                    "--out", self.p("kept"))
        self.assertEqual(os.listdir(self.p("kept")), ["notes.txt"])

    def test_unequal_set_lists_refuse(self):
        os.makedirs(self.p("short.sets"))
        shutil.copy(self.p("ref.sets", "tables.set"), self.p("short.sets"))
        self.expect("set-lists-differ", 1, COMPARE_SETS, self.p("ref.sets"), self.p("short.sets"))

    def two(self, a, b, files):
        for folder in (a, b):
            os.makedirs(self.p(folder))
        for (folder, name), text in files.items():
            self.write(os.path.join(folder, name), text)
        return self.p(a), self.p(b)

    def test_restriction_without_intersection_is_no_coverage(self):
        # 🔴 Two prefixes: 5 sets out of 6 once announced MISSING=0 having compared nothing.
        a, b = self.two("pfx-a", "pfx-b", {
            ("pfx-a", "tables.set"): "aaa_orders\naaa_product\n",
            ("pfx-b", "tables.set"): "bbb_orders\nbbb_product\n",
            ("pfx-a", "columns.set"): "aaa_orders.total:decimal:NO\n",
            ("pfx-b", "columns.set"): "bbb_orders.total:decimal:NO\n"})
        out = self.expect("no-coverage", 1, COMPARE_SETS, a, b, "--restrict-to-common", "tables",
                          "--quiet")
        self.assertIn("prefix", out)
        self.assertIn("reference sample", out)

    def test_set_comparing_zero_entries_is_no_coverage(self):
        a, b = self.two("zc-a", "zc-b", {
            ("zc-a", "tables.set"): "orders\n", ("zc-b", "tables.set"): "orders\n",
            ("zc-a", "columns.set"): "elsewhere.x:int:NO\n",
            ("zc-b", "columns.set"): "elsewhere.x:int:NO\n"})
        self.expect("no-coverage", 1, COMPARE_SETS, a, b, "--restrict-to-common", "tables",
                    "--quiet")

    def test_bad_args(self):
        self.expect("bad-args", 1, COMPARE_SETS, self.p("ref.sets"))
        self.expect("bad-args", 1, COMPARE_SETS, self.p("ref.sets"), self.p("ref.sets"),
                    "--restrict-to-common", "nope")


if __name__ == "__main__":
    unittest.main(verbosity=2)
