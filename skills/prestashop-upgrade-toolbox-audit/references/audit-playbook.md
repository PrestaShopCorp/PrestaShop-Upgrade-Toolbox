# Audit playbook — workstreams A→K

Prerequisite: download and unpack the **exact vanilla release** of the shop's version. Every diff
below is against it. Adapt `<prefix>_` to the shop's table prefix and use its own MySQL client.

Throughout: **measure, do not assume**. And read what you find — a large diff is not automatically
a feature to carry over.

> 🔴 **The commands below MEASURE a workstream; they do not complete it.** Apply the mandatory
> steps of `SKILL.md` ("How to run every workstream") to each section: size it and tell the user,
> read every item and write its card, then tick the **Done when** box that closes the section and
> write its section of the report (`page/report/<section>.html`, "The end-of-audit report" below).
> A workstream whose commands ran but whose items were not read is reported as *measured — analysis
> pending*, never as *done*.

## A. Modified core files

```bash
V=/path/to/vanilla ; L=/path/to/shop
python3 scripts/core-diff.py --vanilla "$V" --shop "$L" \
  --exclude '^tools/(tcpdf|smarty|profiling)/' --diff-out /tmp/core-hunks.txt
```

- 🔴 **Do not size this workstream with `diff -w` and a line count.** `-w` ignores spaces inside a
  line, not a statement re-split across lines: a file whose braces moved shows hundreds of
  "changed lines" for a few dozen real changes, and the inflated figure goes straight into the
  decision grid. `core-diff.py` compares **statements** after removing comments and all
  whitespace, refuses to run against a vanilla tree of another release, separates
  comment/format-only files, and reports libraries (`--exclude`) apart from the shop's own changes.
- **Then read every changed file's hunks** (`--diff-out`) and classify each file: *business*
  (behaviour the shop relies on — becomes a module specification), *operations / debug /
  security* (debug switches, logging, a disabled cache backend), *compatibility* (PHP-version
  patches: `create_function`, `each()`, `count()` guards — irrelevant on the target), *library*
  (a bundled library partially upgraded), *syntax only*.
- **Business changes hidden in the core are the dangerous ones**: an in-place upgrade overwrites
  core files without warning, so they vanish silently. Typical finds: order-handling screens,
  extra attachments on customer-service messages, an e-mail variable chosen by customer group, a
  notification removed on credit notes, a price display rule, a front office switched off for
  secondary shops in the bootstrap.
- Count the **callers** of every helper the core gained (`grep -rho 'Tools::<name>('`): a function
  used hundreds of times in templates is a theme requirement, one used once is a detail.
- List the **classes added** to `classes/` (`ADDED=` lines) with their table and callers.
- Note **forgotten debugging** reachable from outside (a request parameter that dumps data and
  `die()`s) — it is a finding, written in the audit with the file and line.
- Exclude files you modified yourself to get the shop running locally.

**Done when** — Every non-vanilla core file is classified (business / operations-debug-security / compatibility / library / syntax) from `core-diff.py` run against the exact release; every **business** change has a card; the classes added to the core are listed with their tables and callers; forgotten debugging reachable from outside is written as a finding.

## B. Overrides

```bash
python3 scripts/override-map.py --vanilla "$V" --shop "$L" --php <php-cli> \
  --methods-out /tmp/override-methods.tsv --files-out /tmp/override-files.tsv
```

🔴 **Line counts say nothing about an override.** A huge utility override can be ninety new
helpers and no core change; a medium one can be order creation rewritten. The map classifies every
method: **NEW**, **EXTEND** (calls `parent::` and repeats little of the core method), **REPLACE**
(the core method copied, wholly or in part, then edited — an in-place upgrade drops it, a fresh
install must rebuild it) or **IDENTICAL** (a copy that changes nothing: dead weight). EXTEND and
REPLACE are told apart by the statements shared with the core method and by where `parent::` is
called, not by length (the script's help gives the rule, the threshold, why, and its limit). It also flags what a listing never shows:

- **`SILENT_CORE_REPLACEMENT`** — an override file declaring the core class itself (`XxxCore`):
  the class index loads it instead of the core file, so a modified core file can be dead code;
- **`MODULE_BLOCK` / `ORPHAN_MODULE_BLOCK`** — code a module wrote at install time (`* module:`
  annotation): it belongs to that module, and an orphan belongs to one that is gone;
- **`NO_VANILLA_COUNTERPART`** — an override extending a core class under another file name;
- **`NO_METHOD`** — an override that declares no method: it adds or changes only constants or
  properties (listed), which a module may read by name, so the file needs a card even though no
  method changed; or it declares nothing at all (`none; none`), dead weight to remove.

Then, per file, a card (SKILL.md, step 3). **Read the REPLACE diffs yourself** for the classes
that carry money, stock and legal weight — order creation (`PaymentModule::validateOrder`), order,
order detail, order history, invoices, credit notes, cart (delivery options, shipping cost), cart
rules, product price, the front controller and the back-office order controller. The usual
discoveries there, each one a decision input:

- **the order model changed**: one order carrying several carriers (one per product or per
  supplier) instead of the native split into several orders — the target splits, so the ETL and
  the back office need a design decision;
- **native stock bypassed**: stock decremented in custom per-warehouse tables, native stock no
  longer updated on status changes — the source of truth is not where the core thinks it is;
- **invoice or delivery-slip numbering overridden** — check it in J *as printed*;
- **credit-note safeguards removed** (refundable quantity no longer capped, amounts editable after
  issue, VAT recomputed with a hard-coded rate);
- **order addresses frozen** by duplicating them into hidden rows at order time — those rows are
  what the invoices show and must be carried over as such;
- **native search indexation disabled** (`Search::indexation` short-circuited): measure how many
  active products are missing from the index; the target will need a full re-index.

For each: what it does, why it exists, and whether it is portable. The override mechanism still
exists in 9 with differences — but on a migration the right question is usually *"can this
become a module and a hook?"* (`prestashop-upgrade-toolbox-modules`), not *"can this override be ported?"*.

### Subsystems an override short-circuits

Some overrides do not adjust a native behaviour, they **replace a whole subsystem**: search,
price computation, page cache, routing, mail sending. When that happens, the native subsystem's
**configuration in the source is dead code** — it was stored, displayed in the back office, and
never read. Carry it over faithfully and the target, where the native code runs again, behaves
differently: a search weight set to zero that had no effect in the source, for instance, silently
disables a lookup on the target.

For each override, record:

- which native subsystem it bypasses, if any;
- the configuration keys of that subsystem (`SELECT name, value FROM <prefix>_configuration WHERE
  name LIKE 'PS_SEARCH_%'`, and so on for the subsystem concerned); a key that holds a password, a
  key or a token is read by name and whether it is set, never by its value (the masked query of
  "Configuration inventory" below);
- whether the target will run the native subsystem again, or a rewritten module.

That list is an input to the ETL: those keys are **re-decided** in light of the port, never copied
blind.

Read the overrides for **hard-coded production URLs** too (`grep -rn 'https\?://' override/`): a
redirect to the production domain is both a containment leak on the working copy and a behaviour
the target must not inherit by accident.

**Done when** — `override-map.py` has run and its flags (silent core replacement, module blocks, orphans, no vanilla counterpart, no method) are explained; every **REPLACE** method of the money / stock / legal classes listed above was read by you; every override file has a card with usage evidence and fate; module-installed code is separated from the shop's own.

## C. Modules — automatic triage, then focus

```bash
# native = present in the vanilla release; everything else is third-party or custom
ls "$V/modules" | grep -vE '^index\.php$' | sort > /tmp/native.txt
ls -d "$L"/modules/*/ | xargs -n1 basename | sort   > /tmp/local.txt
mysql … -e "SELECT name, active FROM <prefix>_module"   # installed ones only
comm -23 /tmp/local.txt /tmp/native.txt              # non-native
```

- Expect **far more directories than installed modules**: leftovers accumulate for years.
- 🔴 Triage is the *measured* level. **Done** means one card per installed module: role, real usage
  (hooks registered and active on which shops, back-office tabs, front controllers referenced by
  the theme or the route table, its tables' most recent rows), data, outbound flows, fate.
  Read custom modules that touch money, stock or orders yourself; delegate the rest.
- Look for modules that are **gone but still called** — a template including a missing module's
  hook output, a controller instantiating a missing class — they show up as blank pages or fatal
  errors on rarely visited URLs.
- **Start from what production serves**, not only from the database: every module in the
  `module.set` of production's served fingerprint (Baselines, below) has a card. A module the
  pages load but nobody listed is a function of the shop nobody decided.
- Classify: legacy native (renamed or replaced in 9), official, commercial third-party, custom.
- Flag every module with an **outbound flow** (payment, analytics, feeds, SaaS, ERP): those are
  both containment subjects and reconnection work.
- **Its settings on the third party's side go on the card too**: the notification URL registered
  with the provider, the options of the production contract, the sandbox or production mode, the
  list or account it writes to. They are not in the database and nobody remembers them on the day.
  On the cutover each one becomes a box of the runbook — done **by the merchant**, in the
  provider's own interface, never by the agent — and the acceptance checks its effect.
- **Table prefix written by hand.** The target is installed with a random table prefix, so any
  custom code (custom modules, overrides, scripts outside the dispatcher) that writes `ps_` instead
  of `_DB_PREFIX_` breaks on it. List every occurrence:

  ```bash
  grep -rnE "[\"'\` (]ps_[a-z_]+" --include=*.php --include=*.tpl override modules/<custom> <scripts>
  ```

  Each one is fixed in the port, or the reason it is harmless is written.
- **Compare the installed names to the directories case-sensitively.** PrestaShop loads
  `modules/<name>/<name>.php` with the name stored in `<prefix>_module`. If the stored name and the
  directory differ only by case, a case-sensitive production filesystem never finds the file — the
  module is "installed and active" yet has never run — while a case-insensitive workstation loads
  it twice and dies on a duplicate class. Either way the inventory is wrong until this is checked:

  ```bash
  mysql … -N -e "SELECT name FROM <prefix>_module" | sort > /tmp/db.txt
  ls "$L/modules" | sort > /tmp/dirs.txt
  comm -23 /tmp/db.txt /tmp/dirs.txt          # installed, no directory with that exact name
  comm -23 <(tr 'A-Z' 'a-z' </tmp/db.txt | sort) <(tr 'A-Z' 'a-z' </tmp/dirs.txt | sort)
  # a name in the first list but not in the second = a case mismatch, not a missing module
  ```

### Third-party modules: version, vendor, licence, known vulnerabilities

Compatibility is one column; the decision needs five more. For every commercial or community
module still in scope:

| Column | How to fill it |
|---|---|
| installed version | `SELECT name, version FROM <prefix>_module` |
| vendor and channel | the module's own header or `config.xml` author, and where it was bought |
| PrestaShop 9 version exists? | the vendor's catalogue — **ask**, do not infer it from the module name |
| licence cost of that version | a quote from the vendor; a renewal is a budget line, not a detail |
| known vulnerabilities | public PrestaShop security advisories for that module and version |
| maintained? | date of the last release; a vendor that no longer answers means a rewrite |

A module with a published vulnerability at the installed version is a finding, reported to the merchant and
fixed in production independently of the migration. The vendor questions are
**lead-time actions** (see the Phase 0 list in `SKILL.md`): send them during the audit, not when the
module is about to be reinstalled.

**Done when** — Every **installed** module has a card with usage evidence; every third-party module also has vendor, target-version availability (with its source), licence and known vulnerabilities; directories without a module row and rows without a directory (case!) are explained; modules gone but still called are listed.

## D. Theme

```bash
# The theme ACTUALLY served — do not trust the directory name or the config:
curl -s "http://localhost:<port>/index.php" |
  grep -oiE '/themes/[a-z0-9_-]+/' | sort | uniq -c
mysql … -e "SELECT id_shop, id_theme FROM <prefix>_shop"
diff -rq "$V/themes/<theme>" "$L/themes/<theme>" | grep -c differ
```

A 1.6 theme is **incompatible** with 9: it will be rebuilt (outside this plugin), and the
existing one serves as the visual reference. Measure its divergence anyway — it tells you how
much bespoke front-end behaviour is hiding in it.

**The documents and e-mails the theme customises.** PrestaShop reads a PDF or e-mail template in
the theme before its own, so a copy left there is what the customer receives. The new theme does
not have it: the target then sends the standard wording, with no error.

```bash
# PDF and e-mail templates the served theme carries, its modules' included:
find "$L/themes/<theme>" -type f \( -path '*/pdf/*' -o -path '*/mails/*' \) ! -name index.php
```

**Done when** — The theme actually served is identified; its own behaviour is read — overridden module templates, custom JavaScript (what it calls, which third parties it loads), hard-coded IDs and URLs; the templates actually used are separated from the dead ones; the PDF and e-mail templates the theme carries are listed; what the new front must reproduce is listed.

## E. Data — and the files, which no data query sees

```sql
SELECT (SELECT COUNT(*) FROM <prefix>_product)  AS products,
       (SELECT COUNT(*) FROM <prefix>_customer) AS customers,
       (SELECT COUNT(*) FROM <prefix>_orders)   AS orders;

SELECT GROUP_CONCAT(iso_code) FROM <prefix>_lang WHERE active = 1;   -- multi-language?

-- size and biggest tables: spot the purgeable junk (search index, logs, carts, caches, mail log)
SELECT table_name, ROUND((data_length + index_length)/1024/1024, 1) AS mb, table_rows
  FROM information_schema.tables
 WHERE table_schema = DATABASE()
 ORDER BY 2 DESC LIMIT 10;
```

- **Custom tables:** list the live tables absent from the vanilla install SQL
  (`grep 'CREATE TABLE' …/db_structure.sql`).
- **Custom columns** on `product` / `orders` / `customer` / `address` (`SHOW COLUMNS`): often
  there are none, which is good news worth stating explicitly. When there are, each one needs a
  meaning and an owner (the override or module that reads and writes it — grep the column name)
  before the ETL can decide its fate; extend the check to `cart`, `cart_rule`, `order_detail`,
  `order_carrier`, `category`, `carrier`, `customer_message`.
- Note what is **purgeable** before the ETL: a migration is the right moment to leave the junk
  behind, and it shortens every subsequent step. ⚠️ The **search index** is purgeable from the
  dump but must be **rebuilt** on the target — a shop whose storefront search returns nothing
  passes every row count. Put that in the ETL plan, not in the "junk" list.

### The filesystem side, measured now so the ETL plan includes it

```bash
# the whole photo library: originals are <split id>/<id>.jpg, derivatives <id>-<type>.jpg
find img/p -type f -name '*.jpg' | wc -l
find img/p -type f -name '*.jpg' | sed 's|.*/||' | grep -Ecv -- '-[A-Za-z0-9_]+\.jpg$'   # originals
du -sh img download upload mails 2>/dev/null
```

```sql
SELECT COUNT(*) FROM <prefix>_image;                            -- should match the originals
SELECT id_image_type, name, width, height FROM <prefix>_image_type;   -- formats to regenerate
SELECT COUNT(*) FROM <prefix>_product_download;                 -- digital products, files in download/
SELECT COUNT(*) FROM <prefix>_attachment;                       -- product attachments, files in download/
```

Nothing in a dump, a schema upgrade or a table copy carries `img/`, `download/`, `upload/` or an
overridden `mails/` template. Measure both counts here so the discrepancy is a finding later and
not a discovery on the day.

### Multistore, before anything else

```sql
SELECT value FROM <prefix>_configuration WHERE name = 'PS_MULTISHOP_FEATURE_ACTIVE';
SELECT COUNT(*) FROM <prefix>_shop WHERE deleted = 0;
SELECT id_shop, domain, physical_uri, virtual_uri FROM <prefix>_shop_url;
```

If there is more than one shop, say so in the plan: `<prefix>_cms_lang`, `<prefix>_hook_module`,
`<prefix>_stock_available` and `<prefix>_configuration` are all scoped by shop, and any control
that ignores `id_shop` is either non-reproducible or a guaranteed false positive.

### Employees and permissions

```sql
SELECT COUNT(*), SUM(active) FROM <prefix>_employee;
SELECT id_profile, COUNT(*) FROM <prefix>_access GROUP BY id_profile;
```

The permission model changed shape between 1.6 (`<prefix>_access` = per-tab flags) and 9
(authorization roles), so this is not something the migration reconciles — it is a decision to
record. Count it here so the decision is taken with a number in front of it.

**Done when** — Every custom table and every custom column on a core table has a meaning, an owner (override or module) and a carry-over decision; purgeable data is listed as a merchant decision; files on disk are counted against their rows (images, downloads, uploads, overridden mails).

## F. Integrations

```sql
-- payment methods ACTUALLY used, not merely installed:
SELECT payment, COUNT(*) FROM <prefix>_orders GROUP BY payment ORDER BY 2 DESC;
SELECT * FROM <prefix>_webservice_account;                       -- external API consumers
SELECT COUNT(*) FROM <prefix>_order_invoice;                     -- invoices (legal stake)
SELECT MAX(number) FROM <prefix>_order_invoice;                  -- numbering continuity
-- custom statuses = a workflow. The native set is 13 rows, ids 1..13, in both 1.6.1 and 9
-- (id 13 = "Awaiting Cash On Delivery validation"), so the threshold is 13, not 12. Better still,
-- compare the id/name pairs against the vanilla release's own order_state fixture.
SELECT id_order_state FROM <prefix>_order_state WHERE id_order_state > 13;
-- and the flags, which are what decide revenue and invoicing:
SELECT id_order_state, invoice, send_email, logable, delivery, shipped, paid
  FROM <prefix>_order_state ORDER BY id_order_state;
```

Also: an external blog (a separate application with its own database?), ERP or stock
synchronisation (look for parallel tables shadowing the core ones), catalogue feeds.

**Calls made during the checkout** deserve their own list: a live call to a carrier's slot API, a
fuel-index service feeding the shipping price, a payment pre-check. Each one is an availability
dependency of the order funnel on the target, and a containment subject on any working copy. Always
cross-check three sources — payment actually used ↔ installed modules ↔ module front
controllers — because they disagree.

> **Check the numbering as PRINTED, not only as stored.** An override can restart the sequence
> each year (a `MAX(number)+1` restricted to the current year) while the printed format carries no
> year — producing invoices whose printed numbers repeat those of earlier years. Detect it month by
> month (minimum and maximum number per month: a drop back to a low number is a reset), then read
> the formatting path (prefix, year option, any module hooked on the number formatting) to know
> what the customer actually received. Count duplicates of the **printed** number across years.

> **Invoice numbering deserves its own measurement.** Count rows, count **distinct** numbers, and
> take the maximum. These three rarely agree on an old shop: numbers can be shared between
> orders and the sequence can have gaps. Such anomalies **pre-exist** the migration, but you must
> know them before asserting anything accounting- or legally-flavoured — and before a
> reconciliation control reports them as if you had caused them.

**Feeds and sitemaps are flows too.** For each one — sitemap, RSS, product feed — the card says
where the third party reads it (Search Console, a shopping platform, a partner) and under which
address: on the cutover the address must still answer, or the declaration is changed by the
merchant.

**Done when** — Every integration has a flow card: partner, direction, protocol, trigger (cron, hook, webhook, call during checkout), data, credentials owner, behaviour on failure, settings held on the third party's side, and the target-side equivalent. Two lines of the card are read in the code, never assumed: **what an import does when its input is missing, empty or truncated** — an importer that sets by absence (stock to 0 for what the feed omits, customers deleted because absent from a file) wipes the shop the day the feed fails; and **how the integration picks its endpoint** — one that switches production or pre-production on the host name changes target as soon as a working copy forces its domain (`prestashop-upgrade-toolbox-core/references/scope-containment.md`).

## G. Directly-callable scripts

Root scripts served outside the dispatcher, front controllers of removed modules, debug
endpoints reachable without authentication. Inventory them and feed the list into
workstream I (operations): each one gets an owner, a fate and a check for after the cutover.

## H. Multistore and international — beyond counting the shops

E′ answers *how many* shops. A shop that sells in several markets needs *how they relate*, and
what it costs to add one. Everything below is scoped by shop, and a control that ignores `id_shop`
is either non-reproducible or a guaranteed false positive.

```sql
-- what the shops share: customers, orders, stock — this decides how the data is carried over
SELECT id_shop_group, name, share_customer, share_order, share_stock FROM <prefix>_shop_group;
SELECT id_shop, id_shop_group, name, id_theme FROM <prefix>_shop;
-- configuration overridden per shop: the size of each shop's own "settings"
SELECT id_shop, COUNT(*) FROM <prefix>_configuration WHERE id_shop IS NOT NULL GROUP BY id_shop;
-- the commercial reality per shop: orders by shop and currency
SELECT id_shop, id_currency, COUNT(*), MIN(date_add), MAX(date_add)
  FROM <prefix>_orders GROUP BY id_shop, id_currency;
-- the market building blocks
SELECT iso_code, active FROM <prefix>_currency WHERE deleted = 0;
SELECT COUNT(*), SUM(active) FROM <prefix>_country;
SELECT c.iso_code, COUNT(*) FROM <prefix>_tax_rule tr
  JOIN <prefix>_country c ON c.id_country = tr.id_country GROUP BY c.iso_code;   -- tax per country
SELECT m.name, COUNT(*) FROM <prefix>_module_country mc
  JOIN <prefix>_module m ON m.id_module = mc.id_module GROUP BY m.name;          -- payment per country
```

Then write down, as a list of objects and steps, **what opening one more market involves today**:
shop or not, language and translations, currency, country and zone, tax rule group (cross-border
VAT regimes included), carriers and their zones, payment modules restricted by country, legal CMS
pages, domain. That list is the baseline against which the target is judged — "faster to open a
market" is a claim the audit should make measurable, not a promise the migration makes.

**Done when** — Shops, what they share, per-shop configuration and the commercial reality per market are measured, and the market-opening baseline is written as a list of objects and steps.

## I. Operations — what runs the business when nobody is looking

The code audit says what the shop *can* do; this workstream says what it *does*, every day.

**Scheduled jobs.** Three sources, and they disagree:

- the **server crontab** — ask the host for it, with the user each line runs as; it is not in the
  code export;
- **module cron endpoints** — `find modules -name 'cron*.php'`, plus front controllers whose name
  says so;
- the **root scripts** found in workstream G.

For each job: schedule, what it reads and writes, which external party it talks to, what breaks
for the business if it stops. Each one is rewritten, replaced, or dropped — in writing.

**Then the fourth source, which settles the disagreement: the production access logs.** The three
sources above say what *could* be called; the logs say what *is*. A product feed a shopping
platform downloads every night, a module endpoint a partner polls, an export the accountant fetches
by URL — none of them renders a page, so no page-based control will ever see them go, and the
third party notices days after the cutover. `scripts/access_surfaces.py` reads the logs (and the
crontabs of every account), drops pages and static assets, groups the rest into endpoints, and
refuses every endpoint that has no inventory line naming its **owner**, its **fate** on the target
(keep, replace, drop) and the **check** that proves it after the cutover:

```bash
access_surfaces.py scan --log access.log.1.gz --log access.log.2.gz … \
  --crontab crontab-www.txt --system-crontab etc-crontab.txt \
  --families url-families.tsv            # the SEO families file: matching paths are pages
# first run: STATUS uninventoried, with a skeleton to fill; then:
access_surfaces.py scan … --inventory surfaces.tsv   # until STATUS: inventoried
```

A "replace later" fate is a valid answer if it has a date and an owner; a fate with neither is the
gap. An inventory line to keep that the logs never show fails too (`unseen-inventory`): the log
window is too short, or the caller already stopped — both must be known before the date is set.

**File exchanges (EDI).** Carriers, suppliers, logistics and accounting partners often exchange
files rather than call an API. Look for module directories named like `in/`, `out/`, `import/`,
`export/`, and for transfer settings:

```sql
SELECT name FROM <prefix>_configuration
 WHERE name REGEXP 'FTP|SFTP|_HOST|_PORT|_LOGIN|_PATH' ORDER BY name;
```

Per flow: partner, direction, protocol, format, frequency, credentials owner, and what happens on
failure. Credentials stay out of the dossier (caviarded), and are rotated if they have travelled.

**Advanced stock management.** Warehouses, supply orders and stock movements were dropped from the
1.7 line — verify on the target release itself. Measure whether the source relies on them:

```sql
SELECT value FROM <prefix>_configuration WHERE name = 'PS_ADVANCED_STOCK_MANAGEMENT';
SELECT (SELECT COUNT(*) FROM <prefix>_warehouse)    AS warehouses,
       (SELECT COUNT(*) FROM <prefix>_supply_order) AS supply_orders,
       (SELECT COUNT(*) FROM <prefix>_stock_mvt)    AS stock_movements;
```

Non-zero means a business process with no native home in the target: it becomes an ERP's job, a
module, or a decision to stop.

**Back-office usage.** Who uses the back office, for what, and through which custom screens:

```sql
-- custom admin screens: tabs declared by a module
SELECT t.class_name, t.module, t.active FROM <prefix>_tab t
 WHERE t.module IS NOT NULL AND t.module <> '' ORDER BY t.module;
-- profiles actually in use
SELECT p.id_profile, pl.name, COUNT(e.id_employee), SUM(e.active), MAX(e.last_connection_date)
  FROM <prefix>_profile p
  JOIN <prefix>_profile_lang pl ON pl.id_profile = p.id_profile AND pl.id_lang = 1
  LEFT JOIN <prefix>_employee e ON e.id_profile = p.id_profile
 GROUP BY p.id_profile, pl.name;
```

Then interview each profile: their daily tasks, the screens and exports they depend on. A
migration that preserves every row and loses a daily export has failed for the people who run
the shop.

**The team that will execute.** When the merchant's own developers will carry out the migration,
audit how they work: repository and branches, CI, how code reaches production, which environments
exist (and how they are refreshed from production), what is documented. Directives that ignore
their workflow will not be applied.

**Done when** — Every scheduled job and every file exchange has a card (schedule, reads/writes, partner, what breaks if it stops, fate); the production crontab is on record or explicitly requested, and every one of its lines has its fate (kept, rewritten for the target, dropped); back-office usage per profile is documented or the interviews are scheduled.

## J. Legal and financial — beyond the invoice counter

Workstream F measures the invoice numbering. The accounting perimeter is wider, and every item
below is a carry-over requirement *and* a reconciliation metric later.

```sql
-- invoice numbering per shop: shared sequence or one per shop? Measure, do not assume.
SELECT o.id_shop, COUNT(*), COUNT(DISTINCT oi.number), MIN(oi.number), MAX(oi.number)
  FROM <prefix>_order_invoice oi JOIN <prefix>_orders o ON o.id_order = oi.id_order
 GROUP BY o.id_shop;
-- credit notes and delivery slips have numbering stakes of their own
SELECT COUNT(*), MAX(id_order_slip) FROM <prefix>_order_slip;
SELECT COUNT(*), MAX(delivery_number) FROM <prefix>_orders WHERE delivery_number > 0;
-- every order freezes its exchange rate: it must survive untouched
SELECT id_currency, COUNT(*), MIN(conversion_rate), MAX(conversion_rate)
  FROM <prefix>_orders GROUP BY id_currency;
-- vouchers still redeemable by customers
SELECT COUNT(*) FROM <prefix>_cart_rule
 WHERE active = 1 AND quantity > 0 AND date_to > NOW();
-- proof of newsletter consent: date and IP must be carried over, not just the flag
SELECT COUNT(*), SUM(newsletter_date_add IS NOT NULL), SUM(ip_registration_newsletter <> '')
  FROM <prefix>_customer WHERE newsletter = 1;
```

Also:

- **stored value** — gift cards, store credit, loyalty points live in module tables: their
  outstanding balances are a **liability**, to reconcile to the cent between source and target;
- **invoices** — PrestaShop stores no invoice PDF: it regenerates each one from the database. What
  secures them is their numbers and totals, compared in full between source and target
  (`metrics/accounting.tsv`); at acceptance, open a few regenerated invoices next to the ones the
  customers received;
- **cross-border VAT** — which regime the shop applies per destination country (workstream H);
- **retention** — what personal data is kept, for how long, and what the migration is the right
  moment to purge (old carts, guests, connection logs) — a decision for the merchant, in writing.

**Done when** — Numbering (invoices, credit notes, delivery slips) is checked **as printed** and per year; stored value (vouchers, gift cards, sponsorship, loyalty) is reconciled to the cent or listed as a merchant question; consent proof is measured; retention is a written merchant decision.

## K. Cutover and performance — the numbers the merchant will ask for

The two questions every merchant asks are *how long will the shop be closed* and *will it be
faster*. Neither can be answered at cutover time; both need a baseline taken now.

**Performance baseline**, on representative pages (home, category, product, search, cart), both
on the reference copy and — from the host or an APM — on production, since a laptop is not the
server:

```bash
for u in / /<category-url> /<product-url> "/<search-url>?q=<term>"; do
  for i in 1 2 3; do curl -s -o /dev/null -w "%{http_code} %{time_total} $u\n" "http://localhost:<port>$u"; done
done
```

Keep the production figures with their source and date. Without them, "faster on the target" is
an impression.

**What a freeze costs.** The order rate decides how long a write freeze can be:

```sql
SELECT DATE_FORMAT(date_add, '%H') AS hour, COUNT(*) FROM <prefix>_orders
 WHERE date_add > NOW() - INTERVAL 90 DAY GROUP BY 1 ORDER BY 1;    -- quietest hours
SELECT DATE(date_add), COUNT(*) FROM <prefix>_orders
 WHERE date_add > NOW() - INTERVAL 365 DAY GROUP BY 1 ORDER BY 2 DESC LIMIT 10;   -- peak days
```

Ask the merchant for the **calendar**: sales periods and campaigns during which no cutover is
acceptable. The duration of the freeze itself comes from a **timed** run of the upgrade chain on
a disposable clone (`prestashop-upgrade-toolbox-data`) — never from an estimate, which is reliably wrong
in one direction or the other.

**Target hosting — questions to the host, not work for the agent.** Server configuration differs
from one host to the next (a shared hosting panel, a managed server, a machine the agency runs),
so the plugin gives advice and never changes it. Ask, and record each answer with its date and who
gave it:

- PHP and database versions supported by the target release; PHP on the command line, and the
  real memory limit;
- who operates the server; how the mail relay and the TLS certificates are provisioned;
- **backups**: do they hold the target's database **and** its folder, and has a restore been
  tested;
- **outbound connections**, IPv4 and IPv6, to each third party the shop calls;
- **scheduled jobs**: a crontab, or the hosting panel's scheduler;
- **log rotation**;
- **the switch on the day**: a DNS change (lower its TTL a few days before), or a document root
  changed on the same server.

None of these blocks the migration: they are the merchant's and the host's to settle, and the
runbook carries them as advice. If the merchant gives the agent a shell on the server to do more,
that access and what is done with it are the merchant's responsibility, written in the dossier.

**Done when** — Local and production performance baselines, the order-rate profile and the blackout calendar are on record — or explicitly requested from the merchant — and the hosting questions are asked, each answer recorded with its date.

## SEO — the URLs the shop serves, and the ones it generates

Capture the inventory from the **live** shop early (sitemaps, then a crawl or the search console's
top pages). Then look for what an inventory of the sitemap misses:

- **pages generated by custom code** — an SEO landing-page module, a category-filter controller —
  with their own traffic data if the shop records it: they are often the best-performing pages and
  are served through **catch-all routes** (`{rewrite}.html` and the like) that will collide with the
  target's URL scheme;
- **redirection tables** of a redirect module, with their hit counts: they are part of the 301 plan,
  and a high-traffic redirect shows a URL family that still matters;
- **controllers no longer reached** because a redirect fires first — dead code, but their URLs
  still need a destination;
- **links generated by templates and e-mails** towards URLs that are redirected or dead.

**Classify by family, from the outside in.** A page can be served under two shapes — a link the
theme hard-codes, and the default route the sitemap advertised for years. A rebuild that reproduces
the first passes every template-based control while the indexed one answers 404. So write a
families file (`<family><TAB><regex>`, one line per entity type: product, category, CMS, brand,
supplier, paginated lists, each module route) and feed it every outside source you have: the
sitemaps declared to search engines (old ones included), the search console's indexed pages, the
paths found in the access logs. `prestashop-upgrade-toolbox-integrity/scripts/url_families.py` refuses
a path that fits no family and a family that received no path — run it against the live shop now
to calibrate the file, against the target in acceptance. Capture the route configuration too
(`metrics/route-sets.tsv`): an absent route key means "this version's default", and the defaults
differ between versions.

**Done when** — The inventory is captured from the live shop; dynamic SEO pages and redirections are inventoried with their traffic; routes that will collide with the target's URL scheme are identified.

## Configuration inventory — by script, not by browsing

The configuration table is where a legacy shop keeps what its code does not say: which carrier is
"the express one", which category feeds the home page, which order state a cron waits for. Browse
it and you see a few hundred keys you recognise; inventory it and you find the ones that carry the
business.

```sql
-- keys grouped by owner: the prefix is usually the module (or the custom code) that reads them
SELECT SUBSTRING_INDEX(name, '_', 1) AS owner, COUNT(*) AS n, COUNT(DISTINCT id_shop) AS shops
FROM <prefix>_configuration GROUP BY owner ORDER BY n DESC;

-- keys whose value is an ID: they break silently when IDs change (fresh install, new front)
SELECT name, value FROM <prefix>_configuration
WHERE value REGEXP '^[0-9]+(,[0-9]+)*$'
  AND (name LIKE '%CARRIER%' OR name LIKE '%CATEGORY%' OR name LIKE '%STATE%' OR name LIKE '%OS_%'
       OR name LIKE '%CMS%' OR name LIKE '%GROUP%' OR name LIKE '%ZONE%' OR name LIKE '%FEATURE%');

-- keys that hold state rather than settings: last run date, last synced ID, a counter, a token;
-- a secret's value is never printed, only whether it is set
SELECT name,
       CASE WHEN name REGEXP 'TOKEN|KEY|SECRET|PASSW' THEN IF(value <> '', '<SECRET>', '')
            ELSE LEFT(value, 30) END AS value,
       date_upd
FROM <prefix>_configuration
WHERE name REGEXP 'LAST|DATE|CURSOR|OFFSET|COUNTER|TOKEN|LOCK' ORDER BY date_upd DESC;
```

For each owner: is the module still installed (orphan keys), does the target read the same key,
and who sets it. A key that holds an ID goes on the ID-mapping list; a key that holds state goes
on the cutover runbook (copied at the freeze, not before). Secrets found here are reported by name
only. Feed the key list to `coverage-check.py --items config=<file>`.

**Done when** — Keys are grouped by owner with counts; every key holding an ID or a state is
listed with its fate; orphan keys of uninstalled modules are counted.

## Baselines — capture them while the old front still runs

Once the old front is switched off, nothing can be compared with it any more. Capture now, from
the **live shop**, everything acceptance will need to prove "same as before" and that can be read
without writing — production is read only. A copy is not a reference: it is frozen at a date, its
guardrails cut services, its server is not production's.

- **what production serves**: `scripts/served_fingerprint.py` reads a list of pages — at least one
  of each type, and each language — over HTTP, GET only, and records the modules the pages load,
  the third-party domains, the cookies, the analytics ids, the announced feeds, the sharing meta
  and the forms. Take it on production **and** on the reference copy with the same page list, then
  compare the two with `state_diff.py compare` (`prestashop-upgrade-toolbox-integrity`): every
  difference is explained in writing — a guardrail of the copy, or a gap of the copy to fix —
  signed and dated. The copy becomes a reference only at `decided` or `identical`. The same
  capture is taken again on production at the freeze, on the day. When production bans bursts of
  requests, pace the read with `--delay`, or ask the host to allow the operator's address for the
  audit and the cutover;

- **URLs**: the SEO inventory (above), plus every URL the templates and e-mails generate;
- **links per template**: for each page type (home, category, product, CMS, cart, account), the
  list of outgoing links and blocks shown — a removed block is visible only against a list;
- **reference carts**: a handful of carts covering the price rules that matter (cumulative
  discounts, a voucher, a free-shipping threshold, a tax exemption, a multi-carrier order), with
  their totals line by line. A cart is a write, so **never on production**: a person builds them
  in the browser on the reference copy (the old version, the same data), and writes down each
  cart's definition — customer or group, country, lines, voucher, carrier — so the same carts are
  built again on the staging. This check stays with a person: discounts combine rules per customer
  group, product, category, quantity and date, too many cases for a script to cover, and a price
  is too important to trust to one that covers some of them. Never place an order to read a total;
- **volumes**: e-mails sent per type and per day, orders per state, the run frequency and output
  size of every scheduled job and file exchange (I);
- **response times** of the pages above (K).

Store them with the date and the command that produced them; acceptance re-runs the same
commands against the target. The reference carts have no command: store each cart's written
definition, its totals, who built it and when.

**Done when** — Each list above is on file, dated, with the command that reproduces it — or, for the reference carts, each cart's written definition, its totals, who built it and when.

## Contradictory review — before calling the audit done

Once every workstream is ticked, brief **one** independent reviewer — read-only, writing a
single output file — to work through the eight angles below and **find what the audit forgot or
under-sized**. One reviewer per angle, eight in all, only on a stated trigger: multistore, several
markets, heavy custom code — and the dossier records which one fired. A gap exists only
if the reviewer proves it (file and line, query and result, configuration key); a "covered"
confirmation cites the report that covers it.

The eight angles:

1. **Configuration** — keys that carry business rules, IDs or state (see above);
2. **Business processes** — follow an order, a return, a supplier delivery, a payment end to end
   and check every step is in a report;
3. **Execution and acceptance** — can every finding be re-tested on the target; are reference
   data and baselines captured;
4. **Outside the code** — systems, scripts, folders and accounts that live outside the repository
   or the database dump;
5. **Target architecture** — the upgrade path and the target hosting, against what the reports
   assume;
6. **Coherence** — figures that disagree between reports, statements contradicted by later
   findings;
7. **People and compliance** — permissions, personal data, legal retention, accessibility;
8. **The team's own documentation** — what the merchant's docs, patch logs and diagrams say that
   the reports do not.

Brief template (adapt the paths): the target in two lines; the list of reports to read first;
read-only rules (no network to production or third parties, no secrets or personal data in the
output, temporary files in a dedicated folder, never delete what you did not create); output
format — verdict in three lines, gaps sorted by severity (gap / evidence / why it is part of the
migration / blocking-major-minor / proposed action), under-sized topics with a figure, five to ten
confirmations. Then **re-verify every blocking claim yourself** before carrying it into a report.

**Done when** — The review output covers the eight angles (one file, or eight on a trigger), every
blocking gap is re-verified and carried into the workstream it belongs to, and the deliverable says
what the review changed.

## Output

Before synthesising, run `scripts/coverage-check.py` until it reports `covered`, tick every **Done when** box above and state the real level of
each workstream (done / measured — analysis pending, with what is missing) in the Workstreams
table of `00-audit.md`: the end-of-audit report reads it from there. The workstream reports of
`audit/` stay the source the coverage check reads; the report's sections summarise them.

Synthesise A→K into the upgrade-vs-fresh grid ([decision-matrix.md](decision-matrix.md)), then
**have the recommendation attacked** by a neutral reviewer briefed to look for blind spots —
starting with the carry-over of orders and invoices, missing workstreams, and the framing of the
grid itself.

Alongside the grid, keep a **requests to the merchant** document — the requests section of the
end-of-audit report, `page/report/requests.html`, not a file of its own. Comparing the source closely
always surfaces findings that **pre-exist** the migration; present them as such, never as
regressions, in four groups:

- **act now, independently of the migration** — secrets stored in clear, a disabled security
  setting, a vulnerable module version;
- **business decisions** that block a step — a freeze window, an accounting rule, whether a dead
  feature is rebuilt or dropped;
- **pre-existing anomalies** worth a business check — data that contradicts itself, a feed that
  disagrees with the shop, a page that has answered "not found" for years;
- **opportunities** — a capability available and never used (an index never built, a native
  feature replacing a custom one). They are part of the case for migrating.

### The end-of-audit report

The audit has one document for the merchant, the agency and the host,
`migration/audit-report.html`, written by `dossier.py report --dir migration`
(`prestashop-upgrade-toolbox-core/scripts/`). It is laid out when phase 2 starts and filled as each
workstream closes, so the reader follows the audit on it; the audit ends when it reaches
`STATUS: reported`. Its outline is fixed: summary, the state of the
workstreams, one section per workstream A→K, SEO, configuration, coverage, reference copy,
decision, contradictory review, requests to the merchant, journal.

- **Read from the files, never written by hand:** the step table and what blocks each step, the
  gate of step 00 with each row's real state,
  the state and key figures of each workstream (the Workstreams table of `00-audit.md`), the
  journal.
- **Written by the audit, in the dossier's language:** `page/report/intro.html` (who wrote it, for
  whom, where the figures come from), `page/summary.html`, and one
  `page/report/<section>.html` per section. The first `report` lays out each one from its skeleton
  (`references/dossier/report/`), the components of the format already in place; replace the
  placeholders and delete the `<!-- report:skeleton -->` line. A section still holding that line
  is shown as unwritten, never with its placeholders.

Run it until `STATUS: reported`. A section that does not apply says so in one line (one shop, one
market) rather than staying a skeleton. Before sending it, `dossier.py check` at
`STATUS: consistent`: a report the files have moved past since — a finding added, a step closed —
is `drift`, and `check --write` rewrites it. The report is a local file: sending it, or publishing
it anywhere, is the operator's call.

