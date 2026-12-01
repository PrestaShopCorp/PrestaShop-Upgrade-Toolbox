#!/usr/bin/env python3
"""Tests for hop_check — no database: the SQL client is a fake command that answers from a table
of canned results.

The cases that matter are the RED ones:

* `test_lost_queries_fail_although_version_is_right` — the defect this control exists for: the
  tool exits 0, the version key reads 9.2.0, and three migrations were lost as WARNINGs.
* `test_nothing_to_do_is_refused` — "already up to date": no migration ran.
* `test_version_key_right_schema_wrong` — the version reads right, the probe of the version's own
  change does not: the schema was not migrated.
* `test_no_probe_for_the_branch` — a hop nobody wrote a probe for cannot be proven.
* `test_myisam_left_before_the_hop_to_9` — the tables that make the hop to 9 lose migrations.
* `test_wrong_prefix_is_not_all_innodb` — an empty answer is not "everything converted".

Run: python3 test_hop_check.py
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

import hop_check as hc  # noqa: E402

FAKE_SQL = """#!/bin/sh
q="$(cat)"
while IFS="$(printf '\\t')" read -r needle answer; do
  case "$q" in *"$needle"*) [ "$answer" = "ERROR" ] && { echo "ERROR 1146" >&2; exit 1; }
                            printf '%b\\n' "$answer"; exit 0 ;; esac
done < "$FAKE_SQL_TABLE"
exit 0
"""

GOOD_LOG = "Upgrading database...\nDatabase upgraded.\nUpgrade process done.\n"
LOST_LOG = GOOD_LOG + (
    "WARNING - The execution of the query failed: 1071, Specified key was too long\n"
    "Migration file: 9.0.0.sql, Query: ALTER TABLE `ps_shop_url` CHANGE `domain` `domain` "
    "VARCHAR(255) NOT NULL\n")
OPEN_BOX = "enum('new','used','refurbished','open_box','damaged','new_with_defects')"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.sql = os.path.join(self.tmp, "fake-sql")
        with open(self.sql, "w") as fh:
            fh.write(FAKE_SQL)
        os.chmod(self.sql, os.stat(self.sql).st_mode | stat.S_IEXEC)
        self.table = os.path.join(self.tmp, "answers.tsv")
        os.environ["FAKE_SQL_TABLE"] = self.table

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def answers(self, pairs):
        with open(self.table, "w") as fh:
            fh.write("".join("%s\t%s\n" % p for p in pairs))

    def log(self, text):
        path = os.path.join(self.tmp, "hop.log")
        with open(path, "w") as fh:
            fh.write(text)
        return path

    def run_main(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = hc.main(list(argv))
        return rc, buf.getvalue()

    def hop(self, log_text, expect="9.2.0", *extra):
        return self.run_main("hop", "--log", self.log(log_text), "--sql-cmd", self.sql,
                             "--prefix", "ps_", "--expect", expect, *extra)


class TestHop(Base):
    def good_92(self, condition=OPEN_BOX):
        self.answers([("PS_VERSION_DB", "9.2.0"), ("feature_flag", "1"), ("shop_tax", "1"),
                      ("COLUMN_NAME = 'condition'", condition)])

    def test_migrated(self):
        self.good_92()
        rc, out = self.hop(GOOD_LOG)
        self.assertEqual(rc, 0, out)
        self.assertIn("PROBE=product.condition_accepts_open_box SINCE=9.2.0 ok", out)
        self.assertIn("STATUS: migrated", out)

    def test_lost_queries_fail_although_version_is_right(self):
        self.good_92()
        rc, out = self.hop(LOST_LOG)
        self.assertEqual(rc, 1)
        self.assertIn("LOSS_LINES=1", out)
        self.assertIn("LOST Migration file: 9.0.0.sql", out)
        self.assertIn("STATUS: queries-lost", out)

    def test_ignorable_failures_are_not_losses(self):
        # The tool's own "duplicate column" class of errors, logged when verbose.
        self.good_92()
        rc, out = self.hop(GOOD_LOG + "DEBUG - The execution of the query failed: 1060, Duplicate "
                           "column name. This error code can be safely ignored.\n")
        self.assertIn("STATUS: migrated", out)

    def test_losses_of_the_older_tool_and_in_french(self):
        self.good_92()
        for line in ("SQL 1.7.0.0.sql 1071 in ALTER TABLE `ps_x` ADD KEY k (a): Specified key was "
                     "too long",
                     "Warning detected during upgrade.",
                     "L'exécution de la requête a échoué : 1071, Specified key was too long",
                     "Avertissement détecté lors de la mise à jour."):
            rc, out = self.hop(GOOD_LOG + line + "\n")
            self.assertIn("STATUS: queries-lost", out, line)

    def test_nothing_to_do_is_refused(self):
        self.good_92()
        for wording in ("Your store is currently running the latest compatible version. No updates "
                        "are needed at this time.",
                        "You already have the 1.7.8.11 version.",
                        "No upgrade is possible",
                        "Votre boutique utilise actuellement la dernière version compatible."):
            rc, out = self.hop(GOOD_LOG + wording + "\n")
            self.assertIn("STATUS: hop-refused", out, wording)

    def test_version_not_reached(self):
        self.answers([("PS_VERSION_DB", "8.2.8")])
        rc, out = self.hop(GOOD_LOG)
        self.assertIn("STATUS: hop-did-not-apply", out)

    def test_unreadable_version(self):
        self.answers([("PS_VERSION_DB", "ERROR")])
        rc, out = self.hop(GOOD_LOG)
        self.assertIn("STATUS: no-version", out)

    def test_version_key_right_schema_wrong(self):
        self.good_92(condition="enum('new','used','refurbished')")
        rc, out = self.hop(GOOD_LOG)
        self.assertEqual(rc, 1)
        self.assertIn("MISSING product.condition accepts open_box", out)
        self.assertIn("STATUS: schema-incomplete", out)

    def test_pre_release_suffix_ignored(self):
        self.good_92()
        rc, out = self.hop(GOOD_LOG, "9.2.0-beta.1")
        self.assertIn("STATUS: migrated", out)

    def test_no_probe_for_the_branch(self):
        self.answers([("PS_VERSION_DB", "9.1.5"), ("feature_flag", "1"), ("shop_tax", "1")])
        rc, out = self.hop(GOOD_LOG, "9.1.5")
        self.assertIn("STATUS: no-probe", out)

    def test_probes_of_the_shipped_list_cover_the_reference_chain(self):
        # The three hops of the chain the plugin documents each have a probe of their own branch.
        probes = hc.read_probes(hc.DEFAULT_PROBES)
        for target in ("1.7.8.11", "8.2.8", "9.2.0"):
            want = hc.version_tuple(target)
            self.assertTrue(any(hc.branch(p["since"]) == hc.branch(want) for p in probes),
                            target)

    def test_empty_log_is_refused(self):
        self.good_92()
        rc, out = self.hop("")
        self.assertIn("STATUS: bad-args", out)


class TestEngines(Base):
    def engines(self, *extra):
        return self.run_main("engines", "--sql-cmd", self.sql, "--prefix", "ps_", *extra)

    def test_all_innodb(self):
        self.answers([("information_schema.TABLES", "InnoDB\\tps_orders\\nInnoDB\\tps_cart")])
        rc, out = self.engines()
        self.assertEqual(rc, 0, out)
        self.assertIn("STATUS: innodb", out)

    def test_myisam_left_before_the_hop_to_9(self):
        self.answers([("information_schema.TABLES",
                       "InnoDB\\tps_orders\\nMyISAM\\tps_shop_url\\nMyISAM\\tps_legacy_log")])
        rc, out = self.engines()
        self.assertEqual(rc, 1)
        self.assertIn("MYISAM ps_shop_url", out)
        self.assertIn("STATUS: myisam-left", out)
        decisions = os.path.join(self.tmp, "myisam.tsv")
        with open(decisions, "w") as fh:
            fh.write("ps_shop_url\tconverted by hand, by the agency, 2026-11-14\n"
                     "ps_legacy_log\tFULLTEXT on old MySQL: dropped after export, by the agency, "
                     "2026-11-14\n")
        rc, out = self.engines("--decisions", decisions)
        self.assertEqual(rc, 0, out)
        self.assertIn("DECIDED ps_legacy_log", out)
        self.assertIn("STATUS: innodb", out)
        # Converted since: the decision on ps_shop_url no longer matches anything.
        self.answers([("information_schema.TABLES", "InnoDB\\tps_orders\\nMyISAM\\tps_legacy_log")])
        rc, out = self.engines("--decisions", decisions)
        self.assertIn("STATUS: stale-decision", out)

    def test_wrong_prefix_is_not_all_innodb(self):
        self.answers([("information_schema.TABLES", "")])
        rc, out = self.engines()
        self.assertEqual(rc, 1)
        self.assertIn("STATUS: probe-error", out)


if __name__ == "__main__":
    unittest.main(verbosity=1)
