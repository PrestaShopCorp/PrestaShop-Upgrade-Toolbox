# Containment guardrails for a working copy

Goal: **no action of a working copy — local or staging — may reach production, a third party, or
a real customer.** Apply this the moment a copy of a live shop comes up, and re-verify it during
acceptance.

Two layers beat one: neutralise at the **infrastructure** level *and* anonymise the **data**.
Either alone fails — a disabled module can be re-enabled by a replay script, and anonymised data
still lets a tracker report traffic.

## Per channel

| Channel | Risk | Neutralisation |
|---|---|---|
| **E-mail** | messages to real customers | set the shop's mail method to "never send", or point it at a local catcher; **and** anonymise customer e-mail addresses to a reserved domain (also a data-protection win) |
| **Payment** | real transactions, live IPN callbacks | payment modules in sandbox/test mode, or disabled |
| **Analytics & ad trackers** | polluting the live shop's statistics and ad audiences | disable the modules; until then **test with an HTTP client, not a browser** — client-side tags only fire in a browser |
| **Catalogue feeds** | pushing products to shopping channels, pinging crawlers | disable the feed modules and their cron jobs |
| **SaaS connectors** | outbound e-mail/SMS, data sync | disable, or swap in test credentials |
| **Stock / ERP synchronisation** | **writing** into the client's ERP | disable the module *and* neutralise its cron jobs. ⚠️ It must work again after the migration — disable, never delete |
| **Shop domain** | links, callbacks and cookies pointing at production | force the local domain in the database (shop URL rows *and* the domain configuration keys) and disable SSL enforcement |
| **Host-based switches in custom code** | an integration that picks its endpoint from the host name — production when the domain is the live one, the partner's pre-production otherwise | read the custom modules and scripts for a test on the host or the shop domain before forcing the local domain: forced, it sends real orders to the partner's pre-production and marks them sent; a staging served under the production host name would send them for real. Cut the integration by its own switch, never by the domain |
| **Search-engine indexing** | a staging copy getting indexed | `noindex` plus access control if the copy is reachable from outside |
| **Customer data exports** | plain-text personal data in files | keep them out of version control; delete them from production too |
| **Web-service API** | an endpoint exposing live data | inventory the API accounts; do not re-expose them from a working copy |

## Order of application

1. **At import:** anonymise e-mail addresses, force the local domain, set mail to "never send",
   disable SSL enforcement.
2. **Before the first browser page view:** disable client-side trackers. Until that is done, use
   an HTTP client only — this is the step people skip, and a browser is enough to send a working
   copy's traffic into the live shop's analytics and ad platforms.
3. **Then:** disable ERP, feeds and SaaS connectors. The precise fate of each module (keep,
   replace, rewrite, drop) is an audit decision, not a containment one.
4. **During acceptance:** re-verify that nothing leaves — and remember containment is a
   *non-regression* control, not a one-off: re-check it after every fresh import or replay, which
   can silently re-enable a module or restore a production domain.
5. **At the cutover:** run every restore step, then prove each channel is **live** (registry
   below). A guardrail still contained in production fails the gate like any other criterion.

## A registry, not a list: every cut has its way back

A list of things to switch off says nothing about how each one comes back on, and the cutover is
the worst moment to improvise it. Three failures follow from a list, and a project can collect all
three: a guardrail never restored (the analytics tag stays off in production, the newsletter keeps
simulating, the feed never restarts); a guardrail that cut nothing (the statement aimed at a module
table or a key the target does not have, touched zero rows, exited 0); a channel forgotten
altogether — usually payment, because nobody thinks of it as outbound, or the upgrade tool itself,
which sends the module list to the vendor's APIs and uninstalls what they call incompatible
(`prestashop-upgrade-toolbox-data/references/upgrade-chain.md`). That one is cut in the hop containers,
not in the database: its line is `none`, with how the hops are kept offline as its reason.

So write the guardrails as a registry, one line per channel, **one registry per copy that
differs**: the reference copy of the audit runs the old shop's modules and is never switched back
on (`containment-reference.tsv`, restore step `never: …`); the clone, the staging and the cutover
share `containment.tsv`, written for the target's modules. Each line holds: a **probe** that reads
the real state (a SQL query or a shell command), the value it returns when **contained**, the value
it returns when **live**, and the **restore step** that switches it back. Template:
[containment-registry.example.tsv](containment-registry.example.tsv). Then:

```bash
containment_check.py lint   --registry containment.tsv                       # before anything
containment_check.py verify --registry containment.tsv --state contained --sql-cmd "<client>"
containment_check.py verify --registry containment.tsv --state live      --sql-cmd "<client>"   # at the cutover
```

(`prestashop-upgrade-toolbox-data/scripts/`.) `lint` refuses a mandatory channel family with no line
(customer e-mail anonymisation, `privacy`, among them), a line with no restore step, and a probe
whose two values are equal — it can never fail. `verify` fails on a probe that reads nothing, which
is the zero-rows case. It never prints a probed value: configuration values hold API keys.

Module-specific switches (a payment module's test/live key, a connector's dry-run flag) are the
shop's own: read their names in the module's configuration code. Never guess them — a guessed key
reads nothing, and the probe fails, which is the point.

## What containment does not cover

Two things must be raised with the client rather than fixed in the working copy:

- **Secrets that have travelled.** Credentials found in the shop's configuration have now passed
  through a dump and a development machine. Clean the copy, and handle the **dump and its copies**
  as carrying live credentials. Report the exposure as a fact; whether to re-issue those
  credentials is the shop owner's call, not a migration task
  (`prestashop-upgrade-toolbox-integrity/references/access-and-data-checks.md`).
- **Directly-exposed scripts and hard-coded credentials on the live shop.** These stay exploitable
  for the whole project. Report them (never exploit them) to be fixed without waiting for the
  cutover.
