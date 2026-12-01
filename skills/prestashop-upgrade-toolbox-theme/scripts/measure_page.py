#!/usr/bin/env python3
"""Compare the form of the new storefront with the old one, measured on both renders.

The form polish loop needs facts, not impressions: how big the largest title is against the
running text, whether the bands share one spacing, whether blocks share one radius, whether images
share one aspect ratio, whether the page scrolls sideways on a phone. capture.py measures each page
it renders with MEASURE_JS below (the old shop, the HTML templates, the new shop after each round)
and writes measures.json; this script compares two of them.

The yardstick is THE OLD SHOP, not a generic band: a migration reproduces a storefront the merchant
already sells with, so a measure is "right" when it is close to what the old page measured. Two
rules hold whatever the old shop did, because they are defects, not style: no horizontal scroll at
375 px, exactly one <h1> per page.

A page whose content is missing on one side is not a form defect. When the target shows far fewer
images than the old page (product photos not copied yet, a page builder's content absent), its
rhythm and image ratios cannot match whatever the CSS does: the page is reported CONTENT-GAP and
those two measures are left out of its comparison, so the polish loop does not spend rounds on
them. The other measures still count.

🔴 A comparison against a hollow measure says nothing. A page that answered an error, a page with
   almost no text, a capture of the wrong environment: each gives numbers, and two of them compare
   "close". A side whose page is marked not ok (capture.py records why) is refused, and a
   comparison where no page and viewport is common to both sides is no-coverage.

Usage:
  measure_page.py compare --reference <measures.json> --target <measures.json>
                          [--ratio-tolerance <percent>] [--share-tolerance <points>]

  --ratio-tolerance  how far type_ratio and content_width may move, in percent (default 20)
  --share-tolerance  how far the *_dominance and rhythm shares may move, in points (default 15)

Measures (per page and viewport):
  type_ratio             largest short text ÷ the running-text size
  rhythm_regularity      share of full-width bands sharing the most common vertical padding
  radius_main / radius_dominance   the most common corner radius of blocks, and its share
  image_ratio_dominance  share of images sharing the most common aspect ratio
  content_width          the most common width of wide blocks, px
  families               number of font families in running text
  overflow_x             the page is wider than the viewport (a horizontal scroll)
  h1                     number of <h1> elements

STATUS values:
  bad-args     — missing argument, unreadable or malformed measures file, bad tolerance
  hollow       — a page of one side is marked not ok (error status, too little text): listed
  no-coverage  — no page and viewport measured on both sides
  drift        — at least one measure is outside its tolerance, or a defect is present (listed)
  close        — every common measure is within tolerance and no defect is present
"""
import json
import sys

MEASURE_JS = r"""(() => {
  const vis = e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const all = [...document.querySelectorAll('body *')].filter(vis);
  let maxFs = 0;
  all.forEach(e => { const t = (e.innerText || '').trim();
    if (!t || t.length < 3 || t.length > 90) return;
    const f = parseFloat(getComputedStyle(e).fontSize); if (f > maxFs) maxFs = f; });
  const leaf = [];
  all.forEach(e => { if (e.children.length) return; const t = (e.innerText || '').trim();
    if (!t || t.length < 3) return; const s = getComputedStyle(e);
    const f = Math.round(parseFloat(s.fontSize)); if (f < 10) return;
    leaf.push({f, ff: s.fontFamily.split(',')[0].replace(/["']/g, '').trim(), len: t.length}); });
  const byChars = {}; leaf.forEach(t => byChars[t.f] = (byChars[t.f] || 0) + t.len);
  const body = +(Object.entries(byChars).sort((a, b) => b[1] - a[1])[0] || [16])[0];
  const W = innerWidth;
  const cand = all.filter(e => { const r = e.getBoundingClientRect();
    return r.width >= W * 0.9 && r.height >= 120 && r.height < innerHeight * 4; });
  const secs = [...document.querySelectorAll('section')].filter(e => vis(e) && e.getBoundingClientRect().height > 120);
  const bands = secs.length > 2 ? secs : cand.filter(e => !cand.some(o => o !== e && o.contains(e)));
  const top = o => Object.entries(o).sort((a, b) => b[1] - a[1])[0];
  const pads = {}; bands.forEach(e => { const s = getComputedStyle(e);
    const k = Math.round(parseFloat(s.paddingTop)) + '/' + Math.round(parseFloat(s.paddingBottom));
    pads[k] = (pads[k] || 0) + 1; });
  const rad = {}; all.forEach(e => { const b = e.getBoundingClientRect(); if (b.width < 60 || b.height < 30) return;
    const s = getComputedStyle(e);
    if (s.backgroundColor === 'rgba(0, 0, 0, 0)' && s.borderTopWidth === '0px' && e.tagName !== 'IMG') return;
    const v = Math.round(parseFloat(s.borderTopLeftRadius) || 0); rad[v] = (rad[v] || 0) + 1; });
  const radTot = Object.values(rad).reduce((a, b) => a + b, 0);
  const ratios = {}; [...document.querySelectorAll('img')].forEach(e => { if (!vis(e)) return;
    const r = e.getBoundingClientRect(); if (r.width < 100 || !r.height) return;
    const k = (r.width / r.height).toFixed(1); ratios[k] = (ratios[k] || 0) + 1; });
  const imgTot = Object.values(ratios).reduce((a, b) => a + b, 0);
  const wdt = {}; all.forEach(e => { const x = Math.round(e.getBoundingClientRect().width);
    if (x > Math.min(700, W * 0.8) && x <= W) { const b = Math.round(x / 20) * 20; wdt[b] = (wdt[b] || 0) + 1; } });
  const text = (document.body.innerText || '').replace(/\s+/g, ' ').trim();
  return {
    type_ratio: +(maxFs / body).toFixed(2), body_font_px: body,
    families: [...new Set(leaf.map(t => t.ff))].length,
    bands: bands.length,
    rhythm_regularity: bands.length ? Math.round(100 * top(pads)[1] / bands.length) : null,
    radius_main: radTot ? +top(rad)[0] : null,
    radius_dominance: radTot ? Math.round(100 * top(rad)[1] / radTot) : null,
    image_ratio_dominance: imgTot ? Math.round(100 * top(ratios)[1] / imgTot) : null,
    images: imgTot,
    content_width: +((top(wdt) || [0])[0]),
    overflow_x: document.documentElement.scrollWidth > W + 1,
    h1: document.querySelectorAll('h1').length,
    text_chars: text.length,
  };
})()"""

RATIO = ("type_ratio", "content_width")
# Measures that depend on the content being there: left out of a page with a content gap.
CONTENT_BOUND = ("rhythm_regularity", "image_ratio_dominance")
GAP_MIN_IMAGES = 3
SHARE = ("rhythm_regularity", "radius_dominance", "image_ratio_dominance")


class Stop(Exception):
    def __init__(self, status, reason):
        super().__init__(status)
        self.status, self.reason = status, reason


def load(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        pages = data["pages"]
        if not isinstance(pages, dict):
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError):
        raise Stop("bad-args", "%s is not a measures.json written by capture.py" % path)
    return data


def number(value, what):
    try:
        out = float(value)
    except ValueError:
        raise Stop("bad-args", "%s '%s' is not a number" % (what, value))
    if out < 0:
        raise Stop("bad-args", "%s cannot be negative" % what)
    return out


def compare(ref, tgt, ratio_tol, share_tol):
    hollow = ["%s %s: %s" % (side, key, m.get("why", "not ok"))
              for side, data in (("reference", ref), ("target", tgt))
              for key, m in sorted(data["pages"].items()) if not m.get("ok")]
    if hollow:
        for line in hollow:
            print("  HOLLOW %s" % line)
        raise Stop("hollow", "%d page(s) measured on an error or an empty page" % len(hollow))
    common = sorted(set(ref["pages"]) & set(tgt["pages"]))
    if not common:
        raise Stop("no-coverage", "no page and viewport measured on both sides")
    drift = gaps = 0
    for key in common:
        r, t = ref["pages"][key]["measures"], tgt["pages"][key]["measures"]
        notes = []
        content_gap = (r.get("images") or 0) >= GAP_MIN_IMAGES and \
            (t.get("images") or 0) * 2 < r["images"]
        if content_gap:
            gaps += 1
            print("  CONTENT-GAP %-16s images %s→%s: %s left out" % (
                key, r.get("images"), t.get("images"), ", ".join(CONTENT_BOUND)))
        for name in RATIO:
            if r.get(name) and t.get(name) is not None:
                gap = 100.0 * abs(t[name] - r[name]) / r[name]
                if gap > ratio_tol:
                    notes.append("%s %s→%s (%.0f%%)" % (name, r[name], t[name], gap))
        for name in SHARE:
            if content_gap and name in CONTENT_BOUND:
                continue
            if r.get(name) is not None and t.get(name) is not None:
                if abs(t[name] - r[name]) > share_tol:
                    notes.append("%s %s→%s" % (name, r[name], t[name]))
        if r.get("radius_main") is not None and t.get("radius_main") is not None and \
                abs(t["radius_main"] - r["radius_main"]) > 2:
            notes.append("radius_main %spx→%spx" % (r["radius_main"], t["radius_main"]))
        if r.get("families") is not None and t.get("families") is not None and \
                t["families"] > r["families"] + 1:
            notes.append("families %s→%s" % (r["families"], t["families"]))
        # Defects whatever the old shop did.
        if t.get("overflow_x"):
            notes.append("DEFECT horizontal scroll")
        if t.get("h1") != 1:
            notes.append("DEFECT %s <h1>" % t.get("h1"))
        if notes:
            drift += 1
            print("  DRIFT %-22s %s" % (key, "; ".join(notes)))
        else:
            print("  close %-22s type_ratio %s/%s radius %s/%s" % (
                key, r.get("type_ratio"), t.get("type_ratio"), r.get("radius_main"),
                t.get("radius_main")))
    only = sorted(set(ref["pages"]) ^ set(tgt["pages"]))
    print("COMPARED=%d DRIFT=%d CONTENT_GAPS=%d ONLY_ONE_SIDE=%s" % (
        len(common), drift, gaps, ",".join(only) or "-"))
    if drift:
        raise Stop("drift", "%d of %d page(s) drift from the old shop or carry a defect"
                   % (drift, len(common)))
    return "close"


def main(argv):
    if not argv or argv[0] != "compare":
        raise Stop("bad-args", "give a command: compare")
    opts, i = {}, 1
    names = ("--reference", "--target", "--ratio-tolerance", "--share-tolerance")
    while i < len(argv):
        if argv[i] not in names or i + 1 >= len(argv):
            raise Stop("bad-args", "unexpected argument %s" % argv[i])
        opts[argv[i]] = argv[i + 1]
        i += 2
    if not opts.get("--reference") or not opts.get("--target"):
        raise Stop("bad-args", "compare needs --reference and --target")
    return compare(load(opts["--reference"]), load(opts["--target"]),
                   number(opts.get("--ratio-tolerance", "20"), "--ratio-tolerance"),
                   number(opts.get("--share-tolerance", "15"), "--share-tolerance"))


if __name__ == "__main__":
    try:
        status = main(sys.argv[1:])
    except Stop as stop:
        print("STATUS: %s (%s)" % (stop.status, stop.reason))
        sys.exit(1)
    print("STATUS: %s" % status)
    sys.exit(0)
