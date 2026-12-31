#!/usr/bin/env python3
"""Tests for dossier.py — a temporary dossier per test, no shop needed.

The cases that matter are the RED ones:

* `test_done_without_proof_is_unproven` — "done" written by hand, gate empty.
* `test_failing_status_is_not_proof` — a dated STATUS line that is not a passing one.
* `test_status_without_date_is_not_proof` — a STATUS line nobody can place in time.
* `test_tampered_expected_is_bad_gate` — writing "failed" as the expected status of a control.
* `test_removed_marker_is_bad_status` — a step file whose marker was edited away.
* `test_stale_readme_is_drift` — a README that no longer says what the step files say.
* `test_journal_entry_outside_the_table_is_bad_journal` — an entry written as a heading, which
  the page and the report would show nowhere.
* `test_password_in_a_profile_command_is_refused` — a client command holding its password,
  which every command written from the profile would print.
* `test_init_never_overwrites` — a second init on a live dossier writes nothing.
* `test_another_skills_script_is_never_run` — in a skills folder shared with other skills, a
  `scripts/smoke.py` that is not ours never stands in for ours.

The page (dossier.html) never says more than `check`:

* `test_result_typed_by_hand_is_not_shown_proven` — a passing STATUS without its log stays "not
  proven" on the page too.
* `test_failing_expected_status_is_shown_failing` — a tampered expected status is never green.
* `test_stale_page_is_drift` — a fragment changed, the page not rewritten.
* `test_stale_report_is_drift` — a step status changed, the report not rewritten.
* `test_page_never_reads_local_files` — a secret in a *.local.* file never reaches the page.

The end-of-audit report (audit-report.html) never passes off a form as content:

* `test_a_skeleton_left_in_one_section_is_listed` — one section still its skeleton: unwritten.

And the one that keeps the dossier usable in any language:

* `test_translated_dossier_still_checks` — every heading translated, the check still reads it.

Run: python3 test_dossier.py
"""
import glob
import io
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import dossier  # noqa: E402

DOSSIER = os.path.join(HERE, "..", "scripts", "dossier.py")

PROOF_LINT = ("2026-11-13 — STATUS: well-formed (every family has a decision) "
             "· logs/containment-ref-lint.log")
PROOF_CONTAINMENT = ("2026-11-14 — STATUS: as-declared (every row verified) "
                     "· logs/containment-ref-verify.log")


def run(argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = dossier.main(argv)
    return code, buf.getvalue()


def prove_dayafter(text, result="n/a: not in this test"):
    """Fill every J+1 result of a 05-cutover text."""
    begin, end = text.index("<!-- dayafter:begin -->"), text.index("<!-- dayafter:end -->")
    lines = text[begin:end].split("\n")
    for i, line in enumerate(lines):
        c = [x.strip() for x in line.strip().strip("|").split("|")]
        if line.startswith("| ") and len(c) == 3 and not c[2] and not c[0].startswith("Check"):
            lines[i] = "| %s | %s | %s |" % (c[0], c[1], result)
    return text[:begin] + "\n".join(lines) + text[end:]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.dir = os.path.join(self.tmp, "migration")
        code, out = run(["init", "--dir", self.dir, "--lang", "fr", "--shop", "Test shop",
                         "--source", "1.6.1.20", "--target", "9.1.4"])
        self.assertEqual(code, 0, out)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def path(self, name):
        return os.path.join(self.dir, name)

    def edit(self, name, fn):
        with open(self.path(name), encoding="utf-8") as fh:
            text = fh.read()
        with open(self.path(name), "w", encoding="utf-8") as fh:
            fh.write(fn(text))

    def set_status(self, step, status):
        self.edit(step + ".md", lambda t: re.sub(r"(· status: )\S+( -->)", r"\g<1>%s\2" % status,
                                                 t, count=1))

    def prove_audit(self, logs=True, all_rows=True):
        if logs:
            os.makedirs(self.path("logs"), exist_ok=True)
            for name, status in (("containment-ref-lint.log", "well-formed"),
                                 ("containment-ref-verify.log", "as-declared")):
                with open(self.path("logs/" + name), "w") as fh:
                    fh.write("output\nSTATUS: %s (from the control)\n" % status)
        def fill(t):
            t = t.replace("| well-formed | |", "| well-formed | %s |" % PROOF_LINT, 1)
            t = t.replace("| as-declared | |", "| as-declared | %s |" % PROOF_CONTAINMENT, 1)
            if all_rows:
                t = t.replace("| covered | |", "| covered | n/a: not in this test |", 1)
                t = t.replace("| inventoried | |", "| inventoried | n/a: not in this test |", 1)
                t = t.replace("| decided, identical | |",
                              "| decided, identical | n/a: not in this test |", 1)
            return t
        self.edit("00-audit.md", fill)


class TestInit(Base):
    def test_created_and_consistent(self):
        code, out = run(["check", "--dir", self.dir])
        self.assertEqual(code, 0, out)
        self.assertIn("STATUS: consistent", out)
        with open(self.path("README.md"), encoding="utf-8") as fh:
            readme = fh.read()
        self.assertIn("language=fr", readme)
        self.assertIn("| 00-audit | not-started | 0 / 5 |", readme)
        with open(self.path(".gitignore"), encoding="utf-8") as fh:
            self.assertIn("*.local.*", fh.read())
        # A project that is also the web root must not serve the dossier.
        with open(self.path(".htaccess"), encoding="utf-8") as fh:
            self.assertIn("Require all denied", fh.read())
        self.assertNotIn("HTACCESS=missing", out)
        # A dossier without it (created before init wrote it) is told, not refused.
        os.remove(self.path(".htaccess"))
        code, out = run(["check", "--dir", self.dir])
        self.assertEqual(code, 0, out)
        self.assertIn("HTACCESS=missing", out)

    def test_init_never_overwrites(self):
        self.edit("journal.md", lambda t: t + "| 2026-11-13 | 00 | 2 h | kept | | |\n")
        code, out = run(["init", "--dir", self.dir, "--lang", "en", "--shop", "x",
                         "--source", "1.7", "--target", "9"])
        self.assertEqual(code, 1)
        self.assertIn("STATUS: exists", out)
        with open(self.path("journal.md"), encoding="utf-8") as fh:
            self.assertIn("kept", fh.read())


class TestCheck(Base):
    def test_done_without_proof_is_unproven(self):
        self.set_status("00-audit", "done")
        code, out = run(["check", "--dir", self.dir])
        self.assertEqual(code, 1)
        self.assertIn("STATUS: unproven", out)

    def test_done_with_proof_is_consistent(self):
        self.prove_audit()
        self.set_status("00-audit", "done")
        code, out = run(["check", "--dir", self.dir])
        self.assertIn("STATUS: drift", out)                  # the README must follow
        code, out = run(["check", "--dir", self.dir, "--write"])
        self.assertEqual(code, 0, out)
        self.assertIn("STEP=00-audit STATUS=done GATE_PROVEN=5/5", out)

    def test_failing_status_is_not_proof(self):
        self.prove_audit()
        self.edit("00-audit.md", lambda t: t.replace(
            "STATUS: as-declared (every row verified",
            "STATUS: not-contained (every row verified"))
        self.set_status("00-audit", "done")
        code, out = run(["check", "--dir", self.dir])
        self.assertIn("STATUS: unproven", out)

    def test_status_without_date_is_not_proof(self):
        self.prove_audit()
        self.edit("00-audit.md", lambda t: t.replace("2026-11-14 — ", ""))
        self.set_status("00-audit", "done")
        code, out = run(["check", "--dir", self.dir])
        self.assertIn("STATUS: unproven", out)

    def test_not_applicable_needs_a_reason(self):
        self.edit("05-cutover.md", lambda t: t.replace("| matches-staging | |",
                                                       "| matches-staging | n/a: |"))
        self.set_status("05-cutover", "done")
        code, out = run(["check", "--dir", self.dir])
        self.assertIn("STATUS: unproven", out)

    def test_blocking_check_without_logs_is_unproven(self):
        # Prove every gate row of 06 by n/a so only the before/after checks decide.
        def prove(t):
            out = []
            for line in t.splitlines():
                c = [x.strip() for x in line.strip().strip("|").split("|")]
                if line.startswith("|") and len(c) == 4 and c[1].startswith("`") and not c[3]:
                    line = "| %s | %s | %s | n/a: not in this test |" % tuple(c[:3])
                out.append(line)
            return prove_dayafter("\n".join(out))
        self.edit("05-cutover.md", prove)
        self.set_status("05-cutover", "done")
        code, out = run(["check", "--dir", self.dir])
        self.assertIn("STATUS: unproven", out)
        self.assertIn("check 1. Performance", out)
        self.assertNotIn("check 14.", out)          # informative rows block nothing

        def fill(t):
            out = []
            for line in t.splitlines():
                if line.startswith("| ") and "| 🔴 |" in line:
                    label = line.split("|")[1].strip()
                    line = "| %s | 🔴 | logs/before.log | n/a: same as before | |" % label
                out.append(line)
            return "\n".join(out)
        self.edit("05-cutover.md", fill)
        # The cited log does not exist yet: a typed path proves nothing.
        code, out = run(["check", "--dir", self.dir])
        self.assertIn("STATUS: unproven", out)
        self.assertIn("cites no existing log", out)
        os.makedirs(self.path("logs"), exist_ok=True)
        with open(self.path("logs/before.log"), "w") as fh:
            fh.write("PageSpeed report, saved 2026-11-14\n")
        code, out = run(["check", "--dir", self.dir, "--write"])
        self.assertEqual(code, 0, out)
        self.assertIn("STATUS: consistent", out)

    def test_day_after_is_part_of_the_proof(self):
        # The cutover done with an empty J+1: the project would close on a check nobody ran.
        def gates_and_checks(t):
            out = []
            for line in t.splitlines():
                c = [x.strip() for x in line.strip().strip("|").split("|")]
                if line.startswith("|") and len(c) == 4 and c[1].startswith("`") and not c[3]:
                    line = "| %s | %s | %s | n/a: not in this test |" % tuple(c[:3])
                if line.startswith("| ") and "| 🔴 |" in line:
                    line = "| %s | 🔴 | n/a: x | n/a: y | |" % line.split("|")[1].strip()
                out.append(line)
            return "\n".join(out)
        self.edit("05-cutover.md", gates_and_checks)
        self.set_status("05-cutover", "done")
        code, out = run(["check", "--dir", self.dir])
        self.assertIn("STATUS: unproven", out)
        self.assertIn("J+1 Invoice numbering — its result cites no existing log", out)
        # A log cited for every line, the log present: the step can close.
        self.edit("05-cutover.md", lambda t: prove_dayafter(t, "seen 2026-11-15 · logs/j1.log"))
        os.makedirs(self.path("logs"), exist_ok=True)
        with open(self.path("logs/j1.log"), "w") as fh:
            fh.write("orders of the day, per payment method\n")
        code, out = run(["check", "--dir", self.dir, "--write"])
        self.assertEqual(code, 0, out)

    def test_dropped_day_after_row_is_bad_gate(self):
        self.edit("05-cutover.md", lambda t: re.sub(r"\| Invoice numbering \|.*\n", "", t, count=1))
        code, out = run(["check", "--dir", self.dir])
        self.assertIn("STATUS: bad-gate", out)
        self.assertIn("J+1 checks", out)

    def test_dropped_blocking_check_is_bad_gate(self):
        self.edit("05-cutover.md", lambda t: "\n".join(
            l for l in t.splitlines() if not l.startswith("| 11. CDN")))
        code, out = run(["check", "--dir", self.dir])
        self.assertIn("STATUS: bad-gate", out)
        self.assertIn("13 blocking before/after checks and this step 12", out)

    def test_tampered_expected_is_bad_gate(self):
        self.edit("00-audit.md", lambda t: t.replace("| covered | |", "| not-covered | |"))
        code, out = run(["check", "--dir", self.dir])
        self.assertEqual(code, 1)
        self.assertIn("STATUS: bad-gate", out)

    def test_renamed_control_is_bad_gate_not_ignored(self):
        # A dossier written before a control was renamed: ignoring the row would let the step
        # pass without that proof. Here, the password proof of the data step.
        self.edit("01-data.md", lambda t: t.replace("`check-password-lineage.py",
                                                    "`check-password-lineage.sh"))
        code, out = run(["check", "--dir", self.dir])
        self.assertEqual(code, 1)
        self.assertIn("STATUS: bad-gate", out)

    def test_unknown_script_is_bad_gate(self):
        self.edit("04-integrity.md", lambda t: t.replace("`smoke.py", "`my-own-smoke.py"))
        code, out = run(["check", "--dir", self.dir])
        self.assertIn("STATUS: bad-gate", out)
        self.assertIn("my-own-smoke.py, which is not a known control", out)

    def test_result_typed_by_hand_is_not_proof(self):
        # A dated passing STATUS line with no log behind it proves only that someone typed it.
        self.prove_audit(logs=False)
        self.set_status("00-audit", "done")
        code, out = run(["check", "--dir", self.dir])
        self.assertIn("STATUS: unproven", out)
        self.assertIn("a result typed by hand proves only that someone typed it", out)

    def test_log_saying_otherwise_is_not_proof(self):
        self.prove_audit()
        with open(self.path("logs/containment-ref-verify.log"), "w") as fh:
            fh.write("STATUS: not-contained (some rows are not contained)\n")
        self.set_status("00-audit", "done")
        code, out = run(["check", "--dir", self.dir])
        self.assertIn("STATUS: unproven", out)

    def test_dropped_template_row_is_bad_gate(self):
        self.edit("04-integrity.md", lambda t: re.sub(r"\| Critical routes, no soft 404 \|.*\n", "",
                                                      t, count=1))
        code, out = run(["check", "--dir", self.dir])
        self.assertIn("STATUS: bad-gate", out)
        self.assertIn("the template gates on smoke.py", out)

    def test_gate_row_with_five_cells_is_bad_gate(self):
        self.edit("04-integrity.md", lambda t: t.replace("| ok | |", "| ok | | extra |", 1))
        code, out = run(["check", "--dir", self.dir])
        self.assertIn("STATUS: bad-gate", out)
        self.assertIn("has 5 cells", out)

    def test_another_table_mentioning_a_control_is_not_a_gate_row(self):
        # The day's log of the cutover names a control in its second cell, without backticks.
        self.edit("05-cutover.md", lambda t: t + "\n| 10:05 | Carry-over planned with "
                  "staging_delta.py plan | ops | 12 tables |\n")
        code, out = run(["check", "--dir", self.dir])
        self.assertIn("STATUS: consistent", out)

    def test_workaround_row_naming_a_php_file_is_not_a_gate_row(self):
        # The workarounds table of the audit step: a cell may start with a file name in backticks.
        self.edit("00-audit.md", lambda t: t.replace(
            "| Date | Workaround | Consequence for the audit |\n|---|---|---|\n",
            "| Date | Workaround | Consequence for the audit |\n|---|---|---|\n"
            "| 2026-01-01 | `parameters.php` regenerated locally | customer logins cannot be tested |\n", 1))
        code, out = run(["check", "--dir", self.dir, "--write"])
        self.assertEqual(code, 0, out)
        self.assertNotIn("BAD-GATE", out)

    def test_malformed_gate_row_is_cited_by_line(self):
        self.edit("04-integrity.md", lambda t: t.replace("| ok | |", "| ok | | extra |", 1))
        with open(self.path("04-integrity.md"), encoding="utf-8") as fh:
            line = next(n for n, l in enumerate(fh, 1) if "| ok | | extra |" in l)
        code, out = run(["check", "--dir", self.dir])
        self.assertIn("04-integrity.md:%d:" % line, out)

    def test_translated_gate_table_is_still_read(self):
        # The dossier is written in the merchant's language, headings included.
        for step in ("00-audit", "01-data", "02-modules", "03-theme", "04-integrity", "05-cutover"):
            self.edit(step + ".md", lambda t: t.replace("| Control | Command | Expected | Result |",
                                                        "| Contrôle | Commande | Attendu | Résultat |"))
        self.edit("04-integrity.md", lambda t: t.replace("`smoke.py", "`my-own-smoke.py"))
        code, out = run(["check", "--dir", self.dir])
        self.assertIn("STATUS: bad-gate", out)
        self.assertIn("my-own-smoke.py, which is not a known control", out)

    def test_log_in_a_subfolder_proves(self):
        self.prove_audit()
        os.makedirs(self.path("logs/run2"))
        for name in ("containment-ref-lint.log", "containment-ref-verify.log"):
            os.rename(self.path("logs/" + name), self.path("logs/run2/" + name))
        self.edit("00-audit.md", lambda t: t.replace("logs/containment", "logs/run2/containment"))
        self.set_status("00-audit", "done")
        code, out = run(["check", "--dir", self.dir, "--write"])
        self.assertEqual(code, 0, out)
        self.assertIn("STEP=00-audit STATUS=done GATE_PROVEN=5/5", out)

    def test_cited_path_that_is_not_a_file_is_named(self):
        self.prove_audit()
        os.makedirs(self.path("logs/run2"))
        self.edit("00-audit.md", lambda t: t.replace("logs/containment-ref-lint.log", "logs/run2", 1))
        self.set_status("00-audit", "done")
        code, out = run(["check", "--dir", self.dir])
        self.assertIn("STATUS: unproven", out)
        self.assertIn("it cites logs/run2, which is not a file of the dossier", out)

    def test_log_path_climbing_out_of_logs_proves_nothing(self):
        self.prove_audit()
        os.rename(self.path("logs/containment-ref-lint.log"), self.path("lint.log"))
        self.edit("00-audit.md", lambda t: t.replace("logs/containment-ref-lint.log",
                                                     "logs/../lint.log", 1))
        self.set_status("00-audit", "done")
        code, out = run(["check", "--dir", self.dir])
        self.assertIn("STATUS: unproven", out)

    def test_removed_marker_is_bad_status(self):
        self.edit("01-data.md", lambda t: re.sub(r"<!-- step: .*? -->\n", "", t, count=1))
        code, out = run(["check", "--dir", self.dir])
        self.assertIn("STATUS: bad-status", out)

    def test_unknown_status_is_bad_status(self):
        self.set_status("02-modules", "almost")
        code, out = run(["check", "--dir", self.dir])
        self.assertIn("STATUS: bad-status", out)

    def test_journal_entry_outside_the_table_is_bad_journal(self):
        # Written as a heading and a list, the entry is shown neither on the page nor in the report.
        self.edit("journal.md", lambda t: t + "\n## 2026-11-26 — Session\n\n- found something\n")
        code, out = run(["check", "--dir", self.dir, "--write"])
        self.assertEqual(code, 1)
        self.assertIn("STATUS: bad-journal", out)
        self.assertRegex(out, r"BAD-JOURNAL journal\.md line \d+: ## 2026-11-26")

    def test_journal_without_its_table_is_bad_journal(self):
        self.edit("journal.md", lambda t: "# Journal\n\n- 2026-11-26: found something\n")
        code, out = run(["check", "--dir", self.dir, "--write"])
        self.assertIn("STATUS: bad-journal", out)
        self.assertIn("has no table", out)

    def test_journal_rows_after_a_blank_line_are_fine(self):
        self.edit("journal.md", lambda t: t + "| 2026-11-26 | 00 | 1 h | kept | | |\n\n"
                                          "| 2026-11-27 | 00 | 1 h | kept | | |\n")
        code, out = run(["check", "--dir", self.dir, "--write"])
        self.assertIn("STATUS: consistent", out)

    def test_stale_readme_is_drift(self):
        self.set_status("00-audit", "in-progress")
        code, out = run(["check", "--dir", self.dir])
        self.assertEqual(code, 1)
        self.assertIn("STATUS: drift", out)

    def test_missing_step_file(self):
        os.remove(self.path("04-integrity.md"))
        code, out = run(["check", "--dir", self.dir])
        self.assertIn("STATUS: missing-file", out)

    def test_translated_dossier_still_checks(self):
        french = {"# 00 — Migration audit": "# 00 — Audit de migration", "## Gate": "## Porte",
                  "| Control | Command | Expected | Result |":
                  "| Contrôle | Commande | Attendu | Résultat |",
                  "Reference copy containment registry complete":
                  "Registre de confinement de la copie de référence complet",
                  "Reference copy contained: no mail sent, addresses anonymised":
                  "Copie de référence confinée : pas de mail envoyé, adresses anonymisées"}
        def translate(t):
            for en, fr in french.items():
                t = t.replace(en, fr)
            return t
        self.edit("00-audit.md", translate)
        self.prove_audit()
        self.set_status("00-audit", "done")
        code, out = run(["check", "--dir", self.dir, "--write"])
        self.assertEqual(code, 0, out)
        self.assertIn("GATE_PROVEN=5/5", out)


class TestScriptPath(unittest.TestCase):
    """The skills folder may be shared with other people's skills (`gemini skills install`,
    `npx skills`): a gate must run this plugin's script or none."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.saved = dossier.PLUGIN
        dossier.PLUGIN = self.root

    def tearDown(self):
        dossier.PLUGIN = self.saved
        shutil.rmtree(self.root)

    def script(self, skill, name):
        os.makedirs(os.path.join(self.root, skill, "scripts"), exist_ok=True)
        path = os.path.join(self.root, skill, "scripts", name)
        open(path, "w").close()
        return path

    def test_another_skills_script_is_never_run(self):
        self.script("aaa-other-skill", "smoke.py")
        ours = self.script("prestashop-upgrade-toolbox-integrity", "smoke.py")
        self.assertEqual(dossier.script_path("smoke.py"), ours)

    def test_only_another_skills_script_is_none(self):
        self.script("aaa-other-skill", "smoke.py")
        self.assertIsNone(dossier.script_path("smoke.py"))

    def test_real_plugin_finds_its_scripts(self):
        dossier.PLUGIN = self.saved
        found = dossier.script_path("smoke.py")
        self.assertTrue(found and os.sep + "prestashop-upgrade-toolbox-integrity" + os.sep in found)


class TestPage(Base):
    """dossier.html: written by check --write, never saying more than check does."""

    def page(self):
        with open(self.path("dossier.html"), encoding="utf-8") as fh:
            return fh.read()

    def gate_row(self, label):
        m = re.search(r"<tr><td>%s<span class=\"ctl\">.*?</tr>" % re.escape(label), self.page())
        self.assertIsNotNone(m, label)
        return m.group(0)

    def write(self):
        return run(["check", "--dir", self.dir, "--write"])

    def test_init_writes_the_page_in_the_dossier_language(self):
        page = self.page()
        self.assertIn('<html lang="fr">', page)
        self.assertIn("<h3>Porte</h3>", page)
        self.assertIn("PrestaShop 1.6.1.20", page)
        self.assertIn('id="step-05"', page)
        self.assertNotIn("{{", page)

    def test_stale_page_is_drift(self):
        os.makedirs(self.path("page"))
        with open(self.path("page/00-audit.html"), "w", encoding="utf-8") as fh:
            fh.write('<div class="panel"><h3 id="a-core" data-toc="A Core">A</h3></div>')
        code, out = run(["check", "--dir", self.dir])
        self.assertEqual(code, 1)
        self.assertIn("STATUS: drift", out)
        self.assertIn("DRIFT dossier.html", out)
        code, out = self.write()
        self.assertEqual(code, 0, out)
        self.assertIn('<h3 id="a-core" data-toc="A Core">A</h3>', self.page())
        self.assertIn('<a href="#a-core">A Core</a>', self.page())     # in the contents
        code, out = run(["check", "--dir", self.dir])
        self.assertEqual(code, 0, out)

    def test_missing_page_is_drift(self):
        os.remove(self.path("dossier.html"))
        code, out = run(["check", "--dir", self.dir])
        self.assertIn("STATUS: drift", out)

    def test_proven_row_is_shown_proven_with_its_log(self):
        self.prove_audit()
        self.write()
        row = self.gate_row("Reference copy containment registry complete")
        self.assertIn('class="pill ok"', row)
        self.assertIn('<a href="logs/containment-ref-lint.log">', row)

    def test_result_typed_by_hand_is_not_shown_proven(self):
        self.prove_audit(logs=False)
        self.write()
        row = self.gate_row("Reference copy containment registry complete")
        self.assertNotIn('class="pill ok"', row)
        self.assertIn('class="pill wait"', row)

    def test_failing_expected_status_is_shown_failing(self):
        self.prove_audit()
        self.edit("00-audit.md", lambda t: t.replace(
            "| as-declared | %s |" % PROOF_CONTAINMENT,
            "| not-contained | 2026-11-14 — STATUS: not-contained · logs/containment-ref-verify.log |"))
        code, out = self.write()
        self.assertIn("STATUS: bad-gate", out)
        row = self.gate_row("Reference copy contained: no mail sent, addresses anonymised")
        self.assertIn('class="pill crit"', row)
        self.assertIn("bad-gate", self.page())                    # the verdict is on the page

    def test_done_without_proof_shows_the_verdict(self):
        self.set_status("00-audit", "done")
        code, out = self.write()
        self.assertIn("STATUS: unproven", out)
        page = self.page()
        self.assertIn("Vérification du dossier : unproven", page)
        self.assertIn("UNPROVEN 00-audit.md", page)

    def test_page_never_reads_local_files(self):
        secret = "s3cr3t-token-of-the-shop"
        os.makedirs(self.path("page"))
        for name in ("production.local.env", "page/00-audit.local.html",
                     "forbidden-values.local.tsv"):
            with open(self.path(name), "w", encoding="utf-8") as fh:
                fh.write("SIDE=target\nSQL_CMD=mysql -p%s\n" % secret)
        self.write()
        self.assertNotIn(secret, self.page())

    def test_markdown_cells_are_escaped(self):
        self.edit("journal.md", lambda t: t + "| 2026-11-15 | 01 | 1 h | <script>x</script> | | |\n")
        self.write()
        self.assertNotIn("<script>x</script>", self.page())
        self.assertIn("&lt;script&gt;x&lt;/script&gt;", self.page())


# A fake database client: a deterministic value per query, so two captures of the same "database"
# are equal. DRIFT=customer makes every query mentioning that word answer something else.
FAKE_SQL = r"""
import os, sys, zlib
q = sys.stdin.read()
drift = os.environ.get("DRIFT", "")
print(zlib.crc32(q.encode()) + (1 if drift and drift in q else 0))
"""


class TestRun(Base):
    """capture and run, end to end, against a fake client and the shipped declarations."""

    def setUp(self):
        super().setUp()
        self.fake = os.path.join(self.tmp, "fake-sql.py")
        with open(self.fake, "w") as fh:
            fh.write(FAKE_SQL)
        self.env = dict(os.environ)

    def profile(self, env, side, extra="", password="secret-pass"):
        # The password sits in the client's option file, as profile.example.env says.
        cnf = self.path(env + ".local.cnf")
        with open(cnf, "w") as fh:
            fh.write("[client]\nuser=shop\npassword=%s\n" % password)
        sql = "%s %s --defaults-extra-file=%s" % (shlex.quote(sys.executable), shlex.quote(self.fake),
                                                 shlex.quote(cnf))
        with open(self.path(env + ".local.env"), "w") as fh:
            fh.write("# test profile\nSIDE=%s\nSQL_CMD=%s\nPREFIX=ps_\nNL_TABLE=ps_newsletter\n"
                     "SAMPLE_MOD=100\nEXCLUDE_STATE_MODULES=none\nANON_DOMAIN=example.test\n%s"
                     % (side, sql, extra))

    def cli(self, *argv, env=None):
        proc = subprocess.run([sys.executable, DOSSIER] + list(argv), stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, env=env or self.env)
        return proc.returncode, proc.stdout.decode()

    def capture(self, env, label=None, only="accounting,emails", drift=""):
        args = ["capture", "--dir", self.dir, "--env", env, "--only", only]
        if label:
            args += ["--label", label]
        return self.cli(*args, env=dict(self.env, DRIFT=drift))

    def result_of(self, step, label):
        with open(self.path(step + ".md"), encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("| " + label + " |"):
                    return line.rstrip("\n").split("|")[4].strip()
        return None

    def test_missing_or_bad_profile(self):
        code, out = self.capture("source")
        self.assertEqual(code, 1)
        self.assertIn("STATUS: bad-profile", out)
        self.profile("source", "source", extra="PREFX=ps_\n")      # a typo is refused, not ignored
        code, out = self.capture("source")
        self.assertIn("unknown key PREFX", out)
        self.profile("source", "elsewhere")
        self.assertIn("STATUS: bad-profile", self.capture("source")[1])

    def test_password_in_a_profile_command_is_refused(self):
        # A password on the client's command line is printed by every command written from the
        # profile, and a printed secret cannot be taken back: refused, and never echoed.
        for command in ("mysql -N -B -u shop -p'secret-pass' shop", "mysql --password=secret-pass shop",
                        "env MYSQL_PWD=secret-pass mysql shop"):
            with open(self.path("source.local.env"), "w") as fh:
                fh.write("SIDE=source\nSQL_CMD=%s\n" % command)
            code, out = self.capture("source")
            self.assertEqual(code, 1, command)
            self.assertIn("STATUS: bad-profile", out)
            self.assertIn("SQL_CMD holds a password in clear", out)
            self.assertNotIn("secret-pass", out)
        # A password read from a variable, as a container's is, and the port, are not refused.
        with open(self.path("source.local.env"), "w") as fh:
            fh.write("SIDE=source\nSQL_CMD=docker exec -i db sh -c 'mariadb -N -uroot "
                     "-p\"$MARIADB_ROOT_PASSWORD\" -P3306 shop'\n")
        self.assertNotIn("password in clear", self.capture("source")[1])

    def test_capture_writes_the_snapshot_and_the_journal(self):
        self.profile("source", "source")
        code, out = self.capture("source", label="freeze")
        self.assertEqual(code, 0, out)
        self.assertIn("STATUS: captured", out)
        self.assertTrue(os.path.isfile(self.path("captures/freeze/accounting.tsv")))
        with open(self.path("journal.md"), encoding="utf-8") as fh:
            self.assertIn("dossier.py capture freeze", fh.read())

    def test_capture_never_replaces_a_reference(self):
        # The freeze snapshot is the cutover's reference: running the same command again — after
        # the source moved — must not overwrite it.
        self.profile("source", "source")
        self.capture("source", label="freeze")
        with open(self.path("captures/freeze/accounting.tsv"), encoding="utf-8") as fh:
            frozen = fh.read()
        code, out = self.capture("source", label="freeze", drift="customer")
        self.assertEqual(code, 1)
        self.assertIn("STATUS: exists", out)
        self.assertIn("EXISTS captures/freeze/accounting.tsv", out)
        with open(self.path("captures/freeze/accounting.tsv"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), frozen)
        # Replacing is possible, explicitly, and the journal says so.
        code, out = self.cli("capture", "--dir", self.dir, "--env", "source", "--label", "freeze",
                             "--only", "accounting", "--replace",
                             env=dict(self.env, DRIFT="customer"))
        self.assertEqual(code, 0, out)
        with open(self.path("captures/freeze/accounting.tsv"), encoding="utf-8") as fh:
            self.assertNotEqual(fh.read(), frozen)
        with open(self.path("journal.md"), encoding="utf-8") as fh:
            self.assertIn("REPLACED the previous capture of accounting", fh.read())

    def test_capture_says_what_it_could_not_serve(self):
        # No --only: files.tsv needs a shell and a root the profile does not give. Reported.
        self.profile("source", "source", extra="SHOP=1\n")
        code, out = self.cli("capture", "--dir", self.dir, "--env", "source")
        self.assertEqual(code, 1)
        self.assertIn("STATUS: incomplete", out)
        self.assertRegex(out, r"NOT-CONFIGURED files +profile has no ROOT, SHELL_CMD")
        self.assertIn("captured accounting", out)
        # By default only what a gate reads: the other declarations are named, not captured.
        self.assertRegex(out, r"NOT_GATED=.*\bconfig\b.*capture one with --only")
        self.assertNotIn("captured shop", out)

    def test_capture_unknown_declaration(self):
        self.profile("source", "source")
        code, out = self.capture("source", only="accounting,nope")
        self.assertIn("STATUS: bad-args", out)

    def test_run_reads_the_path_of_a_labelled_argument(self):
        # coverage-check.py --items <label>=<file>: the file is the part after `=`.
        tree = os.path.join(self.tmp, "tree")
        os.makedirs(os.path.join(tree, "config"))
        open(os.path.join(tree, "config", "config.inc.php"), "w").close()
        os.makedirs(self.path("audit"))
        with open(self.path("items-tables.txt"), "w") as fh:
            fh.write("ps_orders\n")
        with open(self.path("source.local.env"), "w") as fh:
            fh.write("SIDE=source\nTREE=%s\n" % tree)
        self.edit("00-audit.md", lambda t: t.replace(
            "--reports {dossier}/audit` | covered",
            "--reports {dossier}/audit --items tables={dossier}/items-tables.txt` | covered", 1))
        code, out = self.cli("run", "--dir", self.dir, "--step", "00-audit")
        self.assertNotIn("not-ready Every item cited", out)
        self.assertRegex(self.result_of("00-audit", "Every item cited by a report"), r"STATUS: \S+ · logs/")
        os.remove(self.path("items-tables.txt"))
        self.edit("00-audit.md", lambda t: re.sub(r"(\| covered \| )[^|]*\|", r"\1|", t, count=1))
        code, out = self.cli("run", "--dir", self.dir, "--step", "00-audit")
        self.assertIn("not-ready Every item cited by a report              missing items-tables.txt", out)

    def test_run_before_any_capture_writes_nothing(self):
        before = open(self.path("05-cutover.md"), encoding="utf-8").read()
        code, out = self.cli("run", "--dir", self.dir, "--step", "05-cutover")
        self.assertEqual(code, 1)
        self.assertIn("STATUS: nothing-run", out)
        self.assertIn("not-ready Final production reconciled", out)
        self.assertIn("manual Staging carry-over", out)
        self.assertEqual(open(self.path("05-cutover.md"), encoding="utf-8").read(), before)

    def test_run_equal_captures_writes_dated_proof(self):
        self.profile("source", "source")
        self.profile("production", "target")
        self.capture("source", label="freeze")
        self.capture("production")
        code, out = self.cli("run", "--dir", self.dir, "--step", "05-cutover")
        self.assertEqual(code, 0, out)
        self.assertIn("STATUS: passed", out)
        result = self.result_of("05-cutover", "Final production reconciled")
        self.assertRegex(result, r"^\d{4}-\d\d-\d\d — STATUS: equivalent · logs/\S+\.log$")
        log = re.search(r"logs/\S+\.log", result).group(0)
        with open(self.path(log), encoding="utf-8") as fh:
            self.assertIn("STATUS: equivalent", fh.read())
        with open(self.path("journal.md"), encoding="utf-8") as fh:
            # Rows not verified are counted in the dated record too, not only on screen.
            self.assertIn("dossier.py run: 2 gate row(s) run, 2 passing, 0 failing, 2 left manual, "
                          "6 not configured, 11 not ready", fh.read())
        # run proves rows, it never closes a step: the rehearsal row is still unproven.
        self.set_status("05-cutover", "done")
        code, out = self.cli("check", "--dir", self.dir)
        self.assertIn("STATUS: unproven", out)
        self.assertIn("Rehearsal reconciled", out)

    def test_run_writes_a_failing_result_too(self):
        self.profile("source", "source")
        self.profile("production", "target")
        self.capture("source", label="freeze")
        self.capture("production", drift="customer")
        code, out = self.cli("run", "--dir", self.dir, "--step", "05-cutover")
        self.assertEqual(code, 1)
        self.assertIn("STATUS: failing", out)
        self.assertIn("STATUS: differences", self.result_of("05-cutover", "Final production reconciled"))
        self.set_status("05-cutover", "done")
        self.assertIn("STATUS: unproven", self.cli("check", "--dir", self.dir)[1])

    def test_the_secret_in_a_profile_never_reaches_the_dossier(self):
        self.profile("source", "source")
        self.profile("production", "target")
        self.capture("source", label="freeze")
        self.capture("production")
        # A registry, so the containment row runs with {production.SQL_CMD} on its command line.
        with open(self.path("containment.tsv"), "w") as fh:
            for family in ("mail", "payment", "analytics", "sync", "newsletter", "feeds",
                           "webservice", "scheduled-jobs", "vendor", "privacy"):
                fh.write("%s:x\tnone\t\t\t\tn/a: not on this test shop\n" % family)
        code, out = self.cli("run", "--dir", self.dir, "--step", "05-cutover")
        self.assertRegex(out, r"(passed|FAILING) Guardrails restored in production")
        for root, _, files in os.walk(self.dir):
            for name in files:
                if ".local." in name:
                    continue
                with open(os.path.join(root, name), encoding="utf-8", errors="replace") as fh:
                    self.assertNotIn("secret-pass", fh.read(), os.path.join(root, name))

    def test_missing_profile_value_is_not_configured(self):
        with open(self.path("routes.tsv"), "w") as fh:
            fh.write("/\t200\n")
        self.profile("staging", "target")                      # no BASE_URL
        code, out = self.cli("run", "--dir", self.dir, "--step", "04-integrity")
        self.assertIn("STATUS: nothing-run", out)
        self.assertRegex(out, r"NOT-CONFIGURED Critical routes.* staging\.BASE_URL")

    def test_set_declarations_are_captured_as_directories(self):
        self.profile("staging", "target", extra="SCHEMA=shop\n")
        code, out = self.capture("staging", only="module-state-sets")
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.isfile(self.path("captures/staging/module-state-sets/hook_modules.set")))
        self.assertIn("STATUS: exists", self.capture("staging", only="module-state-sets")[1])
        code, out = self.cli("capture", "--dir", self.dir, "--env", "staging", "--only",
                             "module-state-sets", "--replace")
        self.assertEqual(code, 0, out)

    def test_payment_gate_runs_on_a_set_capture(self):
        # A client answering hook rows, so the payment filter has something to read.
        rows = os.path.join(self.tmp, "rows.py")
        with open(rows, "w") as fh:
            fh.write("import sys\nq = sys.stdin.read()\n"
                     "print('paymentOptions|ps_checkout|shop1\\npaymentOptions|ps_wirepayment|shop1'"
                     " if 'hook_module' in q else 'x')\n")
        with open(self.path("staging.local.env"), "w") as fh:
            fh.write("SIDE=target\nSQL_CMD=%s %s\nPREFIX=ps_\nSCHEMA=shop\n"
                     % (shlex.quote(sys.executable), shlex.quote(rows)))
        self.cli("capture", "--dir", self.dir, "--env", "staging", "--label", "modules",
                 "--only", "module-state-sets")
        with open(self.path("payment-modules.expected"), "w") as fh:
            fh.write("paymentOptions?ps_checkout?*\n")
        code, out = self.cli("run", "--dir", self.dir, "--step", "02-modules")
        self.assertIn("STATUS: failing", out)                 # ps_wirepayment nobody asked for
        self.assertIn("STATUS: unexpected", self.result_of("02-modules",
                      "Modules on the payment hook exactly the expected ones"))
        with open(self.path("payment-modules.expected"), "a") as fh:
            fh.write("paymentOptions?ps_wirepayment?*\n")
        code, out = self.cli("run", "--dir", self.dir, "--step", "02-modules")
        self.assertEqual(code, 0, out)

    def test_carrier_gate(self):
        # The target answers: Standard switched off, a new carrier module enabled.
        rows = os.path.join(self.tmp, "carriers.py")
        with open(rows, "w") as fh:
            fh.write("import os, sys\nq = sys.stdin.read()\n"
                     "if 'carrier' in q:\n"
                     "    print(os.environ.get('CARRIERS', '').replace(';', '\\n'))\n"
                     "else:\n    print('x')\n")
        with open(self.path("staging.local.env"), "w") as fh:
            fh.write("SIDE=target\nSQL_CMD=%s %s\nPREFIX=ps_\nSCHEMA=shop\n"
                     % (shlex.quote(sys.executable), shlex.quote(rows)))
        with open(self.path("carriers.expected"), "w") as fh:
            fh.write("10?Standard?-?enabled\n11?Relay?-?enabled\n")
        drifted = ("10|Standard|-|disabled;11|Relay|-|enabled;11|Relay|-|deleted;"
                   "12|Express|somecarrier|enabled")
        self.cli("capture", "--dir", self.dir, "--env", "staging", "--label", "modules",
                 "--only", "module-state-sets", env=dict(self.env, CARRIERS=drifted))
        self.cli("run", "--dir", self.dir, "--step", "02-modules")
        with open(sorted(glob.glob(self.path("logs/*02-modules*.log")))[-1]) as fh:
            log = fh.read()
        self.assertIn("UNEXPECTED 12|Express|somecarrier|enabled", log)
        self.assertIn("MISSING    10?Standard?-?enabled", log)
        self.assertIn("STATUS: unexpected", self.result_of("02-modules",
                      "Carriers offered exactly the expected ones"))
        # A deleted version of a carrier, or a disabled one nobody expects, is not offered: ignored.
        same = "10|Standard|-|enabled;11|Relay|-|enabled;11|Relay|-|deleted;4|Old|-|disabled"
        self.cli("capture", "--dir", self.dir, "--env", "staging", "--label", "modules",
                 "--only", "module-state-sets", "--replace", env=dict(self.env, CARRIERS=same))
        self.cli("run", "--dir", self.dir, "--step", "02-modules")
        self.assertIn("STATUS: as-expected", self.result_of("02-modules",
                      "Carriers offered exactly the expected ones"))

    def test_profile_path_that_does_not_exist_is_not_ready(self):
        with open(self.path("source.local.env"), "w") as fh:
            fh.write("SIDE=source\nCONFIG_FILE=%s\n" % os.path.join(self.tmp, "no-such-settings.php"))
        with open(self.path("staging.local.env"), "w") as fh:
            fh.write("SIDE=target\nCONFIG_FILE=%s\nPHP_CMD=php\nROOT=/var/www/html\n"
                     % os.path.join(self.tmp, "no-such-parameters.php"))
        code, out = self.cli("run", "--dir", self.dir, "--step", "01-data")
        self.assertRegex(out, r"not-ready Customer passwords.*source\.CONFIG_FILE")
        self.assertIsNone(self.result_of("01-data", "Customer passwords still verifiable") or None)

    def test_registry_gate_runs_without_any_profile(self):
        # Step 01's lint row needs only a file of the dossier: a real control, run for real.
        with open(self.path("containment.tsv"), "w") as fh:
            for family in ("mail", "payment", "analytics", "sync", "newsletter", "feeds",
                           "webservice", "scheduled-jobs", "vendor", "privacy"):
                fh.write("%s:x\tnone\t\t\t\tn/a: not on this test shop\n" % family)
        code, out = self.cli("run", "--dir", self.dir, "--step", "01-data")
        self.assertIn("passed Containment registry complete", out)
        self.assertRegex(out, r"NOT-CONFIGURED Working copy contained.*clone\.SQL_CMD")
        self.assertIn("STATUS: well-formed", self.result_of("01-data", "Containment registry complete"))

    def test_run_never_executes_a_row_expecting_a_failure(self):
        self.profile("source", "source")
        self.profile("production", "target")
        self.capture("source", label="freeze")
        self.capture("production", drift="customer")
        self.edit("05-cutover.md", lambda t: t.replace(
            "{captures}/production/accounting.tsv --sides source:target` | equivalent |",
            "{captures}/production/accounting.tsv --sides source:target` | differences |"))
        code, out = self.cli("run", "--dir", self.dir, "--step", "05-cutover")
        self.assertEqual(code, 1)
        self.assertIn("REFUSED Final production reconciled", out)
        self.assertIn("STATUS: bad-gate", out)                   # never "passed"

    def test_init_ignores_captures_logs_and_local_files(self):
        with open(self.path(".gitignore"), encoding="utf-8") as fh:
            ignored = fh.read().split()
        for pattern in ("*.local.*", "captures/", "logs/"):
            self.assertIn(pattern, ignored)
        self.assertTrue(os.path.isfile(self.path("profile.example.env")))


class TestReport(Base):
    """The end-of-audit report: what it reads from the files, and the sections the audit writes."""

    def report(self):
        code, out = run(["report", "--dir", self.dir])
        with open(self.path("audit-report.html"), encoding="utf-8") as fh:
            return code, out, fh.read()

    def write_all(self, body='<div class="panel"><p>Written by the audit.</p></div>'):
        for rel in [dossier.REPORT_INTRO] + [s[2] for s in dossier.REPORT_SECTIONS if s[2]]:
            path = self.path(os.path.join("page", rel + ".html"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(body)

    def test_first_report_lays_every_skeleton_and_says_unwritten(self):
        code, out, page = self.report()
        self.assertEqual(code, 1)
        self.assertIn("STATUS: unwritten", out)
        self.assertIn("SKELETON page/report/a-core.html", out)
        self.assertIn("UNWRITTEN page/summary.html", out)
        self.assertTrue(os.path.isfile(self.path("page/report/requests.html")))
        # The skeleton's placeholders never reach the report: the section says it is unwritten.
        self.assertNotIn("one sentence a merchant can act on", page)
        self.assertIn("Section pas encore rédigée", page)
        for ident in [s[0] for s in dossier.REPORT_SECTIONS]:
            self.assertIn('<section id="%s">' % ident, page)
            self.assertIn('href="#%s"' % ident, page)      # in the contents
        self.assertNotIn("{{", page)

    def test_a_skeleton_never_reaches_the_dossier_page(self):
        # Laid out by the report, unfilled: dossier.html stays what it was, and check sees no drift.
        self.report()
        code, out = run(["check", "--dir", self.dir])
        self.assertEqual(code, 0, out)
        with open(self.path("dossier.html"), encoding="utf-8") as fh:
            self.assertNotIn("The 5 points that matter most", fh.read())

    def test_every_section_written_is_reported(self):
        self.write_all()
        code, out, page = self.report()
        self.assertEqual(code, 0, out)
        self.assertIn("STATUS: reported", out)
        self.assertIn("UNWRITTEN=0", out)
        self.assertEqual(page.count("Written by the audit."), len(
            [s for s in dossier.REPORT_SECTIONS if s[2]]) + 1)
        self.assertIn("Test shop — audit de migration PrestaShop", page)
        self.assertIn("PrestaShop 1.6.1.20", page)
        self.assertIn("Diffusion restreinte", page)

    def test_a_skeleton_left_in_one_section_is_listed(self):
        self.write_all()
        with open(self.path("page/report/j-legal.html"), "w", encoding="utf-8") as fh:
            fh.write(dossier.SKELETON + "\n<p>…</p>")
        code, out, page = self.report()
        self.assertEqual(code, 1)
        self.assertIn("UNWRITTEN page/report/j-legal.html", out)
        self.assertIn("STATUS: unwritten", out)

    def test_report_never_overwrites_a_fragment(self):
        os.makedirs(self.path("page/report"))
        with open(self.path("page/report/a-core.html"), "w", encoding="utf-8") as fh:
            fh.write("<p>Core, written.</p>")
        code, out, page = self.report()
        self.assertNotIn("SKELETON page/report/a-core.html", out)
        self.assertIn("<p>Core, written.</p>", page)

    def test_steps_and_workstreams_are_read_from_the_step_files(self):
        self.edit("00-audit.md", lambda t: t.replace(
            "| A Core files | | | |", "| A Core files | done | audit/a.md | 5 files modified |"
        ).replace("| Blocked by | |", "| Blocked by | access logs not received |"))
        self.prove_audit(all_rows=False)
        code, out, page = self.report()
        self.assertIn("access logs not received", page)              # what is missing, step 00
        self.assertIn("5 files modified", page)                      # key figures of A
        self.assertRegex(page, r'id="a-core">.*?<span class="pill ok">done</span>')
        self.assertIn("2 / 5", page)                                 # the gate of step 00, proven
        self.assertIn('<a href="logs/containment-ref-lint.log">', page)

    def test_e_prime_has_its_row_and_shows_on_e(self):
        # E′ is a workstream of its own: folded into E, or dropped, its state would go unseen.
        self.edit("00-audit.md", lambda t: t.replace(
            "| E Data and files | | | |", "| E Data and files | done | audit/e.md | 48 orders |"
        ).replace("| E′ Multistore, employees | | | |",
                  "| E′ Multistore, employees | measured | audit/e2.md | 3 shops, 41 employees |"))
        code, out, page = self.report()
        progress = page[page.index('<section id="progress">'):page.index('<section id="a-core">')]
        self.assertIn('<a href="#e-data">E′ Multistore, employees</a>', progress)
        self.assertIn("3 shops, 41 employees", progress)
        self.assertRegex(page, r'id="e-data">.*?<span class="pill ok">done</span> '
                               r'<span class="pill info">E′ · measured</span>')

    def test_page_date_is_never_a_date_from_free_text(self):
        # A deadline typed in Blocked by would date the page in the future.
        self.edit("00-audit.md", lambda t: t.replace(
            "| Blocked by | |", "| Blocked by | access logs promised for 2027-01-15 |"))
        with open(self.path("journal.md"), "a", encoding="utf-8") as fh:
            fh.write("| 2026-11-18 | 00-audit | 2 h | workstream A | | |\n")
        code, out, page = self.report()
        self.assertIn('État au <b class="num">2026-11-18</b>', page)
        self.assertNotIn('<b class="num">2027-01-15</b>', page)
        run(["check", "--dir", self.dir, "--write"])
        with open(self.path("dossier.html"), encoding="utf-8") as fh:
            dossier_page = fh.read()
        self.assertIn('<b class="num">2026-11-18</b>', dossier_page)
        self.assertNotIn('<b class="num">2027-01-15</b>', dossier_page)

    def test_stale_report_is_drift(self):
        # A report-only fragment changed after the report: the report is behind.
        self.write_all()
        run(["check", "--dir", self.dir, "--write"])
        self.report()
        code, out = run(["check", "--dir", self.dir])
        self.assertEqual(code, 0, out)
        # Change a fragment only the report reads (not the dossier page).
        with open(self.path("page/report/a-core.html"), "w", encoding="utf-8") as fh:
            fh.write('<div class="panel"><p>Core, updated after the report.</p></div>')
        code, out = run(["check", "--dir", self.dir])
        self.assertEqual(code, 1)
        self.assertIn("DRIFT audit-report.html differs from the files it reads", out)
        self.assertIn("STATUS: drift", out)
        code, out = run(["check", "--dir", self.dir, "--write"])
        self.assertIn("REPORT_WRITTEN=audit-report.html", out)
        code, out = run(["check", "--dir", self.dir])
        self.assertEqual(code, 0, out)

    def test_report_never_reads_local_files(self):
        secret = "s3cr3t-token-of-the-shop"
        os.makedirs(self.path("page/report"))
        for name in ("production.local.env", "page/report/a-core.local.html"):
            with open(self.path(name), "w", encoding="utf-8") as fh:
                fh.write("SIDE=target\nSQL_CMD=mysql -p%s\n" % secret)
        code, out, page = self.report()
        self.assertNotIn(secret, page)


if __name__ == "__main__":
    unittest.main(verbosity=2)
