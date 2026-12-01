#!/usr/bin/env python3
"""Prove that every family of URLs the outside world knows still answers on the target.

WHY THIS EXISTS
---------------
The other URL controls start from what the shop GENERATES: the links of its templates, the URLs its
own database derives. That is not what search engines and inbound links know. A legacy shop can
serve the same page under two shapes — a link hard-coded in the theme, and the default route its
sitemap advertised for years — and a rebuild that reproduces only the first passes every
template-based control while the second, the one actually indexed, answers 404. A whole family of
entities (brands, suppliers, paginated lists, a module's own sitemap) can also have no test at all,
simply because nobody thought of it.

So this control starts from the OUTSIDE: the sitemaps that were declared to search engines, the
pages a search console reports as indexed, the paths found in access logs. It classifies every
path into a declared family — and a path that fits no family is itself a failure, because it is a
family nobody declared — then samples each family and requests the samples on the target, without
following redirects blindly:

  * 200 is an answer;
  * 301/308 is followed, up to five hops, and must end on a 200;
  * a temporary redirect (302/303/307) on a legacy URL is a failure: it tells engines to keep the
    old URL;
  * a redirect that lands on the home page is a LOSS, not an answer — the page is gone, wearing a
    301;
  * a redirect that leaves the target's host is a failure (often back to the old domain).

Route configuration is captured separately (metrics/route-sets.tsv, compared with state_diff.py):
an absent route key means "the version's default", and defaults differ between versions, so only a
request proves what a URL does.

Usage:
  url_families.py check --families <tsv> --base <url>
                  (--from-sitemap <file> | --from-paths <file>)…
                  [--per-family <n>] [--home <path>]… [--allow-empty-family <name>]…
                  [--allow-unclassified <n>] [--http-cmd <cmd>] [--timeout <seconds>]

  --families     TSV, first match wins: <family> <TAB> <Python regex searched in the path, query
                 string included>. A family named `ignore` holds paths you decided not to test —
                 say why in a comment above it. '#' comments and blank lines are ignored.
  --from-sitemap a sitemap file; every <loc> is read (url sets and sitemap indexes alike).
  --from-paths   one URL or path per line: a search-console export, the output of
                 access_surfaces.py, a crawl of the old site.
  --per-family   samples per family (default 5), spread evenly over the sorted paths.
  --home         path(s) of the home page, one per language (default: /).
  --allow-empty-family  a declared family that may legitimately receive no path (repeatable).
  --allow-unclassified  how many paths may fit no family (default 0).
  --http-cmd     command receiving a URL and printing one line "<code> <Location or ->". Defaults
                 to an internal client that never follows redirects. Injectable for tests.

STATUS values:
    bad-args            — missing argument, unreadable file, invalid regex
    no-coverage         — not a single path was read from the sources, or not one was tested
                          (every path fell in `ignore`)
    unclassified        — more paths than allowed fit no declared family (samples listed)
    empty-family        — a declared family received no path from any source
    failures            — at least one sampled URL is lost (listed with the reason)
    reachable           — every sample answers, directly or through permanent redirects

Exit code: 0 for reachable, 1 otherwise.
"""
import html
import re
import shlex
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

MAX_HOPS = 5
LIST_CAP = 40


class BadArgs(Exception):
    pass


def read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError as exc:
        raise BadArgs("%s is not readable (%s)" % (path, exc.strerror))


def to_path(url_or_path):
    s = url_or_path.strip()
    if not s:
        return None
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", s):
        parts = urllib.parse.urlsplit(s)
        s = parts.path or "/"
        if parts.query:
            s += "?" + parts.query
    return s if s.startswith("/") else None


def paths_from_sitemap(path):
    return [p for p in (to_path(html.unescape(m))
                        for m in re.findall(r"<loc>\s*([^<]+?)\s*</loc>", read_text(path)))
            if p]


def paths_from_list(path):
    out = []
    for line in read_text(path).splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            p = to_path(line.split("\t")[0])
            if p:
                out.append(p)
    return out


def read_families(path):
    families = []
    for number, line in enumerate(read_text(path).splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) < 2 or not cols[0].strip() or not cols[1]:
            raise BadArgs("%s:%d: expected <family> <TAB> <regex>" % (path, number))
        try:
            families.append((cols[0].strip(), re.compile(cols[1])))
        except re.error as exc:
            raise BadArgs("%s:%d: invalid regex (%s)" % (path, number, exc))
    if not families:
        raise BadArgs("%s declares no family" % path)
    return families


def classify(paths, families):
    by_family = {name: [] for name, _ in families}
    unclassified = []
    for p in sorted(set(paths)):
        for name, rx in families:
            if rx.search(p):
                by_family[name].append(p)
                break
        else:
            unclassified.append(p)
    return by_family, unclassified


def sample(paths, k):
    if len(paths) <= k:
        return list(paths)
    if k == 1:
        return [paths[0]]
    return [paths[round(i * (len(paths) - 1) / (k - 1))] for i in range(k)]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def internal_fetch(url, timeout):
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, headers={"User-Agent": "url-families-check"})
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.status, resp.headers.get("Location")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers.get("Location") if exc.headers else None
    except Exception:
        return 0, None


def command_fetch(cmd, url, timeout):
    try:
        res = subprocess.run(shlex.split(cmd) + [url], capture_output=True, text=True,
                             timeout=timeout)
    except Exception:
        return 0, None
    first = (res.stdout.splitlines() or ["000 -"])[0].split()
    code = int(first[0]) if first and first[0].isdigit() else 0
    loc = first[1] if len(first) > 1 and first[1] != "-" else None
    return code, loc


def norm_home(path):
    return path.split("?")[0].rstrip("/") or "/"


# A language root (/fr, /en-us) is a home page too: a product redirected to /fr/ on a
# multilingual shop is lost exactly like one redirected to /.
LANG_HOME = re.compile(r"^/[a-z]{2}(?:-[a-z]{2})?$")


def is_home(path, homes):
    home = norm_home(path)
    return home in homes or bool(LANG_HOME.match(home))


def follow(base, path, fetch, homes):
    """Return None when the URL answers, else the reason it is lost."""
    base_host = urllib.parse.urlsplit(base).netloc
    url = base.rstrip("/") + path
    chain = []
    for _ in range(MAX_HOPS + 1):
        code, loc = fetch(url)
        chain.append(str(code))
        if code == 200:
            final = urllib.parse.urlsplit(url)
            if final.netloc != base_host:
                return "left the target host for %s (%s)" % (final.netloc, "→".join(chain))
            final_path = final.path or "/"
            if len(chain) > 1 and is_home(final_path, homes) and not is_home(path, homes):
                return "redirected to the home page (%s) — a lost URL wearing a 301" % "→".join(chain)
            return None
        if code in (301, 308):
            if not loc:
                return "%d without a Location header" % code
            url = urllib.parse.urljoin(url, loc)
            continue
        if code in (302, 303, 307):
            return "temporary redirect %d: engines keep the old URL (%s)" % (code, "→".join(chain))
        if code == 0:
            return "no HTTP answer (transport failure)"
        return "answers %d (%s)" % (code, "→".join(chain))
    return "more than %d redirects (%s)" % (MAX_HOPS, "→".join(chain))


def check(paths, families, base, fetch, per_family=5, homes=("/",), allow_empty=(),
          allow_unclassified=0):
    out = ["PATHS=%d" % len(set(paths))]
    if not paths:
        return "no-coverage", out
    by_family, unclassified = classify(paths, families)
    out.append("UNCLASSIFIED=%d" % len(unclassified))
    if len(unclassified) > allow_unclassified:
        out.extend("  unclassified: %s" % p for p in sample(unclassified, 20))
        return "unclassified", out
    empty = [n for n, ps in by_family.items() if not ps and n != "ignore" and n not in allow_empty]
    if empty:
        out.append("EMPTY_FAMILIES=%s" % ",".join(empty))
        return "empty-family", out
    homes = {norm_home(h) for h in homes}
    lost, tested = [], 0
    for name, _ in families:
        ps = by_family[name]
        if name == "ignore":
            out.append("FAMILY=ignore PATHS=%d (not tested, by decision)" % len(ps))
            continue
        picked = sample(ps, per_family)
        reasons = [(p, follow(base, p, fetch, homes)) for p in picked]
        bad = [(p, r) for p, r in reasons if r]
        out.append("FAMILY=%s PATHS=%d SAMPLED=%d LOST=%d" % (name, len(ps), len(picked), len(bad)))
        lost.extend("  LOST %s: %s — %s" % (name, p, r) for p, r in bad)
        tested += len(picked)
    out.append("TESTED=%d" % tested)
    if not tested:
        # Every path went to `ignore`: nothing was requested, which is not "reachable".
        return "no-coverage", out
    if lost:
        out.extend(lost[:LIST_CAP])
        if len(lost) > LIST_CAP:
            out.append("  … and %d more lost" % (len(lost) - LIST_CAP))
        return "failures", out
    return "reachable", out


def main(argv):
    try:
        if not argv or argv[0] != "check":
            raise BadArgs("usage: url_families.py check --families f --base url "
                          "(--from-sitemap f | --from-paths f)…")
        opts = {"--per-family": "5", "--allow-unclassified": "0", "--timeout": "20"}
        multi = {"--from-sitemap": [], "--from-paths": [], "--home": [], "--allow-empty-family": []}
        rest = argv[1:]
        i = 0
        while i < len(rest):
            arg = rest[i]
            if i + 1 >= len(rest) or not arg.startswith("--"):
                raise BadArgs("unexpected argument %s" % arg)
            if arg in multi:
                multi[arg].append(rest[i + 1])
            elif arg in ("--families", "--base", "--per-family", "--allow-unclassified",
                         "--http-cmd", "--timeout"):
                opts[arg] = rest[i + 1]
            else:
                raise BadArgs("unknown option %s" % arg)
            i += 2
        if "--families" not in opts or "--base" not in opts:
            raise BadArgs("--families and --base are required")
        if not multi["--from-sitemap"] and not multi["--from-paths"]:
            raise BadArgs("give at least one --from-sitemap or --from-paths")
        try:
            per_family = int(opts["--per-family"])
            allow_unclassified = int(opts["--allow-unclassified"])
            timeout = float(opts["--timeout"])
        except ValueError:
            raise BadArgs("--per-family, --allow-unclassified and --timeout take numbers")
        if per_family < 1:
            raise BadArgs("--per-family must be at least 1")
        families = read_families(opts["--families"])
        paths = []
        for f in multi["--from-sitemap"]:
            paths += paths_from_sitemap(f)
        for f in multi["--from-paths"]:
            paths += paths_from_list(f)
    except BadArgs as exc:
        print("STATUS: bad-args (%s)" % exc)
        return 1
    if "--http-cmd" in opts:
        def fetch(url):
            return command_fetch(opts["--http-cmd"], url, timeout)
    else:
        def fetch(url):
            return internal_fetch(url, timeout)
    status, report = check(paths, families, opts["--base"], fetch, per_family,
                           multi["--home"] or ["/"], multi["--allow-empty-family"],
                           allow_unclassified)
    for line in report:
        print(line)
    reasons = {
        "no-coverage": "no path was read: nothing was tested",
        "unclassified": "paths known from outside fit no declared family — declare it",
        "empty-family": "a declared family received no path: its source was not loaded",
        "failures": "URLs known from outside are lost on the target",
        "reachable": "every sampled URL answers",
    }
    print("STATUS: %s (%s)" % (status, reasons[status]))
    return 0 if status == "reachable" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
