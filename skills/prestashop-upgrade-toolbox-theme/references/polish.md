# Polish — two bounded loops, then the merchant's eye

A restituted page starts below the bar: a margin the templates did not have, a native module in the
parent's colour, a title one size too small. Polish brings it to the validated templates and to the
old shop — and stops. Every round is captured, compared and written down; none is improvised.

## The line never crossed

| Bucket | Whose | In polish |
|---|---|---|
| Content: texts, photos, logo, product names and prices | the merchant's | never touched |
| Signature: the palette and the fonts taken from the old shop | the merchant's | never touched |
| Structure validated in the HTML templates | the merchant's decision | restored when it drifted, never redesigned |
| Neutral form: spacing, title scale, radius, shadow, density, image scrim, a section shown or hidden | ours | the only thing polish changes |

A content or structure change the merchant asks for goes back to the templates (step 2) and is
validated again: polish does not redesign.

## Loop 1 — fidelity

Capture the staging with the page names of the reference (`capture.py --base <staging> --out
migration/theme/staging-rN`). For each page and viewport, look at three images side by side: the old
page, the validated template, the staging. Name what still betrays a different shop: a header bar
in the wrong order, a section missing or swapped, a font not loaded, a native block in the parent's
blue, a footer column lost, a mobile menu that does not open.

## Loop 2 — form

```bash
python3 scripts/measure_page.py compare --reference migration/theme/reference/measures.json \
  --target migration/theme/staging-rN/measures.json
```

The yardstick is the old shop's own measures:

- `type_ratio` — largest short text ÷ running text. Far below the old shop's: nothing dominates,
  the page reads like a template. Fix the title scale.
- `rhythm_regularity` — share of full-width bands sharing one vertical padding. The old shop held
  its rhythm with one interval; one padding per section is drift.
- `radius_main`, `radius_dominance` — one shape, repeated. A new radius appearing is the parent's.
- `image_ratio_dominance` — the product images share one ratio.
- `families` — more families than the old shop: a fallback font is showing.
- Defects whatever the old shop did: `overflow_x` (a sideways scroll at 375 px) and `h1` ≠ 1.

**Missing content is not a form defect.** Where the staging has no product photos yet (the
originals not copied) or a page builder's content is not there, the rhythm and the image ratios
cannot match the old shop whatever the CSS does. `measure_page.py compare` reports such a page as a
`CONTENT-GAP` and leaves its image-based measures out: copy the files first, or write the gap,
instead of spending rounds on it.

## The rules of both loops

- **At most three changes per round.** A change cannot be judged without a new capture; three are
  three bets whose effects can still be told apart.
- **Faults before merits.** A missing section or a broken mobile menu outranks a radius.
- **A round that makes the comparison worse is reverted**, whole.
- **Clean ends the loop.** Every page close to the old shop and to its template, no defect: change
  nothing more. No change is made to look busy.
- **Three rounds per loop at most.** What remains is a gap, written with the merchant's decision.
- Each round is a line in `03-theme.md`: the round, what was changed, the comparison's status and
  its log.

## The blind review, then the confrontation

Once both loops are clean:

1. **Write your own review first**, on the rendered staging (home, category, product, CMS, cart;
   desktop and mobile) against [quality-bar.md](quality-bar.md) and the signature list. Keep it to
   yourself; say only that it is ready.
2. **Ask the merchant's impression**, free, without hinting at your findings — what they recognise,
   what bothers them.
3. **Confront both**, point by point: seen by both (fix first), seen by you only (usually
   accessibility or SEO: make the case, the merchant decides), seen by the merchant only (usually
   brand and feel: their call). The result is a short decision list.
4. Apply it as one more round, capture, compare, show again.

The merchant's approval of the rendered staging is dated in `03-theme.md`, next to the gate.
