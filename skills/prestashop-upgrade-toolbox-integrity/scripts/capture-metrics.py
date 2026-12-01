#!/usr/bin/env python3
"""Capture one side of a comparison: run a declared metric set and write a TSV capture.

Why capture, then compare separately: at a cutover the source is a dump, not a live database.
Capturing the source once — at the freeze, before anything is touched — gives an archivable
reference that the target can be compared against later, as many times as needed. It is also
the only way to compare a "before" and an "after" of the SAME database.

Each metric collapses to a SINGLE cell, so comparison is a string equality: a count, or an MD5
of a GROUP_CONCAT ordered by a TOTAL key. Two rules behind that:
  * order by a key that is total. A "natural" business key (a reference, a slug) is not
    necessarily unique, and a partial ORDER BY makes the hash depend on physical row order —
    so it stops being reproducible after a reload. Watch id_shop in particular: several core
    tables are keyed on it, and a hash that ignores it is not reproducible on a multistore
    install (see metrics/shop.tsv).
  * normalise by NAME, never by identifier: ids legitimately shift after a reload. Where an id
    matters (a record hanging off the wrong homonym), that needs its OWN metric — a hash
    normalised by name cannot see it.

🔴 An empty metric value ABORTS the capture. A failed query (missing table, container restarted
   mid-capture) used to record an empty value silently — and if the reference had been captured
   the same way, "" == "" compared as "equivalence proven" on two hollow captures. A partial
   capture is worse than no capture. On abort the client's own error output is shown, so you
   read its message instead of guessing: "column does not exist" and "the socket moved" are the
   same symptom here and have nothing to do with each other.

🔴 Every placeholder a metric file uses must be substituted here. An unresolved marker produces
   a syntactically-plausible query that fails, i.e. an "empty-metric" that looks like a data
   problem. A query in which any @MARKER@ remains is refused before it runs.

🔴 --diagnose exists because aborting on the FIRST empty metric is right at a cutover and wrong
   when you are setting up. A 33-metric declaration pointed at a version that cannot serve five
   of them takes SIX runs to reveal them one at a time, each re-executing every metric that
   already worked. --diagnose runs them all, reports each one with the client's own error, and
   writes NO capture — a diagnostic must never be mistakable for a usable reference.

🔴 A declaration can state its own SCOPE, and then the runner enforces it. Some sets only make
   sense on one side: config.tsv reads <prefix>shop.theme_name and <prefix>translation, neither
   of which exists before 1.7. Written only in the header, that scope is prose — and prose does
   not stop code: metrics that break on a 1.6 source were added to config.tsv by someone who had
   read the header. Worse, the symptom of a misuse ("Table … doesn't exist") reads as missing
   DATA rather than as the wrong SIDE. Declare it in the file instead:
       #!scope target-only | source-and-target | any
       #!min-version 1.7.0
   A file that declares a scope REQUIRES --side, because a check that cannot fire is not a check.

Usage: capture-metrics.py --metrics <file> --sql-cmd <command> --out <file>
                          [--side source|target] [--prefix <p>] [--schema <db>]
                          [--nl-table <t>] [--sample-mod <n>] [--shop <id>] [--root <dir>]
                          [--exclude-state-modules <m,m|none>] [--anon-domain <domain>]
                          [--label <text>] [--no-prelude]
       capture-metrics.py --metrics <file> --sql-cmd <command> --diagnose [same options]

  --metrics      TSV declaration file: <name><TAB><QUERY>. '#' comments and blank lines ignored.
  --sql-cmd      command that reads a query on stdin and prints raw rows (no headers). Supply
                 whatever exec form your stack needs; this script knows nothing about it. It is
                 split like a shell command line (quotes respected) but never run through a shell.
                 For metrics/files.tsv the interpreter is a SHELL inside the target, e.g.
                 'bash -s' — pass --no-prelude with it, the prelude is MySQL-specific.
  --out          capture file to write (TSV: <name><TAB><value>)
  --prefix       table prefix, default ps_                            -> @P@
  --schema       database name used by information_schema metrics     -> @SCHEMA@
  --nl-table     newsletter subscribers table. 1.6: <prefix>newsletter;
                 1.7+: <prefix>emailsubscription (the module renames it on install)
                                                                      -> @NLTABLE@
  --sample-mod   modulus of the deep per-order sample, default 100    -> @SAMPLE_MOD@
  --shop         id_shop for the metrics scoped to one shop, default 1 -> @SHOP@
  --root         shop document root, as the interpreter sees it       -> @ROOT@
  --exclude-state-modules  modules whose own order statuses are left out of the status metrics,
                 comma separated, or `none`. A payment module installed on the target creates
                 statuses the source never had; excluding them BY MODULE keeps a status added or
                 lost on the source side visible, which a tolerance would not.
                                                                      -> @STATE_MODULES@
  --anon-domain  the reserved domain customer e-mails are anonymised to on a working copy
                 (e.g. example.test): addresses on it are not real ones -> @ANON_DOMAIN@
  --side         which side of the comparison this database is. Required when the declaration
                 carries a #!scope directive; ignored otherwise.
  --diagnose     evaluate EVERY metric, report each one, write no capture. --out is not needed.
  --label        free text recorded in the capture header
  --no-prelude   do not send the MySQL session prelude (required for a shell interpreter)

STATUS values:
  bad-args         — missing argument, unreadable metric file, unwritable output
  no-metrics       — the metric file declares nothing: a capture of nothing is not a capture
  unresolved-marker— a query still contains an @MARKER@ this run cannot substitute
  wrong-side       — the declaration's #!scope forbids this --side (or --side is missing)
  empty-metric     — a query returned nothing (listed, with the client's error): capture aborted
  diagnose-failures— --diagnose: at least one metric could not be evaluated (all of them listed)
  diagnose-clean   — --diagnose: every metric produced a value. NO capture was written
  ok               — every metric captured
"""
import datetime
import os
import re
import shlex
import subprocess
import sys

# GROUP_CONCAT truncates at a low default (1024 bytes on MySQL 8) and the truncated concat
# produces a hash that is STABLE and WRONG — the worst possible failure for a reconciliation.
# Measured on a real 1.6 shop: the product concat ran to several hundred kilobytes, so the 1024
# default covered well under 1 % of the catalogue — and the truncated hash was identical across
# two consecutive runs, so two captures taken that way compare as "equivalent".
#
# 64 MB is a compromise, not a safe upper bound: group_concat_max_len above the server's
# max_allowed_packet turns a large concat into a client error, which surfaces here as
# "empty-metric". On the server this was measured against, max_allowed_packet is exactly
# 67108864 — equal, not greater. If a concat ever approaches it, the abort shows the client's
# error, so the real cause is legible instead of guessed.
PRELUDE = "SET SESSION group_concat_max_len=67108864;"
MARKER = re.compile(r"@[A-Z_]+@")
FLAGS = {"--diagnose", "--no-prelude"}
OPTIONS = {"--metrics", "--sql-cmd", "--out", "--prefix", "--schema", "--nl-table",
           "--sample-mod", "--shop", "--root", "--label", "--side", "--exclude-state-modules",
           "--anon-domain"}
MODULE = re.compile(r"[A-Za-z0-9_]+")
DOMAIN = re.compile(r"[A-Za-z0-9.-]+")


class Stop(Exception):
    def __init__(self, status, reason):
        super().__init__(status)
        self.status, self.reason = status, reason


def parse_args(argv):
    opts = {"--prefix": "ps_", "--schema": "prestashop", "--sample-mod": "100", "--shop": "1"}
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg in FLAGS:
            opts[arg] = True
            i += 1
        elif arg in OPTIONS:
            opts[arg] = argv[i + 1] if i + 1 < len(argv) else ""
            i += 2
        else:
            raise Stop("bad-args", "unknown option %s" % arg)
    return opts


def declarations(path):
    """(name, query) pairs of a TSV declaration; comments, directives and blank lines skipped."""
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\r\n").strip("\t")
            if not line or line.startswith("#"):
                continue
            name, _, query = line.partition("\t")
            yield name, query.strip("\t")


def directive(path, word, pattern):
    with open(path, encoding="utf-8") as fh:
        m = re.search(r"^#!\s*%s\s+(%s)" % (word, pattern), fh.read(), re.M)
    return m.group(1) if m else ""


def run_query(cmd, payload):
    """(stdout bytes, stderr bytes) of the client fed with payload; a missing client is stderr."""
    try:
        proc = subprocess.run(cmd, input=payload.encode("utf-8"), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE)
    except OSError as exc:
        return b"", str(exc).encode("utf-8")
    return proc.stdout, proc.stderr


def last_line(out):
    lines = out.split(b"\n")
    if lines and lines[-1] == b"":
        lines.pop()
    return lines[-1].rstrip(b"\n") if lines else b""


def show(raw):
    return raw.decode("utf-8", "replace")


def client_lines(out, err):
    return [l for l in show(err + out).splitlines() if l.strip()]


def main(argv):
    opts = parse_args(argv)
    metrics, sql_cmd, out = opts.get("--metrics", ""), opts.get("--sql-cmd", ""), opts.get("--out", "")
    diagnose, side = opts.get("--diagnose", False), opts.get("--side", "")
    if not metrics or not sql_cmd:
        raise Stop("bad-args", "--metrics and --sql-cmd are both required")
    if not diagnose and not out:
        raise Stop("bad-args", "--out is required unless --diagnose is given")
    if side not in ("", "source", "target"):
        raise Stop("bad-args", "--side takes 'source' or 'target', not '%s'" % side)
    if not os.access(metrics, os.R_OK) or not os.path.isfile(metrics):
        raise Stop("bad-args", "%s is not readable" % metrics)
    base = os.path.basename(metrics)

    # --- The declaration's own scope, enforced ---
    scope = directive(metrics, "scope", r"[a-z-]+")
    minver = directive(metrics, "min-version", r"[0-9.]+")
    if scope:
        print("DECLARED_SCOPE=%s%s" % (scope, " MIN_VERSION=%s" % minver if minver else ""))
    if scope and scope != "any":
        if not side:
            raise Stop("wrong-side", "%s declares '#!scope %s', so --side source|target is "
                       "required — a scope nobody checks is prose, and prose does not stop a "
                       "misuse" % (base, scope))
        if scope == "target-only" and side != "target":
            raise Stop("wrong-side", "%s is target-only%s — capturing it on the source produces "
                       "\"table doesn't exist\" errors that read like missing DATA instead of the "
                       "wrong SIDE" % (base, ", it reads tables that do not exist before %s"
                                       % minver if minver else ""))

    cmd = shlex.split(sql_cmd)
    prelude = "" if opts.get("--no-prelude") else PRELUDE
    # A marker is substituted ONLY when its option was given a value. Substituting an unset option
    # with the empty string would turn "FROM @NLTABLE@" into "FROM ", i.e. a broken query that
    # reads as missing data — which is precisely what the strict check below exists to prevent.
    values = {"@P@": opts.get("--prefix"), "@SCHEMA@": opts.get("--schema"),
              "@NLTABLE@": opts.get("--nl-table"), "@SAMPLE_MOD@": opts.get("--sample-mod"),
              "@SHOP@": opts.get("--shop"), "@ROOT@": opts.get("--root"),
              "@STATE_MODULES@": state_modules(opts.get("--exclude-state-modules")),
              "@ANON_DOMAIN@": anon_domain(opts.get("--anon-domain"))}

    names, queries = [], []
    for name, query in declarations(metrics):
        if not query:
            raise Stop("bad-args", "metric '%s' has no query" % name)
        for marker, value in values.items():
            if value:
                query = query.replace(marker, value)
        left = sorted(set(MARKER.findall(query)))
        if left:
            print("UNRESOLVED_MARKER=%s" % name)
            print("  %s " % " ".join(left))
            remove(out)
            raise Stop("unresolved-marker", "pass the matching option, e.g. --nl-table / --root / "
                       "--sample-mod — a marker left in place produces a query that fails and "
                       "reads as missing data")
        names.append(name)
        queries.append(query)

    print("METRICS_DECLARED=%d" % len(names))
    if not names:
        remove(out)
        raise Stop("no-metrics", "%s declares nothing — a capture of nothing is not a capture"
                   % metrics)

    if diagnose:
        # Evaluate everything, abort nothing, write nothing. The point is the full list in one pass.
        good = bad = 0
        for name, query in zip(names, queries):
            stdout, stderr = run_query(cmd, "%s %s;\n" % (prelude, query))
            value = last_line(stdout)
            if value:
                good += 1
                print("  ok    %-32s %s" % (name, show(value)[:46]))
            else:
                bad += 1
                said = client_lines(stdout, stderr)
                print("  FAIL  %-32s %s" % (name, said[0][:96] if said else ""))
        print("EVALUATED=%d OK=%d FAILED=%d" % (len(names), good, bad))
        print("NO_CAPTURE_WRITTEN=1")
        if bad:
            raise Stop("diagnose-failures", "%d of %d metric(s) could not be evaluated — listed "
                       "above with the client's own message; this run wrote NO capture"
                       % (bad, len(names)))
        return "diagnose-clean", ("every metric produced a value; this run wrote NO capture — "
                                  "re-run without --diagnose to capture")

    header = [("capture", datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")),
              ("label", opts.get("--label") or "(none)"), ("metrics", str(len(names))),
              ("prefix", opts.get("--prefix", "")), ("declaration", base),
              ("side", side or "(unspecified)")]
    try:
        fh = open(out, "wb")
    except OSError:
        raise Stop("bad-args", "%s is not writable" % out)
    with fh:
        for key, value in header:
            fh.write(("# %s\t%s\n" % (key, value)).encode("utf-8"))
        for name, query in zip(names, queries):
            stdout, stderr = run_query(cmd, "%s %s;\n" % (prelude, query))
            value = last_line(stdout)
            if not value:
                print("EMPTY_METRIC=%s" % name)
                print("  query: %s" % query[:140])
                print("  client says:")
                for line in client_lines(stdout, stderr)[:5]:
                    print("    %s" % line)
                fh.close()
                remove(out)
                raise Stop("empty-metric", "the query returned nothing — capture aborted and "
                           "removed, because two hollow captures compare as equivalent")
            fh.write(name.encode("utf-8") + b"\t" + value + b"\n")

    print("CAPTURED=%d" % len(names))
    print("OUT=%s" % out)
    return "ok", None


def state_modules(value):
    """SQL list for NOT IN (…). `none` excludes nothing: a sentinel no module name can match —
    an empty list is a syntax error and NULL would exclude every row."""
    if not value:
        return None
    if value == "none":
        return "'(none)'"
    names = [v.strip() for v in value.split(",") if v.strip()]
    bad = [n for n in names if not MODULE.fullmatch(n)]
    if bad or not names:
        raise Stop("bad-args", "--exclude-state-modules takes module names or 'none', not %s"
                   % ", ".join(bad or [value]))
    return ",".join("'%s'" % n for n in names)


def anon_domain(value):
    if not value:
        return None
    value = value.lstrip("@")
    if not DOMAIN.fullmatch(value):
        raise Stop("bad-args", "--anon-domain takes a domain such as example.test, not %s" % value)
    return value


def remove(path):
    if path and os.path.isfile(path):
        os.remove(path)


if __name__ == "__main__":
    try:
        status, reason = main(sys.argv[1:])
    except Stop as stop:
        print("STATUS: %s (%s)" % (stop.status, stop.reason))
        sys.exit(1)
    print("STATUS: %s%s" % (status, " (%s)" % reason if reason else ""))
    sys.exit(0)
