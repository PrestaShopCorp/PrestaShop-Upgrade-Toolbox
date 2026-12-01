#!/usr/bin/env python3
"""Prove that one hop of the upgrade chain really migrated the schema — and that the clone's tables
can take the next one.

WHY THIS EXISTS
---------------
The upgrade tool reports success in three ways that are not success, all seen on a real chain:

  * it exits 0 saying the shop is already up to date: the core files had been replaced by an
    earlier attempt, so it skipped the schema migration altogether;
  * it exits 0 after LOSING migrations: a query that fails is written to its log as a WARNING and
    the run goes on. On a real 8 → 9.2 hop three schema changes of the 9.0.0 file were lost that
    way — MyISAM caps an index key at 1,000 bytes, a varchar(255) in utf8mb4 needs 1,020, and
    most tables were still MyISAM, inherited from the 1.6, because the first two hops never
    convert them. The version key read right; the schema did not;
  * the guard written against the second case had a bug of its own (`grep -c … || echo 0`
    printed "0\\n0", the integer test errored, and the script announced "no query lost" having
    checked nothing).

So, after every hop:

  hop      reads the tool's log — no "nothing to do" signature, no failed migration query — then
           the version FROM THE DATABASE, then the schema probes of hop-probes.tsv that apply to
           the target version, at least one of them from the target's own branch. A probe is a
           change the version's upgrade file makes, read back: the version key can be right while
           the schema is not.
  engines  lists the tables still on MyISAM. Run it after the hop to 8 and before the hop to 9:
           the conversion to InnoDB comes BETWEEN them, because once the hop to 9 has skipped a
           migration, converting afterwards repairs nothing — the tool does not replay it. A table
           that refuses the conversion stays only with a written decision.

Usage:
  hop_check.py hop     --log <file> --sql-cmd <cmd> --prefix <p> --expect <version>
                       [--probes <tsv>]
  hop_check.py engines --sql-cmd <cmd> --prefix <p> [--decisions <tsv>]

  --log        the upgrade tool's output for this hop, saved to a file
  --sql-cmd    the database client of the CLONE, reading a query on stdin and printing bare rows;
               split like a shell command line, never run through a shell
  --expect     the version this hop targets (9.2.0); a pre-release suffix (-beta.1) is ignored
  --probes     default: ../references/hop-probes.tsv
  --decisions  engines: TSV, one table per line: <table> <TAB> <decision, signed and dated>

STATUS values:
  bad-args           — missing argument, unreadable file, malformed probe line
  hop-refused        — the log says there was nothing to do: no migration ran
  queries-lost       — migration queries failed in the log (listed), though the tool went on
  no-version         — PS_VERSION_DB could not be read
  hop-did-not-apply  — the database is on another version than the hop targeted
  no-probe           — no probe of hop-probes.tsv comes from the target's branch
  probe-error        — a probe query failed
  schema-incomplete  — a probe answered something else than the change it looks for (listed)
  migrated           — hop: version and every applicable probe as expected, nothing lost
  myisam-left        — engines: MyISAM tables remain with no decision (listed)
  stale-decision     — engines: a decision names a table that is not MyISAM (any more)
  innodb             — engines: every table is InnoDB, or each one left has its decision

Exit code: 0 for migrated and innodb; 1 otherwise.
"""
import os
import re
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PROBES = os.path.join(HERE, "..", "references", "hop-probes.tsv")
# The tool's own wordings, read in its sources: autoupgrade 4.x (the hop out of 1.6) and 7.x (the
# hops to 8 and 9), in English and in French. Prove them against the release you pinned: run a hop
# you know is a no-op, and one you know loses a query, and watch each fire.
NOTHING_TO_DO = re.compile(
    r"latest compatible version|no updates are needed|already have the .* version|"
    r"no upgrade is possible|derni[eè]re version compatible|d[ée]j[aà] en possession de la version",
    re.I)
# A migration query that failed and was NOT one of the error codes the tool itself ignores
# (duplicate column, key already there…). 7.x: "The execution of the query failed: <n>, <msg>"
# then "Migration file: <f>, Query: <q>", and "Warning detected during update." at the end;
# the ignorable ones carry "can be safely ignored". 4.x: "SQL <file> <n> in <query>: <msg>" at
# error level, "[ERROR] PHP <file>", and "Warning detected during upgrade.".
LOST = re.compile(
    r"execution of the query failed|ex[ée]cution de la requ[eê]te a [ée]chou[ée]|"
    r"warning detected during (?:upgrade|update)|avertissement d[ée]tect[ée] lors de la mise|"
    r"^\s*SQL \S+\.sql \d+ in |\[ERROR\] PHP ", re.I)
IGNORABLE = re.compile(r"safely ignored|ignor[ée] en toute s[ée]curit[ée]", re.I)


class Stop(Exception):
    def __init__(self, status, lines):
        super().__init__(status)
        self.status, self.lines = status, lines


class BadArgs(Exception):
    pass


def version_tuple(text):
    core = re.sub(r"-.*$", "", text.strip())
    if not re.fullmatch(r"\d+(\.\d+)*", core):
        raise BadArgs("%r is not a version" % text)
    return tuple(int(x) for x in core.split("."))


def branch(v):
    """1.7.8.11 -> (1, 7, 8); 8.2.8 -> (8, 2); 9.2.0 -> (9, 2)."""
    return v[:3] if v[0] == 1 else v[:2]


def sql(sql_cmd, query, timeout=120):
    try:
        res = subprocess.run(shlex.split(sql_cmd), input=query.rstrip().rstrip(";") + ";\n",
                             capture_output=True, text=True, timeout=timeout)
    except Exception as exc:
        return False, str(exc)
    if res.returncode != 0:
        return False, ((res.stderr or "").strip().splitlines() or ["exit %d" % res.returncode])[-1]
    return True, "\n".join(l.rstrip() for l in res.stdout.strip().splitlines())


def matches(expected, value):
    if expected.startswith("~"):
        return re.fullmatch(expected[1:], value, re.S) is not None
    return value == expected


def read_probes(path):
    try:
        with open(path, encoding="utf-8") as fh:
            raw = fh.read().splitlines()
    except OSError as exc:
        raise BadArgs("%s is not readable (%s)" % (path, exc.strerror))
    probes = []
    for number, line in enumerate(raw, 1):
        if not line.strip() or line.startswith("#") or line.startswith("since\t"):
            continue
        cols = line.split("\t")
        if len(cols) != 5 or not all(c.strip() for c in cols):
            raise BadArgs("%s:%d: expected five non-empty tab-separated columns" % (path, number))
        since, until, name, query, expected = (c.strip() for c in cols)
        probes.append({"since": version_tuple(since),
                       "until": None if until == "-" else version_tuple(until),
                       "name": name, "sql": query, "expected": expected})
    return probes


def check_hop(log, sql_cmd, prefix, expect, probes):
    out = []
    try:
        with open(log, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError as exc:
        raise BadArgs("%s is not readable (%s)" % (log, exc.strerror))
    if not text.strip():
        raise BadArgs("%s is empty: no output of the tool to read" % log)
    m = NOTHING_TO_DO.search(text)
    if m:
        raise Stop("hop-refused", ["  LOG says: %s" % m.group(0)])
    lost = [l.strip() for l in text.splitlines() if LOST.search(l) and not IGNORABLE.search(l)]
    out.append("LOSS_LINES=%d" % len(lost))
    if lost:
        detail = re.findall(r"(?:Migration file|Fichier de migration) ?: [^,\n]*, "
                            r"(?:Query|Requ[eê]te) ?: [^\n]*", text)
        raise Stop("queries-lost", out + ["  LOST %s" % d[:200] for d in (detail or lost)])

    ok, got = sql(sql_cmd, "SELECT value FROM %sconfiguration WHERE name = 'PS_VERSION_DB'"
                  % prefix)
    if not ok or not got.strip():
        raise Stop("no-version", out + ["  PS_VERSION_DB: %s" % (got or "no row")])
    out.append("VERSION_DB=%s EXPECTED=%s" % (got, expect))
    want = version_tuple(expect)
    if version_tuple(got) != want:
        raise Stop("hop-did-not-apply", out)

    applicable = [p for p in probes
                  if p["since"] <= want and (p["until"] is None or want < p["until"])]
    if not any(branch(p["since"]) == branch(want) for p in applicable):
        raise Stop("no-probe", out + ["  no probe from branch %s in the probe list: add one from "
                                      "that release's upgrade file"
                                      % ".".join(map(str, branch(want)))])
    errors, wrong = [], []
    for p in applicable:
        ok, value = sql(sql_cmd, p["sql"].replace("{prefix}", prefix))
        if not ok:
            errors.append("%s (%s)" % (p["name"], value))
            continue
        good = matches(p["expected"], value)
        out.append("PROBE=%s SINCE=%s %s" % (p["name"].replace(" ", "_"),
                                            ".".join(map(str, p["since"])),
                                            "ok" if good else "MISSING"))
        if not good:
            wrong.append(p["name"])
    if errors:
        raise Stop("probe-error", out + ["  ERROR %s" % e for e in errors])
    if wrong:
        raise Stop("schema-incomplete", out + ["  MISSING %s" % w for w in wrong])
    return "migrated", out


def check_engines(sql_cmd, prefix, decisions_path):
    decisions = {}
    if decisions_path:
        try:
            with open(decisions_path, encoding="utf-8") as fh:
                for number, line in enumerate(fh, 1):
                    if not line.strip() or line.startswith("#"):
                        continue
                    cols = line.rstrip("\n").split("\t")
                    if len(cols) != 2 or not cols[0].strip() or not cols[1].strip():
                        raise BadArgs("%s:%d: expected <table> TAB <decision>"
                                      % (decisions_path, number))
                    decisions[cols[0].strip()] = cols[1].strip()
        except OSError as exc:
            raise BadArgs("%s is not readable (%s)" % (decisions_path, exc.strerror))
    like = prefix.replace("\\", "\\\\").replace("_", "\\_").replace("%", "\\%") + "%"
    ok, rows = sql(sql_cmd, "SELECT ENGINE, TABLE_NAME FROM information_schema.TABLES "
                            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_TYPE = 'BASE TABLE' "
                            "AND TABLE_NAME LIKE '%s' ORDER BY TABLE_NAME" % like)
    if not ok:
        raise Stop("probe-error", ["  ERROR %s" % rows])
    tables = [r.split("\t", 1) for r in rows.splitlines() if "\t" in r]
    if not tables:
        # An empty answer is a wrong prefix or database, never "everything converted".
        raise Stop("probe-error", ["  no table with prefix %s in this database" % prefix])
    myisam = [t for e, t in tables if e.lower() == "myisam"]
    out = ["TABLES=%d MYISAM=%d" % (len(tables), len(myisam))]
    undecided = [t for t in myisam if t not in decisions]
    stale = [t for t in decisions if t not in myisam]
    out.extend("  DECIDED %s — %s" % (t, decisions[t]) for t in myisam if t in decisions)
    if undecided:
        raise Stop("myisam-left", out + ["  MYISAM %s" % t for t in undecided])
    if stale:
        raise Stop("stale-decision", out + ["  STALE %s" % t for t in stale])
    return "innodb", out


def main(argv):
    reasons = {
        "hop-refused": "the tool said there was nothing to do: no migration ran",
        "queries-lost": "migration queries failed though the tool went on",
        "no-version": "PS_VERSION_DB could not be read",
        "hop-did-not-apply": "the database is not on the version this hop targeted",
        "no-probe": "no schema probe from the target's branch",
        "probe-error": "a query could not run",
        "schema-incomplete": "a change of the target version is missing from the schema",
        "migrated": "version and schema probes as expected, nothing lost in the log",
        "myisam-left": "MyISAM tables remain with no decision",
        "stale-decision": "a decision names a table that is not MyISAM",
        "innodb": "every table InnoDB, or left with a decision",
    }
    try:
        if not argv or argv[0] not in ("hop", "engines"):
            raise BadArgs("usage: hop_check.py hop|engines …")
        mode, rest, opts, i = argv[0], argv[1:], {}, 0
        allowed = {"hop": {"--log", "--sql-cmd", "--prefix", "--expect", "--probes"},
                   "engines": {"--sql-cmd", "--prefix", "--decisions"}}[mode]
        while i < len(rest):
            if rest[i] not in allowed or i + 1 >= len(rest):
                raise BadArgs("unexpected argument %s" % rest[i])
            opts[rest[i]] = rest[i + 1]
            i += 2
        need = ["--sql-cmd", "--prefix"] + (["--log", "--expect"] if mode == "hop" else [])
        missing = [o for o in need if not opts.get(o)]
        if missing:
            raise BadArgs("%s required" % ", ".join(missing))
        try:
            if mode == "hop":
                version_tuple(opts["--expect"])
                status, out = check_hop(opts["--log"], opts["--sql-cmd"], opts["--prefix"],
                                        opts["--expect"],
                                        read_probes(opts.get("--probes", DEFAULT_PROBES)))
            else:
                status, out = check_engines(opts["--sql-cmd"], opts["--prefix"],
                                            opts.get("--decisions"))
        except Stop as stop:
            status, out = stop.status, stop.lines
    except BadArgs as exc:
        print("STATUS: bad-args (%s)" % exc)
        return 1
    for line in out:
        print(line)
    print("STATUS: %s (%s)" % (status, reasons[status]))
    return 0 if status in ("migrated", "innodb") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
