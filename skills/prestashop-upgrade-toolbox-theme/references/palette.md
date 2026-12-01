# Palette — taken from the old shop, carried at two levels

## Where the colours come from

From `identity.json` of the reference capture, never from a guess:

- **primary** — the dominant interface colour: the header or menu background, the buttons, the
  links (`chrome`, `buttons`, `links`, and `background_by_area` once the page background is set
  aside);
- **accent** — the call-to-action colour if it differs (the add-to-cart button, prices, badges);
- **ink**, **muted**, **line**, **surface** — the text, secondary text, hairline and background
  colours (`text_by_chars`, `background_by_area`).

**Verbatim.** The old shop's hex is written as read: never "improved". A shade the old shop did
not have (a hover, a tint for a subtle background) is **derived** and written as derived in
`03-theme.md`. Colours that appear only inside images are not taken.

## Deriving what the old shop did not have

| Token | What it is | From |
|---|---|---|
| `--v-primary`, `--v-primary-rgb` | the interface colour, and its `R, G, B` | verbatim |
| `--v-primary-dark` | hover, emphasis | primary, 15–20 % darker |
| `--v-primary-soft` | very light tint for subtle backgrounds | primary mixed with ~88 % white |
| `--v-accent`, `--v-accent-rgb` | the call-to-action colour | verbatim, or primary when the old shop had one colour |
| `--v-accent-dark` | accent hover, and the fill of small white-on-accent badges | accent, ~15 % darker |
| `--v-accent-text` | accent for small text on white (≥ 4.5:1) | accent darkened until it passes |
| `--v-ink`, `--v-muted`, `--v-line`, `--v-surface-1`, `--v-surface-2` | text, secondary text, hairlines, backgrounds | verbatim from the old shop; `muted` darkened if it fails 4.5:1 |

`rgb` twins: `#1f2d3d` → `31, 45, 61`. Mixing with white at X %: `X·255 + (1 − X)·channel`.

## The two levels

Hummingbird is Bootstrap 5.3: colours are custom properties at **two levels**, both required.

```css
:root, [data-bs-theme=light] {
  --v-primary: #1f2d3d;  --v-primary-rgb: 31, 45, 61;
  --v-accent:  #c9a86a;  --v-accent-rgb: 201, 168, 106;
  --bs-primary: var(--v-primary);
  --bs-primary-rgb: var(--v-primary-rgb);
  --bs-link-color: var(--v-primary);
  --bs-link-color-rgb: var(--v-primary-rgb);
}
.btn-primary {                      /* the add-to-cart button */
  --bs-btn-bg: var(--v-accent);
  --bs-btn-border-color: var(--v-accent);
  --bs-btn-hover-bg: var(--v-accent-dark);
  --bs-btn-hover-border-color: var(--v-accent-dark);
  --bs-btn-active-bg: var(--v-accent-dark);
  --bs-btn-focus-shadow-rgb: var(--v-accent-rgb);
}
```

Bootstrap writes literal colours into each component when it is built
(`.btn-primary { --bs-btn-bg: #0b69f6 }`): a `:root` override does not reach them, and the
add-to-cart button stays blue. Add `.btn-outline-primary`, `.pagination`, `.nav-pills`,
`.form-check-input:checked` the same way, and any component the rendered staging still shows in
the parent's colour — find its `--bs-*` variable in the served CSS and set it.

Every palette hex appears **verbatim** in `custom.css` (`child_theme.py lint --palette` checks
it), so the palette can be read back and checked on the served CSS (`verify_theme.py`).

## Two cautions

- **When the ink is the primary** (a dark-navy shop whose text is navy), keep the text token
  explicit: changing the primary must not change the reading colour.
- **Neutral surfaces stay neutral.** Tinting every surface to the brand hue hurts contrast and is
  rarely what the old shop did: take its surfaces as they were.
