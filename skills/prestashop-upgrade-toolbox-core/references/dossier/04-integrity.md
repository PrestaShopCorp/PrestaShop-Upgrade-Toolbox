# 04 — Integrity

<!-- step: 04-integrity · skill: prestashop-upgrade-toolbox-integrity · status: not-started -->
<!-- status is one of not-started, in-progress, blocked, done. Change it in this comment; `dossier.py check --write` copies it into the README. done requires every gate row proven. -->

| Field | Value |
|---|---|
| Owner | |
| Started | |
| Last update | |
| Blocked by | |

## Gate

`dossier.py run --step 04-integrity` executes these commands. Captures first, one per environment:
`dossier.py capture --env import` (the dump the staging was built from), `--env staging`,
`--env reference --only files` (the local copy of the source, for its served files) and
`--env vanilla --only schema-sets` (a fresh install of the target version). Files named
`{dossier}/…` are this dossier's own. A row run by hand cites its output saved under `logs/`: a result without its log is not a proof.

| Control | Command | Expected | Result |
|---|---|---|---|
| Business data reconciled | `compare-captures.py {captures}/import/accounting.tsv {captures}/staging/accounting.tsv --sides source:target` | equivalent | |
| Served files carried over | `compare-captures.py {captures}/reference/files.tsv {captures}/staging/files.tsv --sides source:target` | equivalent | |
| Every vanilla table and column of the target version present | `compare-sets.py {captures}/vanilla/schema-sets {captures}/staging/schema-sets --restrict-to-common tables` | covered | |
| URL families known from outside answer | `url_families.py check --families {dossier}/url-families.tsv --base {staging.BASE_URL} --from-paths {dossier}/known-urls.txt` | reachable | |
| Critical routes, no soft 404 | `smoke.py --base {staging.BASE_URL} --routes {dossier}/routes.tsv` | ok | |
| Navigation intact, template by template | `audit_template_links.py --source {reference.BASE_URL} --target {staging.BASE_URL} --pages {reference.TEMPLATE_PAGES} --out {dossier}/logs/template-links` | clean | |
| No leftover after acceptance | `landing_check.py leftovers --sql-cmd {staging.SQL_CMD} --prefix {staging.PREFIX} --shell-cmd {staging.SHELL_CMD} --root {staging.ROOT}` | clean | |

## Checks before and after

The project plan's before/after checks are measured on the final production, on the day: their
table is in `05-cutover.md`. Take their **before** cells now, on the production source, while it
still runs.

## Findings

| Finding | Verdict (regression · decision · pre-existing) | Action |
|---|---|---|

## Holes in the acceptance

What could not be tested, written as a hole, not as a finishing touch.
