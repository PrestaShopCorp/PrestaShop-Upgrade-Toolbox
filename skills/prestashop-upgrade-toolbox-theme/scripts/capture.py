#!/usr/bin/env python3
"""Capture a storefront page by page: full-page screenshots, its identity, its measures.

One instrument for the three things the theme skill looks at, so they are compared like for like:
  * the OLD shop (the `reference` environment, the local copy that runs) — the specification;
  * the HTML templates (file:// pages) — checked against the old shop before any Smarty;
  * the NEW shop after each polish round — checked against the templates and the old shop.

For every page and viewport (desktop 1440 px, mobile 375 px) it writes <page>-<viewport>.png, and
in measures.json the HTTP status, the amount of visible text and the measures of measure_page.py.
From the desktop renders it reads the identity the interface carries — background colours weighted
by area, text and link colours, button colours and corner radius, header and footer colours, font
families weighted by characters and the web fonts actually loaded — into identity.json: the
palette and fonts are TAKEN from the old shop, never invented.

🔴 The reference capture is the specification of the new front, and the old shop may be gone when
   someone wants to look at it again: a capture is never written over. A folder that already holds
   one is refused unless --replace is given, which removes the old capture whole (screenshots and
   both JSON files) before writing the new one.
🔴 A capture of the wrong page looks exactly like a capture. A page that did not answer 200 (an
   error, a maintenance page, a login redirect followed to a 200 elsewhere is caught by the text
   floor) or that holds less visible text than --min-text is marked not ok, its reason written,
   and the run ends incomplete. file:// pages have no status: they are judged on their text only.
   A page whose images were still loading once it was scrolled and awaited is marked not ok the
   same way: its shot shows empty image blocks the page does have.

Usage:
  capture.py --base <url> --pages "<name>=<path> …" --out <dir> [--viewports desktop,mobile]
             [--min-text <chars>] [--replace] [--cookie-file <file>] [--chrome <path>]
             [--probe-cmd <cmd>]

  --base       the storefront's base URL (http…), or file:///…/templates/ for the HTML templates
  --pages      space separated name=path pairs: home=/ category=/3-clothes product=/1-1-shirt.html
               cms=/content/1-delivery. The same names on every capture, so they compare.
  --min-text   minimum visible text, in characters, for a page to count (default 200)
  --cookie-file  a local file (*.local.*, never committed) holding the Cookie header of a logged-in
               test customer: pages a visitor does not see, prices and the add-to-cart button of a
               shop for professionals
  --probe-cmd  a command standing in for the browser (browser.py, Renderer) — for tests

STATUS values:
  bad-args    — missing argument, malformed --pages, unknown viewport
  exists      — the output folder already holds a capture (nothing written)
  no-browser  — no Chrome or Chromium found, or it did not start
  failed      — the browser could not load or read a page (reason printed)
  incomplete  — at least one page answered an error, was too empty to count, or still had images
                loading (listed); what was captured is kept
  captured    — every page and viewport was captured
"""
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from browser import DESKTOP, MOBILE, BrowserError, Renderer, read_cookie  # noqa: E402
from measure_page import MEASURE_JS  # noqa: E402

VIEWPORTS = {"desktop": DESKTOP, "mobile": MOBILE}
NAME = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
IDENTITY_JS = r"""(() => {
  const vis = e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const clear = c => !c || c === 'transparent' || /rgba\(.*,\s*0\)$/.test(c);
  const add = (o, k, w) => { o[k] = (o[k] || 0) + w; };
  const top = (o, n) => Object.entries(o).sort((a, b) => b[1] - a[1]).slice(0, n);
  const all = [...document.querySelectorAll('body, body *')].filter(vis);
  const bg = {}, ink = {}, fam = {};
  all.forEach(e => { const s = getComputedStyle(e); const r = e.getBoundingClientRect();
    if (!clear(s.backgroundColor)) add(bg, s.backgroundColor, Math.round(r.width * r.height / 100));
    if (!e.children.length) { const t = (e.innerText || '').trim(); if (t.length > 1) {
      add(ink, s.color, t.length); add(fam, s.fontFamily.split(',')[0].replace(/["']/g, '').trim(), t.length); } } });
  const filled = e => { for (let x = e; x && x !== document.documentElement; x = x.parentElement) {
      const c = getComputedStyle(x).backgroundColor; if (!clear(c)) return c; }
    return getComputedStyle(document.body).backgroundColor; };
  const first = sels => { for (const s of sels) { const e = document.querySelector(s); if (e && vis(e)) return e; } return null; };
  const chrome = {};
  [['header', ['#header', 'header', '.header']], ['nav', ['#block_top_menu', '#_desktop_top_menu', '.main-menu', 'nav']],
   ['footer', ['#footer', 'footer', '.footer']]].forEach(([k, sels]) => { const e = first(sels);
    chrome[k] = e ? {background: filled(e), color: getComputedStyle(e).color} : null; });
  const btn = {};
  document.querySelectorAll('.btn-primary, .button, .exclusive, .ajax_add_to_cart_button, .add-to-cart, ' +
    '[data-button-action="add-to-cart"], button[type=submit], input[type=submit]').forEach(e => { if (!vis(e)) return;
    const s = getComputedStyle(e); add(btn, [filled(e), s.color, Math.round(parseFloat(s.borderTopLeftRadius) || 0)].join('|'), 1); });
  const links = {};
  document.querySelectorAll('main a, #columns a, #content a, #wrapper a').forEach(e => { if (vis(e)) add(links, getComputedStyle(e).color, 1); });
  const h = first(['h1', 'h2', '.page-heading', '.h1']);
  const faces = document.fonts ? [...new Set([...document.fonts].filter(f => f.status === 'loaded').map(f => f.family.replace(/["']/g, '')))] : [];
  return {
    background_by_area: top(bg, 10), text_by_chars: top(ink, 8), fonts_by_chars: top(fam, 6),
    heading_font: h ? getComputedStyle(h).fontFamily : null,
    body_font: getComputedStyle(document.body).fontFamily,
    body_background: filled(document.body),
    chrome: chrome, buttons: top(btn, 5).map(([k, n]) => { const [b, c, r] = k.split('|');
      return {background: b, color: c, radius: +r, count: n}; }),
    links: top(links, 3), loaded_fonts: faces,
  };
})()"""
EXPRESSION = "(() => ({measures: %s, identity: %s}))()" % (MEASURE_JS, IDENTITY_JS)
RGB = re.compile(r"rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)(?:[,\s/]+([\d.]+))?\s*\)")


class Stop(Exception):
    def __init__(self, status, reason):
        super().__init__(status)
        self.status, self.reason = status, reason


def to_hex(color):
    """'rgb(31, 45, 61)' → '#1f2d3d'; anything else unchanged."""
    m = RGB.search(color or "")
    if not m:
        return color
    return "#%02x%02x%02x" % tuple(int(m.group(i)) for i in (1, 2, 3))


def hexify(value):
    if isinstance(value, str):
        return RGB.sub(lambda m: to_hex(m.group(0)), value)
    if isinstance(value, list):
        return [hexify(v) for v in value]
    if isinstance(value, dict):
        return {k: hexify(v) for k, v in value.items()}
    return value


def parse_pages(spec):
    pages = []
    for pair in spec.split():
        name, sep, path = pair.partition("=")
        if not sep or not NAME.match(name) or not path:
            raise Stop("bad-args", "--pages wants name=path pairs, got '%s'" % pair)
        pages.append((name, path))
    if not pages:
        raise Stop("bad-args", "--pages is empty: a capture of no page captures nothing")
    if len({n for n, _ in pages}) != len(pages):
        raise Stop("bad-args", "a page name is given twice in --pages")
    return pages


def join(base, path):
    if re.match(r"^[a-z]+://", path):
        return path
    return base.rstrip("/") + "/" + path.lstrip("/")


def merge_identity(per_page):
    """One identity for the shop: the weights of every desktop page added up."""
    sums = {"background_by_area": {}, "text_by_chars": {}, "fonts_by_chars": {}}
    for ident in per_page.values():
        for key, acc in sums.items():
            for value, weight in ident.get(key) or []:
                acc[value] = acc.get(value, 0) + weight
    merged = {k: sorted(v.items(), key=lambda kv: -kv[1])[:10] for k, v in sums.items()}
    merged["pages"] = per_page
    return merged


def main(argv):
    opts, flags, i = {}, set(), 0
    names = ("--base", "--pages", "--out", "--viewports", "--min-text", "--chrome", "--probe-cmd",
             "--cookie-file")
    while i < len(argv):
        if argv[i] == "--replace":
            flags.add("--replace")
            i += 1
        elif argv[i] in names and i + 1 < len(argv):
            opts[argv[i]] = argv[i + 1]
            i += 2
        else:
            raise Stop("bad-args", "unexpected argument %s" % argv[i])
    for need in ("--base", "--pages", "--out"):
        if not opts.get(need):
            raise Stop("bad-args", "%s is required" % need)
    pages = parse_pages(opts["--pages"])
    viewports = [v.strip() for v in opts.get("--viewports", "desktop,mobile").split(",") if v.strip()]
    if not viewports or any(v not in VIEWPORTS for v in viewports):
        raise Stop("bad-args", "--viewports is a list of desktop and/or mobile")
    try:
        min_text = int(opts.get("--min-text", "200"))
    except ValueError:
        raise Stop("bad-args", "--min-text is a number of characters")
    out = opts["--out"]
    if os.path.isdir(out) and os.listdir(out) and "--replace" not in flags:
        raise Stop("exists", "%s already holds a capture — a capture is never written over; give "
                   "another --out, or --replace if this one is really to be thrown away" % out)
    os.makedirs(out, exist_ok=True)
    if "--replace" in flags:
        # The capture thrown away goes whole: a screenshot of a page no longer captured, left next
        # to the new measures, would be looked at as if it were current.
        for f in os.listdir(out):
            if f.endswith(".png") or f in ("measures.json", "identity.json"):
                os.remove(os.path.join(out, f))
    is_file = opts["--base"].startswith("file://")
    measures = {"base": opts["--base"], "captured": datetime.date.today().isoformat(),
                "pages": {}}
    identity, bad = {}, []
    cookie = read_cookie(opts["--cookie-file"]) if opts.get("--cookie-file") else ""
    with Renderer(opts.get("--chrome", ""), opts.get("--probe-cmd", ""), cookie) as renderer:
        for name, path in pages:
            for vp in viewports:
                url = join(opts["--base"], path)
                res = renderer.render(url, VIEWPORTS[vp], EXPRESSION, png=True)
                value = res.get("value") or {}
                facts = value.get("measures") or {}
                status = int(res.get("status") or 0)
                chars = int(facts.get("text_chars") or 0)
                not_loaded = int(res.get("images_not_loaded") or 0)
                why = ""
                if res.get("error"):
                    why = "did not load: %s" % res["error"]
                elif not is_file and status != 200:
                    why = "HTTP %s" % (status or "unknown")
                elif chars < min_text:
                    why = "only %d characters of visible text (floor %d)" % (chars, min_text)
                elif not_loaded:
                    why = "%d image(s) still loading after the scroll: the shot shows them empty" % (
                        not_loaded)
                key = "%s/%s" % (name, vp)
                measures["pages"][key] = {"url": url, "status": status, "ok": not why,
                                          "why": why, "images_not_loaded": not_loaded,
                                          "measures": facts}
                if res.get("png"):
                    with open(os.path.join(out, "%s-%s.png" % (name, vp)), "wb") as fh:
                        fh.write(res["png"])
                if why:
                    bad.append("%s: %s" % (key, why))
                    print("  NOT-OK %-22s %s (%s)" % (key, why, url))
                else:
                    print("  ok     %-22s HTTP %s TEXT=%d TYPE_RATIO=%s OVERFLOW=%s" % (
                        key, status or "file", chars, facts.get("type_ratio"),
                        facts.get("overflow_x")))
                if vp == "desktop" and value.get("identity") and not why:
                    identity[name] = hexify(value["identity"])
    with open(os.path.join(out, "measures.json"), "w", encoding="utf-8") as fh:
        json.dump(measures, fh, indent=1, sort_keys=True)
    merged = merge_identity(identity)
    with open(os.path.join(out, "identity.json"), "w", encoding="utf-8") as fh:
        json.dump(merged, fh, indent=1, sort_keys=True)
    for color, weight in merged["background_by_area"][:5]:
        print("BACKGROUND %s %s" % (color, weight))
    for color, weight in merged["text_by_chars"][:3]:
        print("TEXT %s %s" % (color, weight))
    for family, weight in merged["fonts_by_chars"][:3]:
        print("FONT %s %s" % (family, weight))
    print("PAGES=%d VIEWPORTS=%d NOT_OK=%d OUT=%s" % (len(pages), len(viewports), len(bad), out))
    if bad:
        raise Stop("incomplete", "%d page(s) not captured as a page: %s" % (len(bad), "; ".join(bad)))
    return "captured"


if __name__ == "__main__":
    try:
        status = main(sys.argv[1:])
    except (Stop, BrowserError) as stop:
        print("STATUS: %s (%s)" % (stop.status, stop.reason))
        sys.exit(1)
    print("STATUS: %s" % status)
    sys.exit(0)
