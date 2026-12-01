#!/usr/bin/env python3
"""The gate of the new front: the shop serves the reproduced theme, and nothing in it is silently wrong.

Run on the STAGING (the new shop being accepted, under its own host name), never on the new
production — there, the old domain is the shop's own. Every check below is one that a status code,
a screenshot or a glance would pass while the front is wrong:

  * the theme served is the child theme (its assets are on the page), not the parent left active
    by a reload of the database or a cache;
  * every reproduced page answers 200 and carries its marker data-mt-page="<page>": the shop
    renders the child's template for that page, not the parent's;
  * exactly one <h1> per page — a reproduced header that wraps the logo in an <h1>, or a native
    title hidden in CSS, leaves two;
  * no asset loaded from the old domain or from the reference copy (src, srcset, stylesheet or icon
    href, url() in the served HTML and in the theme's served CSS): the page looks right as long as
    the old server answers, and loses its images the day it is switched off. Links (<a href>) are
    not assets: in content, they follow the domain at the cutover. The served HTML also carries
    CONTENT — a CMS image or a blog feed written with the old domain — which the theme cannot
    change and which works after the cutover when the domain stays: such a folder is allowed by
    --allow-asset, a decision written in 03-theme.md, and the run lists what it allowed. Failures
    name the host and the first folder of the path, to tell a theme asset from content;
  * the logo and the favicon answer 200, and are not the target's default ones when a vanilla
    install of the target is given to compare with (--vanilla-base): otherwise the run says
    DEFAULT_ASSET_GUARD=off;
  * every palette colour is present in the theme's served CSS, and the add-to-cart button of the
    product page is rendered in one of them — not in the parent's blue (#0b69f6), which is what a
    :root-only recolour leaves;
  * no page scrolls sideways at 375 px.

Usage:
  verify_theme.py --base <url> --theme <name> --pages "<name>=<path> …" --palette "#hex,…"
                  --forbid "<host or URL> …" [--allow-asset "<folder URL> …"]
                  [--vanilla-base <url>] [--cookie-file <file>] [--http-cmd <cmd>]
                  [--probe-cmd <cmd>] [--chrome <path>]

  --pages    the reproduced pages, as in capture.py; a page named "product" is required (the
             add-to-cart button is the litmus of the recolour)
  --allow-asset  folder URLs on a forbidden host whose assets are content, decided to stay
             (https://www.old.example/blog/ https://www.old.example/img/cms/), each ending with
             "/" so it covers that folder only. Never a whole host, never the theme's CSS.
  --forbid   the old domain(s) and the reference copy: no asset may come from them. Hosts or URLs;
             a host without a port forbids all its ports, so a reference copy on localhost:8888
             and a staging on localhost:9090 are told apart. At least one, never --base itself.
  --cookie-file  a local file (*.local.*, never committed) holding the Cookie header of a logged-in
             test customer of the staging, sent to the staging's own host only (never to a font,
             a CDN or the vanilla install): a shop for professionals shows prices and the
             add-to-cart button only to a customer logged in
  --http-cmd a command receiving a URL and printing the status code on the first line, then the
             body (as smoke.py). Defaults to curl, which does not follow redirects.
  --probe-cmd  a command standing in for the browser (browser.py, Renderer) — for tests

STATUS values:
  bad-args    — missing argument, no product page, no forbidden host, a forbidden host that is the
                one under test, a palette colour that is not #rrggbb, an --allow-asset that is not
                a folder of a forbidden host ending with /
  no-browser  — no Chrome or Chromium found, or it did not start
  failures    — at least one check failed (listed)
  ok          — every check passed on every page
"""
import hashlib
import os
import re
import shlex
import subprocess
import sys
import tempfile
from urllib.parse import urljoin, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from browser import DESKTOP, MOBILE, BrowserError, Renderer, read_cookie  # noqa: E402

HEX = re.compile(r"^#[0-9a-f]{6}$")
NAME = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
PARENT_BLUE = "#0b69f6"
H1 = re.compile(rb"<h1[\s>]", re.I)
STYLESHEET = re.compile(rb"<link\b[^>]*>", re.I)
HREF = re.compile(rb"""href\s*=\s*["']([^"']+)["']""", re.I)
LOGO = re.compile(rb"""<img\b[^>]*class\s*=\s*["'][^"']*\blogo\b[^"']*["'][^>]*>""", re.I)
SRC = re.compile(rb"""\bsrc\s*=\s*["']([^"']+)["']""", re.I)
ICON = re.compile(rb"""<link\b[^>]*rel\s*=\s*["'](?:shortcut )?icon["'][^>]*>""", re.I)
# Where an asset is loaded from: src, srcset, the href of a <link>, a CSS url().
ASSET = (re.compile(rb"""\b(?:src|srcset|data-src|data-srcset)\s*=\s*["']([^"']+)["']""", re.I),
         re.compile(rb"""url\(\s*["']?([^"')\s]+)""", re.I))
PROBE = r"""(() => {
  const b = document.querySelector('[data-button-action="add-to-cart"], button.add-to-cart, .add-to-cart');
  return {overflow_x: document.documentElement.scrollWidth > innerWidth + 1,
          button: b ? getComputedStyle(b).backgroundColor : null};
})()"""
RGB = re.compile(r"rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)")


class Stop(Exception):
    def __init__(self, status, reason):
        super().__init__(status)
        self.status, self.reason = status, reason


class Http:
    def __init__(self, cmd, cookie="", base=""):
        self.cmd = shlex.split(cmd) if cmd else None
        self.cookie = cookie
        # The session goes to the shop under test only: never to a logo or a stylesheet on
        # another host, nor to the vanilla install.
        self.home = urlparse(base).netloc.lower()
        self.cache = {}

    def cookie_for(self, url):
        return self.cookie if self.cookie and urlparse(url).netloc.lower() == self.home else ""

    def get(self, url):
        """(code, body bytes); a failed transport is code 000, never an exception."""
        if url not in self.cache:
            self.cache[url] = self._get(url)
        return self.cache[url]

    def _get(self, url):
        if self.cmd is not None:
            try:
                out = subprocess.run(self.cmd + [url], stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL,
                                     env=dict(os.environ, MT_COOKIE=self.cookie_for(url))).stdout
            except OSError:
                return "000", b""
            code, _, body = out.partition(b"\n")
            return code.decode("utf-8", "replace").strip(), body
        fd, path = tempfile.mkstemp()
        os.close(fd)
        try:
            cookie = self.cookie_for(url)
            extra = ["-H", "Cookie: " + cookie] if cookie else []
            proc = subprocess.run(["curl", "-s", "-o", path, "-w", "%{http_code}", "--max-time",
                                   "30"] + extra + [url], stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL)
            code = proc.stdout.decode("ascii", "replace").strip() if proc.returncode == 0 else ""
            with open(path, "rb") as fh:
                body = fh.read()
        except OSError:
            code, body = "", b""
        finally:
            os.remove(path)
        return code or "000", body


def host_of(value):
    """(host, port or None) of a URL or a bare host[:port]."""
    value = value.strip()
    parsed = urlparse(value if "//" in value else "//" + value)
    try:
        port = parsed.port
    except ValueError:
        port = None
    return (parsed.hostname or "").lower(), port


def forbidden(where, forbid):
    """The forbidden entry `where` falls under: a host without a port forbids every port of it."""
    host, port = where
    for f_host, f_port in forbid:
        if host == f_host and (f_port is None or f_port == port):
            return f_host if f_port is None else "%s:%s" % (f_host, f_port)
    return None


def to_hex(color):
    m = RGB.search(color or "")
    return "#%02x%02x%02x" % tuple(int(m.group(i)) for i in (1, 2, 3)) if m else ""


def theme_css(base, html, theme, http):
    """The stylesheets served from the theme's own folder (custom.css, or the combined cache)."""
    out = []
    for tag in STYLESHEET.findall(html):
        if b"stylesheet" not in tag.lower():
            continue
        m = HREF.search(tag)
        if not m:
            continue
        href = m.group(1).decode("utf-8", "replace").replace("&amp;", "&")
        if "/themes/%s/" % theme not in href:
            continue
        url = urljoin(base, href)
        code, body = http.get(url)
        out.append((url, code, body))
    return out


def asset_hosts(body, base, forbid, allowed=()):
    """Assets loaded from a forbidden host, as {"<host> /<first segment>/": count}, and those
    an --allow-asset prefix covers, as {prefix: count}."""
    hits, kept = {}, {}
    for pattern in ASSET:
        for m in pattern.findall(body):
            for part in m.decode("utf-8", "replace").split(","):
                url = part.strip().split(" ")[0]
                if not url:
                    continue
                full = urljoin(base, url)
                hit = forbidden(host_of(full), forbid)
                if not hit:
                    continue
                prefix = next((a for a in allowed if full.startswith(a)), None)
                if prefix:
                    kept[prefix] = kept.get(prefix, 0) + 1
                    continue
                segment = urlparse(full).path.lstrip("/").split("/")[0]
                key = "%s /%s" % (hit, segment + "/" if segment else "")
                hits[key] = hits.get(key, 0) + 1
    return hits, kept


def first_url(pattern, attr, html, base):
    m = pattern.search(html)
    if not m:
        return ""
    a = attr.search(m.group(0))
    return urljoin(base, a.group(1).decode("utf-8", "replace").replace("&amp;", "&")) if a else ""


def digest(http, url):
    code, body = http.get(url)
    return code, hashlib.sha256(body).hexdigest() if body else ""


def main(argv):
    opts, i = {}, 0
    names = ("--base", "--theme", "--pages", "--palette", "--forbid", "--allow-asset",
             "--vanilla-base", "--cookie-file", "--http-cmd", "--probe-cmd", "--chrome")
    while i < len(argv):
        if argv[i] not in names or i + 1 >= len(argv):
            raise Stop("bad-args", "unexpected argument %s" % argv[i])
        opts[argv[i]] = argv[i + 1]
        i += 2
    for need in ("--base", "--theme", "--pages", "--palette", "--forbid"):
        if not opts.get(need):
            raise Stop("bad-args", "%s is required" % need)
    base, theme = opts["--base"].rstrip("/") + "/", opts["--theme"]
    if not NAME.match(theme):
        raise Stop("bad-args", "--theme is the theme's name, a slug")
    pages = []
    for pair in opts["--pages"].split():
        name, sep, path = pair.partition("=")
        if not sep or not NAME.match(name) or not path:
            raise Stop("bad-args", "--pages wants name=path pairs, got '%s'" % pair)
        pages.append((name, path))
    if "product" not in dict(pages):
        raise Stop("bad-args", "--pages needs a page named product: its add-to-cart button is the "
                   "proof the recolour reached Bootstrap's components")
    palette = [c.strip().lower() for c in opts["--palette"].split(",") if c.strip()]
    if not palette or any(not HEX.match(c) for c in palette):
        raise Stop("bad-args", "--palette is a list of #rrggbb colours")
    forbid = {host_of(h) for h in opts["--forbid"].split()}
    forbid = {f for f in forbid if f[0]}
    if not forbid:
        raise Stop("bad-args", "--forbid names no host: the old domain and the reference copy's "
                   "host are what this check exists for")
    if forbidden(host_of(base), forbid):
        raise Stop("bad-args", "%s is both the shop under test and a forbidden host — run this "
                   "gate on the staging, under its own host name" % urlparse(base).netloc)
    allowed = opts.get("--allow-asset", "").split()
    for prefix in allowed:
        parsed = urlparse(prefix)
        # A prefix that names a whole host, or no forbidden host, would switch the check off in
        # silence: it must point at one folder of a forbidden host.
        # And it ends with "/": ".../b" would cover /blog/, /banners/ and every folder in b.
        if parsed.scheme not in ("http", "https") or len(parsed.path.strip("/")) == 0 or \
                not parsed.path.endswith("/") or parsed.query or \
                not forbidden(host_of(prefix), forbid):
            raise Stop("bad-args", "--allow-asset %s must be a folder URL ending with / on a "
                       "forbidden host (https://<old domain>/blog/), never a whole host" % prefix)
    cookie = read_cookie(opts["--cookie-file"]) if opts.get("--cookie-file") else ""
    http = Http(opts.get("--http-cmd", ""), cookie, base)
    failures = []

    def fail(page, what):
        failures.append("%s: %s" % (page, what))
        print("  FAIL %-10s %s" % (page, what))

    css_seen = {}
    home_html = b""
    for name, path in pages:
        url = urljoin(base, path.lstrip("/"))
        code, html = http.get(url)
        if code != "200":
            fail(name, "HTTP %s at %s (wanted 200)" % (code, url))
            continue
        if name == "home":
            home_html = html
        problems = []
        if ("/themes/%s/" % theme).encode() not in html:
            problems.append("the theme served is not %s (no asset of themes/%s/ on the page)"
                            % (theme, theme))
        if ('data-mt-page="%s"' % name).encode() not in html:
            problems.append("marker data-mt-page=\"%s\" absent: the child's template for this "
                            "page is not the one rendered" % name)
        h1 = len(H1.findall(html))
        if h1 != 1:
            problems.append("%d <h1> (exactly one wanted)" % h1)
        hits, kept = asset_hosts(html, url, forbid, allowed)
        for css_url, css_code, css in theme_css(url, html, theme, http):
            if css_code != "200":
                problems.append("theme stylesheet %s answers %s" % (css_url, css_code))
                continue
            css_seen[css_url] = css.lower()
            # The theme's own CSS is never content: no --allow-asset prefix applies to it.
            for host, n in asset_hosts(css, css_url, forbid)[0].items():
                hits[host] = hits.get(host, 0) + n
        for host, n in sorted(hits.items()):
            problems.append("%d asset(s) loaded from %s" % (n, host))
        if kept:
            print("  ALLOWED_ASSETS %-10s %s" % (name, ", ".join(
                "%s x%d" % (p, n) for p, n in sorted(kept.items()))))
        for p in problems:
            fail(name, p)
        if not problems:
            print("  ok   %-10s HTTP 200, marker, one <h1>, no asset from %s" % (
                name, ",".join(sorted(h if p is None else "%s:%s" % (h, p) for h, p in forbid))))

    served = b"".join(css_seen.values()).decode("utf-8", "replace")
    if not css_seen:
        fail("css", "no stylesheet served from themes/%s/ on any page" % theme)
    else:
        missing = [c for c in palette if c not in served]
        if missing:
            fail("css", "palette colour(s) %s absent from the theme's served CSS" % ",".join(missing))
        else:
            print("  ok   %-10s %d palette colour(s) in %d stylesheet(s)" % ("css", len(palette),
                                                                           len(css_seen)))

    if home_html:
        home = urljoin(base, dict(pages).get("home", "").lstrip("/"))
        logo = first_url(LOGO, SRC, home_html, home)
        icon = first_url(ICON, HREF, home_html, home)
        own = {}
        for label, asset in (("logo", logo), ("favicon", icon)):
            if not asset:
                fail("home", "no %s found on the page" % label)
                continue
            code, own[label] = digest(http, asset)
            if code != "200":
                fail("home", "%s %s answers %s" % (label, asset, code))
        vanilla = opts.get("--vanilla-base", "")
        if vanilla:
            vcode, vhtml = http.get(vanilla.rstrip("/") + "/")
            for label, pattern, attr in (("logo", LOGO, SRC), ("favicon", ICON, HREF)):
                vurl = first_url(pattern, attr, vhtml, vanilla.rstrip("/") + "/") if vcode == "200" else ""
                if not vurl:
                    fail("home", "the vanilla install shows no %s to compare with" % label)
                    continue
                if own.get(label) and own[label] == digest(http, vurl)[1]:
                    fail("home", "the %s is the target's default one, not the shop's" % label)
            print("DEFAULT_ASSET_GUARD=on")
        else:
            print("DEFAULT_ASSET_GUARD=off (no --vanilla-base: a logo or favicon left at the "
                  "target's default would pass)")

    with Renderer(opts.get("--chrome", ""), opts.get("--probe-cmd", ""), cookie) as renderer:
        for name, path in pages:
            url = urljoin(base, path.lstrip("/"))
            res = renderer.render(url, MOBILE, PROBE)
            if (res.get("value") or {}).get("overflow_x"):
                fail(name, "scrolls sideways at 375 px")
        res = renderer.render(urljoin(base, dict(pages)["product"].lstrip("/")), DESKTOP, PROBE)
        color = to_hex((res.get("value") or {}).get("button"))
        if not color:
            fail("product", "no add-to-cart button found to read its colour")
        elif color == PARENT_BLUE or color not in palette:
            fail("product", "add-to-cart button rendered in %s, not a palette colour%s" % (
                color, " (the parent's blue)" if color == PARENT_BLUE else ""))
        else:
            print("  ok   %-10s add-to-cart button in %s" % ("product", color))

    print("PAGES=%d FAILED=%d THEME=%s" % (len(pages), len(failures), theme))
    if failures:
        raise Stop("failures", "%d check(s) failed" % len(failures))
    return "ok"


if __name__ == "__main__":
    try:
        status = main(sys.argv[1:])
    except (Stop, BrowserError) as stop:
        print("STATUS: %s (%s)" % (stop.status, stop.reason))
        sys.exit(1)
    print("STATUS: %s" % status)
    sys.exit(0)
