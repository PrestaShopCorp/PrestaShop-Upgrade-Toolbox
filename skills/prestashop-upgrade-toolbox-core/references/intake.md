# Starting a migration — the intake

The first thing done when someone asks to migrate a shop and there is no `migration/` dossier yet.
With a dossier already there, nothing here is asked again: read the dossier.

The rule is the core's: **measure, never assume — and never ask what a file can tell.** The
version, the shop's name, its URL and its perimeter are read; the person is asked only what no
file holds, and confirms the rest in one summary. Nothing in the intake blocks the start: an
answer not known yet becomes a request on file, not a wait.

## 1. Find the material

The shop's files and a database dump. If the working directory already holds the shop's files,
there is nothing to ask. Otherwise ask once where the copy of the files and the dump are; if they
do not exist yet, they are the first request (section 5) and the intake goes on with what it has.

List the root of the shop's files and open what PrestaShop does not ship — an archive, a `.sql` or
`.gz` file — before asking what it is: its first lines tell a dump (`CREATE TABLE`, `INSERT`) from
an access log (one request per line). Search a compressed dump as it is (`gzip -dc <dump> | grep
…`), never into a decompressed copy: that copy is gigabytes of personal data left outside the
dossier's rules.

A database the shop already runs on locally (a working copy someone uses) is read, never written:
its URL is the local one, and its data may be older than production's. The production values are
in the dump.

## 2. Read, without asking

Each value is written with where it was read.

- **Source version** — in the shop's files, in this order: `config/settings.inc.php`,
  `config/defines.inc.php`, `app/AppKernel.php`; the value of `_PS_VERSION_`, or of
  `const VERSION` in `AppKernel.php`. These are the files and the order `core-diff.py`
  (`prestashop-upgrade-toolbox-audit`) reads; it confirms the version in phase 2, and fails with
  `no-version` when it cannot. A 1.6 export often lacks `settings.inc.php`: read the next file.
- **Shop name, production URL, default language** — in the dump, the `<prefix>configuration`
  rows `PS_SHOP_NAME` and `PS_LANG_DEFAULT` (its `iso_code` in `<prefix>lang`), and the domain in
  `<prefix>shop_url`. Search the dump file for them; once the reference copy runs (phase 1), read
  them with a query instead, which settles a value the search left unsure. Without a dump yet, the
  name of the project's folder stands in, marked provisional.
- **Perimeter — the triggers of the heavier path.** Every skill is light by default and heavier
  only on a stated trigger: multistore, several markets, heavy custom code.
  - multistore: `PS_MULTISHOP_FEATURE_ACTIVE` and the count of shops, with the queries of
    `audit-playbook.md` ("Multistore, before anything else");
  - several markets: the active languages, currencies and countries;
  - custom code: the PHP files under `override/` (not counting `index.php`) and the folders under
    `modules/`. How many of those modules are not native is known only once workstream C compares
    them with the vanilla release.

  Write the counts. Whether custom code is *heavy* is a judgement: proposed in the summary, written
  with who made it, never a threshold. What needs the database stays "to be read in phase 1" until
  the copy runs.
- **Target** — the latest published 9.x, read from the releases of PrestaShop's own repository,
  never from a blog post or a search result, which lag behind:

  ```bash
  gh api repos/PrestaShop/PrestaShop/releases --paginate \
    --jq '.[] | select(.prerelease | not) | .tag_name' | grep '^9\.' | sort -V | tail -1
  ```

  or the repository's releases page on GitHub. Proposed with its exact version and pinned; not
  asked, and changed only if the person says so.
- **Language of the dossier** — the language of the conversation. Ask only when it differs from
  the shop's default language: the dossier is written for the merchant. It is passed to `init` as
  its ISO 639-1 code (`fr`, `en`, `es`…), the form `iso_code` already has in `<prefix>lang` — never
  as a name: `init` accepts `français` or `French` without a word, and the dossier's page then
  falls back to English labels.

## 3. One message: the summary, then the questions

One message, sent **before anything is created**: *here is what I read* — version, name, URL,
language, perimeter with its counts, the target proposed — *correct what is wrong*, followed by the
questions of section 4. A value read is confirmed by the summary, never asked as a question of its
own; the language is not asked when it is the shop's. The dossier is created once this message is
answered (section 6), not before. A value the person corrects is written as declared, with who
declared it.

## 4. The only questions

What no file holds, asked in the message of section 3:

- **Who does what**: the merchant, the agency (or the person running the migration), the host.
- **Access to the server**: a hosting panel, FTP, SSH, or none — then everything goes through
  the host. The agent never connects to production itself; access given to do more is the
  merchant's responsibility, written in the dossier.

"Not known yet" is an answer: it becomes a request in section 5.

## 5. What takes time — asked now, never waited for

These are the lead-time actions of the audit's phase 0, asked on day one because some answers
take weeks. Each one is a line of the requests table of `00-audit.md`, with who it was asked to
and when:

- the **settings file with the cookie keys** — every customer password depends on them;
- at least **two weeks of production access logs** — the only list of what third parties call;
- the **scheduled jobs** — a crontab, or the hosting panel's scheduler;
- the **target hosting** answers — the questions of `00-audit.md`, "Target hosting";
- the **vendors** to contact — ERP or logistics bridges, payment providers, commercial modules.

### Without SSH

Everything above can be had without a shell; say how, as advice:

- the files: an archive made from the hosting panel, or a download by FTP;
- the database: an export from phpMyAdmin or from the hosting panel's database tool;
- the scheduled jobs: the panel's scheduler page, exported or captured, or a copy of the crontab
  sent by the host;
- the access logs: downloaded from the panel's logs page, or sent by the host;
- the settings file: by FTP, from the shop's `config/` (1.6) or `app/config/` (1.7) folder.

### The message to the host

Draft it in the merchant's language, ready to send, for the person to send themselves — the agent
never sends it. It asks for the items above that only the host holds (access logs, scheduled
jobs, the target hosting questions, and the files and dump when nobody else has them), and says
what each one is for in a sentence a non-developer understands.

It never carries a secret, and never asks for one in its body: the settings file holds the cookie
keys and the database password, so ask for it **through a secure channel**, named in the message
(a shared vault, an encrypted archive with the password given by phone). Write in `00-audit.md`
the date it was handed over and to whom it was addressed.

## 6. Then

Create the dossier with what was read and confirmed:

```bash
python3 scripts/dossier.py init --dir migration --lang <ISO 639-1 code> --shop <name> \
  --source <version read> --target <version pinned>
```

Translate the templates, as the core says, then fill:

- the README's **Starting point**: each value, read (where) or declared (by whom), with its date,
  the counts of the perimeter, the line **Heavier path triggered by**, and the answers of section 4;
- the **Requests** table of `00-audit.md` with the lines of section 5.

A value read later — the name, the URL or the perimeter once the reference copy runs — completes
the Starting point then, with its source.

**Done when** — the message of section 3 was answered before `init`; every row of the Starting
point holds a value with its source, or "to be read in phase 1", or "not known yet" with the
request it became; every line of the Requests table says who it is asked to; the message to the
host is drafted and shown to the person, with a blank for the host's name when it is not known;
the person is told where the dossier's page is (`migration/dossier.html`, written by `check
--write`) and that it is where they follow the migration.
The intake does not end the conversation: the audit's phase 0 goes on from here.
