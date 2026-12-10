#!/usr/bin/env python3
"""Tests for landing_check — no database, no server: the SQL client and the shell are fake
commands answering from canned tables.

The cases that matter are the RED ones:

* `test_tables_left_with_old_prefix` — the rename missed tables: invisible to the shop.
* `test_prefixes_that_overlap` — `ps_` and `ps_ab12_`: a table of the longer prefix is not a
  table of the shorter one.
* `test_ghost_module_and_dead_tab` — a module row with no folder, a menu entry of a removed module.
* `test_supplier_without_translation` — the entity that made a real target answer 500.
* `test_long_list_says_it_was_cut` — 60 ghosts printed as 50 names with nothing to say 10 were
  missing.
* `test_kept_module_does_not_block_clean` / `test_stale_keep_entry_blocks_clean` — a module
  awaiting its vendor's version keeps its rows (removing them loses its upgrade path) without
  blocking the gate, and a --keep entry that is no longer a ghost cannot linger.
* `test_empty_listing_is_not_clean` — a listing that failed must not read as "every module has
  its folder".

Run: python3 test_landing_check.py
"""
import io
import os
import shutil
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import landing_check as lc  # noqa: E402

FAKE = """#!/bin/sh
q="$(cat)"
while IFS="$(printf '\\t')" read -r needle answer; do
  case "$q" in *"$needle"*) [ "$answer" = "ERROR" ] && { echo "ERROR 1146" >&2; exit 1; }
                            printf '%b\\n' "$answer"; exit 0 ;; esac
done < "$FAKE_TABLE"
exit 0
"""
CONFIG = "<?php return array('parameters' => array(\n  'database_prefix' => '%s',\n));\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cmd = os.path.join(self.tmp, "fake")
        with open(self.cmd, "w") as fh:
            fh.write(FAKE)
        os.chmod(self.cmd, os.stat(self.cmd).st_mode | stat.S_IEXEC)
        self.table = os.path.join(self.tmp, "answers.tsv")
        os.environ["FAKE_TABLE"] = self.table

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def answers(self, pairs):
        with open(self.table, "w") as fh:
            fh.write("".join("%s\t%s\n" % p for p in pairs))

    def run_main(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = lc.main(list(argv))
        return rc, buf.getvalue()


class TestPrefix(Base):
    def prefix(self, new="ab12_", old="ps_"):
        config = os.path.join(self.tmp, "parameters.php")
        with open(config, "w") as fh:
            fh.write(CONFIG % new)
        return self.run_main("prefix", "--sql-cmd", self.cmd, "--config", config,
                             "--old-prefix", old)

    def test_renamed(self):
        self.answers([("information_schema.TABLES", "ab12_orders\\nab12_cart")])
        rc, out = self.prefix()
        self.assertEqual(rc, 0, out)
        self.assertIn("STATUS: renamed", out)

    def test_tables_left_with_old_prefix(self):
        self.answers([("information_schema.TABLES", "ab12_orders\\nps_cart\\nps_legacy")])
        rc, out = self.prefix()
        self.assertEqual(rc, 1)
        self.assertIn("OLD ps_cart", out)
        self.assertIn("STATUS: old-prefix-left", out)

    def test_prefixes_that_overlap(self):
        self.answers([("information_schema.TABLES", "ps_ab12_orders\\nps_ab12_cart")])
        rc, out = self.prefix(new="ps_ab12_", old="ps_")
        self.assertIn("STATUS: renamed", out)
        self.answers([("information_schema.TABLES", "ps_ab12_orders\\nps_cart")])
        rc, out = self.prefix(new="ps_ab12_", old="ps_")
        self.assertIn("STATUS: old-prefix-left", out)

    def test_foreign_tables(self):
        self.answers([("information_schema.TABLES", "ab12_orders\\nwp_posts")])
        rc, out = self.prefix()
        self.assertIn("STATUS: foreign-tables", out)

    def test_config_without_prefix(self):
        config = os.path.join(self.tmp, "parameters.php")
        with open(config, "w") as fh:
            fh.write("<?php return array();\n")
        rc, out = self.run_main("prefix", "--sql-cmd", self.cmd, "--config", config,
                                "--old-prefix", "ps_")
        self.assertIn("STATUS: bad-args", out)


class TestLeftovers(Base):
    def base_answers(self, **override):
        pairs = {"ls -1": "ps_banner\\nps_checkout\\nps_mainmenu",
                 "SELECT name FROM ab12_module": "ps_banner\\nps_checkout\\nps_mainmenu",
                 "FROM ab12_tab": "ps_mainmenu",
                 "ab12_supplier_lang": "0"}
        pairs.update(override)
        # Every other count answers 0.
        self.answers(list(pairs.items()) + [("SELECT COUNT(*)", "0")])

    def leftovers(self, *extra):
        return self.run_main("leftovers", "--sql-cmd", self.cmd, "--prefix", "ab12_",
                             "--shell-cmd", self.cmd, "--root", "/var/www/html", *extra)

    def keep_file(self, text):
        path = os.path.join(self.tmp, "awaited-modules.tsv")
        with open(path, "w") as fh:
            fh.write(text)
        return path

    def test_long_list_says_it_was_cut(self):
        gone = "\\n".join("gone%02d" % i for i in range(60))
        self.base_answers(**{"SELECT name FROM ab12_module":
                             "ps_banner\\nps_checkout\\nps_mainmenu\\n" + gone})
        rc, out = self.leftovers()
        self.assertIn("GHOST_MODULES=60", out)
        self.assertEqual(out.count("  GHOST "), 50)
        self.assertIn("GHOST_TRUNCATED=10", out)

    def test_kept_module_does_not_block_clean(self):
        self.base_answers(**{"SELECT name FROM ab12_module":
                             "ps_banner\\nps_checkout\\nps_mainmenu\\nawaited_pay",
                             "FROM ab12_tab": "ps_mainmenu\\nawaited_pay"})
        rc, out = self.leftovers()
        self.assertIn("STATUS: leftovers", out)
        keep = self.keep_file("# kept for step 02\nawaited_pay\tvendor's 9.x version awaited\n")
        rc, out = self.leftovers("--keep", keep)
        self.assertEqual(rc, 0, out)
        self.assertIn("KEPT_FOR_MODULES=1", out)
        self.assertIn("GHOST_MODULES=0", out)
        self.assertIn("STATUS: clean", out)

    def test_stale_keep_entry_blocks_clean(self):
        self.base_answers()
        keep = self.keep_file("ps_checkout\tawaited\n")
        rc, out = self.leftovers("--keep", keep)
        self.assertEqual(rc, 1)
        self.assertIn("STALE-KEEP ps_checkout", out)
        self.assertIn("STATUS: leftovers", out)

    def test_keep_line_without_reason_is_refused(self):
        self.base_answers()
        rc, out = self.leftovers("--keep", self.keep_file("awaited_pay\n"))
        self.assertIn("STATUS: bad-args", out)
        self.assertIn("a line is <module><TAB><reason>", out)

    def test_clean(self):
        self.base_answers()
        rc, out = self.leftovers()
        self.assertEqual(rc, 0, out)
        self.assertIn("SUPPLIER_MISSING_LANG=0", out)
        self.assertIn("PRODUCT_MISSING_SHOP=0", out)
        self.assertIn("STATUS: clean", out)

    def test_ghost_module_and_dead_tab(self):
        self.base_answers(**{"SELECT name FROM ab12_module":
                             "ps_banner\\nps_checkout\\nps_mainmenu\\nold_feed",
                             "FROM ab12_tab": "ps_mainmenu\\nold_stats"})
        rc, out = self.leftovers()
        self.assertEqual(rc, 1)
        self.assertIn("GHOST old_feed", out)
        self.assertIn("DEAD-TAB module old_stats", out)
        self.assertIn("STATUS: leftovers", out)

    def test_supplier_without_translation(self):
        self.base_answers(**{"ab12_supplier_lang": "3"})
        rc, out = self.leftovers()
        self.assertIn("MISSING-LANG supplier: 3", out)
        self.assertIn("STATUS: leftovers", out)

    def test_empty_listing_is_not_clean(self):
        self.base_answers(**{"ls -1": ""})
        rc, out = self.leftovers()
        self.assertEqual(rc, 1)
        self.assertIn("STATUS: probe-error", out)

    def test_missing_table_is_an_error_not_zero(self):
        self.base_answers(**{"ab12_supplier_lang": "ERROR"})
        rc, out = self.leftovers()
        self.assertIn("STATUS: probe-error", out)


if __name__ == "__main__":
    unittest.main(verbosity=1)
