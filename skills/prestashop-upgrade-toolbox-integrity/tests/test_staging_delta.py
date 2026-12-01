#!/usr/bin/env python3
"""Tests for staging_delta — no database: dumps and fingerprint files are written by hand.

The cases that matter:

* `test_two_dump_formats_same_fingerprint` — the reason fingerprints are computed from VALUES:
  one tool writes one INSERT per row, the other one INSERT per table, and the same data must give
  the same fingerprint, whatever the row order.
* `test_one_character_changes_the_fingerprint` — the negative witness: a fingerprint that cannot
  change is not a fingerprint.
* `test_divergence_is_never_resolved_by_default` — the defect this script was rewritten for.
  Staging never touched a table, yet the fresh database differs from the one staging was built
  from: keeping the fresh one silently lost hand-made settings the chain never replays.
* `test_stale_resolution_fails` — a resolution for another day's staging must not apply itself.
* `test_unclassified_table_fails` — a table staging changed, that nobody classified.
* `test_suspect_table_blocks_the_import` — validated configuration about to be overwritten.

Run: python3 test_staging_delta.py
"""
import gzip
import io
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

import staging_delta as sdl  # noqa: E402

ONE_PER_ROW = """-- dump
CREATE TABLE `p_module` (`id` int, `name` varchar(64));
INSERT INTO `p_module` VALUES (1,'cart');
INSERT INTO `p_module` VALUES (2,'it\\'s, (tricky)');
CREATE TABLE `p_empty` (`id` int);
"""

ONE_PER_TABLE = """CREATE TABLE IF NOT EXISTS `p_module` (`id` int, `name` varchar(64));
INSERT INTO `p_module` (`id`, `name`) VALUES (2,'it\\'s, (tricky)'),(1,'cart');
CREATE TABLE `p_empty` (`id` int);
"""

CLASSES = ("# glob\tclass\treason\n"
           "p_configuration\tkeyed\tcompared key by key\n"
           "p_orders\tdata\tcomes from the source\n"
           "p_test_*\texclude\tstaging-only test content\n"
           "p_*\tcarry\tconfiguration staging may have changed\n")


class StagingDeltaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write(self, name, text, gz=False):
        path = os.path.join(self.tmp, name)
        opener = gzip.open if gz else open
        with opener(path, "wt") as fh:
            fh.write(text)
        return path

    def prints(self, name, mapping):
        return self.write(name, "".join("%s\t1\t%s\n" % kv for kv in sorted(mapping.items())))

    def run_main(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = sdl.main(list(argv))
        out = buf.getvalue()
        return [l for l in out.splitlines() if l.startswith("STATUS: ")][-1].split()[1], rc, out

    # ------------------------------------------------------------------ fingerprint
    def test_two_dump_formats_same_fingerprint(self):
        a = sdl.fingerprint(ONE_PER_ROW.splitlines(True))
        b = sdl.fingerprint(ONE_PER_TABLE.splitlines(True))
        self.assertEqual(a, b)
        self.assertEqual([t for t, _, _ in a], ["p_module", "p_empty"])
        self.assertEqual(a[0][1], 2)

    def test_one_character_changes_the_fingerprint(self):
        a = sdl.fingerprint(ONE_PER_ROW.splitlines(True))
        b = sdl.fingerprint(ONE_PER_ROW.replace("'cart'", "'carts'").splitlines(True))
        self.assertNotEqual(a[0][2], b[0][2])

    def test_fingerprint_cli_reads_gzip(self):
        dump = self.write("d.sql.gz", ONE_PER_ROW, gz=True)
        out = os.path.join(self.tmp, "d.tsv")
        status, rc, report = self.run_main("fingerprint", "--dump", dump, "--out", out)
        self.assertEqual((status, rc), ("fingerprinted", 0))
        self.assertIn("DUMP_SHA256=", report)
        with open(out) as fh:
            self.assertEqual(len(fh.read().splitlines()), 2)

    def test_empty_dump_fails(self):
        dump = self.write("e.sql", "-- nothing here\n")
        status, rc, _ = self.run_main("fingerprint", "--dump", dump,
                                      "--out", os.path.join(self.tmp, "e.tsv"))
        self.assertEqual((status, rc), ("no-table", 1))

    # ------------------------------------------------------------------ classify
    def test_unclassified_table_fails(self):
        b = self.prints("b.tsv", {"p_module": "a", "x_custom": "a"})
        p = self.prints("p.tsv", {"p_module": "b", "x_custom": "b"})
        status, rc, out = self.run_main("classify", b, p, "--classes",
                                        self.write("c.tsv", CLASSES))
        self.assertEqual((status, rc), ("unclassified", 1))
        self.assertIn("UNCLASSIFIED x_custom", out)

    def test_classified(self):
        b = self.prints("b.tsv", {"p_module": "a", "p_orders": "a"})
        p = self.prints("p.tsv", {"p_module": "b", "p_orders": "b", "p_test_x": "n"})
        status, rc, _ = self.run_main("classify", b, p, "--classes",
                                      self.write("c.tsv", CLASSES))
        self.assertEqual((status, rc), ("classified", 0))

    # ------------------------------------------------------------------ plan
    def three(self, b, f, p):
        return (self.prints("b.tsv", b), self.prints("f.tsv", f), self.prints("p.tsv", p))

    def test_plan_takes_what_only_staging_changed(self):
        files = self.three({"p_module": "a", "p_hook": "a", "p_orders": "a"},
                           {"p_module": "a", "p_hook": "a", "p_orders": "z"},
                           {"p_module": "b", "p_hook": "a", "p_orders": "y"})
        plan_out = os.path.join(self.tmp, "plan.tsv")
        status, rc, out = self.run_main("plan", *files, "--classes",
                                        self.write("c.tsv", CLASSES), "--out", plan_out)
        self.assertEqual((status, rc), ("planned", 0))
        self.assertIn("take-staging p_module", out)
        self.assertNotIn("p_orders", out)           # data is out of scope for the carry-over
        with open(plan_out) as fh:
            self.assertIn("p_hook\tsame", fh.read())

    def test_divergence_is_never_resolved_by_default(self):
        files = self.three({"p_configuration_ui": "a"}, {"p_configuration_ui": "x"},
                           {"p_configuration_ui": "a"})
        status, rc, out = self.run_main("plan", *files, "--classes",
                                        self.write("c.tsv", CLASSES))
        self.assertEqual((status, rc), ("unresolved", 1))
        self.assertIn("UNRESOLVED divergence p_configuration_ui", out)

    def test_conflict_is_unresolved(self):
        files = self.three({"p_tab": "a"}, {"p_tab": "x"}, {"p_tab": "y"})
        status, _, out = self.run_main("plan", *files, "--classes", self.write("c.tsv", CLASSES))
        self.assertEqual(status, "unresolved")
        self.assertIn("UNRESOLVED conflict p_tab", out)

    def test_resolution_decides(self):
        files = self.three({"p_tab": "a"}, {"p_tab": "x"}, {"p_tab": "a"})
        res = self.write("r.tsv", "p_tab\tstaging\tlocal setting the chain does not replay\n")
        status, rc, out = self.run_main("plan", *files, "--classes", self.write("c.tsv", CLASSES),
                                        "--resolutions", res)
        self.assertEqual((status, rc), ("planned", 0))
        self.assertIn("take-staging p_tab", out)

    def test_stale_resolution_fails(self):
        files = self.three({"p_tab": "a"}, {"p_tab": "a"}, {"p_tab": "b"})
        res = self.write("r.tsv", "p_gone\tfresh\twritten for another day\n")
        status, rc, out = self.run_main("plan", *files, "--classes", self.write("c.tsv", CLASSES),
                                        "--resolutions", res)
        self.assertEqual((status, rc), ("stale-resolution", 1))
        self.assertIn("p_gone", out)

    def test_resolution_without_reason_is_bad_args(self):
        files = self.three({"p_tab": "a"}, {"p_tab": "x"}, {"p_tab": "a"})
        res = self.write("r.tsv", "p_tab\tstaging\t\n")
        status, rc, _ = self.run_main("plan", *files, "--classes", self.write("c.tsv", CLASSES),
                                      "--resolutions", res)
        self.assertEqual((status, rc), ("bad-args", 1))

    def test_key_by_key_scope_all(self):
        files = self.three({"SHOP_EMAIL|0|0": "a", "CHECKOUT_MODE|0|0": "1"},
                           {"SHOP_EMAIL|0|0": "a", "CHECKOUT_MODE|0|0": "0"},
                           {"SHOP_EMAIL|0|0": "b", "CHECKOUT_MODE|0|0": "1"})
        status, _, out = self.run_main("plan", *files)
        self.assertEqual(status, "unresolved")
        self.assertIn("UNRESOLVED divergence CHECKOUT_MODE|0|0", out)

    # ------------------------------------------------------------------ final
    def test_suspect_table_blocks_the_import(self):
        p = self.prints("p.tsv", {"p_module": "b", "p_orders": "y"})
        fin = self.prints("fin.tsv", {"p_module": "a", "p_orders": "z"})
        status, rc, out = self.run_main("final", p, fin, "--classes",
                                        self.write("c.tsv", CLASSES))
        self.assertEqual((status, rc), ("suspect", 1))
        self.assertIn("SUSPECT p_module", out)

    def test_final_matches_staging(self):
        p = self.prints("p.tsv", {"p_module": "b", "p_orders": "y", "p_configuration": "k"})
        fin = self.prints("fin.tsv", {"p_module": "b", "p_orders": "z", "p_configuration": "q"})
        status, rc, _ = self.run_main("final", p, fin, "--classes",
                                      self.write("c.tsv", CLASSES))
        self.assertEqual((status, rc), ("matches-staging", 0))

    def test_final_accepts_a_table_kept_fresh_on_purpose(self):
        p = self.prints("p.tsv", {"p_tab": "a"})
        fin = self.prints("fin.tsv", {"p_tab": "x"})
        res = self.write("r.tsv", "p_tab\tfresh\tthe source changed it since\n")
        status, _, _ = self.run_main("final", p, fin, "--classes", self.write("c.tsv", CLASSES),
                                     "--resolutions", res)
        self.assertEqual(status, "matches-staging")


    # ------------------------------------------------------------------ frozen
    def test_staging_touched_after_the_rehearsal_has_moved(self):
        j2 = self.prints("j2.tsv", {"ps_configuration": "aa", "ps_carrier": "bb"})
        same = self.prints("day.tsv", {"ps_configuration": "aa", "ps_carrier": "bb"})
        status, rc, out = self.run_main("frozen", j2, same)
        self.assertEqual((status, rc), ("frozen", 0), out)
        moved = self.prints("moved.tsv", {"ps_configuration": "zz", "ps_carrier": "bb"})
        status, rc, out = self.run_main("frozen", j2, moved)
        self.assertEqual((status, rc), ("moved", 1))
        self.assertIn("CHANGED ps_configuration", out)

    # ------------------------------------------------------------------ ids
    def ids(self, name, mapping):
        return self.write(name, "".join("%s\t%s\n" % kv for kv in sorted(mapping.items())))

    def test_ids_created_on_both_sides_collide(self):
        base = self.ids("b.tsv", {"ps_order_state": 30, "ps_carrier": 12, "ps_orders": 900,
                                  "ps_configuration": 500})
        fresh = self.ids("f.tsv", {"ps_order_state": 32, "ps_carrier": 12, "ps_orders": 950,
                                   "ps_configuration": 503})
        staging = self.ids("p.tsv", {"ps_order_state": 31, "ps_carrier": 14, "ps_orders": 905,
                                     "ps_configuration": 520})
        classes = self.write("classes.tsv", "ps_order_state\tcarry\tstates\n"
                             "ps_carrier\tcarry\tcarriers\nps_orders\tdata\torders\n"
                             "ps_configuration\tkeyed\tby key name\n")
        status, rc, out = self.run_main("ids", base, fresh, staging, "--classes", classes)
        self.assertEqual((status, rc), ("id-collision", 1))
        self.assertIn("COLLISION ps_order_state: staging created ids 30-30, the source 30-31", out)
        # The carrier was created on staging only; orders are data, never carried; the
        # configuration is carried by key name, so its row ids never collide.
        self.assertNotIn("COLLISION ps_carrier", out)
        self.assertNotIn("COLLISION ps_orders", out)
        self.assertNotIn("COLLISION ps_configuration", out)

    def test_ids_clear_when_only_staging_created(self):
        base = self.ids("b.tsv", {"ps_order_state": 30})
        fresh = self.ids("f.tsv", {"ps_order_state": 30})
        staging = self.ids("p.tsv", {"ps_order_state": 33})
        status, rc, out = self.run_main("ids", base, fresh, staging)
        self.assertEqual((status, rc), ("ids-clear", 0), out)


if __name__ == "__main__":
    unittest.main(verbosity=1)
