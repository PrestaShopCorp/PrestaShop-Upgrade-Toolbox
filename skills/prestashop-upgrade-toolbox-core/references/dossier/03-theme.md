# 03 — Theme

<!-- step: 03-theme · skill: prestashop-upgrade-toolbox-theme · status: not-started -->
<!-- status is one of not-started, in-progress, blocked, done. Change it in this comment; `dossier.py check --write` copies it into the README. done requires every gate row proven. -->

| Field | Value |
|---|---|
| Owner | |
| Started | |
| Last update | |
| Blocked by | |
| Theme (name, folder in the project) | |
| Heavier path triggered (multistore with several themes) | no |

## Gate

`dossier.py run --step 03-theme` executes these commands once each `…` is replaced by this
theme's values, the same in both rows: the theme's folder, **relative to this dossier**
(`../themes/<name>`: the commands run from here), its palette as taken from the old shop
(`#rrggbb,…`), and the reproduced pages as `name=path` pairs of the staging, a `product` among
them. `verify_theme.py` runs on the staging, never on the new production: there the old domain is
the shop's own. Add `--vanilla-base {vanilla.BASE_URL}` when a vanilla install of the target is
served, so a logo or favicon left at the target's default fails. Content the old domain still
serves (a blog feed, CMS images written with the domain) fails the row with the folder it comes
from; add `--allow-asset "https://<old domain>/<folder>/"` only for a folder decided below. A shop
that shows prices and the add-to-cart button only to logged-in customers adds `--cookie-file
{dossier}/staging-customer.cookie.local.txt` (the Cookie header of a test customer of the staging,
never committed). A row run by hand cites its output saved under `logs/`: a result without its
log is not a proof.

| Control | Command | Expected | Result |
|---|---|---|---|
| Theme source: no absolute URL to another host, the palette carried verbatim, buttons recoloured | `child_theme.py lint --dir … --palette "…"` | clean | |
| Staging serves the theme: markers, one h1, no asset from the old shop, palette, add-to-cart colour, no sideways scroll | `verify_theme.py --base {staging.BASE_URL} --theme … --pages "…" --palette "…" --forbid "{source.BASE_URL} {reference.BASE_URL}"` | ok | |

## Approvals

The merchant validates twice, on what they can see: the HTML templates next to the old pages, then
the rendered staging. Screenshots support the decision; they are not a proof.

| What was shown | Pages and viewports | Decided by, date | Changes asked |
|---|---|---|---|
| HTML templates against the old shop | | | |
| Rendered staging | | | |

## Signature list

What makes the old pages this shop's, written from the reference capture before any template:
header, menu, home sections in order, category, product, footer, shapes, type.

| Trait | Old shop | Reproduced (template · theme) |
|---|---|---|

## Decisions

- Old theme purchased: yes · no — licence allows reusing its files: yes · no (asked to, date)
- Palette taken (hex, where read) and derived shades:
- Fonts (families, self-hosted or kept on a third-party host, by whose decision):
- Home built with a page builder: the builder's version for the target, or the home rebuilt in the
  theme (no longer editable in the back office) — decided by, date:
- PDF and e-mail templates customised in the old shop (theme, `pdf/`, `mails/`), each one dropped or
  rebuilt in the theme — decided by, date:
- Modules re-hooked by the theme's hook map, and the database state replayed after `enable`:
- Content folders the old domain still serves, allowed in the gate (`--allow-asset`), and why they
  keep working after the cutover (same domain, or the folder moved with the files):

## Polish rounds

One line per round of each loop, its comparison's status and log.

| Round | Loop (fidelity · form) | Changed (≤ 3) | `measure_page.py compare` status (log) |
|---|---|---|---|

## Gaps

What is not reproduced, and the merchant's decision: a block whose module was dropped, a defect of
the old shop not carried over, a behaviour the new core does differently.

| Gap | Page | Why | Decided by, date |
|---|---|---|---|

## Open questions
