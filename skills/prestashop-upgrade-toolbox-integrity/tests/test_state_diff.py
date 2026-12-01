#!/usr/bin/env python3
"""Tests for state_diff — no database, no server, no container.

The captures are written by hand, in the format capture-sets.py produces (one sorted entry per
line). The cases that matter are the RED ones:

* `test_uninstalled_module_is_undecided` — the defect this control exists for: a module present
  before a hop and gone after it, with nobody's decision, must stop the run. The upgrade tool
  that removed it exited 0.
* `test_module_that_appeared_is_undecided` — the symmetric case: a module the new version brought,
  enabled, that nobody asked for.
* `test_global_switch_flip_is_undecided` — overrides switched off by a hop: no module changed,
  every page behaves differently.
* `test_stale_decision_fails` — a decision that matches nothing must not be applied silently to
  whatever comes next.
* `test_unsigned_decision_is_bad_args` — a decision with no signature is not a decision.
* `test_unexpected_payment_module` — `expect` on the payment hook catches a module that arrived on
  its own, even when no comparison introduced it.

Run: python3 test_state_diff.py
"""
import io
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

import state_diff as sd  # noqa: E402

BEFORE = {
    "modules": ["cardgateway|on|1.0.0", "blockcart|on|1.6.0"],
    "hook_modules": ["displayHeader|blockcart|shop1", "paymentOptions|cardgateway|shop1"],
    "global_switches": ["PS_DISABLE_OVERRIDES|shop0=0"],
}


class StateDiffTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def capture(self, name, sets):
        d = os.path.join(self.tmp, name)
        os.makedirs(d)
        for set_name, entries in sets.items():
            with open(os.path.join(d, set_name + ".set"), "w") as fh:
                fh.write("".join(e + "\n" for e in sorted(entries)))
        return d

    def decisions(self, lines):
        path = os.path.join(self.tmp, "decisions.tsv")
        with open(path, "w") as fh:
            fh.write("# set\tsign\tglob\tdecision\twho\n")
            fh.write("".join("\t".join(l) + "\n" for l in lines))
        return path

    def run_main(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = sd.main(list(argv))
        out = buf.getvalue()
        status = [l for l in out.splitlines() if l.startswith("STATUS: ")][-1].split()[1]
        return status, rc, out

    def after(self, **changes):
        sets = {k: list(v) for k, v in BEFORE.items()}
        sets.update(changes)
        return sets

    def test_identical(self):
        status, rc, _ = self.run_main("compare", self.capture("a", BEFORE),
                                      self.capture("b", BEFORE))
        self.assertEqual((status, rc), ("identical", 0))

    def test_uninstalled_module_is_undecided(self):
        after = self.after(modules=["blockcart|on|1.6.0"],
                           hook_modules=["displayHeader|blockcart|shop1"])
        status, rc, out = self.run_main("compare", self.capture("a", BEFORE),
                                        self.capture("b", after))
        self.assertEqual((status, rc), ("undecided", 1))
        self.assertIn("UNDECIDED - modules: cardgateway|on|1.0.0", out)
        self.assertIn("UNDECIDED - hook_modules: paymentOptions|cardgateway|shop1", out)

    def test_module_that_appeared_is_undecided(self):
        after = self.after(modules=BEFORE["modules"] + ["splitpay|on|2.0.0"])
        status, rc, out = self.run_main("compare", self.capture("a", BEFORE),
                                        self.capture("b", after))
        self.assertEqual((status, rc), ("undecided", 1))
        self.assertIn("UNDECIDED + modules: splitpay|on|2.0.0", out)

    def test_global_switch_flip_is_undecided(self):
        after = self.after(global_switches=["PS_DISABLE_OVERRIDES|shop0=1"])
        status, _, out = self.run_main("compare", self.capture("a", BEFORE),
                                       self.capture("b", after))
        self.assertEqual(status, "undecided")
        self.assertIn("PS_DISABLE_OVERRIDES|shop0=1", out)

    def test_every_change_decided(self):
        after = self.after(modules=["blockcart|on|1.7.0", "cardgateway|on|1.0.0"])
        dec = self.decisions([("modules", "-", "blockcart|*", "upgraded by the hop", "lead"),
                              ("modules", "+", "blockcart|*", "upgraded by the hop", "lead")])
        status, rc, out = self.run_main("compare", self.capture("a", BEFORE),
                                        self.capture("b", after), "--decisions", dec)
        self.assertEqual((status, rc), ("decided", 0))
        self.assertIn("upgraded by the hop (lead)", out)

    def test_stale_decision_fails(self):
        dec = self.decisions([("modules", "-", "oldmodule|*", "dropped", "lead")])
        status, rc, out = self.run_main("compare", self.capture("a", BEFORE),
                                        self.capture("b", BEFORE), "--decisions", dec)
        self.assertEqual((status, rc), ("stale-decision", 1))
        self.assertIn("oldmodule", out)

    def test_unsigned_decision_is_bad_args(self):
        dec = self.decisions([("modules", "-", "cardgateway|*", "dropped", "")])
        status, rc, _ = self.run_main("compare", self.capture("a", BEFORE),
                                      self.capture("b", BEFORE), "--decisions", dec)
        self.assertEqual((status, rc), ("bad-args", 1))

    def test_set_lists_differ(self):
        after = {k: v for k, v in BEFORE.items() if k != "global_switches"}
        status, rc, _ = self.run_main("compare", self.capture("a", BEFORE),
                                      self.capture("b", after))
        self.assertEqual((status, rc), ("set-lists-differ", 1))

    def test_empty_set_fails(self):
        after = self.after(hook_modules=[])
        status, rc, _ = self.run_main("compare", self.capture("a", BEFORE),
                                      self.capture("b", after))
        self.assertEqual((status, rc), ("empty-set", 1))

    def test_unexpected_payment_module(self):
        cap = self.capture("t", self.after(hook_modules=BEFORE["hook_modules"]
                                           + ["paymentOptions|splitpay|shop1"]))
        exp = os.path.join(self.tmp, "expected.txt")
        with open(exp, "w") as fh:
            fh.write("paymentOptions|cardgateway|*\n")
        status, rc, out = self.run_main("expect", cap, "--set", "hook_modules",
                                        "--filter", "paymentOptions|*", "--expected", exp)
        self.assertEqual((status, rc), ("unexpected", 1))
        self.assertIn("UNEXPECTED paymentOptions|splitpay|shop1", out)

    def test_missing_expected_payment_module(self):
        cap = self.capture("t", self.after(hook_modules=["displayHeader|blockcart|shop1"]))
        exp = os.path.join(self.tmp, "expected.txt")
        with open(exp, "w") as fh:
            fh.write("paymentOptions|cardgateway|*\n")
        status, rc, _ = self.run_main("expect", cap, "--set", "hook_modules",
                                      "--filter", "paymentOptions|*", "--expected", exp)
        self.assertEqual((status, rc), ("missing-expected", 1))

    def test_as_expected(self):
        cap = self.capture("t", BEFORE)
        exp = os.path.join(self.tmp, "expected.txt")
        with open(exp, "w") as fh:
            fh.write("# the only payment module agreed with the merchant\n"
                     "paymentOptions|cardgateway|*\n")
        status, rc, _ = self.run_main("expect", cap, "--set", "hook_modules",
                                      "--filter", "paymentOptions|*", "--expected", exp)
        self.assertEqual((status, rc), ("as-expected", 0))


if __name__ == "__main__":
    unittest.main(verbosity=1)
