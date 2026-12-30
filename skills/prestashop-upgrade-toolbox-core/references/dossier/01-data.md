# 01 — Data

<!-- step: 01-data · skill: prestashop-upgrade-toolbox-data · status: not-started -->
<!-- status is one of not-started, in-progress, blocked, done. Change it in this comment; `dossier.py check --write` copies it into the README. done requires every gate row proven. -->

| Field | Value |
|---|---|
| Owner | |
| Started | |
| Last update | |
| Blocked by | |

## Gate

`dossier.py run --step 01-data` executes these commands. Profiles: `clone`, the disposable copy the
hops run on; `source` and `staging` for the password lineage (CONFIG_FILE: a local copy of
settings.inc.php on the source, of app/config/parameters.php on the new install; PHP_CMD and ROOT:
how PHP runs on that install; SHELL_CMD: a shell where the new install's files are). The registry
is `containment.tsv`. The clone is disposable, so its two rows are run when the hop happens and
cite the log saved then; `myisam-decisions.tsv` holds a signed decision for each table left on
MyISAM, if any. A module kept but awaiting its vendor's version for the target keeps its rows until
the modules step installs it: list it with its reason in `awaited-modules.tsv` and add
`--keep {dossier}/awaited-modules.tsv` to the leftovers row; remove the line once the module is
installed. A file of `download/` already lost on the old shop is listed the same way in
`lost-files.tsv`, with `--keep {dossier}/lost-files.tsv` on the downloads row, and reported to the
merchant. A row run by hand cites its output saved under `logs/`: a result without its log is not a proof.

| Control | Command | Expected | Result |
|---|---|---|---|
| Containment registry complete | `containment_check.py lint --registry {dossier}/containment.tsv` | well-formed | |
| Working copy contained | `containment_check.py verify --registry {dossier}/containment.tsv --state contained --sql-cmd {clone.SQL_CMD} --prefix {clone.PREFIX}` | as-declared | |
| Every hop migrated, nothing lost | `hop_check.py hop …` — on the clone after each hop, before the next; cite the last hop's log here, the others in the hop table | migrated | |
| No table left on MyISAM before the hop to 9 | `hop_check.py engines …` — on the clone between the hop to 8 and the hop to 9; cite its log | innodb | |
| Tables renamed to the new install's prefix | `landing_check.py prefix --sql-cmd {staging.SQL_CMD} --config {staging.CONFIG_FILE} --old-prefix {clone.PREFIX}` | renamed | |
| No leftover after the clean-up | `landing_check.py leftovers --sql-cmd {staging.SQL_CMD} --prefix {staging.PREFIX} --shell-cmd {staging.SHELL_CMD} --root {staging.ROOT}` | clean | |
| Every file the database names in download/ is there | `landing_check.py downloads --sql-cmd {staging.SQL_CMD} --prefix {staging.PREFIX} --shell-cmd {staging.SHELL_CMD} --root {staging.ROOT}` | files-present | |
| Customer passwords still verifiable | `check-password-lineage.py --source-config {source.CONFIG_FILE} --target-config {staging.CONFIG_FILE} --target-php {staging.PHP_CMD} --target-root {staging.ROOT}` | ok | |

## Hops

One row per hop, and one for the conversion to InnoDB between the hop to 8 and the hop to 9:
the `hop_check.py` status and its log, never the tool's output.

| Hop | Runtime | `hop_check.py` (status · log) | Perimeter diff (`state_diff.py compare`) | Duration | Date |
|---|---|---|---|---|---|

## Transplant

The upgraded database imported whole into the new install — each step a script, replayed at the
cutover (`prestashop-upgrade-toolbox-data/references/landing-the-data.md`, §0).

| Step | Script · log | Date |
|---|---|---|
| New install's prefix (random), read from its parameters file | | |
| New install's database backed up, dated name | | |
| Clone dump kept (import base of the cutover) | | |
| Import, then tables renamed to the new prefix | | |
| Three cookie keys copied from the clone | | |
| Theme set on the new install's theme | | |
| Environment values re-baselined, cache cleared | | |
| Clean-up: menu entries of absent modules, ghost modules, entities missing a row | | |

## Files

| Directory | Source count | Target count | Derivatives regenerated |
|---|---|---|---|
| img/ | | | |
| download/ | | | |
| upload/ | | | |
| mails/ (overridden) | | | |

## What the transplant overwrote, and how it is replayed

## Open questions
