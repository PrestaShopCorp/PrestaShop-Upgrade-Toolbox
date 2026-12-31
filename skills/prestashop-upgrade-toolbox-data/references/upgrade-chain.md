# The schema-upgrade chain

Getting legacy data onto the target's schema is the part you should **not** write yourself. The
vendor's upgrade tool carries years of tested data migrations; a bespoke transformation of order
and invoice tables does not.

The shape that works: a **disposable clone** of the source, upgraded version hop by version hop.

```
source dump ──► clone ──► hop 1 ──► hop 2 ──► InnoDB ──► hop 3 ──► transplanted into a fresh install
  (read-only)   (throwaway)    (each hop = one supported upgrade step)
```

Testing the upgrade on a copy before touching anything is what the vendor recommends too. What
follows is the transplant: the upgraded database imported whole into a fresh install of the same
version — see [landing-the-data.md](landing-the-data.md).

## The tool upgrades a *running shop*, not a database

This is the constraint that reshapes the whole plan, and it is the one people discover late. The
upgrade tool is a module: it needs a bootable PrestaShop, it rewrites the **files** as well as the
schema, and it runs its data migrations through that code. You cannot point it at a bare dump.

Consequences to plan for **before** naming a date:

- **Each hop needs its own PHP version, one that both ends of the hop accept.** A 1.6 clone will
  not boot on the PHP that runs 9, and 9 will not boot on the PHP that runs 1.6. And the tool runs
  inside the shop it upgrades: the hop's container boots the **starting** version, and the version
  it lands on runs in the same container. Its PHP must be in both ranges, not only the target's.
  Write the hop table down with the runtime next to it:

  | Hop | PrestaShop | PHP of the hop's container: accepted by the starting version **and** the target version |
  |---|---|---|
  | 0 | the source, as it is (no hop: the copy you start from) | whatever production runs (often ≤ 7.1 for 1.6) |
  | 1 | 1.6 → 1.7.x | the overlap of the two ranges. 1.6 declares none in `install_version.php`, and 1.7 declares a maximum only from 1.7.8 (7.4): read both releases' notes |
  | 2 | 1.7.x → 8.x | the overlap of the two ranges: 7.2.5 – 7.4 from 1.7.8 (1.7.8 declares 7.1.3 – 7.4, 8.x 7.2.5 – 8.1) |
  | — | **convert every table to InnoDB** (below) | — |
  | 3 | 8.x → 9.x | the overlap of the two ranges: 8.1 (8.x declares at most 8.1, 9.x at least 8.1) |

  Worked example, 1.7.8 → 8.2 → 9.2. 1.7.8.11 declares PHP 7.1.3 – 7.4, 8.2.9 declares 7.2.5 – 8.1,
  9.2.1 declares 8.1 – 8.5. So the hop to 8.2 runs on 7.2.5 – 7.4, and the hop to 9.2 on 8.1 only.
  A hop from 1.7.8 run on 8.1, inside the target's range, dies on a fatal error in the Doctrine
  DBAL that 1.7 ships.

  When the two ranges do not overlap, no container can run that hop: add an intermediate release
  whose range overlaps both, and make it a hop of its own.

  Read each range from the release itself, `install/install_version.php`
  (`_PS_INSTALL_MINIMUM_PHP_VERSION_` and `_PS_INSTALL_MAXIMUM_PHP_VERSION_`), rather than from this
  page. Ship the chain as containers, one image per hop, or you will spend the freeze window
  switching a PHP version by hand.
- **The tool deletes files.** Its module step removes modules it considers incompatible from the
  filesystem, and its sample-removal step deletes demo assets. Neither is reversible on the clone.
  That is fine — the clone is disposable — but it is a reason the *source* is never the thing you
  upgrade.
- 🔴 **Online, the tool sends the module list out and uninstalls what the vendor's API judges
  incompatible.** Its module check asks the vendor's API about every installed module — the shop's
  module list leaves the machine — and the modules it then judges incompatible are **uninstalled
  before the hop**: their `uninstall()` runs, which drops their tables and their configuration,
  and the hop still exits 0. On a real chain the list held a payment module whose table carried a
  payment eligibility per customer. Offline, the same check judged no module incompatible. So:
  - **every hop runs offline, except the hosts named open below**: the hop's container resolves
    every other vendor host to nowhere
    (`--add-host <api host>:127.0.0.1` for each) — a channel of the containment registry, probed
    before the first hop. Read the hosts from the tool's own code for the version pinned; they are
    not all equal:
    - the **module marketplace API** (`api.addons.prestashop.com` in the tool's code) receives the
      module list and its answers decide the uninstalls: it is **never** reopened, whatever blocks;
    - the **distribution and update APIs** (`api.prestashop.com`, `api.prestashop-project.org`)
      serve release metadata and native module archives. Whether the tool starts with them cut
      depends on its version:
      - 6.2.0 reads the starting version's manifest (`config/xml/<starting version>.xml`) from disk
        when it is less than 12 hours old, and does not fall back on an older one: copy it in, or
        touch it, right before the hop;
      - 7.6.6 asks `api.prestashop-project.org` before it looks at the disk, so no local file is
        enough: reopen that host only, never the marketplace.

      These are the two versions met on a real chain, not a closed list: a newer release may
      behave otherwise, so read the pinned version's code every time.

      Whenever a host is reopened, write in `01-data.md` which one, why, the tool's version and the
      native modules it downloaded, with their versions. On the day, compare them with the last
      rehearsal's: a version that changed is checked before going further;
    - the **translation server** (`i18n.prestashop-project.org`) stays **open**: the tool downloads
      a language pack for each language during the database step, and a failed download stops the
      hop half way. Check that the pack downloads from the container before the hop starts;
  - **read the tool's list of modules to uninstall before the hop**: it must be empty, or each
    entry decided; back up the tables and configuration keys of any module on it, and compare
    them after the hop;
  - both are steps of the scripted chain, replayed at every rehearsal and on the day.
- **The remote channel needs the network.** Anything but the `archive` / `directory` channel
  fetches a channel XML from the vendor. Pin a **local release archive** and use it: it removes a
  network dependency from the freeze window and it is the only way the chain stays replayable
  once a release stops being distributed. It does not make the hop fully offline: the hop still
  depends on every host left open above. Check that each one answers from the container right
  before the hop, at every rehearsal and on the day.

## Rules

**One hop = one supported step.** Jumping several majors at once is unsupported and fails in ways
nobody can diagnose. Check which target version each tool release actually supports before
planning the chain — and note that on its default `minor` channel the tool only offers versions
**within the current branch**, so a major hop always means a pinned archive.

**The clone is disposable, and rebuilt from the dump for every attempt.** Re-running a hop on a
half-upgraded database produces a state that exists in no version.

**Archive the artifacts off the machine.** The exact release archives and upgrade-tool versions
you used are part of the migration: keep them somewhere safe.

**When the release archive is not where the previous ones were**, the vendor's official Docker
image of that version holds the release tree: extract it, check it against the vendor's MD5
manifest for that version (zero file missing, different or extra), and repackage it in the
layout the tool's archive channel expects (an outer `prestashop_<version>.zip` holding
`prestashop.zip`). Record the image digest and the archive's SHA-256 next to the others. A tool
release may name the previous patch of the branch and not the one you target: only the rehearsal
proves it takes it.

**Two release quirks met on a real chain** (`prestashop-upgrade-toolbox-core/references/version-facts.md`):
the 9.x releases publish no checksum manifest, which the tool's local channel requires next to the
archive — rebuild it from the archive you install (a tree of md5 per file); and a pre-release can
lack migrations its own fresh-install schema has — compare the install schema with what the
upgrade path creates, and treat any table you add by hand as a workaround to remove at the final
release, checked before every rehearsal.

> 🔴 **A release you can download today may be gone tomorrow.** A chain documented against a
> version that is no longer distributed cannot be replayed, and a beta may be *refused* by the
> upgrade tool. Verify the chain is replayable **before** promising a cutover date, and treat the
> archives as deliverables. The moment your only path to the validated target is a local dump,
> you have a single point of failure — say so out loud.

## The post-condition that is not optional

**An upgrade tool can exit 0 without upgrading anything — or after losing part of the upgrade.**
Both were seen on a real chain:

- it reports that the shop is already up to date (an earlier attempt had replaced the core files,
  so it skipped the schema migration); the exit code says success, the database stays on the old
  schema;
- it runs, and a migration query fails: the tool writes a **warning** and goes on. On a real
  8 → 9.2 hop three changes of the 9.0.0 file were lost that way while the version key read
  9.2.0 — the tables were still MyISAM (next section).

After **every** hop, save the tool's output to a file and run:

```bash
python3 scripts/hop_check.py hop --log <hop log> --sql-cmd "<clone client>" --prefix <p> \
  --expect <version this hop targets>
```

It reads, in this order, and stops at the first failure:

1. the log: no "nothing to do" wording (`hop-refused`), and no failed migration query
   (`queries-lost`) — the tool's own wordings of both generations, 4.x for the hop out of 1.6 and
   7.x for the hops to 8 and 9, in English and French, read in its sources; the error codes the
   tool itself declares ignorable are not counted;
2. the version **from the database**, never from the tool's output (`hop-did-not-apply`);
3. the **schema probes** of [hop-probes.tsv](hop-probes.tsv) that apply to the target version, at
   least one from its own branch (`no-probe` otherwise): one change the version's upgrade file
   makes, read back from `information_schema` (`schema-incomplete`). The version key is one row;
   a probe is the schema itself.

`STATUS: migrated` is the only way to the next hop. Record each hop's line in the dossier's hop
table with the log of this check. The wordings and the probes are only controls if they match
the release you pinned: run a hop you know is a no-op, and read a log you know lost a query, and
watch each fire (`prestashop-upgrade-toolbox-core/references/control-self-audit.md`). A probe for
another branch is added from that release's own upgrade file, never from memory.

## Before the hop to 9: overrides and modules that stop the boot

The hop to 9 boots the shop on 9's core with the shop's own code still in place. Two things stop
it there, and both were met on a real chain:

- **An override whose signature no longer matches the core** is a PHP fatal error in the middle of
  the upgrade (9 added a parameter to a method a payment-discount module overrode). The tool's own
  "disable all overrides" option does not help: it still loads the file. The hop then exits 0 with
  the database half migrated — `hop_check.py` reads `hop-did-not-apply`. **Move `override/` aside
  on the clone before the hop to 9**, and every module's `override/` folder with it; the target is
  a fresh install anyway, where overrides become modules (`prestashop-upgrade-toolbox-modules`).
- **A module that breaks the boot of 9** — an old version of a native connector, a module that
  replaces a core service — is set aside on the clone (its folder moved, its row kept) and decided
  in step 02.

Both moves are steps of the scripted chain, saved first, never edits by hand. The clone's own front
may answer 500 after the hop to 8 (an old theme, overrides): the clone only transforms the
database, so this is expected and not a finding.

## Convert to InnoDB between the hop to 8 and the hop to 9

A 1.6 shop's tables are mostly MyISAM, and the hops to 1.7 and 8 do not convert them. MyISAM caps
an index key at 1,000 bytes; the 9.0.0 upgrade file widens columns to `varchar(255)` in utf8mb4,
which needs 1,020. On MyISAM those queries fail — as warnings — and the hop to 9 loses them.
Converting afterwards repairs nothing: the tool does not replay a migration it skipped.

So, after the hop to 8 and before the hop to 9, on the clone:

```sql
-- the tables still on MyISAM, then one ALTER per table
SELECT TABLE_NAME FROM information_schema.TABLES
 WHERE TABLE_SCHEMA = DATABASE() AND ENGINE = 'MyISAM' AND TABLE_NAME LIKE '<prefix>%';
ALTER TABLE `<table>` ENGINE = InnoDB;
```

then `python3 scripts/hop_check.py engines --sql-cmd "<clone client>" --prefix <p>
[--decisions <tsv>]` at `STATUS: innodb`. A table that refuses the conversion (a FULLTEXT index
on an old server, a row too large) stays only with a written, signed decision in the TSV —
converted another way, dropped after export, or kept because no migration touches it.

## Schema is not data

Row counts, configuration names and HTTP responses all survive a failed hop. Only a **schema
comparison** catches it: table list, columns and types, indexes, unique keys. That is why
`prestashop-upgrade-toolbox-integrity` ships two schema controls, and they answer different questions:

- `metrics/schema.tsv` with `capture-metrics.py` — the **same database** before and after a hop,
  collapsed to hashes: did the structure move, yes or no;
- `metrics/schema-sets.tsv` with `capture-sets.py` / `compare-sets.py` — the target against a
  **vanilla install of the same version**, as sets, so what you read is "these vanilla tables and
  columns are missing". Hashes cannot express that comparison: a real shop's module and custom
  tables make every hash differ on every run.

Watch specifically for **constraints lost in transit**: a unique key dropped during an upgrade
leaves duplicate rows that the application will resolve inconsistently, and the symptom appears
much later, in features that look unrelated. Vanilla `<prefix>_hook` carries a UNIQUE key on
`name`; if duplicates exist afterwards, hook resolution is undefined, not merely untidy.

## What the chain does not carry

The upgrade tool migrates the schema and the data it owns. These are outside it, and each one has
bitten a migration:

| Not carried | What to do |
|---|---|
| **Product images and their derivatives** | the originals live in `img/p/…` on disk. Carry the directory, then regenerate every format of the target version. `metrics/files.tsv` counts both sides |
| **Search index** | `<prefix>_search_index` / `_search_word` come over empty or stale; storefront search then returns nothing while every row count is green. Rebuild it as a replay step and assert it is non-zero (`metrics/config.tsv`) |
| **Employees and permissions** | the model changed shape between 1.6 and 9 (`<prefix>_access` went from per-tab flags to authorization roles). Decide "re-created" or "carried over" and write it down; `metrics/access.tsv` proves the replay |
| **Multistore topology** | shop URLs are environment-specific and get substituted; per-shop associations are not. `metrics/shop.tsv` before anything else, so you know whether it is in scope |
| **Themes** | a legacy theme is incompatible with 9 in every scenario. It is a visual reference: the old storefront is reproduced as a child theme of the target's by `prestashop-upgrade-toolbox-theme` |
| **Modules with no PrestaShop 9 version** | the tool removes what it judges incompatible. That list is an audit output, not a surprise for the day |

## Timings

Record the duration of every hop, in a file, per run. Not for the report — for the **freeze
window**: at the cutover the shop is closed for exactly as long as this chain takes. An estimate
inflated "for safety" hides the only figure that matters on the day.

And a chain assembled from partial runs has never been measured: if no single run has covered it
end to end, you do not know the freeze duration, whatever the sum of the parts suggests.
