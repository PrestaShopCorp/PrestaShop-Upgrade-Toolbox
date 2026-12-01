# Running a legacy PrestaShop on a modern PHP/MySQL stack

A 1.6-era shop on PHP 7.2+, MySQL 8 and nginx breaks in a dozen ways. Each entry below is a cause
diagnosed on a real shop, written as a signature rather than as a product name — the faulty
module differs from shop to shop, the mechanism does not.

**Setup order:** import the databases → apply containment
(`prestashop-upgrade-toolbox-core/references/scope-containment.md`) → work through the failures below →
verify over HTTP, then under concurrency.

## Importing the databases (MySQL 8)

- MySQL 8 is **strict** and rejects the `0000-00-00` dates a legacy shop is full of. Import
  permissively:
  ```bash
  ( echo "SET SESSION sql_mode='NO_ENGINE_SUBSTITUTION'; SET FOREIGN_KEY_CHECKS=0;";
    gzip -dc dump.sql.gz ) | mysql <database>
  ```
- **No `mysql` client on the PATH?** A bundled stack usually ships its own under its
  installation directory rather than exposing one.
- **Several MySQL servers listening** (a system one plus the bundled one) — target the socket or
  port explicitly. Half the "impossible" connection errors in this phase are a query that went to
  the wrong server.
- **A MariaDB dump does not load as-is into MySQL 8.** Recent `mariadb-dump` versions write a
  first line `/*M!999999\- enable the sandbox mode */` that MySQL rejects. Strip it in the stream
  (`awk 'NR==1 && /^\/\*M!999999/ {next} {print}'`) rather than editing a multi-gigabyte file.
- **Measure the disk before a large import.** The database grows to more than the uncompressed
  dump once indexes are built, and MySQL 8 has **binary logging on by default**, which writes
  roughly the dump a second time. Turn it off for the import session (`SET sql_log_bin=0`).
- **A large import crawls on the default InnoDB sizing.** Raise `innodb_buffer_pool_size` and
  `innodb_redo_log_capacity` for the duration of the import — both are dynamic, so `SET GLOBAL`
  works and nothing persists after a restart.
- **Short of disk: import the structure of the log tables without their rows.** Statistics, logs
  and queues are often the largest tables and the least useful for an audit. Filter their
  `INSERT` lines out of the stream and **record which tables were emptied** — a later count on
  those tables is then a known gap, not a finding.

## Configuration and isolation

- Point the shop's settings file at the local database; back the original up outside git, and
  **keep the cookie keys unchanged** — they are the lineage of every customer password
  (`prestashop-upgrade-toolbox-data`).
- **No settings file in the export?** Regenerating one works, but with new keys: every imported
  password is then invalid, so create a local administrator and record that customer logins cannot
  be tested on this copy. Ask for the original keys before phase 4 — the ETL cannot do without
  them. Also check for **custom constants** the shop's code expects the settings file to define
  (`grep -rhoE "_PS_[A-Z_]+_" config/*.php | sort -u` against the vanilla settings file).
- Prefer an explicit `host:port` over a bare host so the connection cannot silently fall back to
  a default socket.
- In the database: set the shop URL rows and the domain configuration keys to the local host, and
  disable SSL enforcement.

## The failures, in the order they appear

1. 🔴 **Friendly URLs 404, and then the images do** — nginx **ignores PrestaShop's `.htaccess`**,
   which is Apache-only. The front-controller fallback is the part everybody ports:

   ```nginx
   location / { try_files $uri $uri/ /index.php?$args; }
   ```

   **That is not enough, and the missing half is invisible at first.** `Tools::generateHtaccess()`
   writes three more rule families, and none of them is a fallback — they rewrite paths that exist
   nowhere on disk, so `try_files` sends them to the dispatcher, which answers HTML:

   - **product images** — `/12-34-home_default/whatever.jpg` → `img/p/1/2/12-34-home_default.jpg`,
     one rule per id depth (1 to 8 digits). Without them **every catalogue image 404s**, and the
     reference copy looks like a broken theme;
   - **category and other images** — `/c/3-slug/whatever.jpg` → `img/c/3-slug.jpg`, plus the
     `images_ie/` legacy alias;
   - **the web service** — `/api/...` → `webservice/dispatcher.php?url=...`. Silently gone, while
     workstream F is busy inventorying `<prefix>_webservice_account`.

   The equivalents, to put **before** the `location /` block:

   ```nginx
   # product images: img/p/<split id>/<file>.jpg — one rule per id depth
   rewrite "^/([0-9])(-[_a-zA-Z0-9-]*)?(-[0-9]+)?/.+\.jpg$"                 /img/p/$1/$1$2$3.jpg last;
   rewrite "^/([0-9])([0-9])(-[_a-zA-Z0-9-]*)?(-[0-9]+)?/.+\.jpg$"          /img/p/$1/$2/$1$2$3$4.jpg last;
   rewrite "^/([0-9])([0-9])([0-9])(-[_a-zA-Z0-9-]*)?(-[0-9]+)?/.+\.jpg$"   /img/p/$1/$2/$3/$1$2$3$4$5.jpg last;
   # … continue up to the id depth the shop actually reaches (count the digits of MAX(id_image))
   # category images and the IE alias
   rewrite "^/c/([0-9]+)(-[.*_a-zA-Z0-9-]*)(-[0-9]+)?/.+\.jpg$"             /img/c/$1$2$3.jpg last;
   rewrite "^/c/([a-zA-Z_-]+)(-[0-9]+)?/.+\.jpg$"                           /img/c/$1$2.jpg last;
   # web service
   rewrite "^/api/?(.*)$"                                                   /webservice/dispatcher.php?url=$1 last;
   ```

   **Derive them, do not copy them.** Read the shop's own `.htaccess` between the
   `# ~~start~~` / `# ~~end~~` markers: everything inside is generated, so it tells you the exact
   set for that version and that configuration — including a module's own rewrites, which sit in
   the same file and are just as indexed.

   > **Why this matters beyond "images are missing":** the reference copy is what the whole audit
   > measures. Workstream D reads the theme actually served with `curl`, acceptance replays the
   > reference's destinations on the target, and the SEO inventory is built from it. A reference
   > that 404s its own images pollutes all three.

   Turning friendly URLs off "works" but throws away the real SEO URLs, so it is not an option on
   a migration.

2. **HTTP 500 from a hard-coded production path** — some modules cache compiled assets together
   with the absolute path they were built under. Purge that module's asset cache.

3. 🔴 **Undefined `MCRYPT_*` constant, or a blank page — and it is almost never the cookies.**
   `mcrypt` was removed in PHP 7.2, so the reflex is to blame cookie encryption. On **1.6.1.x
   that reflex is wrong**: `RijndaelCore::encrypt()` and `::decrypt()` try `openssl_encrypt` /
   `openssl_decrypt` **first** and only fall back to mcrypt, so the legacy cipher keeps working
   on modern PHP. Check the shop's own `classes/Rijndael.php` before doing anything:

   ```bash
   grep -n 'openssl_encrypt\|mcrypt_encrypt' classes/Rijndael.php
   # 1.6.1.x: openssl first, mcrypt in the elseif  -> cookies are FINE on PHP 7.2+
   # early 1.6.0.x: mcrypt only                    -> cookies really do break
   ```

   So where does the fatal actually come from? In order of likelihood:

   - **a module** using `mcrypt_*` or an `MCRYPT_*` constant — by far the most common;
   - **`AdminPerformanceController`**, which calls `mcrypt_get_key_size()` / `mcrypt_create_iv()`
     unguarded, but only when someone switches the cipher in the back office;
   - **a hacked `Cookie.php`**. Some shops have had the cipher selection replaced by a hard-coded
     `new Rijndael(_RIJNDAEL_KEY_, _RIJNDAEL_IV_)`, losing the `PS_CIPHER_ALGORITHM` branch. That
     still works under OpenSSL — it is a maintenance problem, not this bug.

   **The fix, when it really is the cookie cipher (early 1.6.0.x, or a shop whose OpenSSL is
   unavailable):** set `PS_CIPHER_ALGORITHM` to `0` in `<prefix>_configuration`. Vanilla `Cookie`
   then instantiates `Blowfish(_COOKIE_KEY_, _COOKIE_IV_)`, which is pure PHP. That is **one row
   in the database**, not a core patch — and it matters, because a patch to `Cookie.php` is a
   local↔production divergence you now have to carry, review and never ship, for a fix a
   configuration value already gives you. Existing cookies stop decrypting either way; sessions
   are dropped at the switch and nothing else.

   Installing mcrypt is a dead end — the library has been dropped by most package managers.

4. **"Directory … is not writable"** — create the missing directory and open permissions on the
   writable set (cache, log, images, config, downloads, uploads, translations, mails, template
   compilation).

5. **Fatal PDO error on the authentication plugin** — a module opening its **own** PDO connection
   (often to a companion application's database, with production credentials) hits MySQL 8's
   default `caching_sha2_password`, which an old client cannot negotiate. Create a dedicated user
   with `IDENTIFIED WITH mysql_native_password`, and force an explicit TCP host and port in that
   module's configuration — the default socket path is rarely the bundled server's socket.

6. **Empty or slow responses, a flood of warnings** — a low `memory_limit` with error logging on
   turns a warning storm into saturated stderr and a FastCGI timeout. Raise the limit and turn
   error logging off *for this local stack only*.

7. 🔴 **FastCGI times out after ~60 s while the CLI answers in under a second** — the signature of
   a **CPU meltdown**. Sample the running PHP process (`sample <pid> 5` on macOS) to see the loop.
   Causes seen, all independent of each other:
   - **opcache incompatible** with the legacy code on that PHP build (notably on ARM) → CPU loop.
     Disable opcache for this stack.
   - **a module recompiling its assets on every request** because its cache directory is not
     writable → heavy CPU under concurrency. Fix the cache or disable the module.
   - **concurrent writes to the template compilation cache** → "unable to write file" → 500.
     Disable template caching and fix permissions.
   - **Classic false lead:** cipher-unpacking warnings are a *symptom* (amplified when a module
     has instantiated a SOAP client, whose error handler is expensive), not the root cause.
   - **Always test under concurrency** (10+ parallel requests), never sequentially: a browser
     opens several connections at once, and this class of failure only appears then.

8. **opcache serving stale code after an edit** — reset it over a web request, or wait for
   revalidation. Editing a file and seeing no change is not a caching mystery, it is this.

9. **Assets requested over `https://` with SSL disabled** — the page renders unstyled. Some
   overrides build the media or asset base URL with a hard-coded `https://`, whatever
   `PS_SSL_ENABLED` says. Do not patch the override: serve the local copy over TLS with a
   self-signed certificate and keep SSL enabled in the database, as in production. A headless
   check (`curl -k`) works immediately; a browser asks once for the certificate exception.

10. **"Cannot declare class …, because the name is already in use"** — on a **case-insensitive**
    filesystem (macOS by default) a module whose stored name and directory differ only by case is
    included twice under two paths. Production, on a case-sensitive filesystem, never loads it at
    all. Mirror production: move that module's directory out of `modules/` on the local copy, leave
    the database untouched, and report the mismatch (workstream C).

11. **HTTP 500 from a template that includes an absolute production path** —
    `{include file="/var/www/<site>/modules/…"}`. Same family as failure 2, but in the theme rather
    than in a cache: `grep -rn '/var/www' themes/ modules/*/views` and replace the prefix with
    `$smarty.const._PS_MODULE_DIR_`. This one is worth fixing in the shop's repository too — it is a
    portability defect, not a local workaround.

12. **The back-office login asks for a second factor nobody has** — a custom login override with
    an IP allow-list and a one-time code. Look for the allow-list table or setting in the override
    and add the loopback addresses (`127.0.0.1`, `::1`) **in the local database only**; never
    disable the check in code.

13. **A click on the local copy lands on production** — an override redirects to the production
    domain, written in full, under some condition (for instance a URL without a language prefix).
    This is a containment leak, not a cosmetic bug: find it with
    `grep -rnE "redirect\(['\"]https?://" override/ controllers/`, and browse only through URLs
    that do not trigger it until it is neutralised.

## Environment notes (never ship these to production)

- Do not kill the FastCGI worker processes by hand: the master does not always respawn them, and
  you get a 502/504 that looks like a new bug. Restart the stack properly.
- A bundled stack may be running **nginx, not Apache** — check what actually listens on the port
  before editing a virtual host.
- A bundled stack may **overwrite its own server and PHP configuration** on restart. Back up your
  patches and expect to re-apply them.
- Keep a record of every local↔production divergence: PHP ini settings, server config, database
  users, shop configuration, disabled modules, the settings file.
- **No web server at hand, or no disk for a second one**: PHP's built-in server runs the copy
  (`php -S 127.0.0.1:<port> <router.php>`), with a router script that applies the rewrite rules the
  shop's `.htaccess` holds (friendly URLs, images) — without them every friendly URL is a 404. It
  serves requests one at a time (`PHP_CLI_SERVER_WORKERS` lifts that): response times measured on it
  mean nothing, measure performance on production. On macOS, its workers can crash on fork in
  system libraries: `OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES` in its environment.
- **Measure the disk before the first import**: a dump, its import, a second code tree, then one
  database per hop of the chain and container images per PHP version add up fast; MySQL's binary
  logs grow with every import on a development server.

## Verification

- Over HTTP: home page, back office (the admin directory is often renamed — find it by looking
  for its AJAX entry point rather than guessing), a category, a search.
- Then **under concurrency**: two bursts of ten parallel requests. Expected: every response 200,
  and the workers back to idle afterwards. A shop that only answers sequentially is not running,
  it is merely responding.
