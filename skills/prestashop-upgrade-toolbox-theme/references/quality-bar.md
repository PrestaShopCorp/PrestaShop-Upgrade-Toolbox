# Quality bar — what every reproduced page must clear

Systemic checks, on the **served** staging (not the templates), desktop and 375 px. They hold
whatever the old shop looked like: a reproduction does not reproduce a defect. Each line names its
usual fix.

## Contrast (measure the rendered colours)

- [ ] **Secondary text ≥ 4.5:1** on the lightest surface it sits on (card body, subtitles, labels).
      A grey taken from the old shop on a tinted surface often falls below: darken the token, write
      the gap.
- [ ] **Small accent text ≥ 4.5:1**, on light and on dark: a vivid accent is for large text and
      fills; small text on light uses a darkened accent, on dark a lightened one.
- [ ] **White text on an accent fill** (badges, flags, the cart count) ≥ 4.5:1 when small — use the
      darker accent as the fill.
- [ ] **Text over an image** has a scrim that survives the lightest image it can sit on.

## Interaction

- [ ] Every custom link and button shows its focus (`:focus-visible`). A visually hidden native
      control (a radio behind a tab strip) shows its focus on the visible element.
- [ ] Animations honour `prefers-reduced-motion`.
- [ ] Meaningful icons have a label; decorative ones are hidden from assistive technology.

## SEO

- [ ] **Exactly one `<h1>` per page** (`verify_theme.py` checks it). On the home, hummingbird wraps
      the logo in the `<h1>`: a hero title is an `<h2>`. On a category, a native title hidden in
      CSS is still in the DOM — own `product_list_header` whole.
- [ ] **An `<h1>` written in the content** (a CMS page, a product description edited in the
      old back office) makes two. The theme cannot see it: correct the content on the staging (the
      CMS or product text is carried over on the day with its table), or, when the merchant wants
      the content as it is, demote the theme's title on that template. Write the choice in the
      gaps of `03-theme.md`.
- [ ] Heading order not skipped; landmarks present; links are real `<a href>`.
- [ ] Each page's title and meta description are the shop's (data, from the transplant) — the theme
      must not replace them.

## Language

- [ ] **Read each page's visible text in the shop's selling languages** and flag every string in
      another language: a theme label, a module's "view all", a button, an `aria-label`. A string
      hidden in CSS is still read by screen readers and indexed.
- [ ] **Install the target's language pack** for every selling language before judging: hummingbird
      ships English strings the pack translates (the search field's placeholder, the cart, the
      account). What is still in another language after it is a finding.
- [ ] Fix at the source: a theme or module string through the translations of the back office (a
      replay step if done on the staging), a data label through its object, a hard-coded text of
      the old theme in the template, in every language (`{l s='…' d='Shop.Theme.Global'}`).

## At 375 px

- [ ] No sideways scroll (`verify_theme.py`), tap targets ≥ 44 px, no image overflowing.
- [ ] Grids fall to two columns, not to one long column, where the old shop kept two.
- [ ] **The mobile menu opens.** Hummingbird nests the burger inside the desktop menu's wrapper:
      hiding that wrapper on mobile hides the burger with it.
- [ ] An inline form (newsletter: field and button side by side) stacks.
- [ ] A product page whose desktop layout overlays the buy block on the image stacks on mobile.

## Rhythm

- [ ] No parasitic gap between full-width sections: the native home content is a grid with a gap —
      reset it when the old home's sections touched.
- [ ] Backgrounds alternate as the old shop's did; no lonely tinted band.

## The recolour reaches everything

- [ ] **Colours written as literals are tokens.** An `rgba(…)` or a gradient built from a brand
      colour keeps the old value when the palette changes: write `rgba(var(--v-primary-rgb), .4)`.
- [ ] **Every `--v-*` used is declared** in `:root`: an undefined variable makes the whole
      declaration invalid, and the background silently disappears.
- [ ] **Native modules follow the palette**: reassurance icons (their SVGs carry a hard-coded fill),
      the newsletter block (`.bg-body-tertiary` — set `--bs-tertiary-bg-rgb`), the footer, the
      back-in-stock alert on an out-of-stock product (test one).
- [ ] **Buttons speak one language**: one radius, one weight, primary / accent / outline. Native
      `.btn` radius and weight are set through `--bs-btn-*` on `.btn` itself, not on `:root`.

## Honesty

- [ ] Every native product widget is guarded: a shop without promotions or without sales history
      folds the whole section, title included — test on the staging's real catalogue.
- [ ] The buy block is obvious without scrolling; reassurance is not repeated three times.
