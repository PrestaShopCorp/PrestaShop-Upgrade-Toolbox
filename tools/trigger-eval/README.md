# Trigger evaluation sets

One file per skill measured: `[{"query": …, "should_trigger": true|false}, …]`. Four skills have a
set — audit, data, theme and integrity, the four whose descriptions share the most vocabulary.
Core, modules and module-rewrite have none yet.

## What reads this format

`skill-creator/skills/skill-creator/scripts/run_eval.py`, and **not** `claude plugin eval` — that
subcommand reads a different schema entirely (`<eval dir>/**/case.yaml`, or `prompt.md` +
`graders/*.md`). Pointing it at these files gets you nothing useful.

Run a set through the wrapper, never the harness directly:

```
./run-set.sh prestashop-upgrade-toolbox-audit.json ../../skills/prestashop-upgrade-toolbox-audit
```

`run-set.sh` proves the child CLI answers before spending anything, then splits the score into
recall and specificity. `run-set.test.sh` covers it with 13 stubbed cases — no session, no spend.

**Why each set carries the other skills' positives as negatives.** The seven skills split one
subject, and the four measured here trigger on neighbouring vocabulary — "migrate", "audit",
"verify". A per-skill set of positives alone would score well while the four fight over every
real request. The collision is the thing worth measuring, so each file asserts that a query
belonging to a sibling skill does **not** trigger this one.

## Before reading any score

🔴 **Check that the harness observed anything at all.** A run in which *every* case scores zero —
negatives included — has measured nothing: it means no skill was ever loaded, not that recall is
zero. A dead harness scores 100% specificity and 0% recall, which reads like a description that is
precise but too narrow, and invites exactly the wrong repair.

`run-set.sh` enforces this: it exits `no-measure` (3) rather than print a rate no positive case
earned. An unattended run reads the exit code, not this paragraph.

The harness also discards the child CLI's stderr: a child that cannot authenticate looks like a
child that triggered nothing. `run-set.test.sh` replays that case as a fixture.

## What the harness does to your working copy

For each query it writes a throwaway `<skill>-skill-<uuid>.md` into the **project's**
`.claude/commands/`, so the description appears in the model's available-skills list, then removes
it. The file holds the description only — the skill body is never involved, which is what makes
this a test of the description and nothing else. `.claude/commands/` is not git-ignored here: if a
run is killed mid-flight, check `git status` for a stray `*-skill-*.md`.

## State

The skills' trigger behaviour is **not measured yet**: no run has produced a score with a positive
case at full rate. A set is 25 to 31 cases, run 3 times each per skill.
