# Version-pinned facts

The neutrality rule strips the **shop** out of these skills. It must not strip the **product**
out: the tool's exact message, the native row count of a table, the version a column appeared in
— none of that names a client, and all of it is what turns a method into something executable. A
grep for a phrase the upgrade tool never prints is not a control; a threshold set one off the
native count is a guaranteed false positive.

So the version-pinned facts live here, in one place, each with **where it was verified** and
**when**. This is the only part of these documents that rots, and isolating it makes
re-verification a bounded task instead of a re-read of everything.

> **How to use this file.** Before a project, re-verify the rows that its versions touch, against
> the release archives that project actually pins — not against this table. Then update the
> "verified on" column here. A fact whose verification is older than the release you are running
> is a hypothesis.

Verified on **2026-09-08** against local copies of 1.6.1.19/1.6.1.20, 1.7.8.7, 8.1.7 and 9.1.4,
plus the 1.6-branch upgrade module (4.14.0).

## Passwords and the cookie key

| Fact | Where | Note |
|---|---|---|
| 1.6 hashes as `md5(_COOKIE_KEY_ . $passwd)` | `classes/Tools.php`, `Tools::encrypt()`; compared in `Customer::getByEmail()` | the salt is the shop's own key |
| 9 verifies bcrypt **then** md5 | `src/Core/Crypto/Hashing.php`, `initHashMethods()` — `hashMethods` is ordered `bcrypt`, `md5`; `checkHash()` walks them | `md5` closure is `md5($staticSalt . $passwd) === $hash` |
| the md5 salt defaults to the target's own key | same file — `checkHash($passwd, $hash, $staticSalt = _COOKIE_KEY_)` | 🔴 this is why a probe that hashes *and* verifies with the target's key is a tautology |
| a legacy hash is re-hashed to bcrypt on the first successful login | `classes/Customer.php`, `getByEmail()`: `if (!$crypto->isFirstHash(…)) { $this->passwd = $crypto->hash(…); $this->update(); }` | same shape in `classes/Employee.php` |
| the front-office login form imposes **no** password length | `classes/form/CustomerLoginFormatter.php` — the `password` field declares no constraint | so 1.6-era short passwords still work; good news worth telling the merchant |
| `cookie_key` in the parameters file is `_COOKIE_KEY_` | `config/bootstrap.php` — `define('_COOKIE_KEY_', $config['parameters']['cookie_key'])` | a missing key is *generated*, silently |
| 9 holds a **second** cookie key | same file — `_NEW_COOKIE_KEY_` from `new_cookie_key` | cookie encryption only; it salts no password |
| the parameters file is **cached** | `config/bootstrap.php` writes `var/cache/<env>/appParameters.php` and only regenerates it when `parameters.php` has a **newer mtime** | 🔴 a timestamp-preserving restore leaves the old key in force while the file reads correct |

## The upgrade tool

| Fact | Where | Note |
|---|---|---|
| "nothing to do" is an **info** log and a **success** return | `classes/TaskRunner/Upgrade/UpgradeNow.php` — `if ($upgrader->isLastVersion()) { $this->next = ''; $this->logger->info(…); return; }` | no exception, no non-zero |
| 4.x (the hop out of 1.6) says **"You already have the %s version."** | same file; also thrown as an exception in `classes/UpgradeTools/CoreUpgrader/CoreUpgrader.php`, and listed in `classes/UpgradePage.php` | a second refusal: **"No upgrade is possible."** (`classes/UpgradePage.php`) |
| 7.x (the hops to 8 and 9) says **"Your store is currently running the latest compatible version. No updates are needed at this time."** | autoupgrade 7.6.6, `classes/Task/Update/UpdateInitialization.php` | 🔴 the two generations do not share a wording: `hop_check.py` reads both, in English and French |
| a failed migration query is a **warning**, and the run goes on | 7.x: `CoreUpgrader.php` logs "The execution of the query failed: %s, %s" then "Migration file: %s, Query: %s", and "Warning detected during update." at the end; 4.x: `SQL <file> <errno> in <query>` at error level and "Warning detected during upgrade." | the error codes the tool ignores itself (duplicate column, key already there…) carry "can be safely ignored" (7.x) or are logged as warnings only (4.x) |
| MySQL 8 caches `information_schema.TABLES` statistics, `AUTO_INCREMENT` included, for 24 hours | `information_schema_stats_expiry`, default 86400; measured on 8.0.46: rows inserted after a first read leave `AUTO_INCREMENT` unchanged | 🔴 read the next ids with `SET SESSION information_schema_stats_expiry = 0` first, or from `MAX(<key>) + 1` |
| MyISAM caps an index key at 1,000 bytes | the 9.0.0 upgrade file widens `shop_url.domain` / `domain_ssl` to `varchar(255)` — 1,020 bytes in utf8mb4 | 🔴 on MyISAM those queries fail as warnings and the hop to 9 loses them; convert to InnoDB **before** it (`upgrade-chain.md`) |
| the 9.x releases ship **no checksum manifest** | the tool's local channel requires `--zip` **and** `--xml`, and says so only after unpacking the archive (about half an hour) | the manifest is a tree of md5 per file: rebuild it from the archive you install |
| a **pre-release** can lack migrations | a 9.2 beta's fresh-install schema held two tables no upgrade file created | compare the install schema with what the upgrade path creates; a table added by hand is a workaround to drop at the final release |
| the default channel is `minor` | `UpgradeNow.php` — `checkPSVersion(false, array('minor'))`, with `branch` taken from `_PS_VERSION_` | so unconfigured, on a 1.6 shop, "nothing to do" is the *normal* outcome; a major version step needs a pinned archive |
| the remote channel needs the network | `classes/Upgrader.php`, `checkPSVersion()` → `getXmlChannel()` | the `archive` / `directory` channels do not |
| incompatible modules are **deleted from the filesystem** | `classes/TaskRunner/Upgrade/UpgradeModules.php` | one more reason the clone is disposable and the source untouched |

## Legacy on modern PHP

| Fact | Where | Note |
|---|---|---|
| 1.6.1.x cookie encryption uses **OpenSSL first**, mcrypt as a fallback | `classes/Rijndael.php`, `encrypt()` and `decrypt()`: `if (function_exists('openssl_encrypt') && …) … elseif (function_exists('mcrypt_encrypt'))` | 🔴 so mcrypt's removal in PHP 7.2 does **not** break 1.6.1.x cookies |
| the pure-PHP fallback cipher is Blowfish, seeded with the cookie key and IV | `classes/Blowfish.php` (no mcrypt, no openssl); selected by `Cookie::__construct()` when `PS_CIPHER_ALGORITHM` is falsy | switching to it is one configuration row, not a core patch |
| unguarded `MCRYPT_*` remains in the back office | `controllers/admin/AdminPerformanceController.php` — `mcrypt_get_key_size()` / `mcrypt_create_iv()` | fatal only when someone switches the cipher in the BO |
| the generated `.htaccess` carries far more than the dispatcher | `classes/Tools.php`, `generateHtaccess()` — writes `^api/(.*)$` → `webservice/dispatcher.php`, one product-image rule per id depth (1→8 digits) into `img/p/…`, category-image rules into `img/c/…`, and the `images_ie/` alias | 🔴 `try_files` alone loses every friendly image URL and the web service |
| the generated block is delimited | the same file writes `# ~~start~~` / `# ~~end~~` markers | inside = generated, so it states the exact set for that version; outside = the shop's own rules, and just as indexed |

## Schema facts that change a query

| Fact | Where | Note |
|---|---|---|
| native order statuses: **13**, ids 1..13 | `install/data/xml/order_state.xml` (13 entities; id 13 = "Awaiting Cash On Delivery validation") — same count in 1.6.1 | so "custom statuses" is `id_order_state > 13`, not `> 12` |
| `<prefix>hook` has `UNIQUE KEY hook_name (name)` | `install/data/db_structure.sql` | duplicates afterwards = a constraint lost in transit |
| hook name → id resolution is **unordered** | `classes/Hook.php`, `getAllHookIds()` — `SELECT id_hook, name FROM hook` with no `ORDER BY`, last row per name wins | so with a duplicate name the resolution is *undefined*; fix the constraint, not the registrations |
| `<prefix>cms_lang` is keyed `(id_cms, id_shop, id_lang)` | `install/data/db_structure.sql` | a duplicate-slug query that omits `id_shop` flags every page on a multistore install |
| `<prefix>hook_module` is keyed `(id_module, id_hook, id_shop)` | idem | a hash that omits `id_shop` is not reproducible |
| `<prefix>translation` exists from **1.7.0**, and carries a `theme` column | `install/data/db_structure.sql`; no `Translation` ObjectModel in 1.6 | 1.6 keeps translations in PHP files, so this metric has no source side; `(id_lang, domain, key)` is not unique |
| `<prefix>shop` holds `id_theme` in 1.6 and `theme_name` in 9 | `classes/shop/Shop.php`, `$definition` in each version | a theme metric cannot be compared across the two |
| `<prefix>currency.iso_code` is a plain KEY, plus a `deleted` flag | `install/data/db_structure.sql` | a deleted homonym makes `ORDER BY iso_code` non-total |
| the newsletter table is **renamed at module install** | `modules/ps_emailsubscription/ps_emailsubscription.php` — `RENAME TABLE <prefix>newsletter TO <prefix>emailsubscription` | 1.6: `<prefix>newsletter`; 1.7+: `<prefix>emailsubscription` |
| the permission model changed shape | 1.6 `<prefix>access(id_profile, id_tab, view, add, edit, delete)`; 9 `<prefix>access(id_profile, id_authorization_role)` + `<prefix>authorization_role` | not reconcilable — a decision, not a migration |

## The GDPR technical account

| Fact | Where | Note |
|---|---|---|
| anonymised customers are reassigned to a technical account | `modules/psgdpr/src/Service/CustomerService.php`, `createAnonymousCustomer()` | it also creates an address, so both counts shift |
| there are **two** historical addresses | `anonymous@anonymous.com` up to psgdpr 1.1.0, then `anonymous@psgdpr.com` — renamed by `modules/psgdpr/upgrade/install-1.1.1.php` | exclude both, or a shop that never upgraded the module leaves a permanent ±1 |
| the row is created on the **first anonymisation request**, not at install | same service | on most fresh targets the exclusion is a no-op; say so rather than implying the row exists |
