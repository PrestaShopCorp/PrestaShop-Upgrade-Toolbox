# Migration dossier — {{SHOP}}

<!-- dossier: language={{LANG}} source={{SOURCE}} target={{TARGET}} created={{DATE}} -->

**Language of this dossier:** {{LANG}} — every entry is written in it, headings included.
**Source:** PrestaShop {{SOURCE}} · **Target:** PrestaShop {{TARGET}}

One file per step, kept up to date while the migration runs. A step is **done** only when its gate
table carries, for every control, the `STATUS:` line the control printed and its date —
`dossier.py check` refuses anything else. Findings, decisions and workarounds go in the step file
where they happen; the journal keeps time, problems and solutions in date order.

`dossier.html` is the page of this dossier, for the merchant, the agency and the host: rewritten
by `dossier.py check --write` from these files and from the fragments of `page/`, never edited by
hand. `audit-report.html` is the audit's report, written by `dossier.py report` the same way:
laid out when the audit's phase 2 starts, filled as each workstream closes.

Machine registers (TSV, captures, decisions files) sit next to these files. Anything holding a
secret or a personal datum ends in `.local.md` or `.local.tsv` and is never committed.

## Steps

<!-- steps:begin -->
<!-- steps:end -->

## Starting point

What the intake read and what was declared (`prestashop-upgrade-toolbox-core`, `references/intake.md`).
A value read says where; a value declared says by whom. A value still to read waits for the
reference copy (phase 1) and is filled then, with its source.

| Item | Value | Read in, or declared by | Date |
|---|---|---|---|
| Source version | | | |
| Target version (pinned) | | | |
| Shop name | | | |
| Production URL | | | |
| Default language | | | |
| Multistore (shops) | | | |
| Markets (languages, currencies, countries active) | | | |
| Custom code (override files, module folders) | | | |
| Heavier path triggered by | none | | |
| Merchant | | | |
| Agency, or who runs the migration | | | |
| Host | | | |
| Access to the server (panel, FTP, SSH, none) | | | |

## Environments

One profile per database or copy, `<env>.local.env` next to these files (template:
`profile.example.env`), never committed. A profile names ONE thing: when a step needs another
database, it uses another environment, never a repointed profile.

| Environment | SIDE | What it is | Used by |
|---|---|---|---|
| `source` | source | the live shop — read only: a copy of its files, its logs, its crontab, its configuration file, and its BASE_URL, read over HTTP with GET only | 00, 01, 03 |
| `reference` | source | the local copy of the source that runs (audit) | 00, 03, 04 |
| `clone` | target | the disposable copy the version hops run on | 01 |
| `import` | source | the dump the staging was built from | 04 |
| `vanilla` | target | a fresh install of the target version, no data | 03, 04 |
| `staging` | target | the new shop being accepted | 01, 02, 03, 04 |
| `rehearsal-dump` | source | the fresh production dump the rehearsal replays | 05 |
| `rehearsal` | target | the shop the rehearsal produced | 05 |
| `freeze` | source | the production database at the freeze | 05 |
| `production` | target | the new shop on the day, before opening | 05 |

## Topology

The three environments of this project (source, upgrade clone, target): container or host names,
ports, database names, table prefix, where the credentials live (`topology.local.md`), and the
other shops on the same machine. Multistore or not, stated explicitly.
