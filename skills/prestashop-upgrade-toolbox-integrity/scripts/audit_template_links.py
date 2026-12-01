#!/usr/bin/env python3
"""Compare the OUTGOING LINKS OF EACH TEMPLATE between a reference site and a rebuilt one.

Why this exists: a URL inventory proves that no *indexed page* is lost. It never proves that no
*navigation element* disappeared. Those are two different questions, and the second is how a
header link vanishes from a rebuilt front while every other check stays green — the page still
exists and still answers 200, only its entry point is gone. That gap is normally caught by a
human looking at the site, which is far too late.

Two comparisons, deliberately complementary:

1. LABELS — the set of link texts on each page, reference vs target. A label present on the
   reference and absent on the target is a lost navigation element. Labels are compared, not
   URLs: routes legitimately change between major versions, a menu wording does not.
2. DESTINATIONS — every internal link of the reference is replayed on the target at the same
   path. Anything but 200 or a redirect that lands somewhere real is a route the reference
   exposes and the target does not serve. Redirects are NOT followed: they are read. A rebuilt
   shop that 301s a whole family of legacy URLs to its homepage answers 200 at the end of the
   chain, so following the redirect would score the loss as a success — the classic way a
   migration "keeps" URLs it has actually dropped.

Pick ONE page per TEMPLATE (home, category, product, CMS, contact, cart, account…) in EVERY
language: the template carries the navigation, and a broken template breaks all its pages. A
content sample tells you nothing here.

CONTAINMENT: read-only public GETs, an identifying User-Agent, a pause between requests. No
writes, no form submitted, no cart or account parameter followed. Never point --source at a live
shop without telling its owner.

Reading the result: noise is expected and must be TRIAGED, not ignored — product and article
names vary by nature; the same function may carry different wording; a link may have been removed
on purpose. The rule: a missing label is a regression only if its destination is reachable by no
other path. Verify the destination before concluding.

Two counters exist so the filtering is never silent: DROPPED_AS_CONTENT is the labels excluded
because every destination they carried was an id-bearing content URL, DROPPED_BY_CAP the ones
excluded only for being longer than --max-label. A non-zero DROPPED_BY_CAP is a prompt to raise
the cap, not a result — that is how a 29-character legal footer link went missing unreported.

Output is KEY=VALUE lines plus a final STATUS: line.

STATUS values:
    bad-args     — missing argument, or no page given
    no-coverage  — not one page could be compared (both sides 200): nothing was verified
    incomplete   — at least one page could not be compared: its template was not checked
    differences  — at least one lost label or broken destination (listed; triage them)
    clean        — every page compared, no difference

The HTTP accessors are injected (`fetch`/`status` parameters) so the verdict logic is testable
without a network, a server or a container — see ../tests/test_audit_template_links.py.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

LINK_RE = re.compile(r'<a\b[^>]*?href\s*=\s*"([^"]*)"[^>]*>(.*?)</a>', re.I | re.S)

# Navigation labels are short, but not THAT short: "Conditions générales de vente" is 29
# characters and "Terms and conditions of use" 27. A cap of 28 silently dropped the CGV entry
# point — a legally-required footer link, i.e. exactly what this control exists to catch. The cap
# is a last resort; content is recognised by its DESTINATION first (see is_content_href), which
# does not depend on how a shop words its menu or which language it is in.
DEFAULT_MAX_LABEL = 45

# A destination that carries a catalogue id is dynamic by construction: PrestaShop serves
# products, categories, brands and suppliers at id-bearing paths (/12-slug, ?id_product=12)
# whatever the friendly-URL settings, and their labels are product and category NAMES — the
# dynamic blocks that vary between two shops by nature.
CATALOGUE_HREF_RE = re.compile(
    r"(?:^|/)\d+[-_/]"                                    # /12-slug, /12_slug, /12/…
    r"|-\d+\.html$"                                       # legacy article-id formats
    r"|[?&]id_(?:product|category|manufacturer|supplier)=\d+",
    re.I,
)

# 🔴 CMS pages are the exception, and getting this wrong hides the finding that matters. They are
# ALSO served at an id-bearing path (/content/4-terms), but they are editorial NAVIGATION — legal
# notice, terms, delivery, about — not a dynamic block. A shop has a handful of them and their
# labels do not change because it migrated. Treating them as catalogue noise is how a
# "Conditions générales de vente" footer link disappears without a word.
CMS_HREF_RE = re.compile(r"/content/|[?&]id_cms=|controller=cms", re.I)

# The status codes a replayed destination may answer with. A redirect is legitimate on a
# migration; where it LANDS is the question, and redirect_lands_home answers it.
ACCEPTED_CODES = (200,)
REDIRECT_CODES = (301, 302, 303, 307, 308)
# A redirect whose target is one of these is not a preserved route, it is a lost one.
HOME_PATHS = ("", "/", "/index.php")


def links(doc: str) -> list[tuple[str, str]]:
    """(normalised label, href) pairs; empty labels and technical links dropped."""
    out = []
    for href, inner in LINK_RE.findall(doc):
        label = html.unescape(re.sub(r"<[^>]+>", " ", inner))
        label = re.sub(r"\s+", " ", label).strip()
        href = href.strip()
        if not label or len(label) > 80:
            continue  # decorative anchor, or a whole block wrapped in a link
        if href.startswith(("#", "javascript:", "data:")):
            continue
        out.append((label, href))
    return out


def is_content_href(href: str) -> bool:
    """True when the destination is a catalogue item, i.e. the label is dynamic by nature.

    CMS pages are deliberately excluded even though their URLs are id-bearing too: they are
    navigation, and they are the ones a rebuilt footer loses.
    """
    href = href or ""
    if CMS_HREF_RE.search(href):
        return False
    return bool(CATALOGUE_HREF_RE.search(href))


def redirect_lands_home(location: str | None) -> bool:
    """A redirect to the site root is a dropped route dressed up as a preserved one."""
    if not location:
        return False
    return urllib.parse.urlparse(location).path in HOME_PATHS


def internal_path(href: str, source_host: str) -> str | None:
    """Internal path, or None when the link leaves the site."""
    if href.startswith(("mailto:", "tel:")):
        return None
    p = urllib.parse.urlparse(href)
    if p.netloc and p.netloc != source_host:
        return None  # third-party domain
    return p.path + (("?" + p.query) if p.query else "")


def http_fetch(url: str, ua: str) -> tuple[int, str]:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": ua})
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception as e:  # unreachable host, TLS failure, timeout…
        return 0, "ERROR %s" % e


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Read redirects instead of following them — see the module docstring."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def http_status(url: str, ua: str) -> tuple[int, str | None]:
    """(status code, Location header or None). Redirects are NOT followed."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": ua}, method="GET")
        with _OPENER.open(req, timeout=60) as r:
            return r.status, r.headers.get("Location")
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Location") if e.headers else None
    except Exception:
        return 0, None


def audit(source, target, pages, fetch, status, max_label=DEFAULT_MAX_LABEL,
          pause=0.0, out=print):
    """Run the comparison. Returns (report, status_token, exit_code)."""
    source_host = urllib.parse.urlparse(source).netloc
    report = {"source": source, "target": target, "pages": [],
              "lost_labels": {}, "broken_destinations": {}}
    compared = 0

    for page in pages:
        code_t, doc_t = fetch(target + page)
        if pause:
            time.sleep(pause)
        code_s, doc_s = fetch(source + page)
        if pause:
            time.sleep(pause)
        out("PAGE=%s SOURCE_HTTP=%s TARGET_HTTP=%s" % (page, code_s, code_t))
        if code_t != 200 or code_s != 200:
            # Not a pass: a page that could not be compared was not verified.
            out("  NOT_COMPARED (one side did not answer 200)")
            report["pages"].append(
                {"page": page, "source": code_s, "target": code_t, "compared": False})
            continue
        compared += 1

        labels_t = {l for l, _ in links(doc_t)}
        source_links = links(doc_s)
        labels_s = {l for l, _ in source_links}
        hrefs_by_label: dict[str, list[str]] = {}
        for l, h in source_links:
            hrefs_by_label.setdefault(l, []).append(h)

        lost_nav, dropped_content, dropped_cap = [], 0, 0
        for l in sorted(labels_s - labels_t):
            # Destination first: it does not depend on the shop's wording or its language.
            if hrefs_by_label.get(l) and all(is_content_href(h) for h in hrefs_by_label[l]):
                dropped_content += 1
                continue
            if len(l) > max_label:
                dropped_cap += 1
                continue
            lost_nav.append(l)
        out("  LABELS_SOURCE=%d LABELS_TARGET=%d LOST_NAV=%d "
            "DROPPED_AS_CONTENT=%d DROPPED_BY_CAP=%d"
            % (len(labels_s), len(labels_t), len(lost_nav), dropped_content, dropped_cap))
        if dropped_cap:
            out("    note: %d lost label(s) exceeded --max-label=%d and were NOT reported; "
                "raise it if a navigation wording is that long" % (dropped_cap, max_label))
        for l in lost_nav[:25]:
            out("    lost label: %s" % l)
        if len(lost_nav) > 25:
            out("    … and %d more (see the report)" % (len(lost_nav) - 25))
        report["lost_labels"][page] = lost_nav

        paths = []
        for _, href in source_links:
            p = internal_path(href, source_host)
            if p and p not in paths:
                paths.append(p)
        broken = []
        for p in paths:
            code, location = status(target + p)
            if code in REDIRECT_CODES:
                # A redirect is fine; a redirect to the homepage is a dropped route.
                if redirect_lands_home(location):
                    broken.append((p, "%s -> home" % code))
            elif code not in ACCEPTED_CODES:
                broken.append((p, code))
            if pause:
                time.sleep(pause / 3)
        out("  DESTINATIONS_REPLAYED=%d BROKEN=%d" % (len(paths), len(broken)))
        for p, c in broken[:20]:
            out("    broken destination: %s -> HTTP %s" % (p, c))
        if len(broken) > 20:
            out("    … and %d more (see the report)" % (len(broken) - 20))
        report["broken_destinations"][page] = broken
        report["pages"].append(
            {"page": page, "source": code_s, "target": code_t, "compared": True,
             "lost_labels": len(lost_nav), "broken_destinations": len(broken)})

    lost_total = sum(len(v) for v in report["lost_labels"].values())
    broken_total = sum(len(v) for v in report["broken_destinations"].values())
    report["pages_given"] = len(pages)
    report["pages_compared"] = compared
    report["lost_labels_total"] = lost_total
    report["broken_destinations_total"] = broken_total

    # The sample size is printed next to the result, and n = 0 is a coverage failure: a run that
    # compared nothing must never read as "no difference found".
    out("PAGES_GIVEN=%d PAGES_COMPARED=%d" % (len(pages), compared))
    out("LOST_LABELS=%d BROKEN_DESTINATIONS=%d" % (lost_total, broken_total))
    if compared == 0:
        return report, "no-coverage", 1
    if lost_total or broken_total:
        return report, "differences", 1
    if compared < len(pages):
        # A template that could not be compared (an error page on either side) is a template
        # nobody checked: "clean" would vouch for it.
        return report, "incomplete", 1
    return report, "clean", 0


def main(argv=None):
    p = argparse.ArgumentParser(add_help=True)
    p.add_argument("--source", required=False)
    p.add_argument("--target", required=False)
    p.add_argument("--pages", required=False,
                   help="space-separated paths: one per template, per language")
    p.add_argument("--out", default="./audit-template-links")
    p.add_argument("--ua", default="prestashop-upgrade-toolbox-audit/1.0")
    p.add_argument("--max-label", type=int, default=DEFAULT_MAX_LABEL)
    a = p.parse_args(argv)

    if not a.source or not a.target:
        print("STATUS: bad-args (--source and --target are both required)")
        return 1
    pages = (a.pages or "").split()
    if not pages:
        print("STATUS: bad-args (--pages is required: one representative page per template, "
              "per language)")
        return 1

    print("SOURCE=%s" % a.source)
    print("TARGET=%s" % a.target)
    report, token, code = audit(
        a.source, a.target, pages,
        fetch=lambda u: http_fetch(u, a.ua),
        status=lambda u: http_status(u, a.ua),
        max_label=a.max_label, pause=0.4)

    os.makedirs(a.out, exist_ok=True)
    path = os.path.join(a.out, "report.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print("REPORT=%s" % path)

    messages = {
        "no-coverage": "no page could be compared — nothing was verified",
        "incomplete": "a page could not be compared (not 200 on both sides): its template was "
                      "not checked",
        "differences": ("triage each one: noise / different wording / deliberate removal / real "
                        "regression — a missing label is a regression only if its destination is "
                        "reachable by no other path"),
        "clean": "",
    }
    msg = messages[token]
    print("STATUS: %s%s" % (token, " (%s)" % msg if msg else ""))
    return code


if __name__ == "__main__":
    sys.exit(main())
