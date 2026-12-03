#!/usr/bin/env python3
"""Record what a shop actually SERVES to a browser — modules, third-party domains, cookies, tags,
feeds, forms — so that the reference copy, and later the new shop, are compared with production
and not with an assumption.

WHY THIS EXISTS
---------------
On a real migration the cookie banner and the analytics tag vanished from the target and nothing
noticed. Every inventory had been made on the local copy of the source, where those services were
off — a copy is frozen at a date, its guardrails cut services, its server configuration is not
production's. No control compared what a browser receives from production with what it receives
from the copy, so the copy's gaps became the target's.

This script reads pages over HTTP, GET only, nothing written, and writes one set per kind of thing
served, in the format of capture-sets.py: one entry per line in `<out>/<kind>.set`. The sets of
production and of the copy are then compared with `state_diff.py compare`, where every difference
carries a written explanation — a guardrail of the copy, or a gap to fix — signed and dated; the
copy is not a reference until that comparison is `decided` or `identical`. The same capture is
taken again on the day of the cutover, at the freeze, so a module added to production since the
audit is caught.

  module.set    every module the page loads a file from (`/modules/<name>/`)
  domain.set    every other host a script, stylesheet, image, frame or form points at
  cookie.set    every cookie name set by the server (PrestaShop's per-shop hashed cookie
                `PrestaShop-<hash>` is written `PrestaShop-*`, so two installs compare)
  tag.set       analytics and advertising ids written in the HTML (G-…, UA-…, GTM-…, AW-…)
  feed.set      the feeds announced in <head> (`<link rel="alternate">` RSS or Atom), as paths
  meta.set      sharing and verification meta names (og:*, twitter:*, *-verification)
  form.set      every form target, as a path (`<form action>`), query string removed
  page.set      every page read, with its status code: `<path>|<code>`

Every set also holds the line `(captured)`. Serving nothing of a kind is a fact worth comparing —
a copy with no analytics id at all — while state_diff.py refuses an empty set, which on a database
capture means a query that broke. The marker keeps the set comparable; it is the same on both
sides, so it is never a difference.

What it cannot see: anything JavaScript adds after the page loads — a tag manager's own tags, a
cookie set by a script. The tag manager's id is in tag.set; what it loads is checked by hand
(consent and measurement, in the before/after checks of the integrity step).

Usage:
  served_fingerprint.py --base <url> --pages <file> --out <dir> [--host <name>] [--forwarded-proto https] [--delay <seconds>]

  --base   the shop's base URL, scheme and host (https://www.example.com)
  --pages  one path per line, '#' comments and blank lines ignored: at least one page of each
           type the shop serves — home, category, product, CMS, contact, account, cart, search,
           and each language. The same list is read on every side.
  --out    the directory the sets are written to; it is created, and must not exist yet: a
           capture is a record, never overwritten. It is written only when every page answered
           200, so a capture that exists is a complete one — the comparison that reads it needs no
           other proof
  --host   the shop's host name, sent as the `Host` header instead of the one in --base. For a
           production behind a firewall that bans bursts of requests from outside: read it from the
           server itself, or through an SSH tunnel to its local web server
           (`--base http://127.0.0.1:<tunnel port> --host www.example.com`). Redirects are then NOT
           followed — a redirect to the public name would leave the tunnel and reach production
           from outside — and a page that redirects counts as not answering 200
  --forwarded-proto  sent as `X-Forwarded-Proto` with --host: a shop that forces HTTPS answers 301 to
           a plain-HTTP tunnel; PrestaShop takes this header as "already secure" (Tools::usingSecureMode)
           and serves the page
  --delay  seconds to wait between two pages (default 0): one page per second is gentle enough for
           most rate limits

STATUS values:
  bad-args     — missing argument, unreadable page list, no page in it, --out already exists
  incomplete   — a page did not answer 200 (listed): nothing is written
  captured     — every page answered 200; the sets are written

Exit code: 0 for captured; 1 otherwise.
"""
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "prestashop-upgrade-toolbox-audit/served-fingerprint (read-only)"
MODULE = re.compile(r"/modules/([A-Za-z0-9_]+)/")
ATTR_URL = re.compile(r"<(script|link|img|iframe|source|form)\b[^>]*?\b(src|href|action)\s*=\s*"
                      r"[\"']([^\"']+)[\"']", re.I)
TAG_ID = re.compile(r"\b(G-[A-Z0-9]{6,12}|UA-\d{4,10}-\d{1,4}|GTM-[A-Z0-9]{4,10}|AW-\d{6,12})\b")
LINK = re.compile(r"<link\b[^>]*>", re.I)
META = re.compile(r"<meta\b[^>]*?\b(?:property|name)\s*=\s*[\"']([^\"']+)[\"']", re.I)
FORM = re.compile(r"<form\b[^>]*?\baction\s*=\s*[\"']([^\"']*)[\"']", re.I)
SHOP_COOKIE = re.compile(r"^PrestaShop-[0-9a-f]{16,}$")
CAPTURED = "(captured)"
KINDS = ("module", "domain", "cookie", "tag", "feed", "meta", "form", "page")


class BadArgs(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch(url, timeout=60, host=None, proto=None):
    """(status, body, cookie names). Status 0 when the site did not answer. With `host`, the Host
    header is forced and redirects are not followed (they would leave the tunnel)."""
    headers = {"User-Agent": USER_AGENT}
    opener = urllib.request.build_opener()
    if host:
        headers["Host"] = host
        if proto:
            headers["X-Forwarded-Proto"] = proto
        opener = urllib.request.build_opener(NoRedirect)
    req = urllib.request.Request(url, headers=headers)
    try:
        with opener.open(req, timeout=timeout) as res:
            return (res.status, res.read().decode("utf-8", "replace"),
                    [c.split("=", 1)[0].strip() for c in res.headers.get_all("Set-Cookie") or []])
    except urllib.error.HTTPError as exc:
        return exc.code, "", []
    except Exception:
        return 0, "", []


def as_path(value):
    parts = urllib.parse.urlsplit(value)
    return parts.path or "/"


def read_page(base_host, body, cookies, sets):
    sets["module"].update(MODULE.findall(body))
    for _tag, _attr, value in ATTR_URL.findall(body):
        host = urllib.parse.urlsplit(urllib.parse.urljoin("https://%s/" % base_host,
                                                          value.strip())).hostname
        if host and host.lower() != base_host:
            sets["domain"].add(host.lower())
    for name in cookies:
        sets["cookie"].add("PrestaShop-*" if SHOP_COOKIE.match(name) else name)
    sets["tag"].update(TAG_ID.findall(body))
    for link in LINK.findall(body):
        low = link.lower()
        if "alternate" in low and ("rss+xml" in low or "atom+xml" in low):
            href = re.search(r"\bhref\s*=\s*[\"']([^\"']+)[\"']", link, re.I)
            if href:
                sets["feed"].add(as_path(href.group(1)))
    for name in META.findall(body):
        name = name.strip().lower()
        if name.startswith(("og:", "twitter:")) or name.endswith("-verification"):
            sets["meta"].add(name)
    for action in FORM.findall(body):
        sets["form"].add(as_path(action) if action.strip() else "(same page)")


def capture(base, pages, out, host=None, delay=0.0, proto=None):
    base_host = (host or urllib.parse.urlsplit(base).hostname or "").lower()
    if not base_host:
        raise BadArgs("--base %s has no host" % base)
    sets = {k: set() for k in KINDS}
    failed = []
    for n, path in enumerate(pages):
        if n and delay:
            time.sleep(delay)
        code, body, cookies = fetch(base.rstrip("/") + "/" + path.lstrip("/"), host=host, proto=proto)
        sets["page"].add("%s|%d" % (path, code))
        if code != 200:
            failed.append("%s (%s)" % (path, code or "no answer"))
            continue
        read_page(base_host, body, cookies, sets)
    report = ["PAGES=%d ANSWERED_200=%d " % (len(pages), len(pages) - len(failed))
              + " ".join("%s=%d" % (k.upper() + "S", len(sets[k])) for k in KINDS if k != "page")]
    if failed:
        report.extend("  NOT-200 %s" % f for f in failed)
        return "incomplete", report
    os.makedirs(out)
    for kind in KINDS:
        with open(os.path.join(out, kind + ".set"), "w", encoding="utf-8") as fh:
            fh.write("".join(e + "\n" for e in sorted(sets[kind] | {CAPTURED})))
    return "captured", report


def main(argv):
    opts, i = {}, 0
    try:
        while i < len(argv):
            if argv[i] not in ("--base", "--pages", "--out", "--host", "--delay",
                               "--forwarded-proto") or i + 1 >= len(argv):
                raise BadArgs("unexpected argument %s" % argv[i])
            opts[argv[i]] = argv[i + 1]
            i += 2
        missing = [o for o in ("--base", "--pages", "--out") if o not in opts]
        if missing:
            raise BadArgs("%s required" % ", ".join(missing))
        try:
            with open(opts["--pages"], encoding="utf-8") as fh:
                pages = [l.strip() for l in fh if l.strip() and not l.lstrip().startswith("#")]
        except OSError as exc:
            raise BadArgs("%s is not readable (%s)" % (opts["--pages"], exc.strerror))
        if not pages:
            raise BadArgs("%s lists no page" % opts["--pages"])
        if os.path.exists(opts["--out"]):
            raise BadArgs("%s already exists — a capture is never overwritten" % opts["--out"])
        try:
            delay = float(opts.get("--delay", "0"))
        except ValueError:
            raise BadArgs("--delay %s is not a number of seconds" % opts["--delay"])
        if not math.isfinite(delay) or delay < 0:
            raise BadArgs("--delay %s is not a finite, non-negative number of seconds" % opts["--delay"])
        proto = opts.get("--forwarded-proto")
        if proto is not None and (proto not in ("http", "https") or "--host" not in opts):
            raise BadArgs("--forwarded-proto takes http or https, and only with --host")
        status, report = capture(opts["--base"], pages, opts["--out"],
                                 host=opts.get("--host"), delay=delay, proto=proto)
    except BadArgs as exc:
        print("STATUS: bad-args (%s)" % exc)
        return 1
    for line in report:
        print(line)
    reasons = {"incomplete": "a page did not answer 200: nothing written",
               "captured": "every page answered 200; the sets are written"}
    print("STATUS: %s (%s)" % (status, reasons[status]))
    return 0 if status == "captured" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
