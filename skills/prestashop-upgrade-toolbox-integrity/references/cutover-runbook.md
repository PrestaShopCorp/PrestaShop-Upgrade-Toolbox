# Cutover runbook

The operational document of the rehearsal (J-2), of the day itself (J) and of the day after (J+1):
what to run, in what order, who does it, what to check, and what to do when it goes wrong. Write the
project's own version from this template — the value is in it being **specific and rehearsed**, not
in it being elegant. Every line of it comes from something done or found before: a step of the
chain, a setting of a third party noted in the audit, a case the rehearsal revealed.

**Guiding property:** the chain reads a dump, so **the source is never modified**. As long as the
switch has not happened, abandoning costs one command and nothing else. Protect that property; it
is what makes the whole day survivable.

**Who does what.** Every step names who does it — the **agent**, the **merchant** or the **host**.
Server configuration (the switch by DNS or document root, the crontab or the hosting panel's
scheduler, the CDN, backups) and every setting on a third party's side (a payment provider's
sandbox mode, its keys, a notification URL, a list at an e-mailing service) are done by the
merchant or the host; the runbook writes them as advice and boxes, and the controls check their
effect from outside. The agent changes none of them on its own. If the merchant gives the agent a
shell on the server to do more, that access and what is done with it are the merchant's
responsibility, written in the dossier.

---

## 0. The model: replay the chain, carry the staging over, prove it

On the day, the shop is closed, its database dumped, and **the chain replayed** on that fresh dump:
the hops with their checks, the transplant and its clean-up. Nothing of the staging shop is
imported as a whole, and **no module is reinstalled**: what acceptance validated in the database —
modules installed and configured, hook attachments, order statuses a payment module created,
settings changed by hand, translations — comes back by the **carry-over**, table by table and key
by key. The staging's test orders and customers are never carried.

The carry-over compares three databases (`scripts/staging_delta.py`):

| Letter | Database | When it is taken |
|---|---|---|
| **B** | the database the staging was created from — the transplant's import base (step 5 of the timeline), kept with its sha256 | when the staging is built |
| **P** | the staging, dumped | at J-2, then again on the day |
| **F** | the fresh database the chain just produced from the frozen production | at J-2 (rehearsal), then on the day |

Per table — and per key for the configuration table — a table only staging changed is taken from
staging; one only the source changed stays fresh; one changed on both sides is a **conflict**; one
staging never touched while the fresh database differs is a **divergence**. Conflicts and
divergences stop the run until a resolution file decides each one, with a reason — never a default:
the creation base can carry hand-made settings the chain never replays, and a default silently
loses all of them. Then the **final diff**: every table that still differs from staging must be
data, excluded, or kept fresh on purpose, or the import does not happen.

1. **Classify** every table B and P differ on (`staging_delta.py classify`): `carry` (configuration
   staging may have changed), `data` (always from the source), `exclude` (staging-only content:
   test orders, logs, sessions), `keyed` (the configuration table, compared key by key).
   The `shop` table differs as soon as the reproduced theme is enabled on staging (`theme_name`):
   `exclude` it — the replay writes it (`child_theme.py enable`, step 6) — unless acceptance changed
   another of its columns, then `carry` it and check `theme_name` names the child theme.
2. **Check the ids** the staging created: export `<table> TAB <next id>` from B, F and P and run
   `staging_delta.py ids`. A carried table where both the staging and the source created rows
   since B — an order status, a carrier — would have its rows overwritten or duplicated: decide it
   (renumber on staging, or keep fresh) before the plan. The configuration keys are carried by
   name, never with their row id.

   ```sql
   -- MySQL 8: without the first line, AUTO_INCREMENT is read from a 24-hour cache and a real
   -- collision passes. MariaDB has no such variable: drop the SET line there.
   SET SESSION information_schema_stats_expiry = 0;
   SELECT TABLE_NAME, AUTO_INCREMENT FROM information_schema.TABLES
    WHERE TABLE_SCHEMA = DATABASE() AND AUTO_INCREMENT IS NOT NULL;
   ```
3. **Plan** (`staging_delta.py plan B F P --classes … --resolutions …`), then the same key by key
   for the configuration table (`--scope all`). Carry over what the plan says.
4. **Re-run the production values** (domain, re-enabled guardrails) after the carry-over: the
   carried configuration holds staging's guardrails.
5. **Final diff** — `staging_delta.py final P FINAL` at `STATUS: matches-staging`, or no import.

**The staging is frozen from the rehearsal to the day.** Its fingerprint taken at J-2 and the one
taken on the day must be identical (`staging_delta.py frozen`): a change made in between is missing
from the plan. The staging dump of the day serves twice — base P of the comparison, and the
rollback base (§4) — precisely because nothing moves it after J-2.

If the measured difference between B and P is empty (`classify` lists nothing), the carry-over
carries nothing — the log of that run is the proof, never a sentence. An incremental delta of the
business data (copying the orders taken since an earlier dump) is not a strategy here: it puts new
code next to accounting data, which is the risk the replayed chain removes.

---

## 1. Before naming a date

Each one is cleared, in writing, before the rehearsal. None can be improvised on the day.

- [ ] **The chain replayed end to end at least once**, on a dump that is not frozen, every hop at
      `hop_check.py` `STATUS: migrated`. Its duration is the freeze window; a chain assembled
      from partial runs has never been measured.
- [ ] **The archives reconstituted and kept off the machine** — release archives, upgrade-tool
      versions, the checksum manifests rebuilt for releases that publish none.
- [ ] **Each payment module installed and tested in sandbox**, checkout exercised end to end; the
      module's card says what the **merchant** switches on the day (sandbox off, production keys,
      notification URL) and in which interface.
- [ ] **Each third-party integration (ERP, logistics, marketplace): a test environment asked of the
      provider.** Validated there for real; when the provider has none, in dry run — nothing sent,
      the payloads it would have sent and its log kept as the proof.
- [ ] **Product images carried and their derivatives regenerated**, both measured
      (`metrics/files.tsv` next to `product_images_rows` and `image_types_hash`).
- [ ] **The search index rebuilt** and non-empty.
- [ ] **The theme deployed and enabled by script** on a freshly reloaded database
      (`child_theme.py deploy`, `enable`), and the gate of `03-theme` proven on the staging: the
      import resets the shop's theme, nothing of it is set by hand.
- [ ] **The employees / permissions decision made in writing**, and a non-SuperAdmin profile able
      to open the back office.
- [ ] **Multistore either out of scope in writing, or covered** (`metrics/shop.tsv`).
- [ ] **The target's scheduled jobs written and checked** before J-2: each URL called with a fake
      token answers 403 (`cron-routes.tsv`, `smoke.py`), nothing triggered. Installing them is the
      host's or the merchant's box on the day; the source's are stopped the same way.
- [ ] **The before cells of the before/after checks taken** on the production source
      (`05-cutover.md`), while it still runs.
- [ ] **The forbidden values listed** (`forbidden-values.local.tsv`): the staging domain first, then
      every test value typed during acceptance — a fake bank account, a debugging module, a test
      endpoint. Completed until the rehearsal.
- [ ] **The decided URL losses listed** (`seo-expected-losses.txt`): each URL of the freeze
      inventory that will not answer on the new shop, with its reason.
- [ ] **The merchant's tolerance for downtime** known, and the blackout calendar.
- [ ] **A test customer with a known password** created on the source, so its login on the target
      is a go/no-go criterion.
- [ ] **The containment registry written and linted** (`containment_check.py lint`), every channel
      with its restore step for the day.
- [ ] **Every surface third parties call without a page inventoried** (`access_surfaces.py`,
      `STATUS: inventoried`), each with its owner and its post-switch check.
- [ ] **The URL families file calibrated** against the live shop (`url_families.py`).

**Advice for the host and the merchant**, recorded in the dossier, blocking nothing:

- if the switch goes through a DNS change, lower its TTL a few days before — a rollback then takes
  minutes instead of hours; if it is a document root changed on the same server, write who does it;
- the backups of the new shop hold its database and its folder, and a restore has been tested;
- the outbound connections, IPv4 and IPv6, reach each third party; PHP on the command line, the
  memory limit and the log rotation are set.

Invoices: PrestaShop does not store invoice PDFs, it regenerates them from the database. What
protects the invoices is their numbers and totals, compared in full by the reconciliation
(`metrics/accounting.tsv`) — no PDF archive is needed.

---

## 2. J-2 — the rehearsal

The whole day, replayed on a fresh production dump, timed, the shop **not** closed. It is where the
surprises belong.

1. Fresh production dump; the chain replayed on it, every hop checked; the transplant and its
   clean-up.
2. **Staging dump → P**; fingerprint it, and keep the fingerprint as `delta/staging-j2.tsv`.
3. The carry-over of §0, end to end, up to `final` at `matches-staging`. Every conflict, divergence
   or id collision found here gets its resolution now — and a line of this runbook.
4. **The modules' own cases** (`prestashop-upgrade-toolbox-modules`, "On the day"): a table written on
   both sides, a module's own data script to replay, a module updated during acceptance whose
   update must be replayed. Each one found becomes a line of §3.
5. **Prove the rollback base restores**: restore the staging dump into a throwaway local database,
   dump that database, fingerprint both and compare (`staging_delta.py frozen`) — identical, or the
   rollback of the day is a hypothesis.
6. Play **one NO-GO** on purpose (a criterion failed, the rollback started) — a gate never seen
   refusing is not a gate.
7. Write the duration of every step. From here, **the staging is frozen** until the day.

---

## 3. The day

Record a **measured** duration for every step, run by run. An inflated schedule is not a safety
margin: it hides the only number that matters — how long the shop is closed. Never publish an
estimate as a measurement.

| # | Step | Who | Proof |
|---|---|---|---|
| 1 | Third-party integrations stopped — **before** the maintenance (trap below) | merchant | provider's confirmation |
| 2 | Source in **maintenance**, its scheduled jobs stopped | agent (maintenance) · host (jobs) | `PS_SHOP_ENABLE` re-read from the database |
| 3 | **Freeze proven**: capture `--env freeze`, then five minutes later `--env freeze --label freeze-recheck --only accounting` | agent | gate row "Source frozen", `orders_last_id` unchanged |
| 4 | Fresh production dump, and the **files changed since acceptance** exported (images of products created since, `download/`, `upload/`); the files rewritten modules keep **outside the web root** copied there | agent · host (access) | sizes and counts in the log |
| 5 | **Staging dump** — base P of the comparison **and** rollback base, kept; its fingerprint compared with J-2's | agent | gate row "Staging frozen" |
| 6 | **The chain** on the fresh dump, **offline** (the hop containers do not reach the vendor's APIs): hops (`hop_check.py` each), transplant into the new production install, clean-up; the **structure replays** (collations, missing pages and URLs in `meta`, `prestashop-upgrade-toolbox-data/references/landing-the-data.md` §5) before the carry-over; the theme deployed and enabled (`child_theme.py deploy`, `enable`) and its database state replayed | agent | `hop_check.py`, `landing_check.py`, `child_theme.py` logs; each replay's output, and its second run changing nothing |
| 7 | **The carry-over** of §0: ids, plan, carry, production values re-run, `final` | agent | gate rows "Ids…", "Staging carry-over" |
| 8 | The lines the rehearsal added: module data scripts (with the old module ids recorded before the clean-up removed their rows), module updates replayed; then the **other replays of §5**: native modules re-enabled, the faceted search's price index and the search index rebuilt (several GB: its duration measured at J-2), redirects written last | agent | each with its log and post-condition; gate row "Table structure" |
| 9 | **Images**: the changed files copied — `img/` whole, its root (logo, favicon, invoice and e-mail logos) and `img/cms/` included, and the modules' own upload folders — the derivatives of the products created since acceptance regenerated | agent | `files.tsv` freeze vs production; the logo and favicon answer 200 |
| 10 | **Caches**: PrestaShop's cleared; the **CDN purged** | agent (PrestaShop) · host or merchant (CDN) | the CDN's purge log |
| 11 | **Sitemaps and feeds regenerated** on the new domain; **mail templates regenerated** (`bin/console prestashop:mail:generate <theme> <lang> --overwrite`, each active language: a template carries the address of the shop it was generated on, and without `--overwrite` an existing one is kept; `--overwrite` also replaces a customised template of the same name — keep those in the theme, `prestashop-upgrade-toolbox-theme`, `references/restitution.md`) | agent | `url_families.py`, `forbidden_values.py` (no staging address in `mails/`) |
| 12 | Guardrails switched back on (`containment_check.py verify --state live`) | agent | gate row |
| 13 | **Third-party switches**: payment out of sandbox, production keys, notification URL, lists, feeds declared — one box per item of the module and flow cards | **merchant**, in each provider's interface | the effect, checked in step 15 |
| 14 | The target's **scheduled jobs installed**; checked not to be served the maintenance page (503) | host or merchant | the job's first trace in the data |
| 15 | **GO / NO-GO**: every gate row of `05-cutover.md`, the after cells of the before/after checks, the manual criteria below | agent, merchant | the gate |
| 16 | **Open**: the switch (DNS or document root), the maintenance lifted | host · merchant | the new shop answers on the domain |

> 🔴 **Ordering trap.** Stop the third-party integrations **before** putting the shop into
> maintenance and taking the freeze — not after. The other way round manufactures exactly the
> invisible delta the freeze exists to prevent: writes that land after the reference snapshot and
> are never carried over.

> 🔴 **A freeze must be proven, not announced.** Re-read the shop's "enabled" flag from the
> database, then capture the accounting twice, five minutes apart: the last order id and every
> total unchanged. A script without error handling returns success whatever happens — and a wrong
> database socket then leaves the shop **open** for the whole window while the operator reads
> "freeze done". Back up the scheduled-job table and the maintenance allow-list too: restoring
> them must not depend on anyone's memory.

### Manual criteria, before anyone says "go"

1. **A customer login** with a password of the source lineage, in a clean browser.
2. **Back office**: SuperAdmin *and* a restricted profile; open a recent order; generate its
   invoice PDF.
3. **A product page with its images**, a friendly image URL answering 200 with an image type.
4. **A storefront search** for a known term, with results.
5. **A real order of a small amount** with each payment method switched to production: the right
   status, the e-mail received, the invoice — then **refunded**. The payment module is no longer in
   test mode.
6. **One e-mail actually received** through the production relay; a contact message received by
   someone.

If any criterion fails → **NO-GO** → §4.

---

## 4. Rollback

### Before the switch — cost: minutes

The source was never touched: it is intact, merely in maintenance. Lift the maintenance, restore
its scheduled jobs, tell the third parties (and the merchant switches the providers back). **No
loss**: the shop was closed, no order was taken. Keep the failed target for autopsy.

Returning the new install to the staging state uses **the staging dump of the day** (step 5) —
restorable, since the rehearsal restored the same dump and compared it. After restoring, re-run
`check-password-lineage.py` and check the storefront answers.

> 🔴 **Restore the parameters file with its timestamp and you restore nothing.** On 9,
> `app/config/parameters.php` is cached into `var/cache/<env>/appParameters.php` and only
> regenerated when the file's mtime is **newer**. A `cp -p` / `rsync -t` / archive restore keeps
> the old mtime, so the shop goes on serving the previous cookie key while the file on disk reads
> correct. That is why the lineage control asks PHP for the key it resolved. `touch` the file and
> clear that cache as part of the restore.

### After the switch

1. **Switch back** (the host: DNS or document root).
2. **Re-open the source** and restore its scheduled jobs.
3. **Close the new shop** so it stops taking orders.
4. **Orders taken on the new shop meanwhile:** handle them **manually**. A reverse ETL written
   under pressure, on accounting data, is riskier than re-entering a handful of orders.
5. **Uninstall nothing for a week**: the source must stay startable.

### Invoice numbering — an accounting decision, not a technical one

If the new shop issues invoice numbers and you then roll back, the source would re-issue the
**same numbers** → duplicates in the accounts. Initialise the new shop's counter safely above the
source's maximum: a rollback then leaves a **gap**, never a duplicate. **Get this confirmed in
writing** by whoever owns the accounts.

---

## 5. The day after (J+1) — the last check

One pass, with written expectations (`05-cutover.md`, "The day after"):

- **the real orders of the day**, per payment method, at the expected status — none stuck awaiting
  payment, which is the sign of a notification that does not arrive. A method with no real order
  yet stays "waiting for the first order", never "checked";
- **the confirmation e-mails** sent for those orders (the shop's e-mail log);
- **the day's orders received** by the logistician or the ERP;
- **the invoice numbering** continuing the source's sequence — no gap, no duplicate, no restart;
- **the daily scheduled jobs and feeds** run since the opening, seen in the data.

After that, the shop is the merchant's to watch. Hand over, as information, what is worth looking
at in the first weeks, with the reference values the audit measured: the order rate by hour, the
weekly jobs and feeds (each one's first run), the 404s in the logs and the search console, the
stock movements, the page speed. Judging whether a change there is normal takes knowing the
business — it is the merchant's call. Remind them to change the install's admin password.

---

## 6. What the scripts will never do

By design — these are irreversible, they reach other people, or they depend on a configuration the
plugin cannot know:

- switch the DNS or the document root;
- open the new shop to the public;
- install, change or stop a scheduled job on a server;
- purge a CDN, change a server, a backup or a PHP setting;
- change a setting on a third party's side (payment mode, keys, notification URL, lists);
- tell the third parties their integrations are suspended;
- copy a backup off the machine.
