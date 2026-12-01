# 05 — Cutover

<!-- step: 05-cutover · skill: prestashop-upgrade-toolbox-integrity · status: not-started -->
<!-- status is one of not-started, in-progress, blocked, done. Change it in this comment; `dossier.py check --write` copies it into the README. done requires every gate row proven. -->

| Field | Value |
|---|---|
| Owner | |
| Started | |
| Last update | |
| Blocked by | |

## Gate

`dossier.py run --step 05-cutover` executes these commands and writes the results. Captures: for the
rehearsal (J-2), `--env rehearsal-dump` (the fresh production dump it replays) and `--env rehearsal`
(the shop it produced); on the day, `--env freeze` (the frozen production database), again five
minutes later as `--env freeze --label freeze-recheck --only accounting`, and `--env production`
(the new shop, before opening). What production serves is captured with
`served_fingerprint.py` at the freeze (`{captures}/served-freeze`) and on the new shop
(`{captures}/served-production`), with the page list of step 00. The carry-over files live in
`delta/` (cutover runbook, §0); the forbidden values in `forbidden-values.local.tsv`, completed
during acceptance; the decided URL losses in `seo-expected-losses.txt`; the scheduled-job URLs
with a fake token, expected 403, in `cron-routes.tsv`. Rows marked `…` are run by hand, at the
moment the runbook says, and cite their log. Three rows read the servers' files and need a shell
there (`SHELL_CMD`): the files counted at the freeze and on the new production, the files searched
for forbidden values, and the leftovers (module folders). The agent has no server access by
default: when the merchant gives none, the host runs the same command and sends its output, saved
under `logs/` and cited — or the row says `n/a: <reason>` and the gap is written under "Holes" of
`04-integrity.md`. The database rows never depend on it. A row run by hand cites its output saved under `logs/`: a result without its log is not a proof.

| Control | Command | Expected | Result |
|---|---|---|---|
| Rehearsal reconciled | `compare-captures.py {captures}/rehearsal-dump/accounting.tsv {captures}/rehearsal/accounting.tsv --sides source:target` | equivalent | |
| Rollback dump restorable (J-2) | `staging_delta.py frozen …` — fingerprint of the staging dump against the fingerprint of a dump of that dump restored into a throwaway local database | frozen | |
| Staging frozen since J-2 | `staging_delta.py frozen {dossier}/delta/staging-j2.tsv {dossier}/delta/staging-day.tsv` | frozen | |
| Source frozen: nothing written after the maintenance | `compare-captures.py {captures}/freeze/accounting.tsv {captures}/freeze-recheck/accounting.tsv --sides source:source` | equivalent | |
| Ids created on staging still free in the migrated database | `staging_delta.py ids {dossier}/delta/base-ids.tsv {dossier}/delta/fresh-ids.tsv {dossier}/delta/staging-ids.tsv --classes {dossier}/delta/classes.tsv` | ids-clear | |
| Staging carry-over, nothing validated overwritten | `staging_delta.py final …` — on the plan and the final fingerprint of the day | matches-staging | |
| Table structure of staging and new production the same | `compare-sets.py {captures}/staging/schema-sets {captures}/production/schema-sets` | covered | |
| No leftover on the new production | `landing_check.py leftovers --sql-cmd {production.SQL_CMD} --prefix {production.PREFIX} --shell-cmd {production.SHELL_CMD} --root {production.ROOT}` | clean | |
| Final production reconciled | `compare-captures.py {captures}/freeze/accounting.tsv {captures}/production/accounting.tsv --sides source:target` | equivalent | |
| Real customer e-mails carried over | `compare-captures.py {captures}/freeze/emails.tsv {captures}/production/emails.tsv --sides source:target` | equivalent | |
| Customer passwords verifiable on the new production | `check-password-lineage.py --source-config {source.CONFIG_FILE} --target-config {production.CONFIG_FILE} --target-php {production.PHP_CMD} --target-root {production.ROOT}` | ok | |
| Modules on the payment hook exactly the expected ones | `state_diff.py expect {captures}/production/module-state-sets --set hook_modules --filter paymentOptions?* --expected {dossier}/payment-modules.expected` | as-expected | |
| Carriers offered exactly the expected ones | `state_diff.py expect {captures}/production/module-state-sets --set carriers --filter *?enabled --expected {dossier}/carriers.expected` | as-expected | |
| Files counted against production at the freeze | `compare-captures.py {captures}/freeze/files.tsv {captures}/production/files.tsv --sides source:target` | equivalent | |
| Critical routes, no soft 404 | `smoke.py --base {production.BASE_URL} --routes {dossier}/routes.tsv` | ok | |
| Scheduled-job URLs refuse a fake token | `smoke.py --base {production.BASE_URL} --routes {dossier}/cron-routes.tsv` | ok | |
| URLs as at the freeze, but the decided losses | `seo-inventory.py compare {dossier}/seo/freeze.txt {dossier}/seo/production.txt --expected {dossier}/seo-expected-losses.txt` | equivalent | |
| What production served at the freeze, served by the new production | `state_diff.py compare {captures}/served-freeze {captures}/served-production --only domain,cookie,tag,feed,meta,form --decisions {dossier}/served-differences-cutover.tsv` | decided, identical | |
| No staging domain or test value in the database, robots.txt right | `forbidden_values.py --values {dossier}/forbidden-values.local.tsv --sql-cmd {production.SQL_CMD} --base {production.BASE_URL}` | clean | |
| No staging domain or test value in the theme and module files | `forbidden_values.py --values {dossier}/forbidden-values.local.tsv --sql-cmd {production.SQL_CMD} --shell-cmd {production.SHELL_CMD} --root {production.ROOT}` | clean | |
| Guardrails restored in production | `containment_check.py verify --registry {dossier}/containment.tsv --state live --sql-cmd {production.SQL_CMD} --prefix {production.PREFIX}` | as-declared | |

## Checks before and after

The checks of the project plan: **before** measured on the production source during the audit,
**after** on the new production on the day, before opening. Each cell cites its log (a command's
output, a public tool's report saved as a file, a screenshot named in the log) or says
`n/a: <reason>`. 🔴 blocks: the step cannot be done while one of its cells is empty. ℹ️ is
information from the host or the merchant, recorded with its date: an empty cell blocks nothing.
Settings on a third party's side are the **merchant's** action, in the provider's interface; the
row checks their effect.

<!-- checks:begin -->
| Check | Blocking | Before (production 1.6) | After (new production) | Decision |
|---|---|---|---|---|
| 1. Performance: PageSpeed on home, a category, a product page | 🔴 | | | |
| 2. Payment and shipping: the expected lists, no payment module left in test mode | 🔴 | | | |
| 3. Checkout: a real order at the right status, e-mail and invoice received, then refunded | 🔴 | | | |
| 4. Customer login with an account created before the freeze, clean browser | 🔴 | | | |
| 5. Third-party settings switched by the merchant (notification URL, sandbox off, keys, lists), effect seen | 🔴 | | | |
| 6. E-mails and forms: contact message received by someone, newsletter sign-up completed | 🔴 | | | |
| 7. Logistics and ERP: test environment of the provider, or dry run with payloads and logs | 🔴 | | | |
| 8. Sitemaps and feeds: answer, final URL, same address as before, regenerated on the day | 🔴 | | | |
| 9. Scheduled jobs: the source's stopped, the target's installed, not served the maintenance page | 🔴 | | | |
| 10. Consent and audience measurement: banner present, measurement only after consent, one tag | 🔴 | | | |
| 11. CDN: rules, purged after the switch and after the regeneration | 🔴 | | | |
| 12. Images: originals and derivatives, products created since acceptance, no image in 404 | 🔴 | | | |
| 13. Structured data, sharing image, favicon, no language mixed into another | 🔴 | | | |
| 14. Backups hold the new database and folder, a restore tested (host's answer) | ℹ️ | | | |
| 15. Target server: PHP on the command line, memory, outbound connections, log rotation (host's answer) | ℹ️ | | | |
<!-- checks:end -->

## Rehearsal (J-2)

Date, duration of each step, what failed, what it added to the runbook (a table written on both
sides, a module's own data script to replay, a module update to replay). The staging shop is frozen
from here to the day.

## The day

| Time | Step | Done by (agent · merchant · host) | Result |
|---|---|---|---|

## Go / no-go

## Rollback

The staging dump of the day (cutover runbook, §4), and whether it was used.

## The day after (J+1)

The last check of the project. Each line with its expectation and its log; a payment method that
had no real order yet stays "waiting for the first order", never "checked". What comes after is the
merchant's to watch: the list handed over, with the audit's reference values, is in the runbook.
`dossier.py check` refuses this step done while a line's result cites no log of `logs/` (or says
`n/a: <reason>`).

<!-- dayafter:begin -->
| Check | Expected | Result (log) |
|---|---|---|
| Real orders of the day, per payment method | each at the expected status, none stuck awaiting payment | |
| Confirmation e-mails | sent for each of those orders (the shop's e-mail log) | |
| Logistics and ERP | the day's orders received by the logistician or the ERP | |
| Invoice numbering | continues the source's sequence: no gap, no duplicate, no restart | |
| Daily scheduled jobs and feeds | each has run since the opening, seen in the data | |
<!-- dayafter:end -->
