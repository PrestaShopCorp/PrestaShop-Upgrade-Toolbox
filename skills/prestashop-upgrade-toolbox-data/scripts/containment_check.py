#!/usr/bin/env python3
"""Prove the state of every containment guardrail — contained on a working copy, live after the
cutover — from a registry that pairs each cut with the way it is switched back on.

WHY THIS EXISTS
---------------
Containment is written as a list of things to switch OFF. Nothing forces anyone to write how each
of them comes back ON, and the cutover is the worst moment to improvise it. Three failures follow,
and a migration can collect all three:

  * a guardrail cut on the working copy is never restored — the analytics tag stays off in
    production, the newsletter sign-up keeps simulating, the feed never restarts;
  * a guardrail cuts NOTHING: the statement targets a module table or a configuration key that
    does not exist on the target, touches zero rows, exits 0, and everyone believes the copy is
    isolated;
  * a channel was simply forgotten — usually payment, because it is not thought of as "outbound";
    or the upgrade tool itself, which sends the module list to the vendor's API and uninstalls
    what the answer calls incompatible.

So each guardrail is a registry line: a PROBE that reads its real state (a SQL query or a shell
command), the value it must return when contained, the value it must return when live, and the step
that restores it. The registry is linted before anything runs: every mandatory channel must be
covered (or declared not applicable, with the reason), every line must name its restore step, and
a probe whose contained and live values are equal is refused — it cannot tell the two states apart,
so it can never fail. A probe that returns NOTHING is a failure, not an unknown: it is the
"zero rows" case, the cut that aimed at something that is not there.

The script never writes: it reads states. Cutting and restoring stay the job of your own scripts,
whose names the registry carries. And it never prints a probed value — configuration values hold
API keys — only whether it matched, with a short hash so two runs can be compared.

Usage:
  containment_check.py lint   --registry <tsv> [--require <channel>[,<channel>…]]
  containment_check.py verify --registry <tsv> --state contained|live
                              [--sql-cmd <cmd>] [--prefix <p>] [--require …]

  --registry  TSV, one guardrail per line, '#' comments and blank lines ignored:
              <channel> <TAB> <sql|cmd|none> <TAB> <probe> <TAB> <contained value>
              <TAB> <live value> <TAB> <restore step>
              * channel: `family:detail` — `payment:card`, `mail:transactional`; the family is what
                --require checks;
              * values: exact text, or `~regex` matched against the whole output;
              * kind `none`: a channel that does not exist on this shop, or stays off in production
                on purpose; probe and values empty, restore step `n/a: <reason>`.
              Probes may use @P@ for the table prefix.
  --require   mandatory channel families (default: mail,payment,analytics,sync,newsletter,feeds,
              webservice,scheduled-jobs,vendor,privacy). `vendor` is the vendor's update and module
              marketplace APIs, which the upgrade tool calls with the shop's module list: the hop
              containers must not reach them. `privacy` is the customer e-mail addresses,
              anonymised on a working copy: the second layer behind the mail cut, which a replay
              can switch back on.
  --sql-cmd   the database client, receiving the query on stdin and printing bare values
              (e.g. "mysql -N -B -u … shop"); required when the registry has sql probes

STATUS values:
    bad-args           — missing argument, unreadable registry, malformed line
    uncovered-channel  — a mandatory channel family has no line (listed)
    incomplete         — a line misses its probe, values or restore step, or its two values are equal
    well-formed        — lint: the registry is complete
    probe-error        — verify: a probe failed to run (client error, non-zero exit)
    empty-probe        — verify: a probe returned nothing — the guardrail aims at something absent
    mismatch           — verify: a channel is not in the expected state, or its value matches both
                         states (listed)
    as-declared        — verify: every channel is in the expected state

Exit code: 0 for well-formed and as-declared, 1 otherwise.
"""
import hashlib
import re
import shlex
import subprocess
import sys

DEFAULT_REQUIRE = ("mail", "payment", "analytics", "sync", "newsletter", "feeds", "webservice",
                   "scheduled-jobs", "vendor", "privacy")
KINDS = ("sql", "cmd", "none")


class BadArgs(Exception):
    pass


def read_registry(path):
    try:
        with open(path, encoding="utf-8") as fh:
            raw = fh.read().splitlines()
    except OSError as exc:
        raise BadArgs("%s is not readable (%s)" % (path, exc.strerror))
    lines = []
    for number, line in enumerate(raw, 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) != 6:
            raise BadArgs("%s:%d: expected six tab-separated columns, got %d"
                          % (path, number, len(cols)))
        channel, kind, probe, contained, live, restore = (c.strip() for c in cols)
        if kind not in KINDS:
            raise BadArgs("%s:%d: kind must be one of %s" % (path, number, "|".join(KINDS)))
        lines.append({"line": number, "channel": channel, "kind": kind, "probe": probe,
                      "contained": contained, "live": live, "restore": restore})
    if not lines:
        raise BadArgs("%s declares no guardrail" % path)
    return lines


def lint(registry, require):
    out = []
    families = {g["channel"].split(":")[0] for g in registry}
    uncovered = [r for r in require if r not in families]
    out.append("GUARDRAILS=%d FAMILIES=%s" % (len(registry), ",".join(sorted(families))))
    if uncovered:
        out.append("UNCOVERED=%s" % ",".join(uncovered))
        return "uncovered-channel", out
    problems = []
    for g in registry:
        where = "line %d (%s)" % (g["line"], g["channel"] or "?")
        if not g["channel"]:
            problems.append("%s: no channel name" % where)
        if g["kind"] == "none":
            if not re.match(r"^n/a:\s*\S", g["restore"]):
                problems.append("%s: kind none needs a restore step `n/a: <reason>`" % where)
            continue
        if not g["probe"]:
            problems.append("%s: no probe" % where)
        if not g["contained"] or not g["live"]:
            problems.append("%s: both the contained and the live value are required" % where)
        elif g["contained"] == g["live"]:
            problems.append("%s: contained and live values are equal — this probe can never fail"
                            % where)
        if not g["restore"] or g["restore"].lower().startswith("n/a"):
            problems.append("%s: no restore step — how does it come back on at the cutover?"
                            % where)
        for value in (g["contained"], g["live"]):
            if value.startswith("~"):
                try:
                    re.compile(value[1:])
                except re.error as exc:
                    problems.append("%s: invalid regex %s (%s)" % (where, value, exc))
    if problems:
        out.extend("  INCOMPLETE %s" % p for p in problems)
        return "incomplete", out
    return "well-formed", out


def matches(expected, actual):
    if expected.startswith("~"):
        return re.fullmatch(expected[1:], actual, re.S) is not None
    return actual == expected


def run_probe(g, sql_cmd, prefix, timeout=60):
    """Return (ok, output). ok is False when the probe could not run."""
    probe = g["probe"].replace("@P@", prefix)
    try:
        if g["kind"] == "sql":
            res = subprocess.run(shlex.split(sql_cmd), input=probe.rstrip().rstrip(";") + ";\n",
                                 capture_output=True, text=True, timeout=timeout)
        else:
            res = subprocess.run(["bash", "-c", probe], capture_output=True, text=True,
                                 timeout=timeout)
    except Exception as exc:
        return False, str(exc)
    if res.returncode != 0:
        return False, (res.stderr or "").strip().splitlines()[-1:] or ["exit %d" % res.returncode]
    return True, "\n".join(l.rstrip() for l in res.stdout.strip().splitlines())


def verify(registry, state, sql_cmd, prefix):
    out = []
    errors, empty, mismatch = [], [], []
    for g in registry:
        if g["kind"] == "none":
            out.append("CHANNEL=%s STATE=n/a" % g["channel"])
            continue
        ok, value = run_probe(g, sql_cmd, prefix)
        if not ok:
            errors.append(g["channel"])
            out.append("CHANNEL=%s STATE=PROBE-ERROR" % g["channel"])
            continue
        if value == "":
            empty.append(g["channel"])
            out.append("CHANNEL=%s STATE=EMPTY (the probe read nothing)" % g["channel"])
            continue
        digest = hashlib.sha256(value.encode()).hexdigest()[:8]
        other = "live" if state == "contained" else "contained"
        if matches(g[state], value) and matches(g[other], value):
            # A value matching both states proves neither: `~.*` would pass anything.
            mismatch.append(g["channel"])
            out.append("CHANNEL=%s STATE=MISMATCH expected=%s found=both-states (ambiguous "
                       "values) value_sha=%s" % (g["channel"], state, digest))
        elif matches(g[state], value):
            out.append("CHANNEL=%s STATE=%s value_sha=%s" % (g["channel"], state, digest))
        else:
            mismatch.append(g["channel"])
            seen = other if matches(g[other], value) else "neither state"
            out.append("CHANNEL=%s STATE=MISMATCH expected=%s found=%s value_sha=%s"
                       % (g["channel"], state, seen, digest))
    out.append("CHECKED=%d PROBE_ERRORS=%d EMPTY=%d MISMATCH=%d"
               % (sum(1 for g in registry if g["kind"] != "none"), len(errors), len(empty),
                  len(mismatch)))
    if errors:
        return "probe-error", out
    if empty:
        return "empty-probe", out
    if mismatch:
        return "mismatch", out
    return "as-declared", out


def main(argv):
    try:
        if not argv or argv[0] not in ("lint", "verify"):
            raise BadArgs("usage: containment_check.py lint|verify --registry <tsv> …")
        mode = argv[0]
        opts = {"--prefix": "ps_"}
        rest = argv[1:]
        i = 0
        while i < len(rest):
            if i + 1 >= len(rest) or rest[i] not in ("--registry", "--state", "--sql-cmd",
                                                     "--prefix", "--require"):
                raise BadArgs("unexpected argument %s" % rest[i])
            opts[rest[i]] = rest[i + 1]
            i += 2
        if "--registry" not in opts:
            raise BadArgs("--registry is required")
        require = tuple(r for r in opts.get("--require", ",".join(DEFAULT_REQUIRE)).split(",")
                        if r)
        if not require:
            raise BadArgs("--require cannot be empty")
        registry = read_registry(opts["--registry"])
        if mode == "verify":
            if opts.get("--state") not in ("contained", "live"):
                raise BadArgs("--state contained|live is required")
            if any(g["kind"] == "sql" for g in registry) and not opts.get("--sql-cmd"):
                raise BadArgs("the registry has sql probes: --sql-cmd is required")
    except BadArgs as exc:
        print("STATUS: bad-args (%s)" % exc)
        return 1
    status, report = lint(registry, require)
    if mode == "verify" and status == "well-formed":
        report.append("-- registry well-formed, probing state: %s" % opts["--state"])
        status, more = verify(registry, opts["--state"], opts.get("--sql-cmd", ""),
                              opts["--prefix"])
        report += more
    for line in report:
        print(line)
    reasons = {
        "uncovered-channel": "a mandatory channel has no guardrail — payment is the usual one",
        "incomplete": "a guardrail cannot be verified or restored as written",
        "well-formed": "every channel has a probe, two distinct states and a restore step",
        "probe-error": "a probe could not run",
        "empty-probe": "a probe read nothing: the guardrail targets something absent",
        "mismatch": "a channel is not in the expected state",
        "as-declared": "every channel is in the expected state",
    }
    print("STATUS: %s (%s)" % (status, reasons[status]))
    return 0 if status in ("well-formed", "as-declared") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
