# Security policy

## Reporting a vulnerability

**Please do not report security issues in public issues, pull requests or discussions.**

Report them privately through GitHub: open the repository's **Security** tab and choose
**Report a vulnerability** ([GitHub documentation](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)).

Please include:

- the skill, script, agent or file concerned, and the commit you tested;
- what an attacker could do, and under which conditions;
- steps to reproduce, or a proof of concept;
- if you have one, a suggested fix.

We will acknowledge your report, keep you informed while we work on it, and credit you in the
advisory unless you prefer to stay anonymous.

## Scope

This plugin gives an AI agent instructions, auditor agents and scripts that act on a legacy
PrestaShop shop and on its migration target: they read source trees and database dumps, run SQL
through a database client, send HTTP probes to a shop, and write a migration dossier. The plugin
promises to stay read-only towards production, and its scripts send nothing to a third-party
service (what the agent sends to its own model provider is described in the README's
[Data and GDPR](README.md#data-and-gdpr)). Issues in scope include, for example:

- a script or instruction that can execute unintended commands or SQL (injection through a path,
  a table prefix, a URL or any value read from the audited shop);
- a step that writes to a production shop or database, or sends shop code or data to a third
  party other than the agent's model provider;
- secrets or personal data (database credentials, cookie keys, customer e-mails) written to the
  dossier, logs or reports outside the `*.local.*` files meant for them;
- a control that reports a migration as safe when it is not, in a way that hides data loss or
  a security regression.

Out of scope: vulnerabilities in PrestaShop itself, in third-party modules or in the audited
shop — report those to their maintainers (for PrestaShop core, see the
[PrestaShop security policy](https://github.com/PrestaShop/PrestaShop/security/policy)).

## Supported versions

Only the latest commit on `main` receives security fixes.
