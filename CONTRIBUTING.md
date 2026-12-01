# Contributing

Thanks for your interest in improving this plugin. This guide explains how the repository is
organised, the rules every skill and control follows, and how to get a change merged.

By participating, you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md).

Everything in this repository is written in English: skills, scripts, documentation, commits,
issues and pull requests.

## Ways to contribute

- **Report a bug** — a skill that led a migration the wrong way, a control that failed, or worse,
  a control that went green when it should not have. Use the *Bug report* issue template.
- **Suggest an improvement** — a missing check, a PrestaShop version fact that changed, a step
  that is too heavy for a simple shop. Use the *Feature request* template, and open the issue
  **before** writing a large change so the scope can be agreed first.
- **Fix or improve a skill** — references, scripts, tests, version facts.
- **Report a security issue** — never in a public issue: see [SECURITY.md](SECURITY.md).

## Repository layout

```
.claude-plugin/ .cursor-plugin/ .codex-plugin/ .agents/plugins/
                                 one manifest per agent host that needs one: the repository is the plugin
skills/<skill>/SKILL.md          the skill itself (YAML front matter + instructions)
skills/<skill>/references/       loaded on demand (progressive disclosure)
skills/<skill>/scripts/          deterministic controls
skills/<skill>/tests/            unittest suites — every control with its proven failure case
tools/manifests/                 checks the manifests
tools/trigger-eval/              trigger evaluation sets for the skill descriptions (Claude Code)
tools/check-neutrality.sh        the neutrality gate
```

The [README](README.md) describes each skill; [docs/maturity.md](docs/maturity.md) states what has
and has not been proven on real data.

## Development setup

1. Fork the repository and clone your fork.
2. Load your working copy into your agent from its local path (see the README's Installation).
   In Claude Code, as a local marketplace:

   ```
   /plugin marketplace add <path-to-your-clone>
   /plugin install prestashop-upgrade-toolbox@prestashop-upgrade-toolbox
   ```

   Installed plugins are cached: restart Claude Code after changing a skill.
3. Install the prerequisites listed in the [README](README.md#prerequisites): Python 3.9 or
   later (standard library only), a PHP CLI with `tokenizer`, `curl`, a MySQL/MariaDB client.

## Rules every skill and control follows

These are not style preferences: each one comes from a failure seen on a real migration.

- **Read-only towards production, always.** No script sends anything to a third-party service;
  what the agent itself sends to its model provider is described in the README's
  [Data and GDPR](README.md#data-and-gdpr).
- **Every control can fail.** A control ends with one `STATUS:` line, documents its statuses in a
  `STATUS values:` block of its header, and ships with a test that makes it go red. A control
  without such a test will not be merged.
- **A guardrail earns its place only against a silent failure** — a wrong verdict with no signal
  (green although nothing was measured), or an irreversible loss. An error that already fails
  loudly does not need one.
- **Light by default.** A skill describes first the path of a single shop, single market, with
  little custom code; a heavier step runs only when the trigger it names is true.
- **Python for scripts.** Python 3.9 or later, standard library only, no `pip install`. External
  commands are called with `subprocess`, never through a shell string. No shell script under
  `skills/`. PHP only when PHP's own engine is needed. Tests are `unittest` suites run with
  `python3 -I`.
- **Neutrality.** No client, provider, custom module, volumetry or page title of a real shop
  appears anywhere: state the mechanism and the check, keep the anecdote in the client's dossier.
- **The plugin stands on its own.** No file presents another repository or plugin as the origin of
  this one.
- **The dossier follows the controls.** When a control's passing statuses change, update `PASSING`
  in `skills/prestashop-upgrade-toolbox-core/scripts/dossier.py`; when a step's gate changes, update its
  template in `skills/prestashop-upgrade-toolbox-core/references/dossier/`.

[`AGENTS.md`](AGENTS.md) holds the full version of these rules; it is also what coding agents read
when they work on this repository (`CLAUDE.md` imports it).

## Before opening a pull request

1. Every test suite is green:

   ```bash
   for t in skills/*/tests/*.py tools/*/tests/*.py; do python3 -I "$t" || echo "FAILED $t"; done
   bash tools/trigger-eval/run-set.test.sh | tail -1
   ```

2. The neutrality gate is clean:

   ```bash
   tools/check-neutrality.sh                               # structural patterns
   tools/check-neutrality.sh --denylist <untracked-file>   # plus your own identifying tokens
   ```

   The deny-list holds the names of the shops you work on. It is never committed.

The same checks run on every pull request (`.github/workflows/tests.yml`): every suite under
Python 3.9 (the oldest the scripts promise) and a current Python, the trigger-eval wrapper's test,
and the neutrality gate on its structural patterns — the shell tools also under the bash 3.2 and
BSD utilities of macOS. A pull request is merged only with every check green. Only your
deny-list run stays local: it holds names that must never reach the repository.

## Pull requests

- Branch from `main`, keep one topic per pull request, and keep it as small as the change allows.
- Fill in the pull request template: what changed, why, and how it was tested — including whether
  it ran on a real shop or only against stubs.
- Update the README when you add, rename or remove a skill, a control or a status value.
- A maintainer reviews every pull request; expect questions about how a change was verified.
- When a new PrestaShop version is released, re-verify the rows of
  `prestashop-upgrade-toolbox-core/references/version-facts.md` that its versions touch, against the
  release archives. Update the "verified on" column. A fact whose verification is older than
  the release you are running is a hypothesis.

## Licensing of contributions

This project is licensed under the [Open Software License 3.0](LICENSE). By submitting a
contribution, you agree that it is licensed under the same terms (inbound = outbound), and you
confirm you have the right to submit it.
