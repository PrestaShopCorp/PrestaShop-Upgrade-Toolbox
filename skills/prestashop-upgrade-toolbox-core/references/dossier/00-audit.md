# 00 — Migration audit

<!-- step: 00-audit · skill: prestashop-upgrade-toolbox-audit · status: not-started -->
<!-- status is one of not-started, in-progress, blocked, done. Change it in this comment; `dossier.py check --write` copies it into the README. done requires every gate row proven. -->

| Field | Value |
|---|---|
| Owner | |
| Started | |
| Last update | |
| Blocked by | |

## Gate

`dossier.py run --step 00-audit` executes these commands with the `source` profile (TREE: the shop's
files; ACCESS_LOG: a file or a directory of rotated access logs covering at least a week; CRONTAB:
the shop's crontab) and the `reference` profile, the local copy that runs. The reference copy has
its own containment registry, `containment-reference.tsv`: it runs the old shop's modules, not the
target's, and it is never switched back on, so each line's restore step says so (`never: reference
copy, discarded after the cutover`). Both containment rows run after every fresh import, before the
first page is served. The workstream reports go in `audit/`; the page families, shared with step 04,
in `url-families.tsv`; the surface inventory in `surfaces.tsv`.
What production serves is captured over HTTP, GET only, with the same page list
(`served-pages.txt`) on production and on the reference copy, before the gate runs:
`served_fingerprint.py --base {source.BASE_URL} --pages {dossier}/served-pages.txt --out {captures}/served-source`,
then the same with `{reference.BASE_URL}` into `{captures}/served-reference`. A capture is written
only when every page answered; `served-differences.tsv` explains each difference (state_diff.py
decisions format), signed and dated. A row run by hand cites its output saved under `logs/`: a result without its log is not a proof.

| Control | Command | Expected | Result |
|---|---|---|---|
| Reference copy containment registry complete | `containment_check.py lint --registry {dossier}/containment-reference.tsv` | well-formed | |
| Reference copy contained: no mail sent, addresses anonymised | `containment_check.py verify --registry {dossier}/containment-reference.tsv --state contained --sql-cmd {reference.SQL_CMD} --prefix {reference.PREFIX}` | as-declared | |
| Every item cited by a report | `coverage-check.py --shop {source.TREE} --reports {dossier}/audit` | covered | |
| Surfaces called without a page inventoried | `access_surfaces.py scan --log {source.ACCESS_LOG} --crontab {source.CRONTAB} --families {dossier}/url-families.tsv --inventory {dossier}/surfaces.tsv` | inventoried | |
| What production serves and the copy does not, explained | `state_diff.py compare {captures}/served-source {captures}/served-reference --decisions {dossier}/served-differences.tsv` | decided, identical | |

## Workstreams

A workstream is done when its "Done when" box is ticked and its section of the report
(`page/report/<section>.html`) is written.

| Workstream | State (measured · analysed · done) | Report | Notes |
|---|---|---|---|
| A Core files | | | |
| B Overrides | | | |
| C Modules | | | |
| D Theme | | | |
| E Data and files | | | |
| E′ Multistore, employees | | | |
| F Integrations | | | |
| H Multistore and international | | | |
| I Operations | | | |
| J Legal and financial | | | |
| K Cutover and performance | | | |
| SEO | | | |

## Workarounds on the reference copy

Each workaround with what it makes false or unmeasurable locally.

| Date | Workaround | Consequence for the audit |
|---|---|---|

## Target hosting — questions to the host

Advice only: the agent never changes the server. Each answer with its date and who gave it; none
blocks the migration.

| Question | Answer | Who, date |
|---|---|---|
| PHP and database versions; PHP on the command line; real memory limit | | |
| Backups hold the target's database and folder; a restore tested | | |
| Outbound connections, IPv4 and IPv6, to each third party | | |
| Scheduled jobs: crontab or hosting panel | | |
| Log rotation | | |
| Mail relay, TLS certificates | | |
| The switch on the day: DNS (and its TTL) or document root | | |

## Decision: upgrade in place or fresh install

Recommendation, the argument against it, who decided, when.

## Requests — merchant, host, vendors

Asked on day one by the intake, never waited for (`prestashop-upgrade-toolbox-core`,
`references/intake.md`). Add a line for each request made during the audit.

| Request | Asked to | Asked on | Received |
|---|---|---|---|
| Settings file with the cookie keys, through a secure channel | | | |
| Production access logs, at least two weeks | | | |
| Scheduled jobs: crontab or hosting panel scheduler | | | |
| Target hosting answers (table above) | | | |
| Vendors: ERP or logistics, payment providers, commercial modules | | | |

## Open questions
