# Landing the data on the target

The upgrade chain has left you an upgraded clone running the target version
([upgrade-chain.md](upgrade-chain.md)). This document is about what happens next: the transplant
into a fresh install, the cookie keys, the markers, and the files no database move carries.

## 0. The transplant — the upgraded database into a fresh install

Once the chain has run, the clone's **database** is the one the target keeps; its **files** are
not. A clone's `modules/`, `themes/` and `override/` are the legacy shop's, upgraded in place by a
tool whose job was compatibility, not cleanliness. So:

1. the **database** is the upgraded clone's, imported whole — never a table-by-table copy, which
   re-introduces exactly the risk the vendor's chain removes: a table nobody thought of is a silent
   accounting loss, and it leaves no trace;
2. the **code** is a fresh install of the target version at the exact version of the last hop,
   without demo data, plus the modules the audit kept and the target's theme — and no `override/`;
3. the **assets** are copied from the source: `img/`, `download/`, `upload/`, and any overridden
   mail template the audit found (§4).

### The steps, in order — every one a script, replayed at the cutover

1. **Install the target with a random table prefix** (the installer offers one; never `ps_`).
   Custom code that writes `ps_` instead of `_DB_PREFIX_` was listed by the audit and fixed in the
   port: on this target it would read nothing.
2. **Back up the target's database** before touching it, under a dated name — never a fixed name
   the next run overwrites. It is the way back if the import goes wrong.
3. **Dump the upgraded clone and keep the dump**: it is the import base of the cutover's
   comparison (`prestashop-upgrade-toolbox-integrity`, the staging carry-over), and the artifact a replay
   starts from when the clone is gone.
4. **Import it into the target's database**, emptied first.
5. **Rename the tables** to the prefix the target's `app/config/parameters.php` declares
   (`database_prefix`): one `RENAME TABLE` per table carrying the source's prefix. Then prove it:
   `python3 scripts/landing_check.py prefix --sql-cmd "<target client>" --config <local copy of
   parameters.php> --old-prefix <source prefix>` at `STATUS: renamed` — every table carries the
   target's prefix, none kept the old one, none belongs to something else.
6. **Copy the three cookie keys** — `cookie_key`, `cookie_iv`, `new_cookie_key` — from the clone's
   parameters file into the target's, by key, and stop if one is missing (§1). The fresh install
   generated its own; keeping them breaks every customer password.
7. **Point the shop at the target's theme**: `<prefix>shop.theme_name` still names the legacy
   theme after the import. Once the reproduced theme exists (`prestashop-upgrade-toolbox-theme`), this
   step is its `child_theme.py deploy` and `enable`, replayed after every import.
8. **Re-baseline the environment values** (domain, mail, base URLs) from markers (§2), then clear
   the cache.

Then `scripts/check-password-lineage.py` (§1), and the clean-up below.

### The clean-up after the import

Years of modules installed and removed leave rows behind, and the import carries them:

- **back-office menu entries of modules whose folder is gone** — a 404 in the menu, on every page;
- **ghost modules** — a `<prefix>module` row with no folder, which the shop tries to load;
- **entities missing a row** — no translation in a language the shop serves, or no association
  with the shop: a supplier without its translation made a real target answer 500 on a page
  nobody opened during acceptance.

Remove the first two with their dependent rows (hook attachments, per-shop rows, roles and
accesses), and fill or remove the third with a written decision per entity type. **A module kept
but not yet available for the target** (its vendor's version is awaited) is a ghost too: keep its
rows and tables until the modules step installs it, and only then remove what is left — removing
it here loses its data. List it in `--keep` with its reason, so the leftovers count does not
push its removal. Write down the id of every module row the clean-up removes: a day-J data
script of a rewritten module may need the old module's id after its row is gone.
**A back-office account created for acceptance disappears with every import**: recreate it by a
script after each transplant, and remove it before the cutover. It is a replay
step like the others. Its proof is `python3 scripts/landing_check.py leftovers --sql-cmd "<target
client>" --prefix <p> --shell-cmd "<shell where the files are>" --root <document root>` at
`STATUS: clean`, every count at 0 — after the clean-up, and again on every fresh import.

## 1. The blocking invariant: cookie-key lineage

A merchant will ask what is lost when the password encryption changes. The answer has two parts,
and the second is the one that matters.

1. Passwords are **not encrypted, they are hashed** — irreversible by design, in the source
   version too. There is nothing to decrypt.
2. **But** a 1.6-era shop hashes as `md5(<cookie key> . <password>)` (`Tools::encrypt()`, and
   `Customer::getByEmail()` compares against it). The salt is the shop's own cookie key.
   PrestaShop 9 still *verifies* that format — `Hashing::checkHash()` walks bcrypt then
   `md5($staticSalt . $passwd)`, with `$staticSalt` defaulting to `_COOKIE_KEY_` — and
   `Customer::getByEmail()` re-hashes the row to bcrypt on the first successful login.
   **Only if the cookie key is the same.**

> 🔴 **A fresh install generates a new cookie key by default. If the target keeps it, every
> customer account becomes unusable** — repairable only by a mass password reset, i.e. an e-mail
> to the entire customer base, which is exactly what a migration is trying to avoid.

Nothing carries it on its own: the target is a fresh install, which generated its own keys. The
transplant copies the three keys of the upgraded clone into the target's parameters file (§0,
step 6) — and the clone's are the source's, carried through the hops. Then it is **checked**,
because a rollback, a restore, or a re-install for any reason puts it back in play.

### The checks, in order of strength

```sql
-- (a) hash formats present, source and target: they must match after the move
SELECT CASE WHEN passwd LIKE '$2y$%'        THEN 'bcrypt'
            WHEN CHAR_LENGTH(passwd) = 32   THEN 'md5 legacy'
            ELSE CONCAT('other (', CHAR_LENGTH(passwd), ')') END AS format,
       COUNT(*)
  FROM <prefix>_customer GROUP BY format;
```

```
-- (b) key equality IN THE FILES: compare FINGERPRINTS, never print the secret
--     legacy   : the shop's settings file    -> _COOKIE_KEY_ / _COOKIE_IV_
--     9        : the app's parameters file   -> cookie_key / cookie_iv
```

**(e) the key actually in force.** (b) reads a text file; the shop reads something else. On 9,
`config/bootstrap.php` caches `app/config/parameters.php` into `var/cache/<env>/appParameters.php`
and only regenerates it when the parameters file has a **newer mtime**. Restore that file with
`cp -p`, `rsync -t`, or out of an archive that preserved timestamps — which is exactly what a
rollback does — and the shop keeps serving the **installer's** key while the file on disk reads
correct. So ask PHP, not the filesystem: report `sha256(_COOKIE_KEY_)` as the runtime resolves it
and compare that digest to the source key's.

**(c) the end-to-end proof.** Build a hash with the *source* version's formula and submit it to
the *target*'s verifier, then submit a wrong password and require a rejection.

> 🔴 **(c) only proves something once (e) has passed.** A probe that hashes with the target's own
> `_COOKIE_KEY_` and verifies with the target's own `_COOKIE_KEY_` answers "accepted" whatever the
> lineage: both sides are the same value. It proves the md5 fallback still exists — useful, but
> not what it claims. The source key has to be the one entering the formula, and (e) is what
> establishes that it is.

`scripts/check-password-lineage.py` does (b), (e) and (c), and refuses to skip them silently.

> ⚠️ A comparison is only a comparison if the two sides are independent. Comparing the target's
> key to the source *it was just written from* proves nothing — compare it to the **legacy shop's
> own configuration file**, which is the only judge of the lineage. That mistake is easy to make
> and looks green.

### The rest of the "encryption" question

| Item | Verdict | Why |
|---|---|---|
| Cookie encryption changing algorithm | ✅ no loss | a cookie is ephemeral; the effect is that sessions are invalidated at the switch |
| The legacy cipher's key and IV | ✅ moot | they only ever encrypted cookies |
| The target's own new cookie key | ✅ moot | 9 holds a second key for cookie encryption; it salts no password |
| Stored card data | ✅ **verify there is none** | payments go through hosted pages; search for any table whose name suggests card storage |
| Stored payment tokens | ⚠️ inspect | some payment modules keep customer-side records; check what they actually contain |

**The answer to give the merchant:** nothing is lost — *because* the cookie key was preserved.
Say the "because": it was not a given.

## 2. Substitution markers

Environment-specific values (shop domain, mail account, base URLs) belong in templated SQL or
configuration, substituted at run time.

A file written with `{{PLACEHOLDER}}` markers and executed as-is will write the **literal string**
into the shop domain and the mail settings: an unreachable shop and dead e-mail, silently,
because the SQL is perfectly valid.

Three requirements:

1. substitute from the environment at run time;
2. **refuse to execute a file in which any marker remains unresolved** — scan for the marker
   pattern and abort;
3. verify the written values afterwards, **from the database**.

The same discipline applies to the controls themselves, not only to the migration SQL: a metric
declaration that uses a marker the runner cannot substitute produces a query that fails, and the
failure reads as *missing data* rather than as a missing option. `capture-metrics.py` refuses such
a declaration up front and names the marker; `metrics/environment.tsv` then checks the shop's own
side — no `{{` left in `<prefix>_configuration` or in `<prefix>_shop_url`.

## 3. Resources the chain expects to exist

The chain that lands the data touches database accounts, schemas and directories created by hand
once, months earlier, and are then assumed forever. When they are gone, a replay fails at the
first step with no useful message.

**If a step depends on a resource, it creates it or asserts it.** Database users and their grants
(scoped to the clone, never to production), the clone schema, working directories, artifact paths.
An "it exists on my machine" dependency is a step that only works today.

Same discipline for **fallbacks**: a step that silently falls back to a previous artifact when its
input is missing makes a hard abort unreachable. If a fallback is legitimate, it must announce
itself; if it is not, remove it. A configured path that no script ever creates is a fallback armed
for the worst possible day.

## 4. What no database move carries: the files

Nothing in a schema upgrade, a dump, or a table copy touches the filesystem. Every item below is
served to visitors and lives only on disk:

| Directory | What is in it | If it does not come over |
|---|---|---|
| `img/p/` | **every product photograph** — originals as `<split id>/<id>.jpg`, derivatives as `<id>-<type>.jpg` | a catalogue of broken images; `<prefix>_image` rows all point at nothing |
| `img/c/`, `img/m/`, `img/su/`, `img/st/` | category, brand, supplier, store images | the same, on the listing pages |
| `download/` | the files of **digital products** already sold, and the **product attachments** (`<prefix>_attachment.file`): manuals, data sheets, safety sheets | customers cannot re-download what they paid for; a product page lists a document and its link fails |
| `upload/` | files customers attached to customised products | orders lose their attachments |
| `mails/` | mail templates the shop **overrode** | the target sends the vanilla wording, silently |
| the **root of `img/`** | the shop's logo, the invoice and e-mail logos, the favicon, banners | a logo in 404 on every page — copying only the sub-directories misses them |
| `img/cms/` | the images of CMS pages and of page-builder content | holes in the content; or images still loaded from the old server until it is switched off |
| `modules/<module>/…` uploads | files a module stores in its own folder (custom icons of a reassurance block, uploaded banners) | the module installs clean on the target and shows nothing |
| files a rewritten module keeps **outside the web root** | uploaded customer files, category images | the module works on the staging only |

Three things to do, in this order:

1. **Carry the originals**, then **regenerate every derivative** for the target version's image
   types. Regeneration presupposes the originals arrived — which is the check nobody runs.
2. **Measure both sides.** `metrics/files.tsv` counts originals and derivatives per directory and
   totals their bytes; read it next to `product_images_rows` from `metrics/accounting.tsv` (one
   `<prefix>_image` row should have one original) and `image_types_hash` from `metrics/config.tsv`
   (originals × active types ≈ derivatives). Two counts that disagree is the finding.
3. **Check `download/` against the rows that name its files**: `python3 scripts/landing_check.py
   downloads --sql-cmd "<target client>" --prefix <p> --shell-cmd "<shell where the files are>"
   --root <document root>` at `STATUS: files-present`. The counts of `files.tsv` compare two
   folders: when the copy of the source already lacked a file, they agree. This one lists each
   missing file. A file the old shop had is copied. A file **already lost on the old shop** is
   reported to the merchant, not repaired: run the same command on the reference copy, confirm each
   name against production's own `download/` (a listing, read only), and list it with its reason in
   `--keep`. It stays printed and no longer blocks.

## 5. Replay steps the chain makes necessary

The chain and the transplant leave the database in a state no fresh install has. Each item below
was met on a real 1.7 → 9 migration, passed every row count, and showed up as a 404, an empty list
or an SQL error. Each one is a **replay script**: idempotent (a second run changes nothing, which
is its first test), run after the transplant on every rehearsal and on the day, with its
post-condition in its output.

| What the chain leaves | Symptom | Replay step and its post-condition |
|---|---|---|
| **Pages missing from `<prefix>meta`** — a page the target added since the source's version (the separate registration page of 8) — and **friendly URLs the chain renamed** (a listing's URL translated by the upgrade) | the link has no friendly URL, the page or an indexed URL answers 404 | compare `<prefix>meta` and `meta_lang` with a vanilla install of the target: add the missing pages, restore the source's URL of every indexed page; each URL then answers 200 |
| **Table collations** that differ from a vanilla install (the chain keeps `utf8mb4_unicode_ci`, `utf8mb3_bin`, `utf8mb4_0900_ai_ci`), and module tables still in `utf8mb3` | `Illegal mix of collations` on a join — a page, a control, an export fails | read every table's collation from a vanilla install of the target (`information_schema.TABLES`) as a map, convert what differs, and module tables to `utf8mb4`. `ALTER TABLE … CONVERT TO` **widens text types** (`mediumtext` becomes `longtext`): restore each column's original type. Back up first; the post-condition is the same map on both sides |
| **The faceted search's price index** carried from the source (rows of a country the target does not read) | category listings almost empty, price filter wrong | rebuild the index with the module's own indexer on the target; post-condition: one row per active product |
| **Native modules kept but left disabled** by the chain (the search bar) | a block missing from every page | re-enable each kept native module with its default hooks for the target, from `module-decisions.tsv` |
| **The search index** | the storefront search returns nothing | rebuild it (it can need several GB: measure at the rehearsal); post-condition: a non-zero count |
| **Mail templates** generated on the staging carry its address | customers receive e-mails pointing at the staging | regenerate the templates on the new production (`bin/console prestashop:mail:generate <theme> <lang> --overwrite`, each active language — without `--overwrite` an existing template is kept, and the step changes nothing); `forbidden_values.py` reads `mails/` |
| **Redirects** the old shop served (a redirect module's rules, abandoned URLs) | 404 on indexed URLs | write the rules from a map whose targets are entities, so their URL is computed by the target; refuse a missing or inactive target; post-condition: each line answers 301, then its target 200 |

**Order matters.** The structure (collations, meta) is replayed **before** the staging carry-over,
so the fresh database and the staging have the same structure and the final diff reads only
content. Whatever rewrites `.htaccess` (meta, theme activation) runs **before** the redirects.

## 6. What the move faithfully carries

Everything — including the shop's oddities. A merchant may report that something "looks wrong"
after the migration; the answer is a **measurement**, not an opinion. Compare source and target on
customer groups (and the configuration keys that designate them), tax rules, carriers **and their
ranges**, order statuses (especially custom ones, and their `paid` / `logable` / `invoice` flags),
currencies, languages and countries — that is `metrics/config-crossversion.tsv`, which holds
exactly the subset both versions expose.

A long-standing quirk faithfully carried over is not a regression, and proving that with numbers
is the difference between closing the question and chasing a ghost. Never conclude from a
screenshot: if the display contradicts the database, it is the display that has a bug.
