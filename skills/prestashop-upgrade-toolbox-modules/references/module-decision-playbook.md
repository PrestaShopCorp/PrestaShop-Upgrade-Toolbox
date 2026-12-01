# Module decision playbook

One decision per module and per leftover folder of `modules/`. The decision is written in
`02-modules.md` and in `module-decisions.tsv`; `state_diff.py compare --only modules` refuses
any module without one.

## The five decisions

| Decision | When | What to check before deciding |
|----------|------|-------------------------------|
| **Keep** | The module has a version compatible with the target, from its vendor or the Marketplace. | The vendor's compatibility claim, tested on the staging — not just the version number. A module that installs but breaks on the first use is not compatible. |
| **Update** | A newer version exists for the target, from the same vendor. | The changelog between the installed version and the target version. A major-version jump can change tables, hooks or behaviour — test it, do not assume backwards compatibility. |
| **Rewrite** | No compatible version exists, and the behaviour must survive. The module is 1.6-only, or is an override or a script served outside the dispatcher. | The behaviour is specified from the old shop (not from the old code), and the rewrite is done with `prestashop-upgrade-toolbox-module-rewrite`. **Never for payment or shipping.** |
| **Replace** | Another module does the same job on the target, from the Marketplace or a provider. | The replacement is named in the decision. Its settings are checked against what the old module did, journey by journey — not feature by feature on paper. |
| **Drop** | The module is unused, redundant, or the merchant no longer needs the feature. | Who decided and when. A module with active data (recent rows in its tables) is not unused until the merchant confirms it. The business rules it applied — a discount, a carrier or payment restriction, a price rule — are listed, then re-created natively (cart rules, carrier and payment settings) or their loss decided: dropping the module drops them without an error, and a text announcing them may still be on the shop. |

## Decision criteria, in order

For each module, walk these questions top to bottom. The first match wins.

1. **Is it a payment or shipping module?**
   Yes → the decision is keep, update or replace — from the Marketplace or the provider, never
   rewritten. If no compatible version exists and no replacement is available, the merchant
   chooses another provider or an integrator. This is not negotiable.

2. **Does the Marketplace already sell a module that does this?**
   Yes → replacing is the default. A rewrite needs a written reason (the Marketplace module
   does not cover the specific behaviour, or the cost is disproportionate).

3. **Is it installed and active, with recent data?**
   No → candidate for drop. Confirm with the merchant.

4. **Does a compatible version exist from the vendor?**
   Yes → keep or update. Test the compatible version on the staging before writing "keep".

5. **Is the behaviour needed on the target?**
   No → drop, with who decided and when.
   Yes → rewrite, with `prestashop-upgrade-toolbox-module-rewrite`.

## Leftover folders

A folder in `modules/` that is not in `<prefix>module` is a leftover — an old trial, a
removed module whose folder was not deleted, a module the upgrade tool uninstalled. Each one
gets a row:

- **Usually dropped** — the folder is not carried to the target.
- **Kept** only if the merchant says the module must come back — in which case it needs a
  proper install on the target, not a folder copy.

A leftover folder copied to the target is code served from the new shop. It has no entry in
`<prefix>module`, no hook, no configuration, but its controllers and cron endpoints respond
to requests. This is why every leftover gets a decision.

## What "100 % decided" looks like

- Every row of the source's `<prefix>module` has a line in `module-decisions.tsv`.
- Every folder of `modules/` not in `<prefix>module` has a line.
- No line matches a module that does not exist on the source (stale decision).
- `state_diff.py compare --only modules` returns `STATUS: decided`.

## Common traps

**"Compatible" on paper, broken in practice.** A module whose vendor claims 9.x compatibility
but that was last updated two years ago, or that overrides a core class the target removed.
The test is on the staging, not on the vendor's website.

**A module silently uninstalled by the upgrade tool.** The upgrade chain can remove modules it
considers incompatible. Compare the module list before and after each hop
(`prestashop-upgrade-toolbox-data`, `state_diff.py`): a module that disappeared without a decision is
a gap, not a feature.

**A page builder.** The pages it renders — often the home — are its content, in its own tables,
with images in `img/cms/` and links written as absolute URLs. Without its vendor's version for the
target, the theme step decides: wait for it, or rebuild those pages in the theme
(`prestashop-upgrade-toolbox-theme`).

**A module with settings held on the provider's side.** Payment gateways, shipping APIs,
analytics tags: the module's configuration in `<prefix>configuration` is only half the story.
The other half is the callback URL, the webhook, the API key on the provider's dashboard —
and those point at the old domain. List them in the decision; switch them on the day of the
cutover, not before.
