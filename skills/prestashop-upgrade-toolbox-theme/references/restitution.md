# Restitution — the validated templates as a child theme of hummingbird

The child theme carries only what differs from hummingbird: the templates of the reproduced pages,
the module templates the old shop's chrome needs, and the brand CSS. Everything else falls back to
the parent, so a parent update never erases the work and enabling the parent undoes it at once.

## The folder

```
themes/<name>/
├── config/theme.yml                    # parent: hummingbird, top-level keys only
├── preview.png                         # copied from the parent by deploy if absent
├── assets/css/custom.css               # the brand: tokens, two colour levels, layout
├── assets/fonts/                       # the shop's fonts, self-hosted
├── templates/index.tpl                 # home
├── templates/catalog/product.tpl       # product: grafts
├── templates/catalog/listing/category.tpl
├── templates/cms/page.tpl
├── templates/_partials/header.tpl, footer.tpl
├── pdf/<name>.tpl                      # a customised document, if one is kept
├── mails/<iso>/<name>.html, .txt       # a customised e-mail, if one is kept
└── modules/<module>/views/templates/…  # a module's template, overridden by the theme
```

**`theme.yml` keeps top-level keys only.** The parent/child merge is a shallow `array_merge`:
a partial `meta:`, `theme_settings:` or `global_settings:` block in the child replaces the
parent's whole block and the validator rejects the theme. `use_parent_assets: true` loads the
parent's CSS and JavaScript; `custom.css` is loaded after them by the core (end of the cascade).

**The hook map is part of the theme.** `global_settings.hooks.modules_to_hook` in `theme.yml` says
which module sits on which hook, and **enabling a theme re-hooks the modules by that map**. With
hummingbird's own map, enabling the child moved a reproduced side menu onto `displayTop`, put the
reassurance block in the header and a category tree on the left. When the reproduction places
modules differently, the child carries the **whole** `global_settings` block — copied from the
parent on the target, then edited, never partial — and every `child_theme.py enable` applies it,
on the day too. Unhook from `displayHome` the parent's demo blocks the old home did not have.

## Read the parent before overriding

Block names and markup move between hummingbird versions. Before writing an override, open the
parent's template **on the target** (`themes/hummingbird/templates/…`) and use its block names. An
override written from memory compiles, renders nothing, and passes every status check.

## Page by page

- **Home** (`index.tpl`, `{extends file='parent:index.tpl'}`): the old home's sections, in order,
  as `<section>` blocks inside `page_content`, interleaved with the native modules
  (`{widget name='ps_featuredproducts'}`, `{hook h='displayHome'}`). Wrap each module in
  `{capture}` and print its section only `{if $captured|trim}`: an empty module must fold its
  whole section, title included.
- **Product** (`catalog/product.tpl`): `{extends file='parent:catalog/product.tpl'}` and grafts
  with `{block name='…' append}` / `prepend`. **Never rewrite the buy block** — variants, quantity,
  add to cart, `product_refresh`: the combinations JavaScript needs its markup, and keeps the
  `.js-product-details[data-product]` wrapper even when its section is emptied.
- **Category** (`catalog/listing/category.tpl`): CSS first — the native tree, facets, sort, grid
  and pagination are right, restyle them. Override `product_list_header` only when the layout
  differs (a banner), and own it **whole**: a native title hidden with `display:none` is still an
  `<h1>`.
- **CMS** (`cms/page.tpl`): usually CSS only; a template when the old theme framed CMS pages
  differently.
- **Header and footer** (`_partials/header.tpl`, `footer.tpl`): extend the parent's and override
  its blocks; a module's own markup (menu, cart, account, search, link lists, newsletter) is
  overridden in `themes/<name>/modules/<module>/views/templates/hook/<file>.tpl`, copied from the
  module's template on the target, then changed.

**Documents and e-mails.** For each PDF or e-mail template the audit found in the old theme, and
each one customised in the shop's own `pdf/` or `mails/`, decide: dropped, or rebuilt in the child
theme (`pdf/`, `mails/<iso>/`, `modules/<module>/mails/<iso>/`). Start from the target's own
template and carry the change over: a template of the old version may use variables the target no
longer gives it. Then open the document, or the e-mail as received, on the staging. Customised
e-mails belong in the theme, not in the shop's `mails/`: the cutover regenerates that folder with
`--overwrite`, which replaces a template of the same name.

**Markers.** Each reproduced page carries `data-mt-page="<page>"` on an element its override
renders (the skeleton places it). `verify_theme.py` looks for it on the served page: it is the
proof that the child's template is the one rendered, not the parent's.

**Exactly one `<h1>`.** Hummingbird puts the logo in an `<h1>` on the home: a home hero is an
`<h2>` styled large. On every other page the native title is the `<h1>` — unless the content
brings its own (a CMS page written with an `<h1>`): see [quality-bar.md](quality-bar.md).

## What the theme needs in the database

Some of the reproduced front is not in the theme's files: the native menu's entries and order, the
footer's link blocks, a module's display setting (a reassurance block's icon colour), CMS links
that the old shop wrote as absolute URLs. A database reload erases it all. Write it as **one
replay script, idempotent**, run after `child_theme.py enable` on the rehearsal and on the day
(`prestashop-upgrade-toolbox-data/references/landing-the-data.md`, §5), and run it twice on the staging:
the second run changes nothing. An absolute URL to the old domain found in a menu or a link block
becomes a native link (to the CMS page, the category, the contact page), never a corrected URL.

## Links, assets, fonts

- **Links in Smarty**: `{$urls.base_url}`, `{$urls.pages.cart}`, `{url entity='category' id=3}`,
  `{$link->getCMSLink(4)}`. Never an absolute URL: it is right on the machine it was written on
  and wrong everywhere else. `child_theme.py lint` refuses one to any host not `--allow`ed.
- **Assets relative to the theme** (`../img/…` from the CSS), or the shop's own images through
  their Smarty URL.
- **Fonts self-hosted** in `assets/fonts/`, declared with `@font-face` in `custom.css`. An old shop
  that loaded fonts from a third-party CDN keeps them only if the merchant decides so (privacy,
  availability), and the host goes in `--allow`, decision recorded.
- **Inline `<script>` in a template is wrapped in `{literal}…{/literal}`**: Smarty reads braces as
  its own, and an unwrapped script is a compile error — a 500 on every page that uses it.

## The brand CSS

Colours at **two levels**, both required — [palette.md](palette.md):

1. `:root` — the `--v-*` tokens of the templates, and Bootstrap's `--bs-primary`, `--bs-link-*`;
2. **components** — `.btn-primary { --bs-btn-bg: … }` and the rest: Bootstrap bakes literal
   colours into each component, which a `:root` override never reaches. The add-to-cart button is
   the litmus: `verify_theme.py` reads its rendered colour.

Layout CSS scoped to the page (`#index`, `#product`, `#category`, `#cms` on `body`), so a rule for
the home cannot move the checkout. Prefer setting the variable a utility reads over fighting the
utility: hummingbird ships its utilities in cascade layers, and a layered `!important` beats an
unlayered one whatever its specificity ([hummingbird-gotchas.md](hummingbird-gotchas.md)).

## Cache

`child_theme.py deploy` replaces the theme folder (its `assets/cache/` with it) and purges the
compiled Smarty templates. Never `bin/console cache:clear`: run as the wrong user it leaves cache
files the web server cannot write, and the shop answers 500.
