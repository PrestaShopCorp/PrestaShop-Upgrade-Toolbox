#!/usr/bin/env python3
"""Tests for containment_check — no database: the SQL client is a fake command that answers from a
table of canned results, so every state can be forced.

The cases that matter are the RED ones:

* `test_payment_forgotten_is_uncovered` — the channel people forget, because it is not thought of
  as outbound. A registry without it must not lint.
* `test_anonymisation_forgotten_is_uncovered` — the mail cut alone, with real addresses left in
  the copy: the second layer must be declared too.
* `test_cut_without_restore_is_incomplete` — a guardrail nobody wrote the way back for.
* `test_equal_states_cannot_fail` — a probe whose contained and live values are equal can never
  tell the two states apart.
* `test_empty_probe_fails` — the cut that targeted a key or table the target does not have: zero
  rows, exit 0, and a copy everyone believed isolated.
* `test_still_contained_at_cutover_is_mismatch` — the guardrail never switched back on.
* `test_values_are_never_printed` — configuration values hold API keys.
* `test_example_registry_lints_but_cannot_verify` — the shipped example is well-formed, and its
  placeholder payment probe reads nothing, so it fails until it is adapted.

Run: python3 test_containment_check.py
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

import containment_check as cc  # noqa: E402

EXAMPLE = os.path.join(HERE, "..", "..", "prestashop-upgrade-toolbox-core", "references",
                       "containment-registry.example.tsv")

# Fake client: reads the query on stdin and answers from FAKE_SQL (lines "<needle>\t<answer>").
FAKE_SQL = """#!/bin/sh
q="$(cat)"
while IFS="$(printf '\\t')" read -r needle answer; do
  case "$q" in *"$needle"*) [ "$answer" = "ERROR" ] && { echo "ERROR 1146" >&2; exit 1; }
                            printf '%s\\n' "$answer"; exit 0 ;; esac
done < "$FAKE_SQL_TABLE"
exit 0
"""

ALL = ["mail", "payment", "analytics", "sync", "newsletter", "feeds", "webservice",
       "scheduled-jobs", "vendor", "privacy"]


def line(channel, kind="sql", probe="SELECT x", contained="0", live="1", restore="step R"):
    return "\t".join([channel, kind, probe, contained, live, restore])


class ContainmentTest(unittest.TestCase):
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

    def registry(self, lines):
        path = os.path.join(self.tmp, "registry.tsv")
        with open(path, "w") as fh:
            fh.write("# channel\tkind\tprobe\tcontained\tlive\trestore\n")
            fh.write("".join(l + "\n" for l in lines))
        return path

    def answers(self, pairs):
        with open(self.table, "w") as fh:
            fh.write("".join("%s\t%s\n" % p for p in pairs))

    def full(self, **override):
        lines = []
        for fam in ALL:
            lines.append(override.get(fam, line(fam + ":main", probe="SELECT %s_state" % fam,
                                                contained="0", live="1")))
        return [l for l in lines if l]

    def run_main(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cc.main(list(argv))
        out = buf.getvalue()
        return [l for l in out.splitlines() if l.startswith("STATUS: ")][-1].split()[1], rc, out

    def test_well_formed(self):
        status, rc, _ = self.run_main("lint", "--registry", self.registry(self.full()))
        self.assertEqual((status, rc), ("well-formed", 0))

    def test_payment_forgotten_is_uncovered(self):
        status, rc, out = self.run_main("lint", "--registry",
                                        self.registry(self.full(payment="")))
        self.assertEqual((status, rc), ("uncovered-channel", 1))
        self.assertIn("UNCOVERED=payment", out)

    def test_anonymisation_forgotten_is_uncovered(self):
        # Mail cut but addresses left real: one replay that restores the mail method and the
        # copy writes to every customer. The registry must say how the addresses are anonymised.
        status, rc, out = self.run_main("lint", "--registry",
                                        self.registry(self.full(privacy="")))
        self.assertEqual((status, rc), ("uncovered-channel", 1))
        self.assertIn("UNCOVERED=privacy", out)

    def test_the_upgrade_tools_vendor_calls_cannot_be_forgotten(self):
        status, rc, out = self.run_main("lint", "--registry",
                                        self.registry(self.full(vendor="")))
        self.assertEqual((status, rc), ("uncovered-channel", 1))
        self.assertIn("UNCOVERED=vendor", out)
        # Declared not applicable with how the hops are kept offline: covered.
        reg = self.full(vendor=line("vendor:upgrade-apis", kind="none", probe="", contained="",
                                    live="", restore="n/a: hop containers resolve the vendor's "
                                    "hosts to 127.0.0.1"))
        self.assertEqual(self.run_main("lint", "--registry", self.registry(reg))[:2],
                         ("well-formed", 0))

    def test_cut_without_restore_is_incomplete(self):
        reg = self.registry(self.full(feeds=line("feeds:catalogue", restore="")))
        status, rc, _ = self.run_main("lint", "--registry", reg)
        self.assertEqual((status, rc), ("incomplete", 1))

    def test_equal_states_cannot_fail(self):
        reg = self.registry(self.full(analytics=line("analytics:tags", contained="1", live="1")))
        status, _, out = self.run_main("lint", "--registry", reg)
        self.assertEqual(status, "incomplete")
        self.assertIn("can never fail", out)

    def test_not_applicable_needs_a_reason(self):
        reg = self.registry(self.full(sync="\t".join(["sync:erp", "none", "", "", "", "n/a:"])))
        status, _, _ = self.run_main("lint", "--registry", reg)
        self.assertEqual(status, "incomplete")

    def test_contained_as_declared(self):
        self.answers([("%s_state" % f, "0") for f in ALL])
        status, rc, _ = self.run_main("verify", "--registry", self.registry(self.full()),
                                      "--state", "contained", "--sql-cmd", self.sql)
        self.assertEqual((status, rc), ("as-declared", 0))

    def test_value_matching_both_states_is_a_mismatch(self):
        # contained `~.*` accepts the live answer too: the channel would read contained while live.
        self.answers([("%s_state" % f, "1") for f in ALL])
        lines = self.full(mail=line("mail:main", probe="SELECT mail_state", contained="~.*",
                                    live="1"))
        lines = [l if not l.startswith("mail:") else l for l in lines]
        reg = self.registry([l for l in lines if l.startswith("mail:")] +
                            [line(f + ":main", kind="none", probe="", contained="", live="",
                                  restore="n/a: not on this test shop") for f in ALL if f != "mail"])
        status, rc, out = self.run_main("verify", "--registry", reg, "--state", "contained",
                                        "--sql-cmd", self.sql)
        self.assertEqual((status, rc), ("mismatch", 1), out)
        self.assertIn("found=both-states", out)

    def test_still_contained_at_cutover_is_mismatch(self):
        self.answers([("%s_state" % f, "1") for f in ALL if f != "newsletter"]
                     + [("newsletter_state", "0")])
        status, rc, out = self.run_main("verify", "--registry", self.registry(self.full()),
                                        "--state", "live", "--sql-cmd", self.sql)
        self.assertEqual((status, rc), ("mismatch", 1))
        self.assertIn("CHANNEL=newsletter:main STATE=MISMATCH expected=live found=contained", out)

    def test_empty_probe_fails(self):
        self.answers([("%s_state" % f, "0") for f in ALL if f != "mail"])
        status, rc, out = self.run_main("verify", "--registry", self.registry(self.full()),
                                        "--state", "contained", "--sql-cmd", self.sql)
        self.assertEqual((status, rc), ("empty-probe", 1))
        self.assertIn("CHANNEL=mail:main STATE=EMPTY", out)

    def test_probe_error_fails(self):
        self.answers([("mail_state", "ERROR")] + [("%s_state" % f, "0") for f in ALL])
        status, rc, _ = self.run_main("verify", "--registry", self.registry(self.full()),
                                      "--state", "contained", "--sql-cmd", self.sql)
        self.assertEqual((status, rc), ("probe-error", 1))

    def test_regex_values(self):
        reg = self.registry(self.full(mail=line("mail:main", probe="SELECT mail_state",
                                                contained="3", live="~[12]")))
        self.answers([("mail_state", "2")] + [("%s_state" % f, "1") for f in ALL])
        status, _, _ = self.run_main("verify", "--registry", reg, "--state", "live",
                                     "--sql-cmd", self.sql)
        self.assertEqual(status, "as-declared")

    def test_cmd_probe(self):
        reg = self.registry(self.full(feeds=line("feeds:catalogue", kind="cmd",
                                                 probe="printf 0", contained="0", live="~[1-9]")))
        self.answers([("%s_state" % f, "0") for f in ALL])
        status, _, _ = self.run_main("verify", "--registry", reg, "--state", "contained",
                                     "--sql-cmd", self.sql)
        self.assertEqual(status, "as-declared")

    def test_values_are_never_printed(self):
        self.answers([("%s_state" % f, "sk_live_SECRETVALUE") for f in ALL])
        _, _, out = self.run_main("verify", "--registry", self.registry(self.full()),
                                  "--state", "contained", "--sql-cmd", self.sql)
        self.assertNotIn("SECRETVALUE", out)

    def test_sql_probes_need_a_client(self):
        status, rc, _ = self.run_main("verify", "--registry", self.registry(self.full()),
                                      "--state", "live")
        self.assertEqual((status, rc), ("bad-args", 1))

    def test_example_registry_lints_but_cannot_verify(self):
        status, _, _ = self.run_main("lint", "--registry", EXAMPLE)
        self.assertEqual(status, "well-formed")
        self.answers([("PS_MAIL_METHOD", "3"), ("PS_WEBSERVICE", "0")])
        status, _, out = self.run_main("verify", "--registry", EXAMPLE, "--state", "contained",
                                       "--sql-cmd", self.sql)
        self.assertIn(status, ("empty-probe", "probe-error", "mismatch"))
        self.assertIn("CHANNEL=payment:card STATE=EMPTY", out)


if __name__ == "__main__":
    unittest.main(verbosity=1)
