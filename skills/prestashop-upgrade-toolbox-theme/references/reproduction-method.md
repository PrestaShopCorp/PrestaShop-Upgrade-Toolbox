# Reproduction method — from the old pages to a validated specification

The cheapest place to get a layout right is an HTML file: no Smarty, no cache, no module. So the
old storefront is first reproduced as **self-contained HTML templates**, compared with the old
pages until they match, validated by the merchant — and only then transposed into the theme. The
validated templates are the specification: any difference between them and the theme is a defect
or a written gap.

## 1. What to capture

From the `reference` environment (the local copy that runs, set up by the audit). Never the live
shop: a capture loads every asset of every page, twice.

- **The four templates every shop has:** home, a category (with products, facets and pagination),
  a product (with combinations, several images, a description), a CMS page.
- **What the audit's workstream D adds:** the templates the old theme overrode or added (a
  manufacturer page, a landing page, a contact page, a blog index if a module renders it in the
  theme).
- **Pages a visitor does not see.** A shop for professionals often hides prices and the
  add-to-cart button until the customer logs in: capture those pages logged in, with a test
  customer of the reference copy (`--cookie-file`, below).
- **Both viewports.** The old shop's mobile render is part of the specification — a 1.6 theme was
  often responsive in its own way (a menu that folds, a footer in accordions).
- **A product out of stock and a product with a discount**, if the old shop styled them
  differently: these are states the restitution forgets.

A page that answered an error, a maintenance page, a login wall or a near-empty page is marked not
ok by `capture.py` (status, then a floor of visible text). Fix the reference copy, never lower the
floor to make it pass.

## 2. Reading the capture

`identity.json` gives what the interface carries, weighted:

- `background_by_area` — the surfaces, by the area they cover (the page background first, then the
  header, panels, footer);
- `text_by_chars`, `links`, `buttons` — the ink, the link colour, the button fills and their corner
  radius;
- `chrome` — the header, menu and footer colours, read on their own elements;
- `fonts_by_chars`, `heading_font`, `body_font`, `loaded_fonts` — the families actually used, and
  the web fonts actually loaded.

**Take colours from the interface, never from content.** A product photo, a banner or a slider
image is merchandise: a colour that only appears inside an image is not the brand's. A monochrome
interface (black, white, greys) is an identity: do not import a colour from the products, do not
invent one.

Then write the **signature list** in `03-theme.md`: the handful of traits that make these pages
this shop's. Header: how many bars, their order, logo position and size, search and cart placement.
Menu: horizontal or mega-menu, its colours, its hover. Home: the sections in order and their
proportions. Product: the gallery's place, title and price, the buy block, the tabs or blocks under
it. Category: banner or not, the grid's density, where the facets are. Footer: its columns, its
colours, the newsletter. Shapes: corner radius, borders, shadows. Type: the families, the scale of
the titles.

## 3. The HTML templates

One file per captured page, under `migration/theme/templates/`:

- **self-contained** — styles inline in one `<style>`, no external CSS, JavaScript or font request
  (fonts: the system stack nearest to the old one at this stage, the real font in the theme);
- **header, menu and footer included** in every file: they are half of what the merchant
  recognises;
- **tokens** — a `:root` holding the palette as `--v-primary`, `--v-primary-rgb`, `--v-accent`,
  `--v-accent-rgb`, `--v-ink`, `--v-muted`, `--v-line`, `--v-surface-1`, `--v-surface-2`, used
  everywhere (the theme's `custom.css` uses the same names);
- **the shop's real content** — its menu entries, its home texts, a real product's name and price,
  its footer links, read from the capture. Images: the shop's own files, copied from the reference
  copy's `img/` next to the templates, or neutral placeholders of the right ratio — never a URL to
  the old shop;
- **the semantics the theme will need** — one `<h1>` per page (on the home, hummingbird puts the
  logo in it), `header`/`nav`/`main`/`footer` landmarks, real links.

## 4. The fidelity loop

Capture the templates with the same page names (`--base file://…/templates/`), then compare:

- **side by side**, page by page, desktop then mobile, against the signature list: name each
  difference;
- **measured**, with `measure_page.py compare --reference <reference>/measures.json --target
  <templates-rN>/measures.json`: the hierarchy of titles, the rhythm, the radius, the image ratios
  should be close to the old shop's.

At most **three fixes per round**, then capture again into a new folder. Three rounds at most:
what still differs after them is a gap to write, not a fourth round.

## 5. The merchant's validation

Show the old page and its template side by side, page by page, both viewports. The merchant
validates, or asks for changes — which are made in the templates, then shown again. Record in
`03-theme.md`: the date, who, the pages validated, the changes asked. **Nothing is restituted
before this approval.**

## A home built with a page builder

When the old home is the content of a page-builder module, the theme only frames it: the sections,
carousels and banners live in the module's own tables. Decide with the merchant, before the HTML
templates:

- **the page builder's version for the target**, from its vendor: the content comes back as it is,
  and the merchant keeps editing it — the theme reproduces the frame around it;
- **or the home rebuilt in the theme** from the builder's stored content (its tables hold the
  sections, texts and image paths): faithful today, no longer editable in the back office.

Either way, the images it shows are the merchant's files in `img/cms/` and must be copied. Write
the choice in `03-theme.md`.

## What is not reproduced

- **A block whose module was dropped** (`02-modules.md`): its place is decided with the merchant —
  left empty, filled by the replacement module, or removed.
- **A behaviour of the old core**: the old cart, checkout, account pages or layered navigation.
  The new core's are restyled to the palette and fonts, not rebuilt.
- **The old theme's files** when the theme was purchased, unless its licence allows it (asked once,
  recorded).
- **A defect of the old shop**: two `<h1>`, a page that scrolls sideways on a phone, unreadable
  contrast. Reproduced pages fix it, and the fix is written as a gap the merchant approves.
