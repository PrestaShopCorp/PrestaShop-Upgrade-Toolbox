# hummingbird and PrestaShop 9 — the traps that cost a diagnosis

Each of these passed a status check and was found by looking at the page. Verify on the render,
after a deploy (which purges the compiled templates).

## hummingbird

- **The cascade layers flip `!important`.** hummingbird ships Bootstrap's utilities and components
  in `@layer`s. A layered `!important` beats an unlayered `!important` whatever the specificity,
  and an unlayered normal rule beats a layered normal one. In order of preference:
  1. set the variable the utility reads (`.bg-body-tertiary` → `--bs-tertiary-bg-rgb`);
  2. `!important` on your rule, enough against a layered normal utility;
  3. a property the utility does not set (hide with `position:absolute; clip:…` when
     `display` is a layered `!important`);
  4. starve an `auto` margin utility (`.ms-auto`) of free space: shrink its container to its
     content, and the margin collapses.
- **Header icons are a filled icon font.** Its weight cannot be changed: for the thin icons of an
  old theme, override the module template (`ps_customersignin`, `ps_shoppingcart`) with an inline
  stroke SVG.
- **Quick view ignores `PS_QUICK_VIEW`.** The button is in the product miniature's template: hide it
  in CSS (it stays in the DOM) or override the miniature, and write which.
- **The logo is capped by `max-width`** (`.logo { max-width: 9rem }`), which also bounds its height:
  lift the width cap to enlarge it. An image is never upscaled past its native pixels — a small
  logo file stays small.
- **Keep `.js-product-details[data-product]`** even when its section is emptied: the combinations
  JavaScript needs it.
- **The burger lives inside the desktop menu's wrapper**: hiding the wrapper below the desktop
  width hides the mobile menu.
- **A fixed or transparent header** is reported unreliably by headless computed styles (the sticky
  header script moves it): check its scrolled and unscrolled states on screenshots.

## PrestaShop 9

- **`prestashop:theme:enable` can die on "Cannot build Language context"**: the command prepares
  no context, and the theme is not switched. `child_theme.py enable` falls back on the
  ThemeManager, on a booted kernel, with a language id and an employee, and **forced** — unforced,
  the manager returns false at its permission gate without looking at the theme. A theme switched
  back by hand on such a shop needs the same path.
- **Console and PHP as the web server's user, `--env=prod`.** A cache or log file written by
  another user is a 500 later. Never `bin/console cache:clear`.
- **Inline JavaScript in a template is wrapped in `{literal}`** — otherwise a compile error, a 500
  on every page using it. To recover, enable the parent, fix the template, deploy, enable again.
- **A child controller override matches the parent's signature**, return type included
  (`initContent(): void`) — otherwise every page it serves is a 500.
- **Smarty variables are printed with `{$var}`**, never inside backticks: the backticks reach the
  HTML and break the link.
- **Truncate text multibyte-safe** (`mb_substr`, or Smarty's `truncate` on a string the core
  prepared): a byte cut inside an accented character prints `?`.
- **Multilingual configuration values have one row per language**: a value written without its
  language renders empty, `x`, or in the wrong language — check it on the page, in each language.
