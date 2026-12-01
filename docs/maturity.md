# What has and has not been proven

The method comes from real migrations, and the controls below were run on real shops. On every
run, read the output, and do not trust an exit code you have not seen fail.

## What was measured on real data

### Reconciliation (1.6.1.20 carried to 9.2.0, read only)

- Every single-value metric declaration evaluates on the real 1.6 and on two real 9.2 databases
  (`capture-metrics.py --diagnose`): accounting, emails, shop, config-crossversion and schema on
  both sides, config, access, environment and files on the target.
- **28 / 28 parity** with the cutover's own reconciliation: the freeze snapshot that project took
  with its hand-written script, compared value by value with `dossier.py capture` of
  `accounting.tsv` + `emails.tsv` on the import database after the version hops — counts, invoice
  numbering, hashes of orders, stock and samples, French product slugs, real e-mails.
- `dossier.py capture` and `run --step 05-cutover` end to end on those databases: two captures of
  the same database pass the gate rows (`equivalent`); the import database against the live shop
  fails them, with 13 accounting differences and one e-mail difference, every one explained by
  the orders, customers and logins of the days after the opening.

### Every step's gate, same bench (read only)

- **00-audit** — `coverage-check.py` on the real tree and that project's notes folder: `gaps`,
  since that project kept its audit cards elsewhere. The access-log row stayed not configured: no
  log of the live shop was at hand.
- **01-data** — the containment registry passes `lint`; `verify --state contained` on the upgrade
  clone finds mail switched off but **33,405 real customer e-mails** — that clone was never
  anonymised (`mismatch`). `check-password-lineage.py` passes end to end on real data: same key in both files, the same key resolved by the target's PHP, a 1.6-format hash
  accepted and a wrong password rejected by the real 9.2 verifier.
- **02-modules** — `state_diff.py expect` on the target's `paymentOptions`, against a list written
  from the source's `displayPayment`: bank wire hooked although the 1.6 never offered it, cheque
  gone (`unexpected`); with that decision written, `as-expected`. The `carriers` set reads the
  same two carriers, same `id_reference`, on the real 1.6, the import database and the 9.2.

### A second real project (1.7.8.7 carried to 9.2.1, up to the runbook)

The chain scripted and replayed end to end without
intervention, `hop_check.py` reading `migrated` on each hop and catching, for real, an upgrade
that exited 0 with the database half migrated (`hop-did-not-apply`, an override fatal under 9);
the transplant (`landing_check.py prefix` at `renamed`, `leftovers` listing what the clean-up
left); the password lineage `ok`; every module decided and several custom modules rewritten from
their specification, some proven by a differential test against the old code; the theme step end
to end — capture, HTML templates, child theme, `child_theme.py deploy` and `enable` on the
staging, the gate run; `served_fingerprint.py`, `smoke.py`, `url_families.py`,
`audit_template_links.py` and `forbidden_values.py` run on its copies, their differences triaged.

### The theme step, on a real 9.2 front (read only, GET requests)

`capture.py` renders pages of a running 9.2 shop in a local Chrome, desktop and mobile, writes
the screenshots, the measures and the identity (palette, fonts, buttons), and marks a page that
does not load as not ok (`incomplete`); `verify_theme.py` reads that shop's served theme, its
single `<h1>` per page, its stylesheets, its logo and favicon and the rendered colour of its
add-to-cart button, and fails on the markers that shop's theme does not carry (`failures`).

## What has not been proven on real data

- A red caused by a migration defect introduced on purpose.
- `access_surfaces.py` (no production access log was at hand).
- `staging_delta.py` (its wordings, probes and SQL are read from the upgrade tool's and the
  releases' own files and from a 9.2 install schema, not from a run).
- The cutover, the rehearsal and the day after on a real project.

## Stub tests

Every control ships with tests that force it to go **red** — an unreachable site, a query
returning nothing, two hollow captures, unequal metric sets, a verifier that accepts any password,
a soft 404. They prove the controls **can fail**, not that their SQL fits every schema.

## Domain verification

`prestashop-upgrade-toolbox-core/references/version-facts.md` holds every version-pinned claim these
skills rely on, with the file it was read from and the date. Re-verify the rows a project touches
against the release archives that project pins.
