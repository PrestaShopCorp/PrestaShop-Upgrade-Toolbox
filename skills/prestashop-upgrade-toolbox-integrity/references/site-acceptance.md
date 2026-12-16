# Site acceptance — seven axes

Covers the **site itself**: what the visitor sees, what a search engine sees, what the merchant
uses. Access continuity, personal data and secrets are in
[access-and-data-checks.md](access-and-data-checks.md).

Every axis below exists because a missing control once let something through.

---

## Axis A — Template links (reference vs rebuilt)

The most productive axis, and the one that gets skipped. You do not compare URLs — they change
legitimately between major versions — you compare **link labels**: a menu wording does not change
because the shop migrated.

**Method.** One representative page per **template** (home, category, product, CMS, contact,
blog, cart, account), in **every language** — the template carries the navigation, and a broken
template breaks all its pages. Extract the (label, href) pairs from both sides. Labels present on
the reference and absent on the target are regression candidates. Then **replay every internal
destination of the reference on the target**: anything but a 200, or a redirect that lands
somewhere real, is a route the reference exposes and the target does not serve.

Implementation: `scripts/audit_template_links.py`.

> 🔴 **Redirects are read, not followed.** A rebuilt shop that 301s a whole family of legacy URLs
> to its homepage answers 200 at the end of the chain, so a client that follows redirects — which
> is the default almost everywhere — scores the loss as a success. That is the most common way a
> migration reports "we kept the URLs" about URLs it dropped.
>
> 🔴 **Filtering by label length is a last resort, and it must be visible.** "Conditions générales
> de vente" is 29 characters; a cap set at 28 silently drops the CGV footer link — a
> legally-required entry point, i.e. exactly what this axis exists to catch. Content is recognised
> by its **destination** instead (an id-bearing catalogue URL), with one deliberate exception: CMS
> pages are id-bearing too (`/content/4-terms`) and they are *navigation*, not dynamic blocks. The
> run prints `DROPPED_AS_CONTENT` and `DROPPED_BY_CAP` so the filtering is never silent.

**Reading the result without drowning.** The noise is real and must be triaged, not ignored:

| Kind of difference | Verdict |
|---|---|
| Product, article, category names | **noise** — dynamic blocks, they vary by nature |
| Same function, different wording (a label replaced by an icon, "&" instead of "and") | **false positive** — check the destination before concluding |
| A link removed **on purpose** (it was dead on the old site) | **decision** — record it, do not restore it |
| A navigation element genuinely gone | 🔴 **regression** |
| Recently created content answering 404 | **dump freshness artifact** — ids newer than the dump; that belongs to the delta, not to acceptance |

> **Triage rule:** a missing label is a regression only if its destination is reachable by **no
> other path**. Check the destination first, or you will fix false positives and miss the real
> ones.

Typical findings on this axis: an entry point lost while cleaning up a header; a language
selector present as a block but no longer exposing the languages; a legacy module route linked
from every page of the old site and absent from the new one — while the documentation claimed
otherwise.

---

## Axis B — CMS pages: existence **and** destination

CMS pages are the classic blind spot: they survive the move, so "everything is fine".
Three checks, in this order.

1. **Compared inventory:** id, slug per language, active flag, **content length**. The length is
   the useful signal — a page that shrinks from a full text to a couple of hundred bytes is alive
   and empty.
2. **Duplicate slugs:** `SELECT link_rewrite, COUNT(*) … GROUP BY link_rewrite, id_lang, id_shop
   HAVING COUNT(*) > 1`. They exist on legacy shops and they are dangerous: two pages, two ids,
   the same apparent URL. 🔴 **Group by `id_shop` too.** `<prefix>_cms_lang` is keyed on
   `(id_cms, id_shop, id_lang)`, so on a multistore install a query that omits it reports **every**
   CMS page as a duplicate — a control that is red on a correct run gets switched off.
3. **Which one does the template link?** Compare the id actually linked from the footer (and the
   menu) on both sides.

> 🔴 Two CMS pages can share a slug, and the rebuilt template can link the **stub** while the real
> content lives on the other id. Both answer 200, the slug inventories match, the equivalence
> capture passes — and the visitor lands on an empty page. **No URL-level or slug-level check can
> see this.** Compare the linked id and the content length.

`metrics/config.tsv` carries both the CMS inventory hash (with content lengths, per shop and per
language) and a duplicate-slug count. Note that CMS pages are **not** unique-constrained on their
slug in 9 either — `<prefix>_cms_lang`'s primary key is `(id_cms, id_shop, id_lang)` — so this
is not a legacy-only hazard.

---

## Axis C — SEO URLs and redirects

Build the inventory **before**, build it **after** by the same rule, compare
(`scripts/seo-inventory.py`): exhaustive, every URL, no request sent. Then check that what is known
from outside still answers: a sample of each URL family requested on the new shop
(`scripts/url_families.py`). What people usually miss:

- **A stale sitemap is not a reference.** Check when it was produced. If a generation job stopped
  long ago, the sitemap under-reports the live catalogue — and an inventory derived from it will
  "prove" nothing was lost while whole sections are missing from both sides. Prefer deriving from
  the database, with the same query on both sides.
- **Legacy module routes** exposed by server rewrite rules or by a menu must be served or
  redirected, even if no sitemap ever listed them: a link present on every page has been crawled.
- **Read the canonical-redirect setting from the source's own dump**, not from the working copy
  where it may have been changed.
- **Soft 404s:** a page can answer 200 and display "not found". A URL inventory cannot see it and
  neither can a status code. `scripts/smoke.py` carries the two assertions that can: a
  **must-not-contain** needle (the shop's own not-found wording, one per selling language,
  `|`-separated) and a floor on the **visible text** — `<head>`, `<script>` and `<style>` are
  excluded before measuring, because they are most of a PrestaShop page and measuring the raw body
  makes an empty page look full. The run prints `TEXT_BYTES` per route so the floor comes from a
  real measurement, and it says `SOFT404_GUARD=off` when no route declared either assertion.

---

## Axis D — Generated and served files

What is not in the database and therefore in no data diff. `metrics/files.tsv` measures the
bottom half of this table on both sides; run it with a shell as the interpreter
(`capture-metrics.py --no-prelude --root … --sql-cmd 'bash -s'`).

| File | Check |
|---|---|
| `sitemap.xml` (+ the multilingual index) | regenerated, volume consistent with the active catalogue, **no stray module-controller URLs**, and **a scheduled job that regenerates it** |
| `robots.txt` | present, and **carries the `Sitemap:` line** — often missing on legacy shops |
| favicon, logo | served, and the shop's own, not the default theme's — `verify_theme.py` (`prestashop-upgrade-toolbox-theme`) checks both on the staging, against a vanilla install with `--vanilla-base` |
| **`img/p/` originals** | one per `<prefix>_image` row. Nothing in a database move carries them, and every row count stays green without them |
| **image derivatives** | regenerated for every active image type — originals × active types ≈ derivatives. "Regenerated" is meaningless if the originals never arrived |
| **`download/`** | the files of digital products already sold and product attachments (`<prefix>_attachment.file`). A customer who cannot re-download what they paid for is a support ticket with a legal edge; a missing product attachment (data sheet, manual) fails silently until a customer clicks the link |
| **`upload/`, overridden `mails/`** | customer attachments; mail templates the shop had customised (the target sends the vanilla wording, silently) |
| Catalogue feeds | compared **offline** against a golden master; never wire a real third-party account to a working copy |
| Server rewrite rules | the production **custom** rules inventoried and carried over (module rewrites, inherited 301s, a renamed admin directory) |

---

## Axis E — Forms and interactive journeys

A form is *served* by a route and *driven* by a module: either can drift from the reference.

- **contact:** page reachable **and linked**, module active and hooked, recipients configured;
- **newsletter:** subscription, and above all **unsubscription** (a legal obligation);
- **customer account:** creation, login with a password of the source lineage, password reset;
- **search:** replay a golden master of real queries and compare the **result sets**, not just the
  HTTP code;
- **checkout:** the only control that needs a payment method in sandbox. If it cannot be tested,
  **say so as a hole in the acceptance**, not as a finishing touch.

---

## Axis F — Business configuration

Faithfully carried over by the transplant — which includes faithfully carrying the shop's
oddities. The goal here is not to find regressions but to be able to **answer with data** when
the merchant finds something strange.

Compare source and target on: customer groups (and the configuration keys designating the
default, guest and unidentified groups), taxes and tax rule groups, carriers **and their weight
and price ranges and their per-zone delivery prices**, order statuses (especially **custom** ones,
and their `paid` / `logable` / `invoice` / `shipped` flags — those decide what counts as revenue
and what gets an invoice, and a count-plus-max metric is blind to them), currencies, languages,
countries. That is `metrics/config-crossversion.tsv`: the subset 1.6 and 9 both expose.

> **What cannot be compared, and must be decided instead:** back office permissions.
> `<prefix>_access` holds per-tab flags in 1.6 and authorization roles in 9, so there is no
> mapping to reconcile. See `metrics/access.tsv`.

> **The pattern to expect:** a merchant reports that something "looks wrong". Measurement shows
> identical ids, identical names, identical distribution — and the oddity already present in a
> production dump years older than the project. The migration was faithful; the shop had been
> configured that way for a long time. **Without the numbers, that becomes a ghost hunt.**
>
> Corollary: never conclude from a screenshot. Check the data. If the display contradicts the
> database, it is the display that has a bug.

---

## Axis G — Transactional e-mail

- are the source's **modified templates** carried over (diff each side against vanilla);
- is the **SMTP relay** reconfigured — that is infrastructure, not "a module to reinstall".
  Without it the target sends **no** e-mail: no confirmation, no invoice, no password reset;
- one **real test send** from the target before the cutover;
- and until then, the containment guardrail stays on.

---

## Method traps (they cost more than the bugs)

1. **A control that captures without comparing is not a control.** Check that each criterion
   produces a **verdict**. Test: force a failure and make sure the red light comes on.
2. **A comparison tool must sort on a total key.** A "natural" business key (a reference, a slug)
   is not necessarily unique, and a partial `ORDER BY` makes a hash depend on physical row order,
   so it stops being reproducible after a reload.
3. **A test that cannot fail proves nothing.** Print the sample size next to the result, and treat
   `n = 0` as a coverage failure.
4. **A false alarm costs as much as a miss.** A control that cries wolf on a correct run gets a
   successful cutover cancelled.

---

## Order of play

1. **Axes F and B** (configuration, CMS) — in the database, quick, and they frame the merchant's
   questions before those become worries.
2. **Axis A** (template links) — the most productive; run it as soon as the new front is frozen.
3. **Axes C and D** (SEO, files) — after the sitemap is generated.
4. **Axis E** (forms) — last, it depends on third-party access such as a payment sandbox.
5. **Axis G** (e-mail) — on the **real target environment**, not locally.

> Deliver the result as a **three-column table**: finding / verdict (regression · decision ·
> pre-existing) / action. An audit that does not separate those three is unreadable, and the
> merchant cannot act on it.
