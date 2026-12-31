#!/usr/bin/env python3
"""Create the migration dossier of a project, and refuse a step called done without its proof.

WHY THIS EXISTS
---------------
A migration produces findings, decisions and workarounds every day, and a real one scattered them
over topic notes, phase folders, an external journal and a lessons-learned file written after the
go-live. Nobody could say, on a given day, which step was finished — and "finished" meant whatever
the last person to write it meant.

So every migration keeps one dossier, `migration/` at the root of the shop's project: a README
that states each step, one file per step, and a journal. Each step file carries a GATE table: the
controls that prove the step, the passing status each must print, and the line it actually
printed, with its date. `check` reads every step and refuses:

  * a step marked done whose gate has a row without its proof;
  * a gate row whose expected status is not a passing status of that control — writing
    "expected: failed" next to a failing run would otherwise make any step pass;
  * a gate row whose command names a script that is not a known control, or that has not exactly
    four cells. Ignoring it would drop that proof from the gate without a word;
  * a step missing a control its template gates on — a row that does not apply stays, with
    `n/a: <reason>` as its result;
  * a passing result that cites no log of `logs/`, or a log whose last STATUS is another one: a
    result typed by hand proves only that someone typed it. `run` writes the log; a command run by
    hand saves its output under logs/ and the result cites it;
  * a README whose step table no longer says what the step files say;
  * a page (dossier.html) that no longer says what the files say.

THE PAGE
--------
The dossier is also read by people who will never open a Markdown file: the merchant, the agency,
the host. `check --write` writes `dossier.html` next to the README, a self-contained page built
from two kinds of content:

  * read from the step files, the same way `check` reads them: each step's status, its gate with
    the state of every row (proven, n/a, failing, not proven, to do) and a link to its log, the
    checks before and after, the J+1 table, and the journal. A skill never writes these by hand —
    a page saying "proven" where the gate is not would be a verdict nobody verified;
  * written by the skills, as HTML fragments in `page/`: `summary.html` and one `<step>.html` per
    step, inserted as they are — the findings, figures, decision and requests of the step.

The page reads those fixed files only, never a `*.local.*` file, a capture or the content of a
log. It holds no date of its own, so it is a function of the files: `check` without --write
reports drift when it differs, and `--write` rewrites it whatever the verdict, which it shows.

The dossier is written in the merchant's language, headings included. `check` therefore reads
nothing but language-neutral markers: the `<!-- step: … · status: … -->` comment of each file, and
gate rows recognised by the control they name.

RUNNING THE GATES
-----------------
A result copied into the gate by hand proves only that someone typed it. `run` executes the gate's
commands itself and writes each dated STATUS line into the Result column, with the full output in
`logs/`. The commands are the ones written in the gate row, between backticks, with placeholders:

  {dossier}       this migration directory
  {captures}      its captures/ directory
  {<env>.<KEY>}   a value of the profile of environment <env> — `{production.BASE_URL}`

A PROFILE is one file per environment, `<env>.local.env` in the dossier (source, staging,
production…): KEY=VALUE lines, never committed, read by every command so that a client, a prefix
or a root is written once. SIDE=source|target is required; the other keys are listed in
profile.example.env. A profile holds no password: the database client reads it from
<env>.local.cnf, an option file, and a password written into a *_CMD value is refused. A command still holding "…" is written for a human: `run` lists it as manual
and leaves it alone. `run` never marks a step done — that stays a decision.

`capture` takes the snapshot the reconciliation compares: by default, every metric declaration a
gate reads, allowed on the environment's side (another one with --only), each one captured with the profile into
captures/<label>/ — single-value declarations as <name>.tsv (capture-metrics.py), set
declarations (*-sets.tsv) as a <name>/ directory (capture-sets.py). A declaration the profile cannot serve is reported, never skipped in silence;
choose a subset explicitly with --only.

Usage:
  dossier.py init    --dir <migration dir> --lang <code> --shop <name> --source <version>
                     --target <version>
  dossier.py check   --dir <migration dir> [--write]
  dossier.py capture --dir <migration dir> --env <name> [--label <name>] [--only <decl>,…]
                     [--replace]
  dossier.py run     --dir <migration dir> --step <step>
  dossier.py report  --dir <migration dir>

  init     copies the templates into an empty or missing directory, fills the README, writes a
           .gitignore for local files, captures and logs, and a .htaccess that denies every HTTP
           request (the project is often the web root), then runs `check --write`. It never
           overwrites a file.
  check    verifies every step file; with --write, rewrites the README's step table and the page
           (dossier.html), the page whatever the verdict, and each report already written
           (audit-report.html) its files no longer give — without --write, such a report is
           drift. It says HTACCESS=missing when the folder has no deny rule, without changing
           its verdict.
  capture  captures the metric declarations with the profile of <env> into captures/<label>/
           (label defaults to the environment name), and adds a line to the journal. It never
           replaces a capture already there — the freeze snapshot is the reference of the
           cutover, and a runbook command run twice must not lose it — unless --replace is
           given, which the journal records.
  run      executes the runnable gate rows of <step>, writes their results and logs, adds a line
           to the journal and rewrites the README's step table.
  report   writes audit-report.html, the end-of-audit report for the merchant: the step table,
           the gate of step 00 and the journal, read from the files; the summary and one section
           per workstream, plus SEO, configuration, coverage, reference copy, decision, review
           and requests, read from page/ (summary.html, report/*.html). A fragment the audit has
           not started is laid out from its skeleton (references/dossier/report/), never over an
           existing one; a fragment still holding `<!-- report:skeleton -->` is not content — the
           report marks its section unwritten, and dossier.html ignores it.

STATUS values:
    bad-args     — missing argument, unknown option
    exists       — init: a dossier file is already there; capture: a capture of that label is
                   already there (listed); nothing was written
    created      — init: the dossier was created
    missing-file — check: a step file or the README is missing (listed)
    bad-status   — check: a step marker is missing or its status is not a known one (listed)
    bad-gate     — check: a gate row names a script that is not a known control, a step has no
                   gate row, a row expects a status that is not one of that control's passing
                   statuses, or a step has fewer blocking before/after checks than its template
                   (listed)
    unproven     — check: a step is done but a gate row has no dated passing STATUS line, or a
                   blocking before/after check (🔴, between <!-- checks:begin/end -->) has a
                   Before or After cell citing no log of logs/ (listed)
    bad-journal  — check: journal.md holds lines outside its table, or lost its table (listed);
                   the page and the report read only its rows, so those entries are shown nowhere
    drift        — check: the README's step table, the page (dossier.html) or a report already
                   written (audit-report.html) differs from its files
    consistent   — check: every step is coherent and the README says so
    bad-profile  — capture, run: a profile is missing, malformed, has an unknown key, or writes a
                   password into a command (listed)
    incomplete   — capture: a declaration could not be captured or the profile cannot serve it
                   (listed); what was captured is kept
    captured     — capture: every declaration of the environment's side was captured
    nothing-run  — run: no gate row of the step could be executed (rows left manual, not
                   configured, or not ready because an input of the dossier is missing, listed)
    failing      — run: a gate row printed a status other than the expected one (listed); its
                   result is written all the same
    passed       — run: every runnable gate row printed its expected status (rows left manual or
                   not configured are listed — the step may still lack proof)
    unwritten    — report: the report is written, but sections are still their skeleton or
                   missing (listed)
    reported     — report: the report is written, every section included

Exit code: 0 for created, consistent, captured, passed and reported; 1 otherwise.
"""
import collections
import datetime
import glob
import html
import os
import re
import shlex
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATES = os.path.join(HERE, "..", "references", "dossier")
STEPS = ("00-audit", "01-data", "02-modules", "03-theme", "04-integrity",
         "05-cutover")
STATES = ("not-started", "in-progress", "blocked", "done")
# The passing statuses of each control, read from their own documentation. A gate row may only
# expect these: a failing status written as "expected" would make any step pass.
PASSING = {
    "coverage-check.py": {"covered"},
    "access_surfaces.py": {"inventoried"},
    "served_fingerprint.py": {"captured"},
    "containment_check.py": {"well-formed", "as-declared"},
    "check-password-lineage.py": {"ok"},
    "hop_check.py": {"migrated", "innodb"},
    "landing_check.py": {"renamed", "clean", "files-present"},
    "state_diff.py": {"decided", "identical", "as-expected"},
    "capture-metrics.py": {"ok"},
    "capture-sets.py": {"ok"},
    "compare-captures.py": {"equivalent"},
    "compare-sets.py": {"covered"},
    "smoke.py": {"ok"},
    "seo-inventory.py": {"ok", "equivalent"},
    "url_families.py": {"reachable"},
    "audit_template_links.py": {"clean"},
    "staging_delta.py": {"fingerprinted", "classified", "planned", "matches-staging", "frozen",
                         "ids-clear"},
    "forbidden_values.py": {"clean"},
    "child_theme.py": {"clean"},
    "verify_theme.py": {"ok"},
}
MARKER = re.compile(r"<!-- step: (\S+) · skill: (\S+) · status: (\S+) -->")
DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
STATUS = re.compile(r"STATUS: ([a-z-]+)")
# A log of the dossier: under logs/, subfolders included (`run` writes flat, an operator may not).
LOG = re.compile(r"logs/(?:[A-Za-z0-9._-]+/)*[A-Za-z0-9._-]+")
# An argument `<label>=<path>` whose path is a placeholder: `--items tables={dossier}/tables.txt`.
LABELLED = re.compile(r"^[A-Za-z0-9_-]+=\{")
# The command cell of a gate row starts with the script it runs, in backticks.
SCRIPT = re.compile(r"^`([\w.-]+\.(?:py|sh|php))\b")
BEGIN, END = "<!-- steps:begin -->", "<!-- steps:end -->"
# The before/after checks of a step: rows between these markers. The Blocking cell holds 🔴 (the
# row blocks: its Before and After cells each cite a log, or say n/a: <reason>) or ℹ️ (informative:
# an answer is recorded, an empty cell blocks nothing). Symbols, so a translated dossier still reads.
CHECKS = ("<!-- checks:begin -->", "<!-- checks:end -->")
# The day after (J+1) of the cutover: rows between these markers, the last column the result. A
# step done with these rows empty would close the project on a check nobody ran.
DAYAFTER = ("<!-- dayafter:begin -->", "<!-- dayafter:end -->")
BLOCKING, INFORMATIVE = "🔴", "ℹ️"
PLUGIN = os.path.normpath(os.path.join(HERE, "..", ".."))
METRICS = os.path.join(PLUGIN, "prestashop-upgrade-toolbox-integrity", "scripts", "metrics")
GITIGNORE = ("# secrets, personal data, captures and run logs stay out of git\n"
             "*.local.*\ncaptures/\nlogs/\n")
# The shop's project is often its web root: without this, the audit's findings and the
# captures would be downloadable from the shop itself. Apache reads it; nginx needs a rule.
HTACCESS = ("# The migration dossier is never served: it holds captures and personal data.\n"
            "# Under nginx, deny this folder in the server config.\n"
            "<IfModule mod_authz_core.c>\n  Require all denied\n</IfModule>\n"
            "<IfModule !mod_authz_core.c>\n  Order deny,allow\n  Deny from all\n</IfModule>\n")
# Profile keys, and the capture-metrics option each one feeds (None: used by gate commands only).
PROFILE_KEYS = {
    "SIDE": None, "SQL_CMD": "--sql-cmd", "SHELL_CMD": None, "PREFIX": "--prefix",
    "SCHEMA": "--schema", "NL_TABLE": "--nl-table", "SAMPLE_MOD": "--sample-mod",
    "SHOP": "--shop", "ROOT": "--root", "EXCLUDE_STATE_MODULES": "--exclude-state-modules",
    "ANON_DOMAIN": "--anon-domain", "BASE_URL": None, "TEMPLATE_PAGES": None,
    "TREE": None, "VANILLA_TREE": None, "ADMIN_DIR": None, "ACCESS_LOG": None,
    "CONFIG_FILE": None, "PHP_CMD": None, "CRONTAB": None,
}
# Profile keys naming a file or directory on THIS machine: a gate row reading one that does not
# exist is not ready, it has not failed.
PATH_KEYS = ("TREE", "VANILLA_TREE", "ACCESS_LOG", "CONFIG_FILE", "CRONTAB")
# The marker of a declaration, and the profile key that must give it a value.
MARKER_KEYS = {"@P@": "PREFIX", "@SCHEMA@": "SCHEMA", "@NLTABLE@": "NL_TABLE",
               "@SAMPLE_MOD@": "SAMPLE_MOD", "@SHOP@": "SHOP", "@ROOT@": "ROOT",
               "@STATE_MODULES@": "EXCLUDE_STATE_MODULES", "@ANON_DOMAIN@": "ANON_DOMAIN"}
# The page of the dossier, and the folder of the fragments the skills write for it.
PAGE, FRAGMENTS = "dossier.html", "page"
PLACEHOLDER = re.compile(r"\{(dossier|captures|([a-z][a-z0-9_-]*)\.([A-Z_]+))\}")
COMMAND = re.compile(r"^`([^`]+)`")


class BadArgs(Exception):
    pass


def cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def tables(text):
    """The tables of a step file: runs of consecutive lines starting with `|`, as
    [(line number, cells)]."""
    out, cur = [], []
    for n, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("|"):
            cur.append((n, cells(line)))
        elif cur:
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def gate_rows(text):
    """Gate rows are the rows of the GATE TABLE whose second cell STARTS with a script between
    backticks. The gate table is the table holding at least one row that runs a known control —
    found by its content, not its heading, which the dossier's language translates. A row of
    another table (a workaround on `parameters.php`, a day's log naming a script) is not a gate
    row, whatever its second cell starts with.
    Returns (control, expected, result, label) per row naming a known control, the scripts named
    that are not known controls (script, label, line), and the gate rows that do not have exactly
    four cells (label, cells, line)."""
    rows, unknown, malformed = [], [], []
    for table in tables(text):
        # The script is named exactly: "my-smoke.py" is not "smoke.py".
        hits = [(n, c, SCRIPT.match(c[1]) if len(c) > 1 else None) for n, c in table]
        if not any(m and m.group(1) in PASSING for _, _, m in hits):
            continue
        for n, c, m in hits:
            if not m:
                continue
            if len(c) != 4:
                malformed.append((c[0], len(c), n))
            elif m.group(1) in PASSING:
                rows.append((m.group(1), c[2], c[3], c[0]))
            else:
                unknown.append((m.group(1), c[0], n))
    return rows, unknown, malformed


def template_controls(step):
    """The controls the template of a step gates on: a dossier may add rows, never drop one."""
    path = os.path.join(TEMPLATES, step + ".md")
    if not os.path.isfile(path):
        return collections.Counter()
    with open(path, encoding="utf-8") as fh:
        return collections.Counter(r[0] for r in gate_rows(fh.read())[0])


def log_file(folder, cited):
    """The file of a cited log, or None: not a file, or a path climbing out of logs/."""
    if ".." in cited.split("/"):
        return None
    path = os.path.join(folder, cited)
    return path if os.path.isfile(path) else None


def logged_status(folder, result):
    """The last STATUS of the log a result cites, or None when it cites none or the log is gone."""
    m = LOG.search(result)
    path = log_file(folder, m.group(0)) if m else None
    if not path:
        return None
    with open(path, encoding="utf-8", errors="replace") as fh:
        found = STATUS.findall(fh.read())
    return found[-1] if found else None


def read_step(path):
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    m = MARKER.search(text)
    return text, m


def check_rows(text):
    """The rows of the before/after checks table: (label, blocking, before, after), or None when
    the step has no such table."""
    if CHECKS[0] not in text or CHECKS[1] not in text:
        return None
    block = text[text.index(CHECKS[0]):text.index(CHECKS[1])]
    rows = []
    for line in block.splitlines():
        c = cells(line) if line.lstrip().startswith("|") else []
        if len(c) < 4 or set(c[1]) <= set("-: ") or (BLOCKING not in c[1]
                                                    and INFORMATIVE not in c[1]):
            continue
        rows.append((c[0], BLOCKING in c[1], c[2], c[3]))
    return rows


def dayafter_rows(text):
    """The rows of the J+1 table: (label, result), or None when the step has no such table. The
    first row is the header, whatever its language; separator rows are skipped."""
    if DAYAFTER[0] not in text or DAYAFTER[1] not in text:
        return None
    block = text[text.index(DAYAFTER[0]):text.index(DAYAFTER[1])]
    rows = []
    for line in block.splitlines():
        c = cells(line) if line.lstrip().startswith("|") else []
        if len(c) < 2 or all(set(x) <= set("-: ") for x in c):
            continue
        rows.append((c[0], c[-1]))
    return rows[1:]


def proven_cell(folder, cell):
    """A before/after cell is proven by n/a: <reason>, or by logs it cites that exist — a path
    typed with a typo proves nothing."""
    if cell.startswith("n/a:") and len(cell) > 5:
        return True
    logs = LOG.findall(cell)
    return bool(logs) and all(log_file(folder, l) for l in logs)


def row_state(folder, wanted, result):
    """What a gate result proves, read the same way by `check` and by the page:
    n/a (with a reason), proven (dated, a passing STATUS confirmed by its log), failing (its last
    STATUS is not a passing one), unproven (anything else written), empty."""
    seen = STATUS.findall(result)
    if result.startswith("n/a:") and len(result) > 5:
        return "n/a"
    if not result:
        return "empty"
    if seen and seen[-1] not in wanted:
        return "failing"
    if DATE.search(result) and seen and logged_status(folder, result) == seen[-1]:
        return "proven"
    return "unproven"


def check(folder, write):
    """Verify the dossier, then keep its page in step: with --write the page is rewritten whatever
    the verdict (it shows the verdict); without, a page that differs is drift, like the README. The
    same holds for each report already written (audit-report.html)."""
    status, out = verify(folder, write)
    if status == "missing-file":
        return status, out
    page = render(folder, status, out)
    path = os.path.join(folder, PAGE)
    current = None
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as fh:
            current = fh.read()
    if current != page:
        if write:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(page)
            out.append("PAGE_WRITTEN=yes")
        elif status == "consistent":
            out.append("  DRIFT %s %s the step files (run --write)"
                       % (PAGE, "is missing, it follows" if current is None else "differs from"))
            status = "drift"
    for name, report_html, why in stale_reports(folder):
        if write and report_html is not None:
            with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
                fh.write(report_html)
            out.append("REPORT_WRITTEN=%s" % name)
        elif status == "consistent" or report_html is None:
            out.append("  DRIFT %s %s" % (name, why or "differs from the files it reads (run "
                                                        "--write)"))
            status = "drift" if status == "consistent" else status
    if not os.path.isfile(os.path.join(folder, ".htaccess")):
        # Said, not refused: a dossier outside the web root, or under nginx with a deny rule, is
        # fine without it. A dossier created before init wrote it is the case this line is for.
        out.append("HTACCESS=missing (if this folder sits in the web root, it is served: "
                   "captures and personal data with it. Copy the deny rule `init` writes, or "
                   "deny the folder in the server config)")
    return status, out


def journal_strays(text):
    """The lines of journal.md written outside its table once the table has begun, or one line
    saying the table is gone. The page and the report read only the table's rows: an entry
    written as a heading or a list is shown nowhere, and the page's date stops with it."""
    started, strays = False, []
    for n, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith("|"):
            started = True
        elif stripped and started:
            strays.append("line %d: %s" % (n, stripped[:60]))
    return strays if started else ["has no table: the template's header row was removed"]


def verify(folder, write):
    out, missing, bad_status, bad_gate, unproven, table = [], [], [], [], [], []
    for name in ("README.md", "journal.md") + tuple(s + ".md" for s in STEPS):
        if not os.path.isfile(os.path.join(folder, name)):
            missing.append(name)
    if missing:
        out.extend("  MISSING %s" % m for m in missing)
        return "missing-file", out
    for step in STEPS:
        text, m = read_step(os.path.join(folder, step + ".md"))
        if not m or m.group(1) != step or m.group(3) not in STATES:
            bad_status.append("%s.md: %s" % (step, "marker missing or renamed" if not m or
                              m.group(1) != step else "unknown status %s" % m.group(3)))
            continue
        status = m.group(3)
        rows, unknown, malformed = gate_rows(text)
        for label, n, line in malformed:
            bad_gate.append("%s.md:%d: %s has %d cells — a gate row has exactly four"
                            % (step, line, label, n))
        dropped = template_controls(step) - collections.Counter(r[0] for r in rows)
        for control in sorted(dropped.elements()):
            bad_gate.append("%s.md: the template gates on %s and no row of this step does — keep the "
                            "row, and write `n/a: <reason>` in its result if it does not apply"
                            % (step, control))
        for script, label, line in unknown:
            bad_gate.append("%s.md:%d: %s names %s, which is not a known control"
                            % (step, line, label or "a gate row", script))
        if not rows:
            bad_gate.append("%s.md: no gate row names a known control" % step)
        proven = 0
        for control, expected, result, label in rows:
            wanted = {e.strip() for e in re.split(r"[|,/]| or ", expected) if e.strip()}
            if not wanted or not wanted <= PASSING[control]:
                bad_gate.append("%s.md: %s expects %s — passing statuses of %s are %s"
                                % (step, label or control, expected or "nothing", control,
                                   ", ".join(sorted(PASSING[control]))))
                continue
            seen = STATUS.findall(result)
            state = row_state(folder, wanted, result)
            if state == "n/a":
                proven += 1
                out.append("  N/A %s.md: %s — %s" % (step, label or control, result[4:].strip()))
            elif state == "proven":
                proven += 1
            elif status == "done":
                log_m = LOG.search(result)
                log_path = log_file(folder, log_m.group(0)) if log_m else None
                why = ("no result" if not result else
                       "no dated passing STATUS line" if not (DATE.search(result) and seen
                                                            and seen[-1] in wanted) else
                       "it cites %s, which is not a file of the dossier — a result typed by hand proves only "
                       "that someone typed it" % log_m.group(0)
                       if log_m and not log_path else
                       "it cites no log of logs/ whose last STATUS is %s — a result typed by hand "
                       "proves only that someone typed it" % seen[-1])
                unproven.append("%s.md: %s — %s" % (step, label or control, why))
        checks = check_rows(text)
        if checks is not None:
            with open(os.path.join(TEMPLATES, step + ".md"), encoding="utf-8") as fh:
                wanted_rows = sum(1 for r in check_rows(fh.read()) or [] if r[1])
            blocking = [r for r in checks if r[1]]
            if len(blocking) < wanted_rows:
                bad_gate.append("%s.md: the template has %d blocking before/after checks and this "
                                "step %d — keep every row, `n/a: <reason>` in a cell that does "
                                "not apply" % (step, wanted_rows, len(blocking)))
            if status == "done":
                for label, _, before, after in blocking:
                    for side, cell in (("before", before), ("after", after)):
                        if not proven_cell(folder, cell):
                            unproven.append("%s.md: check %s — its %s cell cites no existing log "
                                            "of logs/" % (step, label, side))
        dayafter = dayafter_rows(text)
        if dayafter is not None:
            with open(os.path.join(TEMPLATES, step + ".md"), encoding="utf-8") as fh:
                wanted_rows = len(dayafter_rows(fh.read()) or [])
            if len(dayafter) < wanted_rows:
                bad_gate.append("%s.md: the template has %d J+1 checks and this step %d — keep "
                                "every row, `n/a: <reason>` in a result that does not apply"
                                % (step, wanted_rows, len(dayafter)))
            if status == "done":
                for label, result in dayafter:
                    if not proven_cell(folder, result):
                        unproven.append("%s.md: J+1 %s — its result cites no existing log of "
                                        "logs/" % (step, label))
        updated = DATE.findall(text)
        table.append("| %s | %s | %d / %d | %s |" % (step, status, proven, len(rows),
                                                      max(updated) if updated else "—"))
        out.append("STEP=%s STATUS=%s GATE_PROVEN=%d/%d" % (step, status, proven, len(rows)))
    if bad_status:
        out.extend("  BAD-STATUS %s" % b for b in bad_status)
        return "bad-status", out
    if bad_gate:
        out.extend("  BAD-GATE %s" % b for b in bad_gate)
        return "bad-gate", out
    if unproven:
        out.extend("  UNPROVEN %s" % u for u in unproven)
        return "unproven", out
    with open(os.path.join(folder, "journal.md"), encoding="utf-8") as fh:
        strays = journal_strays(fh.read())
    if strays:
        out.extend("  BAD-JOURNAL journal.md %s" % s for s in strays[:5])
        if len(strays) > 5:
            out.append("  BAD-JOURNAL journal.md … %d more line(s)" % (len(strays) - 5))
        out.append("  BAD-JOURNAL the page and the report show only the journal's table: write "
                   "each entry as a row (date, step, time, what happened, problem, decision)")
        return "bad-journal", out
    block ="\n".join([BEGIN, "| Step | Status | Gate proven | Last date written |",
                       "|---|---|---|---|"] + table + [END])
    readme = os.path.join(folder, "README.md")
    with open(readme, encoding="utf-8") as fh:
        text = fh.read()
    if BEGIN not in text or END not in text:
        out.append("  DRIFT README.md has no %s … %s block" % (BEGIN, END))
        return "drift", out
    current = text[text.index(BEGIN):text.index(END) + len(END)]
    if current != block:
        if not write:
            out.append("  DRIFT README.md step table differs from the step files (run --write)")
            return "drift", out
        with open(readme, "w", encoding="utf-8") as fh:
            fh.write(text.replace(current, block))
        out.append("README_WRITTEN=yes")
    return "consistent", out


STATE_CLASS = {"proven": "ok", "n/a": "off", "failing": "crit", "unproven": "wait", "empty": "off"}
STEP_CLASS = {"not-started": "off", "in-progress": "wait", "blocked": "crit", "done": "ok"}
# The words of the page itself. Everything else on it is the dossier's own text, already in the
# merchant's language; a language missing here gets the English words around it.
LABELS = {
    "en": {"eyebrow": "Migration dossier", "contents": "Contents", "summary": "Summary",
           "step": "Step", "status": "Status", "proven": "Gate proven", "last": "Last date",
           "gate": "Gate", "control": "Control", "expected": "Expected", "result": "Result",
           "checks": "Checks before and after", "dayafter": "The day after (J+1)",
           "journal": "Journal", "written": "Last date written", "verdict": "Dossier check:",
           "not-started": "not started", "in-progress": "in progress", "blocked": "blocked",
           "done": "done", "proven-state": "proven", "n/a": "n/a", "failing": "failing",
           "unproven": "not proven", "empty": "to do",
           "generated": "Written by dossier.py check --write from the README, the step files, "
                        "journal.md and the fragments of page/. The step statuses and the gate, "
                        "check and J+1 tables are read from the step files and their logs: they "
                        "are changed there, never here."},
    "fr": {"eyebrow": "Dossier de migration", "contents": "Sommaire", "summary": "Synthèse",
           "step": "Étape", "status": "Statut", "proven": "Contrôles prouvés",
           "last": "Dernière date", "gate": "Porte", "control": "Contrôle",
           "expected": "Attendu", "result": "Résultat",
           "checks": "Contrôles avant et après", "dayafter": "Le lendemain (J+1)",
           "journal": "Journal", "written": "Dernière date écrite",
           "verdict": "Vérification du dossier :", "not-started": "non démarré",
           "in-progress": "en cours", "blocked": "bloqué", "done": "fait",
           "proven-state": "prouvé", "n/a": "sans objet", "failing": "en échec",
           "unproven": "non prouvé", "empty": "à faire",
           "generated": "Page écrite par dossier.py check --write à partir du README, des "
                        "fichiers d'étape, de journal.md et des fragments de page/. Les statuts "
                        "des étapes et les tableaux de porte, de contrôles et de J+1 sont lus "
                        "dans les fichiers d'étape et leurs logs : ils se changent là, jamais "
                        "ici."},
}
TOC_ENTRY = re.compile(r"<[a-z][a-z0-9]*\b([^>]*\bdata-toc=\"[^\"]+\"[^>]*)>", re.I)


def esc(text):
    return html.escape(text, quote=True)


def inline(text):
    """A cell of a Markdown table as HTML: escaped, with `code`, **bold** and links to logs/."""
    s = html.escape(text, quote=False)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    return re.sub(r"(?<![\w/])(logs/[A-Za-z0-9._-]+)", r'<a href="\1">\1</a>', s)


def pill(css, text):
    return '<span class="pill %s">%s</span>' % (css, esc(text))


def md_table(lines, decorate=None):
    """The first Markdown table of `lines` as HTML; decorate(row, col, cell) may return the HTML
    of a body cell."""
    rows = [cells(l) for l in lines if l.lstrip().startswith("|")]
    rows = [r for r in rows if not all(set(c) <= set("-: ") for c in r)]
    if not rows:
        return ""
    head = "".join("<th>%s</th>" % inline(c) for c in rows[0])
    body = []
    for i, r in enumerate(rows[1:]):
        tds = []
        for j, c in enumerate(r):
            done = decorate(i, j, c) if decorate else None
            tds.append("<td>%s</td>" % (done if done is not None else inline(c)))
        body.append("<tr>%s</tr>" % "".join(tds))
    return ('<div class="tw"><table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>'
            % (head, "".join(body)))


def between(text, markers):
    if markers[0] not in text or markers[1] not in text:
        return None
    return text[text.index(markers[0]):text.index(markers[1])].splitlines()


def fragment(folder, name):
    """page/<name>.html, written by the skills, inserted as is. Only these fixed names are read:
    the page never reads a *.local.* file, a capture or a log."""
    path = os.path.join(folder, FRAGMENTS, name + ".html")
    if not os.path.isfile(path):
        return ""
    with open(path, encoding="utf-8") as fh:
        text = fh.read().strip()
    # A skeleton laid out by `report` is a form to fill, not content: no page shows its
    # placeholders.
    return "" if SKELETON in text else text


def toc_subs(html_text):
    subs = []
    for m in TOC_ENTRY.finditer(html_text):
        ident = re.search(r'\bid="([^"]+)"', m.group(1))
        label = re.search(r'\bdata-toc="([^"]+)"', m.group(1))
        if ident:
            subs.append('<li class="sub"><a href="#%s">%s</a></li>'
                        % (ident.group(1), label.group(1)))
    return subs


def first_heading(text, default):
    m = re.search(r"^# (.+)$", text, re.M)
    return m.group(1).strip() if m else default


def step_header(text):
    """The rows of a step file's header table — Owner, Started, Last update, Blocked by — by
    position: a translated dossier keeps their order, not their words."""
    head = [cells(l) for l in text.split("## ")[0].splitlines() if l.lstrip().startswith("|")]
    return [r for r in head if not all(set(x) <= set("-: ") for x in r)][1:]


def dossier_date(journal_text, step_texts):
    """The date a page is at: the newest of the journal's Date column and of the steps' Last
    update field. A date typed in free text — a deadline in Blocked by, a due date in a note — says
    nothing of when the dossier was last worked on, and a future one would date the page ahead."""
    rows = (cells(l) for l in journal_text.splitlines() if l.lstrip().startswith("|"))
    dates = [c[0] for c in rows if DATE.fullmatch(c[0])]
    for text in step_texts:
        head = step_header(text)
        if len(head) > 2 and len(head[2]) > 1:
            dates += DATE.findall(head[2][1])
    return max(dates) if dates else "—"


def gate_html(folder, rows, lab):
    """The gate of a step as an HTML table, and how many of its rows are proven or n/a."""
    gate, proven = [], 0
    for control, expected, result, label in rows:
        # Only the passing statuses the control documents count: a row that expects a failing
        # one is shown failing, never proven.
        state = row_state(folder, expected_set(expected) & PASSING[control], result)
        proven += state in ("proven", "n/a")
        gate.append('<tr><td>%s<span class="ctl">%s</span></td><td>%s</td><td>%s%s</td></tr>'
                    % (inline(label), esc(control), inline(expected),
                       pill(STATE_CLASS[state],
                            lab["proven-state"] if state == "proven" else lab[state]),
                       '<span class="res">%s</span>' % inline(result) if result else ""))
    if not gate:
        return "", 0
    return ('<div class="tw"><table><thead><tr><th>%s</th><th>%s</th><th>%s</th></tr></thead>'
            '<tbody>%s</tbody></table></div>'
            % (lab["control"], lab["expected"], lab["result"], "".join(gate))), proven


def render(folder, verdict, out):
    """The page of the dossier: a pure function of its files, so `check` can tell it is stale."""
    with open(os.path.join(folder, "README.md"), encoding="utf-8") as fh:
        readme = fh.read()
    marker = re.search(r"<!-- dossier: (.*?) -->", readme)
    fields = dict(re.findall(r"(\w+)=(\S+)", marker.group(1))) if marker else {}
    lang = fields.get("language", "en").split("-")[0].lower()
    lab = LABELS.get(lang, LABELS["en"])
    title = first_heading(readme, lab["eyebrow"])
    with open(os.path.join(folder, "journal.md"), encoding="utf-8") as fh:
        journal_text = fh.read()
    step_texts = []
    toc, sections, synthesis = [], [], []
    for step in STEPS:
        text, m = read_step(os.path.join(folder, step + ".md"))
        step_texts.append(text)
        status = m.group(3) if m and m.group(3) in STATES else None
        num = step[:2]
        name = re.sub(r"^\d\d\s*[—–-]\s*", "", first_heading(text, step))
        rows = gate_rows(text)[0]
        gate, proven = gate_html(folder, rows, lab)
        status_pill = pill(STEP_CLASS.get(status, "crit"), lab.get(status, status or "?"))
        count = "%d / %d" % (proven, len(rows))
        step_dates = DATE.findall(text)
        synthesis.append('<tr><td><a href="#step-%s">%s %s</a></td><td>%s</td><td class="n">%s'
                         '</td><td class="num">%s</td></tr>'
                         % (num, num, esc(name), status_pill, count,
                            max(step_dates) if step_dates else "—"))
        body = ['<div class="sec-head"><span class="letter">%s</span><h2>%s</h2>%s'
                '<span class="pill info">%s %s</span></div>'
                % (num, esc(name), status_pill, esc(lab["proven"].lower()), count)]
        if gate:
            body.append("<h3>%s</h3>%s" % (lab["gate"], gate))
        frag = fragment(folder, step)
        if frag:
            body.append(frag)
        block = between(text, CHECKS)
        if block is not None:
            def checks_cell(i, j, c, block=block):
                row = [r for r in (cells(l) for l in block if l.lstrip().startswith("|"))
                       if not all(set(x) <= set("-: ") for x in r)][1:][i]
                if j in (2, 3) and len(row) > 1 and BLOCKING in row[1]:
                    return cell_html(folder, c, lab)
                return None
            body.append("<h3>%s</h3>%s" % (lab["checks"], md_table(block, checks_cell)))
        block = between(text, DAYAFTER)
        if block is not None:
            width = max((len(cells(l)) for l in block if l.lstrip().startswith("|")), default=0)
            body.append("<h3>%s</h3>%s" % (lab["dayafter"], md_table(
                block, lambda i, j, c: cell_html(folder, c, lab) if j == width - 1 else None)))
        sections.append('<section id="step-%s">%s</section>' % (num, "".join(body)))
        toc.append('<li><a href="#step-%s"><span class="k">%s</span>%s</a></li>'
                   % (num, num, esc(name)))
        toc.extend(toc_subs(frag))
    summary = fragment(folder, "summary")
    problems = [l.strip() for l in out if re.match(r"\s+(BAD-|UNPROVEN|DRIFT|MISSING)", l)]
    verdict_html = ('<div class="alert %s"><h4>%s %s</h4>%s</div>'
                    % ("ok" if verdict == "consistent" else "", lab["verdict"], esc(verdict),
                       "<ul>%s</ul>" % "".join("<li><code>%s</code></li>" % esc(p)
                                               for p in problems) if problems else ""))
    head = ('<header class="masthead"><div class="eyebrow">%s</div><h1>%s</h1>'
            '<div class="versions"><span class="v">PrestaShop %s</span><span class="arrow">→'
            '</span><span class="v">PrestaShop %s</span></div><div class="meta"><span>%s '
            '<b class="num">%s</b></span></div>%s</header>'
            % (esc(lab["eyebrow"]), esc(title), esc(fields.get("source", "?")),
               esc(fields.get("target", "?")), esc(lab["written"]),
               dossier_date(journal_text, step_texts), verdict_html))
    synth = ('<section id="summary"><div class="sec-head"><h2>%s</h2></div><div class="tw"><table>'
             '<thead><tr><th>%s</th><th>%s</th><th class="n">%s</th><th>%s</th></tr></thead>'
             '<tbody>%s</tbody></table></div>%s</section>'
             % (lab["summary"], lab["step"], lab["status"], lab["proven"], lab["last"],
                "".join(synthesis), summary))
    jlines = journal_text.splitlines()
    journal_html = ('<section id="journal"><div class="sec-head"><h2>%s</h2></div>%s</section>'
                    % (lab["journal"], md_table(jlines)))
    toc_html = ('<details class="toc" id="toc" open><summary>%s</summary><ol>'
                '<li><a href="#summary"><span class="k">—</span>%s</a></li>%s%s'
                '<li><a href="#journal"><span class="k">—</span>%s</a></li></ol></details>'
                % (lab["contents"], lab["summary"], "".join(toc_subs(summary)), "".join(toc),
                   lab["journal"]))
    main = "\n".join([head, synth] + sections + [
        journal_html, '<footer><p>%s</p></footer>' % esc(lab["generated"])])
    return fill_page(lang, title, "dossier.py check --write", toc_html, main)


def fill_page(lang, title, generator, toc_html, main):
    """The page template, shared by dossier.html and the audit report."""
    with open(os.path.join(TEMPLATES, "page.html"), encoding="utf-8") as fh:
        template = fh.read()
    for key, value in (("{{LANG}}", esc(lang)), ("{{TITLE}}", esc(title)),
                       ("{{GENERATOR}}", esc(generator)), ("{{TOC}}", toc_html),
                       ("{{MAIN}}", main)):
        template = template.replace(key, value)
    return template


# The end-of-audit report: one section per entry, in this order. A section is either read from the
# step files (None: the step table, the gate, the journal) or written by the audit, as a fragment
# of page/ (path without .html). Its skeleton is references/dossier/report/<basename>.html. The
# workstream sections also carry the state the 00-audit Workstreams table gives them, found by
# their letter.
REPORT_SECTIONS = (
    # id,              badge,  fragment,                 workstream letter
    ("summary",        "—",    "summary",                None),
    ("progress",       "00",   None,                     None),
    ("a-core",         "A",    "report/a-core",          "A"),
    ("b-overrides",    "B",    "report/b-overrides",     "B"),
    ("c-modules",      "C",    "report/c-modules",       "C"),
    ("d-theme",        "D",    "report/d-theme",         "D"),
    ("e-data",         "E",    "report/e-data",          "E"),
    ("f-integrations", "F",    "report/f-integrations",  "F"),
    ("h-markets",      "H",    "report/h-markets",       "H"),
    ("i-operations",   "I",    "report/i-operations",    "I"),
    ("j-legal",        "J",    "report/j-legal",         "J"),
    ("k-cutover",      "K",    "report/k-cutover",       "K"),
    ("seo",            "SEO",  "report/seo",             "SEO"),
    ("configuration",  "CFG",  "report/configuration",   None),
    ("coverage",       "COV",  "report/coverage",        None),
    ("reference-copy", "REF",  "report/reference-copy",  None),
    ("decision",       "D1",   "report/decision",        None),
    ("review",         "RC",   "report/review",          None),
    ("requests",       "M",    "report/requests",        None),
    ("journal",        "LOG",  None,                     None),
)
# Written in the masthead: who wrote the report, for whom, and where its figures come from.
REPORT_INTRO = "report/intro"
REPORT = "audit-report.html"
SKELETON = "<!-- report:skeleton -->"
SKELETONS = os.path.join(TEMPLATES, "report")
# Groups of the contents: the entry they open before.
REPORT_GROUPS = {"progress": "audit", "decision": "next"}
WORKSTREAM_ROW = re.compile(r"^(SEO|E[′']|[A-K])(?![\w′'])")
DONE_WORDS = ("done", "fait", "hecho", "fatto", "erledigt", "feito")
REPORT_LABELS = {
    "en": {"eyebrow": "Migration dossier · audit before the decision",
           "title": "PrestaShop migration audit", "date": "State at",
           "restricted": "Restricted distribution", "contents": "Contents",
           "audit": "Audit (00)", "next": "Decision and next steps",
           "missing": "What is missing", "workstream": "Workstream", "state": "State",
           "figures": "Key figures", "to-write": "Section not written yet:",
           "footer": "Written by dossier.py report from the dossier: the step statuses, the "
                     "gate of step 00 and the journal are read from its files; every other "
                     "section is a fragment of page/, written by the audit.",
           "sections": {
               "summary": ("Summary", "Summary"),
               "progress": ("Workstreams", "Migration audit: where each workstream stands"),
               "a-core": ("Core", "Modified core files"),
               "b-overrides": ("Overrides", "Overrides"),
               "c-modules": ("Modules", "Modules"),
               "d-theme": ("Theme", "Theme"),
               "e-data": ("Data and files", "Data and files"),
               "f-integrations": ("Integrations", "Integrations"),
               "h-markets": ("Markets", "Multistore and markets"),
               "i-operations": ("Operations", "Operations"),
               "j-legal": ("Legal and financial", "Legal and financial"),
               "k-cutover": ("Cutover", "Cutover and performance"),
               "seo": ("URLs and redirects", "URL inventory and redirects"),
               "configuration": ("Configuration", "Configuration inventory"),
               "coverage": ("Coverage", "Coverage"),
               "reference-copy": ("Reference copy", "Reference copy: workarounds"),
               "decision": ("Decision", "Decision: in-place upgrade or fresh install"),
               "review": ("Contradictory review", "What the contradictory review changed"),
               "requests": ("Requests to the merchant", "Requests to the merchant"),
               "journal": ("Journal", "Journal")}},
    "fr": {"eyebrow": "Dossier de migration · audit avant décision",
           "title": "audit de migration PrestaShop", "date": "État au",
           "restricted": "Diffusion restreinte", "contents": "Sommaire",
           "audit": "Audit (00)", "next": "Décision et suite",
           "missing": "Ce qui manque", "workstream": "Chantier", "state": "État",
           "figures": "Chiffres clés", "to-write": "Section pas encore rédigée :",
           "footer": "Écrit par dossier.py report à partir du dossier : les statuts des étapes, "
                     "la porte de l'étape 00 et le journal sont lus dans ses fichiers ; les "
                     "autres sections sont des fragments de page/, rédigés par l'audit.",
           "sections": {
               "summary": ("Synthèse", "Synthèse"),
               "progress": ("État des chantiers", "Audit de migration : état des chantiers"),
               "a-core": ("Cœur", "Fichiers du cœur modifiés"),
               "b-overrides": ("Overrides", "Overrides"),
               "c-modules": ("Modules", "Modules"),
               "d-theme": ("Thème", "Thème"),
               "e-data": ("Données et fichiers", "Données et fichiers"),
               "f-integrations": ("Intégrations", "Intégrations"),
               "h-markets": ("Multiboutique et marchés", "Multiboutique et marchés"),
               "i-operations": ("Exploitation", "Exploitation"),
               "j-legal": ("Juridique et financier", "Juridique et financier"),
               "k-cutover": ("Bascule et performance", "Bascule et performance"),
               "seo": ("URL et redirections", "Inventaire des URL et redirections"),
               "configuration": ("Configuration", "Inventaire de la configuration"),
               "coverage": ("Couverture", "Couverture"),
               "reference-copy": ("Copie de référence", "Copie de référence : contournements"),
               "decision": ("Décision",
                            "Décision : mise à niveau sur place ou installation neuve"),
               "review": ("Revue contradictoire", "Ce que la revue contradictoire a changé"),
               "requests": ("Demandes au marchand", "Demandes au marchand"),
               "journal": ("Journal", "Journal")}},
}


def report_fragment(folder, rel):
    """(html, state) of a fragment the report needs: state is written, skeleton or missing."""
    path = os.path.join(folder, FRAGMENTS, rel + ".html")
    if not os.path.isfile(path):
        return "", "missing"
    with open(path, encoding="utf-8") as fh:
        text = fh.read().strip()
    return (("", "skeleton") if SKELETON in text or not text else (text, "written"))


def lay_skeletons(folder):
    """Copy the skeleton of every fragment the report needs and the audit has not started. Never
    overwrites: a fragment already there, written or not, is the audit's."""
    laid = []
    for rel in [REPORT_INTRO] + [s[2] for s in REPORT_SECTIONS if s[2]]:
        path = os.path.join(folder, FRAGMENTS, rel + ".html")
        if os.path.exists(path):
            continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        shutil.copyfile(os.path.join(SKELETONS, os.path.basename(rel) + ".html"), path)
        laid.append(rel)
    return laid


def workstream_states(text):
    """{letter: (name, state, notes)} from the Workstreams table of 00-audit.md: the rows whose
    first cell starts with a workstream letter. E′ is a row of its own: the report lists it in the
    table of workstreams and shows its state on E's section, never folds it into E's."""
    found = {}
    for line in text.splitlines():
        if not line.lstrip().startswith("|"):
            continue
        c = cells(line)
        m = WORKSTREAM_ROW.match(c[0]) if len(c) >= 4 else None
        if m and not SCRIPT.match(c[1]) and m.group(1) not in found:
            found[m.group(1)] = (c[0], c[1], c[3])
    return found


def state_pill(state, lab):
    if not state:
        return pill("off", lab["empty"])
    return pill("ok" if state.lower() in DONE_WORDS else "info", state)


def report(folder):
    """The end-of-audit report, audit-report.html: lays out the skeletons the audit has not
    started, then writes the page. A section left as its skeleton is shown as such and listed."""
    out = ["  SKELETON page/%s.html" % rel for rel in lay_skeletons(folder)]
    page, unwritten, notes = report_page(folder)
    with open(os.path.join(folder, REPORT), "w", encoding="utf-8") as fh:
        fh.write(page)
    out += notes + ["  UNWRITTEN %s" % u for u in unwritten]
    out.insert(0, "REPORT=%s SECTIONS=%d UNWRITTEN=%d"
               % (REPORT, len([s for s in REPORT_SECTIONS if s[2]]) + 1, len(unwritten)))
    return ("unwritten" if unwritten else "reported"), out


def report_page(folder):
    """(page, unwritten fragments, notes) of the end-of-audit report: what the step files prove,
    read from them, and the sections the audit wrote. A pure function of the files, so that
    `check` can tell the written report is stale."""
    with open(os.path.join(folder, "README.md"), encoding="utf-8") as fh:
        readme = fh.read()
    marker = re.search(r"<!-- dossier: (.*?) -->", readme)
    fields = dict(re.findall(r"(\w+)=(\S+)", marker.group(1))) if marker else {}
    lang = fields.get("language", "en").split("-")[0].lower()
    lab = LABELS.get(lang, LABELS["en"])
    rl = REPORT_LABELS.get(lang, REPORT_LABELS["en"])
    shop = re.split(r"\s+[—–-]\s+", first_heading(readme, ""), maxsplit=1)[-1]
    notes, unwritten = [], []

    def section_body(rel):
        text, state = report_fragment(folder, rel)
        if state != "written":
            unwritten.append("page/%s.html" % rel)
            return ('<div class="alert wait"><p>%s <code>page/%s.html</code></p></div>'
                    % (esc(rl["to-write"]), esc(rel)))
        return text

    with open(os.path.join(folder, "journal.md"), encoding="utf-8") as fh:
        journal_text = fh.read()
    steps = {}
    for step in STEPS:
        text, m = read_step(os.path.join(folder, step + ".md"))
        status = m.group(3) if m and m.group(3) in STATES else None
        rows = gate_rows(text)[0]
        gate, proven = gate_html(folder, rows, lab)
        # The header table of a step file: its fourth row says what blocks the step.
        head = step_header(text)
        blocked = head[3][1] if len(head) > 3 and len(head[3]) > 1 else ""
        steps[step] = {"text": text, "status": status, "gate": gate, "rows": rows,
                       "proven": proven, "blocked": blocked,
                       "name": re.sub(r"^\d\d\s*[—–-]\s*", "", first_heading(text, step))}

    def step_pill(step):
        s = steps[step]
        return pill(STEP_CLASS.get(s["status"], "crit"), "%s · %d / %d" % (
            lab.get(s["status"], s["status"] or "?"), s["proven"], len(s["rows"])))

    workstreams = workstream_states(steps["00-audit"]["text"])
    toc, sections = [], []
    for ident, badge, rel, letter in REPORT_SECTIONS:
        short, long_title = rl["sections"][ident]
        if ident in REPORT_GROUPS:
            toc.append('<li class="grp">%s</li>' % esc(rl[REPORT_GROUPS[ident]]))
        toc.append('<li><a href="#%s"><span class="k">%s</span>%s</a></li>'
                   % (ident, esc(badge), esc(short)))
        letter_html = '' if badge == "—" else '<span class="letter">%s</span>' % esc(badge)
        pills, body = "", []
        if ident == "summary":
            rows = "".join(
                '<tr><td>%s %s</td><td>%s</td><td class="n">%d / %d</td><td>%s</td></tr>'
                % (step[:2], esc(steps[step]["name"]),
                   pill(STEP_CLASS.get(steps[step]["status"], "crit"),
                        lab.get(steps[step]["status"], steps[step]["status"] or "?")),
                   steps[step]["proven"], len(steps[step]["rows"]),
                   inline(steps[step]["blocked"]) or "—") for step in STEPS)
            body.append('<div class="tw"><table><thead><tr><th>%s</th><th>%s</th>'
                        '<th class="n">%s</th><th>%s</th></tr></thead><tbody>%s</tbody>'
                        '</table></div>' % (lab["step"], lab["status"], lab["proven"],
                                            rl["missing"], rows))
            body.append(section_body(rel))
        elif ident == "progress":
            pills = step_pill("00-audit")
            rows = "".join(
                '<tr><td><a href="#%s">%s</a></td><td>%s</td><td>%s</td></tr>'
                % (next((s[0] for s in REPORT_SECTIONS if s[3] == key.rstrip("′'")), "progress"),
                   inline(name), state_pill(state, lab), inline(notes))
                for key, (name, state, notes) in workstreams.items())
            body.append(steps["00-audit"]["gate"])
            if rows:
                body.append('<div class="tw"><table><thead><tr><th>%s</th><th>%s</th>'
                            '<th>%s</th></tr></thead><tbody>%s</tbody></table></div>'
                            % (rl["workstream"], rl["state"], rl["figures"], rows))
        elif ident == "journal":
            body.append(md_table(journal_text.splitlines()))
        else:
            if letter:
                pills = state_pill(workstreams.get(letter, ("", "", ""))[1], lab)
                # E′ has no section of its own: its state shows on E's, next to E's.
                for key in [k for k in workstreams if k != letter and k.rstrip("′'") == letter]:
                    state = workstreams[key][1]
                    pills += " " + pill("ok" if state.lower() in DONE_WORDS else
                                        "info" if state else "off",
                                        "%s · %s" % (key, state or lab["empty"]))
            body.append(section_body(rel))
        sections.append('<section id="%s"><div class="sec-head">%s<h2>%s</h2>%s</div>%s'
                        '</section>' % (ident, letter_html, esc(long_title), pills,
                                        "".join(body)))
    intro = section_body(REPORT_INTRO)
    date = dossier_date(journal_text, [steps["00-audit"]["text"]])
    title = "%s — %s" % (shop, rl["title"])
    head = ('<header class="masthead"><div class="eyebrow">%s</div><h1>%s</h1>'
            '<div class="versions"><span class="v">PrestaShop %s</span><span class="arrow">→'
            '</span><span class="v">PrestaShop %s</span></div><div class="meta"><span>%s '
            '<b class="num">%s</b></span><span class="restricted">%s</span></div>%s</header>'
            % (esc(rl["eyebrow"]), esc(title), esc(fields.get("source", "?")),
               esc(fields.get("target", "?")), esc(rl["date"]), date, esc(rl["restricted"]),
               intro))
    toc_html = ('<details class="toc" id="toc" open><summary>%s</summary><ol>%s</ol></details>'
                % (esc(rl["contents"]), "".join(toc)))
    footer = ('<footer><p>%s · PrestaShop %s → %s · %s %s · %s.</p><p>%s</p></footer>'
              % (esc(shop), esc(fields.get("source", "?")), esc(fields.get("target", "?")),
                 esc(rl["date"].lower()), date, esc(rl["restricted"].lower()),
                 esc(rl["footer"])))
    page = fill_page(lang, title, "dossier.py report", toc_html,
                     "\n".join([head] + sections + [footer]))
    return page, unwritten, notes


def stale_reports(folder):
    """[(name, page or None, why)] for each report written in the dossier that its files no longer
    give: a gate row or a journal line written after the report leaves it behind, with no
    signal. page is None when the files it reads are gone."""
    stale = []
    for name, build in ((REPORT, lambda: report_page(folder)[0]),):
        path = os.path.join(folder, name)
        if not os.path.isfile(path):
            continue
        try:
            page, why = build(), ""
        except BadArgs as exc:
            page, why = None, str(exc)
        with open(path, encoding="utf-8") as fh:
            if fh.read() != page:
                stale.append((name, page, why))
    return stale


def cell_html(folder, cell, lab):
    """A before/after or J+1 cell: proven by n/a: <reason> or by the logs it cites."""
    state = ("n/a" if cell.startswith("n/a:") and len(cell) > 5 else
             "empty" if not cell else "proven" if proven_cell(folder, cell) else "unproven")
    return "%s%s" % (pill(STATE_CLASS[state], lab["proven-state"] if state == "proven"
                          else lab[state]),
                     '<span class="res">%s</span>' % inline(cell) if cell else "")


def init(folder, lang, shop, source, target):
    names = ["README.md", "journal.md"] + [s + ".md" for s in STEPS]
    present = [n for n in names + [".gitignore", ".htaccess", "profile.example.env"]
               if os.path.exists(os.path.join(folder, n))]
    if present:
        return "exists", ["  EXISTS %s" % p for p in present]
    os.makedirs(folder, exist_ok=True)
    today = datetime.date.today().isoformat()
    for name in names:
        with open(os.path.join(TEMPLATES, name), encoding="utf-8") as fh:
            text = fh.read()
        for key, value in (("{{LANG}}", lang), ("{{SHOP}}", shop), ("{{SOURCE}}", source),
                           ("{{TARGET}}", target), ("{{DATE}}", today)):
            text = text.replace(key, value)
        with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
            fh.write(text)
    with open(os.path.join(TEMPLATES, "profile.example.env"), encoding="utf-8") as fh:
        example = fh.read()
    with open(os.path.join(folder, "profile.example.env"), "w", encoding="utf-8") as fh:
        fh.write(example)
    with open(os.path.join(folder, ".gitignore"), "w", encoding="utf-8") as fh:
        fh.write(GITIGNORE)
    with open(os.path.join(folder, ".htaccess"), "w", encoding="utf-8") as fh:
        fh.write(HTACCESS)
    status, out = check(folder, True)
    out.insert(0, "DOSSIER=%s FILES=%d" % (folder, len(names) + 3))
    return ("created" if status == "consistent" else status), out


class BadProfile(Exception):
    pass


def read_profile(folder, env):
    """KEY=VALUE lines of <env>.local.env. No shell expansion: a value is taken as written, with
    one pair of surrounding quotes removed."""
    path = os.path.join(folder, env + ".local.env")
    if not os.path.isfile(path):
        raise BadProfile("%s.local.env: no such profile in %s" % (env, folder))
    values = {}
    with open(path, encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, sep, value = line.partition("=")
            key, value = key.strip(), value.strip()
            if not sep or key not in PROFILE_KEYS:
                raise BadProfile("%s.local.env:%d: %s" % (env, n, "not KEY=VALUE" if not sep else
                                 "unknown key %s (known: %s)" % (key, ", ".join(PROFILE_KEYS))))
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                value = value[1:-1]
            values[key] = value
    if values.get("SIDE") not in ("source", "target"):
        raise BadProfile("%s.local.env: SIDE must be source or target" % env)
    for key in sorted(values):
        if key.endswith("_CMD") and has_clear_password(values[key]):
            raise BadProfile("%s.local.env: %s holds a password in clear, and every command written "
                             "from it would print it. Put it in %s.local.cnf ([client] user= "
                             "password=) and call the client with --defaults-extra-file=<that "
                             "file>" % (env, key, env))
    return values


# A password written into a command: -p<value>, --password=<value>, MYSQL_PWD=<value>. A value
# read from a variable ($VAR, as a container's root password is) is not one; -P is the port.
CLEAR_PASSWORD = re.compile(r"(?<![\w-])(?:-p|--password=|MYSQL_PWD=)([^\s]+)")


def has_clear_password(command):
    return any(not m.group(1).lstrip("'\"").startswith("$")
               for m in CLEAR_PASSWORD.finditer(command))


def script_path(name):
    # Only this plugin's skills: installed by `gemini skills install` or `npx skills`, they share
    # a skills folder with other people's skills, and another skill's `scripts/smoke.py` must
    # never stand in for ours.
    found = sorted(glob.glob(os.path.join(PLUGIN, "prestashop-upgrade-toolbox-*", "scripts", name)))
    return found[0] if found else None


def last_status(output):
    found = re.findall(r"^STATUS: ([a-z-]+)(?: \((.*)\))?\s*$", output, re.M)
    return found[-1] if found else (None, None)


def journal(folder, step, what, problem=""):
    clean = lambda s: s.replace("|", "/").replace("\n", " ")
    with open(os.path.join(folder, "journal.md"), "a", encoding="utf-8") as fh:
        fh.write("| %s | %s | | %s | %s | |\n" % (datetime.date.today().isoformat(), step,
                                                   clean(what), clean(problem)))


def declarations():
    """Metric declarations: (name, path, scope, shell interpreter, markers). A name ending in
    -sets is a set declaration, captured by capture-sets.py into a directory."""
    found = []
    for path in sorted(glob.glob(os.path.join(METRICS, "*.tsv"))):
        name = os.path.basename(path)[:-4]
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        scope = re.search(r"^#!\s*scope\s+([a-z-]+)", text, re.M)
        shell = re.search(r"^#!\s*interpreter\s+shell\b", text, re.M)
        body = "\n".join(l for l in text.splitlines() if not l.startswith("#"))
        markers = sorted(set(re.findall(r"@[A-Z_]+@", body)))
        found.append((name, path, scope.group(1) if scope else "", bool(shell), markers))
    return found


def gated_declarations():
    """The declarations a gate command of the templates reads: {captures}/<label>/<declaration>."""
    names = set()
    for step in STEPS:
        with open(os.path.join(TEMPLATES, step + ".md"), encoding="utf-8") as fh:
            names.update(re.findall(r"\{captures\}/[^/\s`]+/([a-z0-9-]+?)(?:\.tsv)?(?=[\s`]|$)",
                                    fh.read()))
    return names


def target_of(name):
    return name if name.endswith("-sets") else name + ".tsv"


def capture(folder, env, label, only, replace=False):
    profile = read_profile(folder, env)
    side, label = profile["SIDE"], label or env
    if not re.fullmatch(r"[A-Za-z0-9._-]+", label):
        raise BadArgs("--label %s: letters, digits, dot, dash and underscore only" % label)
    decls = declarations()
    if not only:
        # By default, what the gates read — nothing to configure that protects nothing.
        gated = gated_declarations()
        skipped = sorted(d[0] for d in decls if d[0] not in gated)
        decls = [d for d in decls if d[0] in gated]
    if only:
        unknown = set(only) - {d[0] for d in decls}
        if unknown:
            raise BadArgs("--only: no declaration named %s" % ", ".join(sorted(unknown)))
        decls = [d for d in decls if d[0] in only]
    out_dir = os.path.join(folder, "captures", label)
    allowed = [d for d in decls if not (d[2] == "target-only" and side == "source")]
    there = [d[0] for d in allowed if os.path.exists(os.path.join(out_dir, target_of(d[0])))]
    if there and not replace:
        return "exists", ["  EXISTS captures/%s/%s.tsv" % (label, n) for n in there] + [
            "  a capture is a reference: take a new label, or pass --replace to overwrite it"]
    os.makedirs(out_dir, exist_ok=True)
    out = ["ENV=%s SIDE=%s LABEL=%s" % (env, side, label)]
    if not only and skipped:
        out.append("NOT_GATED=%s (no gate reads them: capture one with --only)" % ",".join(skipped))
    done, problems = [], []
    if there:
        out.append("REPLACED=%s" % ",".join(there))
    for name, path, scope, shell, markers in decls:
        if scope == "target-only" and side == "source":
            out.append("  not-for-side %-22s target-only" % name)
            continue
        client = "SHELL_CMD" if shell else "SQL_CMD"
        missing = [k for k in [client] + [MARKER_KEYS[m] for m in markers if m in MARKER_KEYS]
                   if not profile.get(k)]
        if missing:
            problems.append("%s: profile has no %s" % (name, ", ".join(sorted(set(missing)))))
            out.append("  NOT-CONFIGURED %-16s profile has no %s" % (name, ", ".join(sorted(set(missing)))))
            continue
        target = os.path.join(out_dir, target_of(name))
        if name.endswith("-sets"):
            argv = [sys.executable, script_path("capture-sets.py"), "--sets", path, "--label",
                    label, "--sql-cmd", profile[client], "--out", target]
            options = ("--prefix", "--schema")
        else:
            argv = [sys.executable, script_path("capture-metrics.py"), "--metrics", path,
                    "--side", side, "--label", label, "--sql-cmd", profile[client], "--out", target]
            options = tuple(o for o in PROFILE_KEYS.values() if o and o != "--sql-cmd")
        if there and name in there and os.path.isdir(target):
            shutil.rmtree(target)                      # --replace: a set capture is a directory
        for key, option in PROFILE_KEYS.items():
            if option in options and profile.get(key):
                argv += [option, profile[key]]
        if shell:
            argv.append("--no-prelude")
        proc = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        status, reason = last_status(proc.stdout.decode("utf-8", "replace"))
        if status == "ok":
            done.append(name)
            out.append("  captured %-22s captures/%s/%s" % (name, label, target_of(name)))
        else:
            problems.append("%s: %s" % (name, status or "no STATUS line"))
            out.append("  FAILED %-24s STATUS: %s (%s)" % (name, status, reason or ""))
            for line in proc.stdout.decode("utf-8", "replace").splitlines()[-6:]:
                out.append("      %s" % line)
    out.append("CAPTURED=%d PROBLEMS=%d" % (len(done), len(problems)))
    journal(folder, "—", "dossier.py capture %s (%s, %s side): %d declaration(s) captured%s"
            % (label, env, side, len(done),
               "; REPLACED the previous capture of %s" % ", ".join(there) if there else ""),
            "; ".join(problems))
    return ("incomplete" if problems or not done else "captured"), out


def expected_set(cell):
    return {e.strip() for e in re.split(r"[|,/]| or ", cell) if e.strip()}


def substitute(token, folder, profiles):
    def one(m):
        if m.group(1) == "dossier":
            return folder
        if m.group(1) == "captures":
            return os.path.join(folder, "captures")
        env, key = m.group(2), m.group(3)
        if env not in profiles:
            if not os.path.isfile(os.path.join(folder, env + ".local.env")):
                raise KeyError("%s (no %s.local.env)" % (m.group(1), env))
            profiles[env] = read_profile(folder, env)
        if not profiles[env].get(key):
            raise KeyError("%s.%s" % (env, key))
        return profiles[env][key]
    return PLACEHOLDER.sub(one, token)


def run(folder, step):
    if step not in STEPS:
        raise BadArgs("--step takes one of %s" % ", ".join(STEPS))
    path = os.path.join(folder, step + ".md")
    if not os.path.isfile(path):
        raise BadArgs("%s.md is missing from %s" % (step, folder))
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().split("\n")
    folder = os.path.abspath(folder)
    os.makedirs(os.path.join(folder, "logs"), exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    today = datetime.date.today().isoformat()
    profiles, out = {}, []
    passed, failing, manual, unconfigured, not_ready, refused = [], [], [], [], [], []
    for i, line in enumerate(lines):
        if not line.lstrip().startswith("|"):
            continue
        c = cells(line)
        if len(c) != 4:
            continue
        m = COMMAND.match(c[1])
        script = SCRIPT.match(c[1])
        if not m or not script or script.group(1) not in PASSING:
            continue
        label, template = c[0], m.group(1)
        wanted = expected_set(c[2])
        if not wanted or not wanted <= PASSING[script.group(1)]:
            refused.append(label)
            out.append("  REFUSED %-43s expects %s, not a passing status of %s"
                       % (label[:43], c[2] or "nothing", script.group(1)))
            continue
        if "…" in template or "..." in template:
            manual.append(label)
            out.append("  manual %-44s written for a human (it holds …)" % label[:44])
            continue
        raw = shlex.split(template)
        try:
            argv = [substitute(tok, folder, profiles) for tok in raw]
        except KeyError as exc:
            unconfigured.append(label)
            out.append("  NOT-CONFIGURED %-36s no profile value for %s" % (label[:36], exc.args[0]))
            continue
        # An input of this dossier that does not exist yet (a capture not taken, a routes file not
        # written) means the row is not ready — not that the control failed.
        # `label={dossier}/file` (coverage-check.py --items) names a file after its `=`.
        paths = [arg.split("=", 1)[1] if LABELLED.match(tok) else arg for tok, arg in zip(raw, argv)]
        absent = [os.path.relpath(path, folder) for j, (tok, path) in enumerate(zip(raw, paths))
                  if ("{captures}" in tok or "{dossier}" in tok)
                  and not (j and raw[j - 1] == "--out") and not os.path.exists(path)]
        absent += [m.group(0)[1:-1] for tok, arg in zip(raw, argv)
                   for m in PLACEHOLDER.finditer(tok)
                   if m.group(3) in PATH_KEYS and not os.path.exists(arg)]
        if absent:
            not_ready.append(label)
            out.append("  not-ready %-41s missing %s" % (label[:41], ", ".join(absent)))
            continue
        tool = script_path(argv[0])
        proc = subprocess.run([sys.executable, tool] + argv[1:], cwd=folder,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        output = proc.stdout.decode("utf-8", "replace")
        log = "logs/%s-%s-%02d.log" % (stamp, step, i)
        with open(os.path.join(folder, log), "w", encoding="utf-8") as fh:
            # The template, not the substituted command: a profile value may hold a password.
            fh.write("# %s\n# command: %s\n# exit: %d\n\n%s" % (label, template, proc.returncode,
                                                                  output))
        status, reason = last_status(output)
        if status:
            result = "%s — STATUS: %s%s · %s" % (today, status,
                                                 " (%s)" % reason[:120] if reason else "", log)
        else:
            result = "%s — no STATUS line, exit %d · %s" % (today, proc.returncode, log)
        result = result.replace("|", "/")
        lines[i] = "| %s | %s | %s | %s |" % (c[0], c[1], c[2], result)
        if status in wanted:
            passed.append(label)
            out.append("  passed %-44s STATUS: %s" % (label[:44], status))
        else:
            failing.append(label)
            out.append("  FAILING %-43s STATUS: %s, expected %s" % (label[:43], status or "none",
                                                                   c[2]))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    out.append("RUN=%d PASSED=%d FAILING=%d MANUAL=%d NOT_CONFIGURED=%d NOT_READY=%d"
               % (len(passed) + len(failing), len(passed), len(failing), len(manual),
                  len(unconfigured), len(not_ready)))
    if passed or failing:
        journal(folder, step, "dossier.py run: %d gate row(s) run, %d passing, %d failing, %d left "
                "manual, %d not configured, %d not ready"
                % (len(passed) + len(failing), len(passed), len(failing), len(manual),
                   len(unconfigured), len(not_ready)),
                "failing: " + "; ".join(failing) if failing else "")
    status, check_out = check(folder, True)
    if status != "consistent":
        out.extend(check_out)
        out.append("CHECK=%s" % status)
    if status in ("bad-gate", "bad-status", "missing-file"):
        return status, out
    if refused:
        return "bad-gate", out
    if failing:
        return "failing", out
    if not passed:
        return "nothing-run", out
    return "passed", out


def main(argv):
    try:
        if not argv or argv[0] not in ("init", "check", "capture", "run", "report"):
            raise BadArgs("usage: dossier.py init|check|capture|run|report "
                          "--dir <migration dir> …")
        mode, rest, opts, i = argv[0], argv[1:], {}, 0
        allowed = {"init": ("--dir", "--lang", "--shop", "--source", "--target"),
                   "check": ("--dir",), "capture": ("--dir", "--env", "--label", "--only"),
                   "run": ("--dir", "--step"), "report": ("--dir",)}[mode]
        optional = ("--label", "--only")
        while i < len(rest):
            if rest[i] == "--write" and mode == "check":
                opts["--write"] = True
                i += 1
                continue
            if rest[i] == "--replace" and mode == "capture":
                opts["--replace"] = True
                i += 1
                continue
            if i + 1 >= len(rest) or rest[i] not in allowed:
                raise BadArgs("unexpected argument %s" % rest[i])
            opts[rest[i]] = rest[i + 1]
            i += 2
        missing = [a for a in allowed if not opts.get(a) and a not in optional]
        if missing:
            raise BadArgs("%s required" % ", ".join(missing))
        if mode == "init":
            status, out = init(opts["--dir"], opts["--lang"], opts["--shop"], opts["--source"],
                               opts["--target"])
        else:
            if not os.path.isdir(opts["--dir"]):
                raise BadArgs("--dir %s is not a directory" % opts["--dir"])
            if mode == "check":
                status, out = check(opts["--dir"], opts.get("--write", False))
            elif mode == "capture":
                only = [o for o in opts.get("--only", "").split(",") if o]
                status, out = capture(opts["--dir"], opts["--env"], opts.get("--label"), only,
                                      opts.get("--replace", False))
            elif mode == "report":
                status, out = report(opts["--dir"])
            else:
                status, out = run(opts["--dir"], opts["--step"])
    except BadArgs as exc:
        print("STATUS: bad-args (%s)" % exc)
        return 1
    except BadProfile as exc:
        print("  BAD-PROFILE %s" % exc)
        print("STATUS: bad-profile (a profile is missing, malformed, has an unknown key or a password in clear)")
        return 1
    for line in out:
        print(line)
    reasons = {
        "exists": "the file is already there; nothing was written",
        "created": "the dossier was created",
        "missing-file": "a step file or the README is missing",
        "bad-status": "a step marker is missing or its status is unknown",
        "bad-gate": "a gate row names an unknown script, or expects a failing status",
        "unproven": "a step is done but a gate row has no dated passing STATUS line",
        "bad-journal": "journal entries written outside its table are shown nowhere",
        "drift": "the README's step table, the page or a report differs from its files",
        "consistent": "every step is coherent and the README says so",
        "incomplete": "a declaration could not be captured; what was captured is kept",
        "captured": "every declaration of the environment's side was captured",
        "nothing-run": "no gate row of the step could be executed",
        "failing": "a gate row printed another status than the expected one; its result is "
                   "written",
        "passed": "every runnable gate row printed its expected status",
        "unwritten": "the report is written, but sections are still their skeleton",
        "reported": "the report is written, every section included",
    }
    print("STATUS: %s (%s)" % (status, reasons[status]))
    return 0 if status in ("created", "consistent", "captured", "passed",
                           "reported") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
