#!/usr/bin/env python3
"""HTTP smoke test of a migrated or rebuilt storefront — the go/no-go control on routes.

Two kinds of route, both needed:
  * DECLARED routes (--routes): fixed paths with an expected status and, optionally, a string
    the body must contain, a string it must NOT contain, and a minimum amount of visible text.
    This is where the shop's own business-critical routes go — the ones that only exist because
    of a module or a historic URL format.
  * DERIVED routes (--derived + --sql-cmd): paths produced by SQL against the shop's own
    database, so the set stays valid after ANY reload and exercises real catalogue URLs. A
    frozen list of URLs rots; a derived one does not.

🔴 Four defects this script exists to avoid, all found in a smoke test that was believed to
   work:
  * it counted matching LINES instead of occurrences, so a "must not contain" assertion passed
    on a page that contained the string many times on one line;
  * it compared case-sensitively against markup that was not;
  * it stayed GREEN when the HTTP client itself failed — so every "expected 0 occurrences"
    assertion passed against an unreachable site;
  * it had no way to express "must NOT contain" at all, which is how a SOFT 404 gets through:
    a page that answers 200 and displays "page not found". Status codes cannot see that.
  Here the transport is asserted FIRST, the body only after, matching is case-insensitive and
  counts occurrences, and a run that tested nothing fails.

🔴 Text is compared after HTML entities are decoded, in the body and in the needle. A page can
   serve its accented text as entities (`Pr&eacute;nom`, `&#233;`) — a module that rewrites the
   page through DOMDocument does — and on the raw body a must-contain needle in plain text fails
   for nothing, while a must-not-contain needle can never be found: the soft-404 guard stays
   announced and sees nothing.

🔴 SOFT 404s. A URL inventory and a status code both call a soft 404 healthy. Two assertions
   catch it, and both are per-route because only you know what the page should say:
     * must-not-contain — the shop's own not-found wording, in every selling language;
     * min-text-bytes — the size of the VISIBLE TEXT, never of the whole page. A PrestaShop
       page is mostly <head>, <script> and <style>; measuring the raw body would make an empty
       page look full. TEXT_BYTES is printed for every route so you can calibrate the floor
       from a real run instead of guessing, and the run says SOFT404_GUARD=off when not a
       single route declared either assertion.

The default transport is curl, which does not follow redirects, so a 301 is seen as a 301; and
which a CDN in front of the shop treats as an ordinary client.

Usage: smoke.py --base <url> [--routes <file>] [--derived <file> --sql-cmd <cmd>]
                [--prefix <p>] [--http-cmd <cmd>] [--min-text-bytes <n>]

  --routes    TSV, tab-separated, trailing columns optional:
              <path> <expected codes, comma separated> <must contain> <must NOT contain> <min text bytes>
              "must NOT contain" may list several needles separated by "|".
  --derived   TSV: <name><TAB><SQL returning one path per row>   (each must answer 200)
  --http-cmd  command receiving a URL and printing the status code on the first line, then the
              body. Defaults to curl. Injectable so this control is testable without a server.
  --min-text-bytes  default floor applied to every route expected to answer 200 whose own
              column is empty. Off (0) unless you set it.
  Commands are split like a shell command line (quotes respected), never run through a shell.

STATUS values:
  bad-args    — missing argument, unreadable file, a text floor that is not a number
  no-coverage — not a single route was tested
  failures    — at least one route failed (listed)
  ok          — every route passed
"""
import html
import os
import re
import shlex
import subprocess
import sys
import tempfile

HEAD = (re.compile(rb"<head[ >]"), re.compile(rb"</head>"))
SCRIPT = (re.compile(rb"<script[ >]"), re.compile(rb"</script>"))
STYLE = (re.compile(rb"<style[ >]"), re.compile(rb"</style>"))
TAG = re.compile(rb"<[^>]*>")
OPTIONS = {"--base", "--routes", "--derived", "--sql-cmd", "--prefix", "--http-cmd",
           "--min-text-bytes"}


class Stop(Exception):
    def __init__(self, status, reason):
        super().__init__(status)
        self.status, self.reason = status, reason


def text_bytes(body):
    """Visible text, in bytes.

    <head>, <script> and <style> are removed BEFORE the tags, because they are most of a
    PrestaShop page: measuring the raw body would make an empty page look full. The body is
    lowercased and cut after every '>', then each of the three blocks is dropped from the line
    that opens it to the line that closes it — the opening line included, whatever precedes the
    tag on it. The [ >] guards stop <header> and </header> from being mistaken for the head.
    """
    lines = body.lower().translate(bytes.maketrans(b"\r\n\t", b"   ")).replace(b">", b">\n")
    ranges = [[start, end, False] for start, end in (HEAD, SCRIPT, STYLE)]
    total = 0
    for line in lines.split(b"\n"):
        dropped = False
        for r in ranges:
            if r[2]:
                if r[1].search(line):
                    r[2] = False
                dropped = True
                break
            if r[0].search(line):
                r[2] = True
                dropped = True
                break
        if not dropped:
            total += len(TAG.sub(b"", line).replace(b" ", b""))
    return total


def plain(text):
    """HTML entities decoded (named and numeric), a no-break space read as a space, lowercased."""
    return html.unescape(text).replace("\xa0", " ").lower()


def occurrences(body, needle):
    """Case-insensitive occurrences, not lines: minified markup puts everything on one line. Body
    and needle are compared with their HTML entities decoded."""
    needle = plain(needle)
    return sum(line.count(needle) for line in plain(body.decode("utf-8", "replace")).split("\n"))


class Transport:
    def __init__(self, http_cmd):
        self.cmd = shlex.split(http_cmd) if http_cmd else None

    def get(self, url):
        """(code, body bytes). A failed transport is code 000, never an exception."""
        if self.cmd is None:
            return self.curl(url)
        try:
            out = subprocess.run(self.cmd + [url], stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL).stdout
        except OSError:
            return "000", b""
        code, _, body = out.rstrip(b"\n").partition(b"\n")
        return code.decode("utf-8", "replace"), body

    @staticmethod
    def curl(url):
        fd, path = tempfile.mkstemp()
        os.close(fd)
        try:
            proc = subprocess.run(["curl", "-s", "-o", path, "-w", "%{http_code}",
                                   "--max-time", "30", url], stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL)
            code = proc.stdout.decode("ascii", "replace").strip() if proc.returncode == 0 else ""
            with open(path, "rb") as fh:
                body = fh.read()
        except OSError:
            code, body = "", b""
        finally:
            os.remove(path)
        return code or "000", body.rstrip(b"\n")


def number(value, what):
    if not re.fullmatch(r"[0-9]+", value):
        raise Stop("bad-args", "%s '%s' is not a number of bytes" % (what, value))
    return int(value)


class Run:
    def __init__(self, base, transport, min_text_default):
        self.base, self.transport, self.default = base, transport, min_text_default
        self.tested = self.failed = self.guarded = 0

    def route(self, path, want, needle, forbidden, mintext):
        want = want or "200"
        code, body = self.transport.get(self.base + path)
        self.tested += 1
        # A 200 route with no floor of its own inherits the run's default, so the guard is armed
        # once rather than route by route.
        floor = number(mintext, "min text bytes of %s" % path) if mintext else (
            self.default if want == "200" else 0)
        if forbidden or floor:
            self.guarded += 1

        # Transport first: a body assertion against a failed request is meaningless, and treating
        # it as a pass is the defect that let a dead site look healthy.
        if code not in want.split(","):
            print("  FAIL %-46s HTTP %s (wanted %s)" % (path, code or "none", want))
            self.failed += 1
            return
        tb = text_bytes(body)
        if needle and not occurrences(body, needle):
            print("  FAIL %-46s HTTP %s but body lacks: %s" % (path, code, needle))
            self.failed += 1
            return
        # 🔴 The soft-404 assertion. Several needles, "|"-separated, because a shop says "not
        # found" differently in each selling language.
        for bad in [b for b in forbidden.split("|") if b]:
            n = occurrences(body, bad)
            if n:
                print("  FAIL %-46s HTTP %s SOFT 404: body contains %s (x%d)" % (path, code, bad, n))
                self.failed += 1
                return
        if floor and tb < floor:
            print("  FAIL %-46s HTTP %s but only %d bytes of visible text (floor %d)"
                  % (path, code, tb, floor))
            self.failed += 1
            return
        print("  ok   %-46s HTTP %s TEXT_BYTES=%d" % (path, code, tb))


def rows(path):
    """TSV rows split on EVERY tab: an empty middle column stays a column."""
    with open(path, encoding="utf-8") as fh:
        for line in fh.read().split("\n"):
            if not line or line.startswith("#"):
                continue
            cells = line.split("\t")
            if cells[0]:
                yield cells + [""] * (5 - len(cells))


def main(argv):
    opts, i = {}, 0
    while i < len(argv):
        if argv[i] not in OPTIONS:
            raise Stop("bad-args", "unknown option %s" % argv[i])
        opts[argv[i]] = argv[i + 1] if i + 1 < len(argv) else ""
        i += 2
    base, routes, derived = opts.get("--base", ""), opts.get("--routes", ""), opts.get("--derived", "")
    if not base:
        raise Stop("bad-args", "--base is required")
    if not routes and not derived:
        raise Stop("bad-args", "give --routes and/or --derived: a smoke test with no route tests "
                   "nothing")
    for path in (routes, derived):
        if path and not (os.path.isfile(path) and os.access(path, os.R_OK)):
            raise Stop("bad-args", "%s is not readable" % path)
    if derived and not opts.get("--sql-cmd"):
        raise Stop("bad-args", "--derived needs --sql-cmd to run its queries")
    default = number(opts.get("--min-text-bytes") or "0", "--min-text-bytes")
    run = Run(base, Transport(opts.get("--http-cmd", "")), default)

    if routes:
        for cells in rows(routes):
            run.route(*cells[:5])

    if derived:
        cmd, prefix = shlex.split(opts["--sql-cmd"]), opts.get("--prefix", "ps_")
        for cells in rows(derived):
            name, query = cells[0], cells[1]
            if not query:
                raise Stop("bad-args", "derived route '%s' has no query" % name)
            try:
                out = subprocess.run(cmd, input=("%s;\n" % query.replace("@P@", prefix)).encode(
                    "utf-8"), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
            except OSError:
                out = b""
            paths = [p.decode("utf-8", "replace") for p in out.split(b"\n") if p]
            print("DERIVED=%s PATHS=%d" % (name, len(paths)))
            # A derivation that produced nothing is a coverage hole, not a silent success: the
            # query is wrong, or the data it relies on is missing. Either way this route family
            # went untested.
            if not paths:
                run.failed += 1
                print("  FAIL %-46s produced no path (query wrong, or no such data)" % name)
                continue
            for path in paths:
                run.route(path, "200", "", "", "")

    print("TESTED=%d FAILED=%d GUARDED=%d" % (run.tested, run.failed, run.guarded))
    # The sample size sits next to the result, and n = 0 fails: a smoke test that tested nothing
    # must never read as "all good".
    if not run.tested:
        raise Stop("no-coverage", "no route was tested — nothing was verified")
    if not run.guarded:
        # Not a failure: on some runs status codes are all you want. But it must be SAID, because
        # a green run with no soft-404 guard proves less than it looks like it proves.
        print("SOFT404_GUARD=off (no route declared a must-not-contain needle or a text floor — "
              "this run cannot see a page that answers 200 and says 'not found')")
    else:
        print("SOFT404_GUARD=on (%d of %d route(s) guarded)" % (run.guarded, run.tested))
    if run.failed:
        raise Stop("failures", "%d of %d route(s) failed" % (run.failed, run.tested))
    return "ok"


if __name__ == "__main__":
    try:
        status = main(sys.argv[1:])
    except Stop as stop:
        print("STATUS: %s (%s)" % (stop.status, stop.reason))
        sys.exit(1)
    print("STATUS: %s" % status)
    sys.exit(0)
