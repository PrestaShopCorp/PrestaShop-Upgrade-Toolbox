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
* `test_missing_attachment_is_named` — a file missing on both sides, which no count can show.
* `test_file_the_migration_lost_stays_red_next_to_a_kept_one` / `test_stale_keep_entry_blocks_files_present`
  — a file already lost on the old shop is reported without blocking; it must not hide another.
* `TestDownloads.test_unreadable_folder_is_not_present` and its neighbours — a run that read no
  folder, or got no answer from the database, must not pass.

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


class KeepBase(Base):
    def keep_file(self, text):
        path = os.path.join(self.tmp, "keep.tsv")
        with open(path, "w") as fh:
            fh.write(text)
        return path


class TestLeftovers(KeepBase):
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
        self.assertIn("a line is <name><TAB><reason>", out)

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


class TestDownloads(KeepBase):
    LIST_ATTACHMENTS = "SELECT id_attachment, file, file_name FROM ab12_attachment"
    LIST_PRODUCTS = "SELECT id_product, filename, display_filename FROM ab12_product_download"

    def base_answers(self, **override):
        pairs = {"ls -1": "index.php\\nabc1\\nabc2\\nfed9",
                 "COUNT(*) FROM ab12_attachment": "2",
                 "COUNT(*) FROM ab12_product_download": "1",
                 self.LIST_ATTACHMENTS: "7\\tabc1\\tmanual.pdf\\n8\\tabc2\\tsafety sheet.pdf",
                 self.LIST_PRODUCTS: "31\\tfed9\\tebook.epub"}
        pairs.update(override)
        self.answers(list(pairs.items()))

    def downloads(self, *extra):
        return self.run_main("downloads", "--sql-cmd", self.cmd, "--prefix", "ab12_",
                             "--shell-cmd", self.cmd, "--root", "/var/www/html", *extra)

    def test_present(self):
        self.base_answers()
        rc, out = self.downloads()
        self.assertEqual(rc, 0, out)
        self.assertIn("ATTACHMENTS=2 MISSING=0", out)
        self.assertIn("DIGITAL_PRODUCTS=1 MISSING=0", out)
        self.assertIn("STATUS: files-present", out)

    def test_missing_attachment_is_named(self):
        self.base_answers(**{"ls -1": "index.php\\nabc1\\nfed9"})
        rc, out = self.downloads()
        self.assertEqual(rc, 1)
        self.assertIn("ATTACHMENTS=2 MISSING=1", out)
        self.assertIn("MISSING attachment 8: abc2 (safety sheet.pdf)", out)
        self.assertIn("STATUS: files-missing", out)

    def test_missing_digital_product_is_named(self):
        self.base_answers(**{"ls -1": "index.php\\nabc1\\nabc2"})
        rc, out = self.downloads()
        self.assertEqual(rc, 1)
        self.assertIn("MISSING file of product 31: fed9 (ebook.epub)", out)
        self.assertIn("STATUS: files-missing", out)

    def test_row_without_a_file_name_is_missing(self):
        self.base_answers(**{self.LIST_PRODUCTS: "31\\t\\tebook.epub"})
        rc, out = self.downloads()
        self.assertIn("MISSING file of product 31: no file name in the row (ebook.epub)", out)
        self.assertIn("STATUS: files-missing", out)

    def test_every_missing_file_is_listed(self):
        rows = "\\n".join("%d\\tgone%d\\tdoc%d.pdf" % (i, i, i) for i in range(1, 61))
        self.base_answers(**{"COUNT(*) FROM ab12_attachment": "60", self.LIST_ATTACHMENTS: rows})
        rc, out = self.downloads()
        self.assertEqual(out.count("MISSING attachment"), 60)

    def test_shop_without_any_reference(self):
        self.base_answers(**{"ls -1": "index.php", "COUNT(*) FROM ab12_attachment": "0",
                             "COUNT(*) FROM ab12_product_download": "0",
                             self.LIST_ATTACHMENTS: "", self.LIST_PRODUCTS: ""})
        rc, out = self.downloads()
        self.assertEqual(rc, 0, out)
        self.assertIn("ATTACHMENTS=0 MISSING=0", out)

    def test_unreadable_folder_is_not_present(self):
        for listing in ("ERROR", ""):
            self.base_answers(**{"ls -1": listing, "COUNT(*) FROM ab12_attachment": "0",
                                 "COUNT(*) FROM ab12_product_download": "0",
                                 self.LIST_ATTACHMENTS: "", self.LIST_PRODUCTS: ""})
            rc, out = self.downloads()
            self.assertEqual(rc, 1, out)
            self.assertIn("STATUS: probe-error", out)

    def test_missing_table_is_an_error(self):
        self.base_answers(**{"COUNT(*) FROM ab12_product_download": "ERROR"})
        rc, out = self.downloads()
        self.assertEqual(rc, 1)
        self.assertIn("STATUS: probe-error", out)

    def test_silent_client_is_not_an_empty_table(self):
        # The client answers nothing, without an error: no reference was read.
        self.base_answers(**{"COUNT(*) FROM ab12_attachment": "", self.LIST_ATTACHMENTS: ""})
        rc, out = self.downloads()
        self.assertEqual(rc, 1)
        self.assertIn("STATUS: probe-error", out)

    def test_file_lost_on_the_source_is_reported_and_does_not_block(self):
        self.base_answers(**{"ls -1": "index.php\\nabc1\\nfed9"})
        rc, out = self.downloads("--keep", self.keep_file("abc2\tlost on the old shop\n"))
        self.assertEqual(rc, 0, out)
        self.assertIn("LOST_ON_SOURCE=1", out)
        self.assertIn("KEPT attachment 8: abc2 (safety sheet.pdf) — lost on the old shop", out)
        self.assertIn("STATUS: files-present", out)

    def test_file_the_migration_lost_stays_red_next_to_a_kept_one(self):
        self.base_answers(**{"ls -1": "index.php\\nabc1"})
        rc, out = self.downloads("--keep", self.keep_file("abc2\tlost on the old shop\n"))
        self.assertEqual(rc, 1)
        self.assertIn("MISSING file of product 31: fed9", out)
        self.assertNotIn("MISSING attachment 8", out)
        self.assertIn("STATUS: files-missing", out)

    def test_stale_keep_entry_blocks_files_present(self):
        # abc2 is there again: left in the list, it would hide its next loss.
        self.base_answers()
        rc, out = self.downloads("--keep", self.keep_file("abc2\tlost on the old shop\n"))
        self.assertEqual(rc, 1)
        self.assertIn("STALE-KEEP abc2", out)
        self.assertIn("STATUS: files-missing", out)

    def test_list_shorter_than_the_count_is_an_error(self):
        self.base_answers(**{"COUNT(*) FROM ab12_attachment": "3"})
        rc, out = self.downloads()
        self.assertEqual(rc, 1)
        self.assertIn("STATUS: probe-error", out)


if __name__ == "__main__":
    unittest.main(verbosity=1)
