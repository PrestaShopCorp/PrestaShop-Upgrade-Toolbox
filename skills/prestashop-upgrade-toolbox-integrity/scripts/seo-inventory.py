#!/usr/bin/env python3
"""Build a URL inventory, and compare two of them. The plainest form of the SEO control:

  1. build the inventory BEFORE  (from the reference shop)
  2. build the inventory AFTER   (from the rebuilt shop, by the SAME rule)
  3. compare the two sets — every URL present before and absent after needs a 301 or an answer

Two sources, because the honest reference is not always the same artifact:
  --from-db       derive the URLs with SQL, from the shop's own data. Use the SAME queries on
                  both sides so the two inventories are comparable by construction.
  --from-sitemap  read a sitemap XML (a file, or several). Use this when the reference is an
                  archived sitemap rather than a live database.

🔴 A stale sitemap is not a reference. If the shop's sitemap was generated long ago — a cron
   that stopped, an export that was never re-run — it under-reports the live catalogue, and an
   inventory derived from it will "prove" that nothing was lost while whole sections are
   missing from both sides. Check when it was produced before trusting it, and prefer the
   database when you can query both sides.

Also worth knowing before reading a comparison:
  * paths whose only difference is character encoding or accent form are the same URL to a
    human and different strings here — normalise or triage them explicitly;
  * a page can answer 200 and still say "not found". A URL inventory cannot see that at all —
    it is smoke.py that carries the soft-404 assertions (a must-not-contain needle and a floor
    on the VISIBLE TEXT, never on the whole page). Run it on this inventory's paths;
  * routes exposed by a module or by server rewrite rules belong in the inventory even when no
    sitemap ever listed them. A link present on every page has been crawled.

🔴 A SINGLE FAMILY returning zero URLs is a coverage failure, not a detail. A query that broke
   (a table renamed between versions, a prefix typo) returns nothing on BOTH sides, so the
   comparison reports "equivalent" while a whole section of the site went unmeasured. Each set
   is therefore required to produce at least one URL — the same rule smoke.py applies to a
   derived route family. --allow-empty-set opts out, per run, loudly, and you should have a
   reason (a shop with no CMS page, say).

A sitemap <loc> keeps its path only, so two hosts stay comparable; a bare host becomes "/".

Usage:
  seo-inventory.py build --out <file> --from-db --sql-cmd <cmd> --queries <file> [--prefix <p>]
                         [--allow-empty-set]
  seo-inventory.py build --out <file> --from-sitemap <file> [--from-sitemap <file> …]
  seo-inventory.py compare <before> <after> [--expected <file>]

  --expected  the URLs whose loss was decided before the day (a 301 to a better page, a page
              dropped on purpose), one per line as the inventories write them, '#' comments
              ignored. A lost URL the list names passes; one it does not name fails; and a listed
              URL that is NOT lost fails too — the list was written for another state of the
              shop, and a stale list is how a decided loss covers an undecided one.

STATUS values:
  bad-args     — missing argument or unreadable file
  empty-set    — one declared set produced no URL: that family went unmeasured
  empty        — the build produced no URL at all: an empty inventory is not an inventory
  ok           — build succeeded (prints COUNT and FINGERPRINT)
  lost-urls    — compare: URLs present before and absent after, not in --expected (listed)
  stale-expected — compare: a URL of --expected is not lost (listed)
  equivalent   — compare: nothing lost but the expected losses (additions are listed but do not
                 fail)
"""
import hashlib
import os
import re
import shlex
import subprocess
import sys

LOC = re.compile(rb"<loc>([^<\n]+)</loc>")
HOST = re.compile(rb"^[a-zA-Z]+://[^/]+")


class Stop(Exception):
    def __init__(self, status, reason):
        super().__init__(status)
        self.status, self.reason = status, reason


def readable(path):
    return os.path.isfile(path) and os.access(path, os.R_OK)


def fingerprint(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()[:16]


def lines_of(path):
    with open(path, "rb") as fh:
        return [line for line in fh.read().split(b"\n") if line]


def show(raw):
    return raw.decode("utf-8", "replace")


def declarations(path):
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\r\n").strip("\t")
            if not line or line.startswith("#"):
                continue
            name, _, query = line.partition("\t")
            yield name, query.strip("\t")


def run_query(cmd, payload):
    try:
        proc = subprocess.run(cmd, input=payload.encode("utf-8"), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE)
    except OSError as exc:
        return b"", str(exc).encode("utf-8")
    return proc.stdout, proc.stderr


def build(argv):
    out = sql_cmd = queries = ""
    prefix, from_db, allow_empty, sitemaps, i = "ps_", False, False, [], 0
    while i < len(argv):
        arg = argv[i]
        value = argv[i + 1] if i + 1 < len(argv) else ""
        if arg == "--allow-empty-set":
            allow_empty = True
        elif arg == "--from-db":
            from_db = True
        elif arg in ("--out", "--sql-cmd", "--queries", "--prefix", "--from-sitemap"):
            if arg == "--out":
                out = value
            elif arg == "--sql-cmd":
                sql_cmd = value
            elif arg == "--queries":
                queries = value
            elif arg == "--prefix":
                prefix = value
            else:
                sitemaps.append(value)
            i += 1
        else:
            raise Stop("bad-args", "unknown option %s" % arg)
        i += 1
    if not out:
        raise Stop("bad-args", "--out is required")
    if from_db:
        if not sql_cmd or not queries:
            raise Stop("bad-args", "--from-db needs --sql-cmd and --queries")
        if not readable(queries):
            raise Stop("bad-args", "%s is not readable" % queries)
    elif not sitemaps:
        raise Stop("bad-args", "give --from-db or at least one --from-sitemap")

    urls, empty_sets = set(), []
    if from_db:
        cmd = shlex.split(sql_cmd)
        for name, query in declarations(queries):
            if not query:
                raise Stop("bad-args", "query '%s' is empty" % name)
            stdout, stderr = run_query(cmd, "%s;\n" % query.replace("@P@", prefix))
            rows = [row for row in stdout.split(b"\n") if row]
            print("SET=%s URLS=%d" % (name, len(rows)))
            if rows:
                urls.update(rows)
            else:
                empty_sets.append(name)
                print("  client says:")
                for line in [l for l in show(stderr + stdout).splitlines() if l.strip()][:3]:
                    print("    %s" % line)
    else:
        for sitemap in sitemaps:
            if not readable(sitemap):
                raise Stop("bad-args", "%s is not readable" % sitemap)
            with open(sitemap, "rb") as fh:
                # <loc> extraction, path only so two hosts stay comparable.
                rows = [HOST.sub(b"", loc.strip()) or b"/" for loc in LOC.findall(fh.read())]
            print("SET=%s URLS=%d" % (os.path.basename(sitemap), len(rows)))
            if rows:
                urls.update(rows)
            else:
                empty_sets.append(os.path.basename(sitemap))

    # 🔴 Per-family coverage, before the total. A broken query returns nothing on both sides and
    # the comparison then reports "equivalent" for a section nobody measured.
    if empty_sets and not allow_empty:
        if os.path.isfile(out):
            os.remove(out)
        print("EMPTY_SETS= %s" % " ".join(empty_sets))
        raise Stop("empty-set", "a declared set produced no URL, so that family went unmeasured — "
                   "fix the query, or pass --allow-empty-set if the shop genuinely has none")
    if empty_sets:
        print("EMPTY_SETS_ALLOWED= %s" % " ".join(empty_sets))

    # Sorted and de-duplicated: an inventory must be reproducible, so it cannot depend on the
    # order rows happened to come back in.
    print("COUNT=%d" % len(urls))
    if not urls:
        if os.path.isfile(out):
            os.remove(out)
        raise Stop("empty", "no URL produced — an empty inventory is not an inventory, and it "
                   "would compare as equivalent to another empty one")
    try:
        with open(out, "wb") as fh:
            fh.write(b"".join(url + b"\n" for url in sorted(urls)))
    except OSError:
        raise Stop("bad-args", "%s is not writable" % out)
    print("FINGERPRINT=%s" % fingerprint(out))
    print("OUT=%s" % out)
    return "ok"


def compare(argv):
    expected_path = None
    if "--expected" in argv:
        i = argv.index("--expected")
        if i + 1 >= len(argv):
            raise Stop("bad-args", "--expected needs a file")
        expected_path = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    if len(argv) != 2:
        raise Stop("bad-args", "usage: seo-inventory.py compare <before> <after> [--expected <file>]")
    before, after = argv
    for path in argv + ([expected_path] if expected_path else []):
        if not readable(path):
            raise Stop("bad-args", "%s is not readable" % path)
    expected = set()
    if expected_path:
        expected = {l.strip() for l in lines_of(expected_path)
                    if l.strip() and not l.lstrip().startswith(b"#")}
    b, a = lines_of(before), lines_of(after)
    print("BEFORE=%s COUNT=%d FINGERPRINT=%s" % (before, len(b), fingerprint(before)))
    print("AFTER=%s COUNT=%d FINGERPRINT=%s" % (after, len(a), fingerprint(after)))
    if not b or not a:
        raise Stop("empty", "one inventory is empty — nothing could be compared")
    lost_all, added = sorted(set(b) - set(a)), sorted(set(a) - set(b))
    lost = [u for u in lost_all if u not in expected]
    stale = sorted(expected - set(lost_all))
    print("LOST=%d EXPECTED_LOSSES=%d ADDED=%d" % (len(lost), len(lost_all) - len(lost), len(added)))
    for url in added[:20]:
        print("  added: %s" % show(url))
    if len(added) > 20:
        print("  … and %d more added" % (len(added) - 20))
    if lost:
        for url in lost[:40]:
            print("  LOST:  %s" % show(url))
        if len(lost) > 40:
            print("  … and %d more lost" % (len(lost) - 40))
        raise Stop("lost-urls", "%d URL(s) present before and absent after — each one needs a 301 "
                   "or an answer, or an explicit decision" % len(lost))
    if stale:
        for url in stale[:40]:
            print("  STALE: %s" % show(url))
        raise Stop("stale-expected", "%d URL(s) of the expected losses are not lost — the list "
                   "was written for another state of the shop" % len(stale))
    return "equivalent"


def main(argv):
    mode = argv[0] if argv else ""
    if mode == "build":
        return build(argv[1:])
    if mode == "compare":
        return compare(argv[1:])
    raise Stop("bad-args", "usage: seo-inventory.py build … | seo-inventory.py compare <before> "
               "<after>")


if __name__ == "__main__":
    try:
        status = main(sys.argv[1:])
    except Stop as stop:
        print("STATUS: %s (%s)" % (stop.status, stop.reason))
        sys.exit(1)
    print("STATUS: %s" % status)
    sys.exit(0)
