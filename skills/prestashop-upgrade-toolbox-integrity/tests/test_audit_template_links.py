#!/usr/bin/env python3
"""Tests for audit_template_links — no network, no server, no container.

Every control in this ecosystem ships with its proven failure case
(prestashop-upgrade-toolbox-core/references/control-self-audit.md). These cases exist to show the
control going RED, not merely green. Two of them matter more than the rest:

* `test_no_coverage_is_a_failure` — the defect this extraction fixed. The original returned
  success when no page could be compared: an unreachable reference site produced "no difference
  found". A control that stays green against a dead site is not a control.
* `test_accepts_redirects` — the false-alarm side. A control that cries wolf on a correct run
  gets a successful cutover cancelled, which costs as much as a missed regression.
* `test_redirect_to_home_is_a_loss` — the other side of the same coin. A shop that 301s a whole
  family of legacy URLs to its homepage has DROPPED them; following the redirect would score
  that as a 200 and call the migration lossless.
* `test_long_navigation_label_is_reported` — the cap that hid a legal footer link. A 29-character
  "Conditions générales de vente" used to be filtered out as "dynamic content".

Run: python3 test_audit_template_links.py
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

import audit_template_links as atl  # noqa: E402

HOME_SOURCE = """
<html><body>
  <a href="/en/">Home</a>
  <a href="/en/contact">Contact</a>
  <a href="/en/content/1-delivery">Delivery</a>
  <a href="/en/12-some-very-long-product-title-that-is-content">A very long product title here</a>
  <a href="/en/content/4-terms">Conditions générales de vente</a>
  <a href="https://example.invalid/somewhere">Partner</a>
  <a href="mailto:someone@example.invalid">Mail us</a>
  <a href="#top">Top</a>
</body></html>
"""

# Same page, rebuilt: the Contact entry point is gone.
HOME_TARGET_MISSING_CONTACT = """
<html><body>
  <a href="/en/">Home</a>
  <a href="/en/content/1-delivery">Delivery</a>
</body></html>
"""

# Same page, faithfully rebuilt: every navigation label survives. The product title differs
# (dynamic content) and the outbound links are still there — this is what "nothing lost" looks
# like on a real rebuild, and the control must call it clean.
HOME_TARGET_COMPLETE = """
<html><body>
  <a href="/en/">Home</a>
  <a href="/en/contact">Contact</a>
  <a href="/en/content/1-delivery">Delivery</a>
  <a href="/en/98-another-product">A different product title entirely</a>
  <a href="/en/content/4-terms">Conditions générales de vente</a>
  <a href="https://example.invalid/somewhere">Partner</a>
  <a href="mailto:someone@example.invalid">Mail us</a>
</body></html>
"""


def fetcher(pages):
    """pages: {url -> (code, body)}; anything unlisted answers 0 (unreachable)."""
    return lambda url: pages.get(url, (0, ""))


def statuser(codes, default=200):
    """codes: {url -> code} or {url -> (code, location)}; unlisted urls answer `default`."""
    def _s(url):
        v = codes.get(url, default)
        return v if isinstance(v, tuple) else (v, None)
    return _s


SILENT = lambda *_a, **_k: None  # noqa: E731


class TestLinkExtraction(unittest.TestCase):
    def test_drops_technical_and_oversized_labels(self):
        got = dict((l, h) for l, h in atl.links(HOME_SOURCE))
        self.assertIn("Contact", got)
        self.assertNotIn("Top", got, "in-page anchors are not navigation")
        self.assertIn("A very long product title here", got,
                      "long labels are collected; the filtering is applied at comparison time")

    def test_content_hrefs_are_recognised_by_destination(self):
        self.assertTrue(atl.is_content_href("/en/12-some-product"))
        self.assertTrue(atl.is_content_href("/index.php?id_product=12&controller=product"))
        self.assertTrue(atl.is_content_href("/news/article/something-4321.html"))
        self.assertFalse(atl.is_content_href("/en/contact"))
        self.assertFalse(atl.is_content_href("/en/"))

    def test_cms_pages_are_navigation_not_content(self):
        """🔴 CMS URLs are id-bearing too, and they are exactly the links a rebuilt footer loses."""
        self.assertFalse(atl.is_content_href("/en/content/4-terms"))
        self.assertFalse(atl.is_content_href("/index.php?id_cms=4&controller=cms"))

    def test_redirect_target_detection(self):
        self.assertTrue(atl.redirect_lands_home("https://shop.example/"))
        self.assertTrue(atl.redirect_lands_home("/index.php"))
        self.assertFalse(atl.redirect_lands_home("/en/contact"))
        self.assertFalse(atl.redirect_lands_home(None))

    def test_internal_path_excludes_third_parties(self):
        self.assertEqual(atl.internal_path("/en/contact", "shop.example"), "/en/contact")
        self.assertEqual(atl.internal_path("https://shop.example/en/x", "shop.example"), "/en/x")
        self.assertIsNone(atl.internal_path("https://other.example/x", "shop.example"))
        self.assertIsNone(atl.internal_path("mailto:a@b.example", "shop.example"))

    def test_query_string_is_kept(self):
        self.assertEqual(atl.internal_path("/search?q=x", "shop.example"), "/search?q=x")


class TestVerdicts(unittest.TestCase):
    def _run(self, source_body, target_body, codes=None, pages=("/en/",)):
        s, t = "https://ref.example", "http://localhost:8080"
        fetch = fetcher({t + "/en/": (200, target_body), s + "/en/": (200, source_body)})
        return atl.audit(s, t, list(pages), fetch, statuser(codes or {}), out=SILENT)

    def test_clean_when_nothing_lost(self):
        _, token, code = self._run(HOME_SOURCE, HOME_TARGET_COMPLETE)
        self.assertEqual((token, code), ("clean", 0))

    def test_lost_navigation_label_is_a_difference(self):
        report, token, code = self._run(HOME_SOURCE, HOME_TARGET_MISSING_CONTACT)
        self.assertEqual((token, code), ("differences", 1))
        self.assertIn("Contact", report["lost_labels"]["/en/"])

    def test_long_labels_are_not_reported_as_lost(self):
        """Dynamic content varies by nature: reporting it would drown the real finding."""
        report, _, _ = self._run(HOME_SOURCE, HOME_TARGET_COMPLETE)
        self.assertEqual(report["lost_labels"]["/en/"], [],
                         "the long product title must not be reported")

    def test_broken_destination_is_a_difference(self):
        codes = {"http://localhost:8080/en/content/1-delivery": 404}
        report, token, code = self._run(HOME_SOURCE, HOME_TARGET_COMPLETE, codes)
        self.assertEqual((token, code), ("differences", 1))
        self.assertEqual(report["broken_destinations"]["/en/"],
                         [("/en/content/1-delivery", 404)])

    def test_accepts_redirects(self):
        """301/302 is a legitimate answer on a migration — flagging it is a false alarm."""
        codes = {"http://localhost:8080/en/contact": (301, "/en/nous-contacter"),
                 "http://localhost:8080/en/content/1-delivery": (302, "/en/livraison")}
        _, token, code = self._run(HOME_SOURCE, HOME_TARGET_COMPLETE, codes)
        self.assertEqual((token, code), ("clean", 0))

    def test_redirect_to_home_is_a_loss(self):
        """🔴 A 301 to the homepage is a dropped route, not a preserved one. Following the
        redirect — which urllib does by default — would report 200 and call it clean."""
        codes = {"http://localhost:8080/en/content/1-delivery": (301, "/")}
        report, token, code = self._run(HOME_SOURCE, HOME_TARGET_COMPLETE, codes)
        self.assertEqual((token, code), ("differences", 1))
        self.assertEqual(report["broken_destinations"]["/en/"],
                         [("/en/content/1-delivery", "301 -> home")])

    def test_long_navigation_label_is_reported(self):
        """🔴 The cap that hid a legal footer link: 29 characters, dropped as 'content'."""
        target = HOME_TARGET_COMPLETE.replace(
            '  <a href="/en/content/4-terms">Conditions générales de vente</a>\n', "")
        report, token, code = self._run(HOME_SOURCE, target)
        self.assertEqual((token, code), ("differences", 1))
        self.assertIn("Conditions générales de vente", report["lost_labels"]["/en/"],
                      "a 29-character legal footer label must be reported as lost")

    def test_third_party_destinations_are_not_replayed(self):
        codes = {"http://localhost:8080/somewhere": 404}
        _, token, _ = self._run(HOME_SOURCE, HOME_TARGET_COMPLETE, codes)
        self.assertEqual(token, "clean", "a partner link must not be replayed on the target")


class TestCoverage(unittest.TestCase):
    def test_no_coverage_is_a_failure(self):
        """🔴 The defect this extraction fixed: nothing compared must never read as 'clean'."""
        s, t = "https://ref.example", "http://localhost:8080"
        fetch = fetcher({})  # both sides unreachable
        report, token, code = atl.audit(s, t, ["/en/"], fetch, statuser({}), out=SILENT)
        self.assertEqual((token, code), ("no-coverage", 1))
        self.assertEqual(report["pages_compared"], 0)

    def test_one_page_down_does_not_hide_the_others(self):
        s, t = "https://ref.example", "http://localhost:8080"
        fetch = fetcher({
            t + "/en/": (200, HOME_TARGET_MISSING_CONTACT),
            s + "/en/": (200, HOME_SOURCE),
            # /fr/ is missing from both sides on purpose
        })
        report, token, code = atl.audit(s, t, ["/en/", "/fr/"], fetch, statuser({}), out=SILENT)
        self.assertEqual((token, code), ("differences", 1))
        self.assertEqual(report["pages_compared"], 1)
        self.assertEqual(report["pages_given"], 2,
                         "the run must expose that it covered less than it was asked")

    def test_a_page_not_compared_is_never_clean(self):
        # The product template answers 500 on the target, the home is identical: not "clean".
        s, t = "https://ref.example", "http://localhost:8080"
        fetch = fetcher({t + "/en/": (200, HOME_SOURCE), s + "/en/": (200, HOME_SOURCE),
                         s + "/en/product": (200, HOME_SOURCE), t + "/en/product": (500, "")})
        report, token, code = atl.audit(s, t, ["/en/", "/en/product"], fetch, statuser({}),
                                        out=SILENT)
        self.assertEqual((token, code), ("incomplete", 1))

    def test_sample_size_is_reported(self):
        lines = []
        s, t = "https://ref.example", "http://localhost:8080"
        fetch = fetcher({t + "/en/": (200, HOME_TARGET_COMPLETE), s + "/en/": (200, HOME_SOURCE)})
        atl.audit(s, t, ["/en/"], fetch, statuser({}), out=lines.append)
        self.assertTrue(any("PAGES_COMPARED=1" in l for l in lines))
        self.assertTrue(any("DESTINATIONS_REPLAYED=" in l for l in lines))
        self.assertTrue(any("DROPPED_AS_CONTENT=" in l for l in lines),
                        "the filtering must never be silent")


class TestCli(unittest.TestCase):
    def test_missing_pages_is_bad_args(self):
        self.assertEqual(atl.main(["--source", "https://a.example", "--target", "http://b"]), 1)

    def test_missing_urls_is_bad_args(self):
        self.assertEqual(atl.main(["--pages", "/en/"]), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
