# Working on this repository

A plugin of seven skills that migrate a PrestaShop 1.6 / 1.7 shop onto PrestaShop 9, for
Claude Code, Cursor, Codex and Gemini CLI, and any agent `npx skills` installs into.
Everything is written in English: skills, scripts, documentation, commits, issues and pull
requests.

## Before every pull request

1. **Every test suite green**:
   ```bash
   for t in skills/*/tests/*.py tools/*/tests/*.py; do python3 -I "$t" || echo "FAILED $t"; done
   bash tools/trigger-eval/run-set.test.sh | tail -1
   ```
2. **Neutrality**: `tools/check-neutrality.sh --denylist <untracked local file>` at `STATUS: clean`.
   No client, provider or custom module is named anywhere in the repository.
   Steps 1 and 2 (without the deny-list) also run in CI on every pull request
   (`.github/workflows/tests.yml`); a new suite under `skills/*/tests/` or `tools/*/tests/` is
   picked up there without editing the workflow.
3. **No origin**: no file names another repository or plugin as the origin of this one, and no
   wording implies a former layout ("moved from", "previous", "another plugin"). The plugin
   reads as if it was born here.
4. **The dossier follows the controls**: when a control's passing statuses change, update
   `PASSING` in `skills/prestashop-upgrade-toolbox-core/scripts/dossier.py`; when a step's gate changes,
   update its template in `skills/prestashop-upgrade-toolbox-core/references/dossier/`.

## Conventions

- **One plugin, one manifest per agent host that needs one.** `.claude-plugin/`,
  `.cursor-plugin/`, `.codex-plugin/` and `.agents/plugins/` carry the same name, version and
  description, and all point at `skills/`; `npx skills` reads `skills/` directly, and Gemini CLI
  reads a copy of it in the project's `.agents/skills/`. A version bump goes into every one of
  them.
- Skills speak in actions ("search the code", "start a subagent"), never in one host's tool
  names.
- Every control ends with one `STATUS:` line and documents its statuses in a `STATUS values:`
  block of its header; every control has a test that makes it fail.
- Read-only towards production, always. No script sends anything to a third-party service; what
  the agent itself sends to its model provider is the README's "Data and GDPR".
- **A guardrail earns its place only against a silent failure.** Before adding a check, a refusal
  or a warning, ask what happens without it:
  - a **wrong verdict with no signal** — green although nothing was measured, or the wrong thing
    was (an empty tree, a query that broke and returned 0, two hollow captures, a pattern that
    matches anything, a profile pointed at the wrong database): add the guardrail, with a test
    that makes it fire;
  - an **irreversible loss** — a reference snapshot overwritten, production modified: add it;
  - an error that **fails loudly** (a traceback, a refusal with its reason, a missing file), or
    that only **deliberate cheating** would cause: do not. The agent reads the message and fixes
    it; the guardrail would only be code, tests and wording to maintain.
  No compatibility code for an older layout of the plugin or of a dossier: there are no users of
  an older layout to protect.
- **Removing a control or a metric can open the same silent hole.** Before deleting one, search
  every use — gates, runbook, procedures in the references, other skills — not only the gates: a
  check a procedure relies on and that disappears leaves that procedure green and blind. A
  duplicated metric that makes each declaration self-sufficient is a duplicated line, not a
  duplicated measure: keep it.
- **Light by default, heavier only on a stated trigger.** Every skill describes first the path a
  single shop, single market, little custom code needs. A heavier step (a card per native module,
  several independent reviewers, forcing every go/no-go criterion to fail) runs only when the
  trigger it names is true — multistore, several markets, heavy custom code — and the dossier
  records which trigger fired. Light by default never removes a step the migration plan requires:
  the staging carry-over, the checks on the new production and the J+1 check always run.
- **Which language for a script the skills run: Python.** Python 3.9 or later (the one macOS
  ships) with its standard library only, no `pip install`, so a script runs as is on the
  operator's machine or a remote one. External commands (database client through `--sql-cmd`,
  `curl`, `docker`) are called with `subprocess`, never through a shell string.
  - No shell script in `skills/`: bash is not portable enough — macOS still ships bash 3.2 and BSD
    `sed`, `grep` and `date` differ from GNU ones.
  - **PHP** only when PHP's own engine is needed, as `php-methods.php` uses its tokenizer.
  - Tests are `unittest` suites in the skill's `tests/`, run with `python3 -I`.
