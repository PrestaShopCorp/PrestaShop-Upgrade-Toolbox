#!/usr/bin/env python3
"""Carry the configuration a staging shop gained during acceptance onto a freshly migrated
database — and prove, before the import, that nothing validated is about to be overwritten.

WHY THIS EXISTS
---------------
A full reload of the staging from replay scripts assumes that every piece of in-database state
the merchant validated can be rebuilt by a script. After weeks of
acceptance it cannot: modules installed from the back office, hook attachments, order states a
payment module created, permissions, a setting changed by hand, a translation. Rebuilding the
staging shop from the replay loses all of it; importing the staging database loses the orders taken
on the old shop since staging was built.

The third strategy: replay ONLY the database chain on a fresh dump of the frozen source, then carry
over, table by table, what staging changed since it was created — and nothing else. It needs three
fingerprints of every table:

  B  the database staging was created from (keep that exact dump, and its sha256);
  F  the fresh database the chain just produced;
  P  staging today.

and one rule, applied per table — or per configuration key, for the tables both sides write to:

  F = P               nothing to do
  F = B, P differs    only staging changed it: take staging
  P = B, F differs    DIVERGENCE: staging never touched it, yet the fresh database differs from
                      B. Either the source changed it since (keep fresh), or B itself carried a
                      local setting the chain does not reproduce (take staging). Only a human knows.
  otherwise           CONFLICT: changed on both sides.

🔴 The first version of this rule silently kept F whenever staging had not touched a table. The
database staging was created from had carried hand-made local settings the chain never replays —
the checkout mode, overrides disabled by the upgrade tool, a menu link, an API account's shop
binding, translations — and the merged result lost all of them. A divergence is therefore never
resolved by default: it stops the run until a resolution file decides it, with a reason.

And a resolution that matches no divergence also stops the run: it was written for another day's
staging, and applying it to something else is how a stale decision does damage.

Before the import, `final` compares the database about to be imported with staging. Every table
that still differs must be a DATA table (it comes from the source: that is the point), an excluded
one, or one a resolution kept fresh on purpose. Anything else is validated configuration about to
be overwritten.

Two more checks surround the carry-over:

  frozen  the staging is frozen from the rehearsal (J-2) to the day: its fingerprint taken at J-2
          and its fingerprint taken on the day must be identical. A change made in between would
          be missing from the day's plan — and the staging dump of the day is also the rollback
          base, so a restore of it is compared the same way (fingerprint of the dump, fingerprint
          of a dump of the restored database).
  ids     rows created on staging in a table that is carried (an order status, a carrier) got
          ids above the ones the creation base had; the source kept creating rows in the same
          table meanwhile, from the same ids. Carrying the staging rows then overwrites or
          duplicates real ones, silently. From each database export `<table> <TAB> <next id>`:
          a table where staging AND the fresh database both went past the creation base is a
          collision, to decide before the import. Only `carry` tables are checked: the
          configuration (`keyed`) is carried by key name, never with its row id.

          🔴 Export the next ids with the statistics cache off. MySQL 8 keeps
          information_schema.TABLES.AUTO_INCREMENT in a cache for 24 hours
          (information_schema_stats_expiry=86400): once a query has read it — and the chain's own
          checks read information_schema.TABLES — rows inserted afterwards do not move it. Measured
          on MySQL 8.0.46: staging and the source both created id 4, every export read 4, and the
          check said ids-clear. So:

            SET SESSION information_schema_stats_expiry = 0;
            SELECT TABLE_NAME, AUTO_INCREMENT FROM information_schema.TABLES
             WHERE TABLE_SCHEMA = DATABASE() AND AUTO_INCREMENT IS NOT NULL;

          MariaDB has no such variable: drop the SET line there.

This script reads fingerprints and decides; it never writes to a database. The carry-over itself
(copy the tables planned `take-staging`, apply the configuration keys) is your own script, run
after `plan` says `planned` and followed by `final`.

Fingerprints come from dumps, not from CHECKSUM TABLE: the three databases may come from
different engines and dump tools (one row per INSERT, or one INSERT per table), and a checksum
depends on the row format. `fingerprint` compares VALUES, tuple by tuple, after a tokenisation
common to both formats; the result is independent of row order.

For the configuration table, export one fingerprint per key from each database with your SQL
client — `<name>|<shop group>|<shop>` then a hash of the value and its per-language values — and
run `plan`/`final` on those files with `--scope all`: the same rule then applies key by key.

Usage:
  staging_delta.py fingerprint --dump <file[.gz]> --out <tsv>
  staging_delta.py classify <B.tsv> <P.tsv> --classes <tsv>
  staging_delta.py plan  <B.tsv> <F.tsv> <P.tsv> [--classes <tsv>] [--scope carry|all]
                         [--resolutions <tsv>] [--out <tsv>]
  staging_delta.py final <P.tsv> <final.tsv> [--classes <tsv>] [--resolutions <tsv>]
  staging_delta.py frozen <before.tsv> <after.tsv>
  staging_delta.py ids <B-ids.tsv> <F-ids.tsv> <P-ids.tsv> [--classes <tsv>]

  fingerprint files: <name> <TAB> … <TAB> <fingerprint>; everything after the name is compared.
  --classes      TSV, first match wins: <name glob> <TAB> <carry|data|exclude|keyed> <TAB> <reason>
                 carry   = configuration staging may have changed: subject to the three-way rule
                 data    = business data: always comes from the fresh database
                 exclude = staging-only content never to carry (test orders, logs, sessions)
                 keyed   = compared key by key in a run of its own (the configuration table)
  --scope        `carry` (default with --classes) or `all` (key files, no classes)
  --resolutions  TSV: <name> <TAB> <staging|fresh> <TAB> <reason>, one per divergence or conflict

STATUS values:
    bad-args          — missing argument, unreadable file, malformed line
    no-table          — fingerprint: the dump holds no table
    fingerprinted     — fingerprint: one line per table written
    unclassified      — classify: a table differs between B and staging and has no class (listed)
    classified        — classify: every differing table has a class
    unresolved        — plan: a divergence or conflict has no resolution (listed)
    stale-resolution  — plan: a resolution matches no divergence or conflict (listed)
    planned           — plan: every name has a decision (tables to take from staging listed)
    suspect           — final: a non-data table still differs from staging (listed)
    matches-staging   — final: the database differs from staging only where it should
    moved             — frozen: the two fingerprints differ (tables listed)
    frozen            — frozen: identical, table by table
    id-collision      — ids: staging and the fresh database both created rows past the creation
                        base in a carried table (listed with both ranges)
    ids-clear         — ids: no carried table where both sides created rows

Exit code: 0 for fingerprinted, classified, planned, matches-staging, frozen and ids-clear;
1 otherwise.
"""
import fnmatch
import gzip
import hashlib
import re
import sys

TOKEN = re.compile(r"'(?:[^'\\]|\\.)*'|[(),;]|[^,()';\s]+")
INSERT = re.compile(r"^INSERT (?:IGNORE )?INTO `([^`]+)`(?:\s*\([^)]*\))?\s*VALUES\s*")
CREATE = re.compile(r"^CREATE TABLE (?:IF NOT EXISTS )?`([^`]+)`")
MOD = 1 << 160
CLASSES = ("carry", "data", "exclude", "keyed")
LIST_CAP = 60


class BadArgs(Exception):
    pass


# ---------------------------------------------------------------------------- fingerprint
def dump_lines(path):
    try:
        with open(path, "rb") as probe:
            gz = probe.read(2) == b"\x1f\x8b"
        raw = gzip.open(path, "rb") if gz else open(path, "rb")
    except OSError as exc:
        raise BadArgs("%s is not readable (%s)" % (path, exc.strerror))
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    def gen():
        with raw:
            for line in raw:
                yield line.decode("utf-8", "surrogateescape")
    return digest.hexdigest(), gen()


def fingerprint(lines):
    """Return [(table, rows, fingerprint)] in dump order."""
    rows, total, order = {}, {}, []
    table, values, inside = None, None, False
    for line in lines:
        m = INSERT.match(line)
        if m:
            table = m.group(1)
            if table not in rows:
                rows[table], total[table] = 0, 0
                order.append(table)
            line = line[m.end():]
        elif table is None:
            c = CREATE.match(line)
            if c and c.group(1) not in rows:
                rows[c.group(1)], total[c.group(1)] = 0, 0
                order.append(c.group(1))
            continue
        for tok in TOKEN.findall(line):
            if tok == "(" and not inside:
                inside, values = True, []
            elif tok == ")" and inside:
                inside = False
                h = hashlib.sha1("\x1f".join(values).encode("utf-8", "surrogateescape")).digest()
                rows[table] += 1
                total[table] = (total[table] + int.from_bytes(h, "big")) % MOD
            elif tok == ";":
                table = None
            elif inside and tok != ",":
                if tok == "_binary":          # prefix some MySQL versions put before binary literals
                    continue
                if tok.startswith("'"):
                    tok = tok[1:-1].replace('\\"', '"')
                values.append(tok)
    return [(t, rows[t], "%040x" % total[t]) for t in order]


# ---------------------------------------------------------------------------- files
def read_tsv(path):
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as fh:
            return [l.rstrip("\n") for l in fh]
    except OSError as exc:
        raise BadArgs("%s is not readable (%s)" % (path, exc.strerror))


def read_prints(path):
    prints = {}
    for number, line in enumerate(read_tsv(path), 1):
        if not line.strip() or line.startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) < 2 or not cols[0]:
            raise BadArgs("%s:%d: expected <name> <TAB> <fingerprint…>" % (path, number))
        prints[cols[0]] = "\t".join(cols[1:])
    if not prints:
        raise BadArgs("%s holds no fingerprint" % path)
    return prints


def read_classes(path):
    classes = []
    for number, line in enumerate(read_tsv(path), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) < 3 or cols[1] not in CLASSES or not cols[0] or not cols[2].strip():
            raise BadArgs("%s:%d: expected <name glob> <TAB> <%s> <TAB> <reason>"
                          % (path, number, "|".join(CLASSES)))
        classes.append((cols[0], cols[1]))
    return classes


def class_of(name, classes):
    for glob, cls in classes:
        if fnmatch.fnmatchcase(name, glob):
            return cls
    return None


def read_resolutions(path):
    res = {}
    for number, line in enumerate(read_tsv(path), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) < 3 or cols[1] not in ("staging", "fresh") or not cols[2].strip():
            raise BadArgs("%s:%d: expected <name> <TAB> <staging|fresh> <TAB> <reason>"
                          % (path, number))
        res[cols[0]] = {"choice": cols[1], "line": number, "used": False}
    return res


def differing(a, b):
    return sorted(n for n in set(a) | set(b) if a.get(n) != b.get(n))


# ---------------------------------------------------------------------------- commands
def classify(base, staging, classes):
    names = differing(base, staging)
    out = ["DIFFERING=%d" % len(names)]
    counts, missing = {c: 0 for c in CLASSES}, []
    for n in names:
        cls = class_of(n, classes)
        if cls:
            counts[cls] += 1
        else:
            missing.append(n)
    out.append(" ".join("%s=%d" % (c.upper(), counts[c]) for c in CLASSES)
               + " UNCLASSIFIED=%d" % len(missing))
    if missing:
        out.extend("  UNCLASSIFIED %s" % n for n in missing[:LIST_CAP])
        return "unclassified", out
    return "classified", out


def plan(base, fresh, staging, classes, scope, resolutions):
    names = sorted(set(base) | set(fresh) | set(staging))
    if scope == "carry":
        names = [n for n in names if class_of(n, classes) == "carry"]
    decisions, unresolved = [], []
    for n in names:
        b, f, p = base.get(n), fresh.get(n), staging.get(n)
        if f == p:
            d = "same"
        elif f == b:
            d = "take-staging"
        else:
            kind = "divergence" if p == b else "conflict"
            r = resolutions.get(n)
            if r:
                r["used"] = True
                d = "take-staging" if r["choice"] == "staging" else "keep-fresh"
                d += " (resolved %s)" % kind
            else:
                d = kind
                unresolved.append("  UNRESOLVED %s %s" % (kind, n))
        decisions.append((n, d))
    stale = [(n, r) for n, r in resolutions.items() if not r["used"]]
    take = [n for n, d in decisions if d.startswith("take-staging")]
    out = ["NAMES=%d SAME=%d TAKE_STAGING=%d KEEP_FRESH=%d UNRESOLVED=%d"
           % (len(decisions), sum(1 for _, d in decisions if d == "same"), len(take),
              sum(1 for _, d in decisions if d.startswith("keep-fresh")), len(unresolved))]
    if unresolved:
        out.extend(unresolved[:LIST_CAP])
        return "unresolved", out, decisions
    if stale:
        out.extend("  STALE resolution line %d: %s" % (r["line"], n) for n, r in stale)
        return "stale-resolution", out, decisions
    out.extend("  take-staging %s" % n for n in take[:LIST_CAP])
    return "planned", out, decisions


def final(staging, final_prints, classes, resolutions):
    names = differing(staging, final_prints)
    expected, suspect = 0, []
    for n in names:
        cls = class_of(n, classes) if classes else None
        r = resolutions.get(n)
        if cls in ("data", "exclude", "keyed"):
            expected += 1
        elif r and r["choice"] == "fresh":
            r["used"] = True
            expected += 1
        else:
            suspect.append(n)
    out = ["DIFFERING=%d EXPECTED=%d SUSPECT=%d" % (len(names), expected, len(suspect))]
    if suspect:
        out.extend("  SUSPECT %s — differs from staging and is not data" % n
                   for n in suspect[:LIST_CAP])
        return "suspect", out
    return "matches-staging", out


# ---------------------------------------------------------------------------- CLI
def parse(rest, known):
    positional, opts = [], {}
    i = 0
    while i < len(rest):
        arg = rest[i]
        if arg in known:
            if i + 1 >= len(rest):
                raise BadArgs("%s needs a value" % arg)
            opts[arg] = rest[i + 1]
            i += 2
        elif arg.startswith("--"):
            raise BadArgs("unknown option %s" % arg)
        else:
            positional.append(arg)
            i += 1
    return positional, opts


REASONS = {
    "no-table": "the dump holds no table: wrong file, or truncated",
    "fingerprinted": "one fingerprint per table",
    "unclassified": "a table staging changed has no class — classify it before the cutover",
    "classified": "every differing table has a class",
    "unresolved": "a divergence or conflict needs a written resolution — never a default",
    "stale-resolution": "a resolution decides nothing — remove it or find where its name went",
    "planned": "every name has a decision",
    "suspect": "validated configuration is about to be overwritten — do not import",
    "matches-staging": "the database differs from staging only by its data",
    "moved": "the database changed between the two fingerprints",
    "frozen": "identical, table by table",
    "id-collision": "staging and the fresh database created rows from the same ids",
    "ids-clear": "no carried table where both sides created rows",
}


def frozen(before, after):
    names = differing(before, after)
    out = ["TABLES=%d CHANGED=%d" % (len(set(before) | set(after)), len(names))]
    if names:
        out.extend("  CHANGED %s" % n for n in names[:LIST_CAP])
        return "moved", out
    return "frozen", out


def read_ids(path):
    ids = {}
    for name, value in read_prints(path).items():
        value = value.split("\t")[0].strip()
        if value in ("", "NULL"):
            continue                       # a table with no auto-increment key
        if not value.isdigit():
            raise BadArgs("%s: %s: next id %r is not a number" % (path, name, value))
        ids[name] = int(value)
    return ids


def ids_check(base, fresh, staging, classes):
    out, hits = [], []
    names = sorted(set(base) & set(fresh) & set(staging))
    if classes:
        names = [n for n in names if class_of(n, classes) == "carry"]
    for n in names:
        b, f, p = base[n], fresh[n], staging[n]
        if p > b and f > b:
            hits.append("  COLLISION %s: staging created ids %d-%d, the source %d-%d"
                        % (n, b, p - 1, b, f - 1))
    out.append("TABLES=%d COLLISIONS=%d" % (len(names), len(hits)))
    if not names:
        raise BadArgs("no table common to the three files%s" % (" among the carried ones"
                                                                if classes else ""))
    if hits:
        return "id-collision", out + hits
    return "ids-clear", out


def main(argv):
    try:
        if not argv or argv[0] not in ("fingerprint", "classify", "plan", "final", "frozen",
                                       "ids"):
            raise BadArgs("usage: staging_delta.py fingerprint|classify|plan|final|frozen|ids …")
        mode, rest = argv[0], argv[1:]
        positional, opts = parse(rest, ("--dump", "--out", "--classes", "--scope",
                                        "--resolutions"))
        classes = read_classes(opts["--classes"]) if "--classes" in opts else []
        resolutions = read_resolutions(opts["--resolutions"]) if "--resolutions" in opts else {}
        report, extra = [], None
        if mode == "fingerprint":
            if "--dump" not in opts or "--out" not in opts:
                raise BadArgs("fingerprint needs --dump and --out")
            sha, lines = dump_lines(opts["--dump"])
            result = fingerprint(lines)
            report.append("DUMP_SHA256=%s" % sha)
            report.append("TABLES=%d" % len(result))
            if not result:
                status = "no-table"
            else:
                with open(opts["--out"], "w", encoding="utf-8", errors="surrogateescape") as fh:
                    fh.write("".join("%s\t%d\t%s\n" % r for r in result))
                report.append("OUT=%s" % opts["--out"])
                status = "fingerprinted"
        elif mode == "classify":
            if len(positional) != 2 or not classes:
                raise BadArgs("classify needs <B.tsv> <P.tsv> --classes <tsv>")
            status, report = classify(read_prints(positional[0]), read_prints(positional[1]),
                                      classes)
        elif mode == "plan":
            if len(positional) != 3:
                raise BadArgs("plan needs <B.tsv> <F.tsv> <P.tsv>")
            scope = opts.get("--scope", "carry" if classes else "all")
            if scope not in ("carry", "all"):
                raise BadArgs("--scope is carry or all")
            if scope == "carry" and not classes:
                raise BadArgs("--scope carry needs --classes")
            status, report, extra = plan(*(read_prints(p) for p in positional), classes, scope,
                                         resolutions)
        elif mode == "frozen":
            if len(positional) != 2:
                raise BadArgs("frozen needs <before.tsv> <after.tsv>")
            status, report = frozen(read_prints(positional[0]), read_prints(positional[1]))
        elif mode == "ids":
            if len(positional) != 3:
                raise BadArgs("ids needs <B-ids.tsv> <F-ids.tsv> <P-ids.tsv>")
            status, report = ids_check(*(read_ids(p) for p in positional), classes)
        else:
            if len(positional) != 2:
                raise BadArgs("final needs <P.tsv> <final.tsv>")
            status, report = final(read_prints(positional[0]), read_prints(positional[1]),
                                   classes, resolutions)
    except BadArgs as exc:
        print("STATUS: bad-args (%s)" % exc)
        return 1
    if extra is not None and "--out" in opts:
        with open(opts["--out"], "w", encoding="utf-8") as fh:
            fh.write("".join("%s\t%s\n" % d for d in extra))
        report.append("PLAN=%s" % opts["--out"])
    for line in report:
        print(line)
    print("STATUS: %s (%s)" % (status, REASONS[status]))
    return 0 if status in ("fingerprinted", "classified", "planned", "matches-staging", "frozen",
                           "ids-clear") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
