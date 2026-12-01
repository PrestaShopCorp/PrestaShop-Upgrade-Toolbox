#!/usr/bin/env bash
# Replay one trigger-evaluation set, and refuse to report a score the run did not earn.
#
# 🔴 THE FAILURE MODE THIS SCRIPT EXISTS FOR. The upstream harness sends the child CLI's stderr to
# /dev/null. When that child cannot run at all — expired OAuth session, no CLI on PATH, a sandbox
# with no network — every case scores zero triggers, and the harness prints a summary that looks
# like a measurement:
#
#     Results: 2/4 passed        ← negatives "passed" because nothing ever triggered
#
# That summary is not a low score, it is an absent one, and it is flattering: a dead harness scores
# 100% specificity and 0% recall. Read naively it says "the description never fires and never
# over-fires", and the repair it invites is to rewrite a description that was never tested. This
# happened once already (recorded as "recall 0%"), and the run that believed it crashed while
# trying to improve a description on the strength of that number. README.md warns about it in
# prose; prose only protects a reader. This protects an unattended run.
#
# So: prove the child CLI answers BEFORE spending a set, and split the score into recall and
# specificity afterwards, because the conflated "passed" count is what hides the failure.
#
# Usage: run-set.sh <set.json> <skill-dir> [-- <extra run_eval.py args>]
# Env:   SKILL_CREATOR=<path to the skill-creator skill dir>   (else: looked up in the marketplace)
#
# STATUS values:
#   no-harness        — skill-creator/scripts/run_eval.py not found (nothing spent)
#   no-cli            — the `claude` CLI is not on PATH (nothing spent)
#   preflight-failed  — 🔴 the child CLI cannot run: the set was NOT spent
#   harness-error     — run_eval.py exited non-zero, which is not a score
#   no-positives      — the set has no should_trigger:true case, so recall cannot be measured
#   no-measure        — 🔴 it ran, and no positive case triggered once: nothing was observed
#   measured          — recall and specificity are real numbers
#
# Exit: 0 measured · 2 preflight failed (nothing spent) · 3 ran but measured nothing · 1 usage/setup
set -u

SET=${1:-}; SKILL=${2:-}; shift 2 2>/dev/null || true
[ "${1:-}" = "--" ] && shift
if [ -z "$SET" ] || [ -z "$SKILL" ]; then
  echo "usage: run-set.sh <set.json> <skill-dir> [-- <extra run_eval.py args>]" >&2; exit 1
fi
[ -f "$SET" ]            || { echo "no such set: $SET" >&2; exit 1; }
[ -f "$SKILL/SKILL.md" ] || { echo "no SKILL.md under: $SKILL" >&2; exit 1; }

# ---- locate the upstream harness -------------------------------------------------------------
# It is `skill-creator/scripts/run_eval.py`, and NOT `claude plugin eval`: that subcommand reads a
# different schema (evals/**/case.yaml, or prompt.md + graders/*.md) and will not consume these
# flat {query, should_trigger} arrays. Naming the exact entry point is the point of this block.
SC=${SKILL_CREATOR:-}
if [ -z "$SC" ]; then
  for c in "$HOME"/.claude/plugins/marketplaces/*/plugins/skill-creator/skills/skill-creator; do
    [ -f "$c/scripts/run_eval.py" ] && SC=$c && break
  done
fi
if [ -z "$SC" ] || [ ! -f "$SC/scripts/run_eval.py" ]; then
  echo "STATUS: no-harness (skill-creator/scripts/run_eval.py not found)"
  echo "  install the skill-creator plugin, or point SKILL_CREATOR at its skill directory."
  exit 1
fi

# ---- preflight: does the child CLI actually answer? -------------------------------------------
# One cheap round trip. Without it, a dead session costs a full set (26 cases x 3 runs) and returns
# a number that is worse than no number.
command -v claude >/dev/null 2>&1 || { echo "STATUS: no-cli (claude not on PATH)"; exit 2; }
PRE=$(env -u CLAUDECODE claude -p 'reply with the single word READY' --output-format json 2>/dev/null)
PRE_ERR=$(printf '%s' "$PRE" | python3 -c 'import json,sys
try: d=json.load(sys.stdin)
except Exception: print("unparsable response"); raise SystemExit
print(str(d.get("result"))[:200] if d.get("is_error") else "")' 2>/dev/null)
if [ -z "$PRE" ] || [ -n "$PRE_ERR" ]; then
  echo "STATUS: preflight-failed (the child CLI cannot run — the set was NOT spent)"
  echo "  reported: ${PRE_ERR:-no response at all}"
  echo "  a run in this state scores every case zero and prints a summary that reads like a result."
  echo "  fix the session (typically: log the CLI back in), then re-run."
  exit 2
fi

# ---- run --------------------------------------------------------------------------------------
# A template with X's: BSD mktemp accepts `-t name`, GNU mktemp refuses a template without them.
OUT=$(mktemp "${TMPDIR:-/tmp}/trigger-eval.XXXXXX"); trap 'rm -f "$OUT"' EXIT
echo "harness:  $SC/scripts/run_eval.py"
echo "set:      $SET"
echo "skill:    $SKILL"
PYTHONPATH="$SC" python3 "$SC/scripts/run_eval.py" \
  --eval-set "$SET" --skill-path "$SKILL" "$@" >"$OUT" || {
    echo "STATUS: harness-error (run_eval.py exited non-zero)"; exit 1; }

# ---- verdict ----------------------------------------------------------------------------------
python3 - "$OUT" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
res = d["results"]
pos = [r for r in res if r["should_trigger"]]
neg = [r for r in res if not r["should_trigger"]]
print()
print("description under test: %d chars" % len(d["description"]))
if not pos:
    print("STATUS: no-positives (a set with no should_trigger:true case cannot measure recall)")
    raise SystemExit(3)
best = max(r["trigger_rate"] for r in pos)
if best == 0:
    print("  positives: %d, every one at rate 0" % len(pos))
    print("STATUS: no-measure (NOT a score of zero — the harness observed nothing)")
    print("  no positive case triggered even once. A dead child CLI is indistinguishable from a")
    print("  description that never fires, EXCEPT that it also scores every negative as a pass.")
    print("  do not rewrite the description on this run. re-run once the harness is proven live.")
    raise SystemExit(3)
recall = sum(1 for r in pos if r["pass"]) / len(pos)
spec   = sum(1 for r in neg if r["pass"]) / len(neg) if neg else float("nan")
print("  recall      %5.1f%%  (%d positives — does it fire when it should)" % (recall*100, len(pos)))
print("  specificity %5.1f%%  (%d negatives — does it stay quiet for its siblings)" % (spec*100, len(neg)))
for r in res:
    if not r["pass"]:
        print("  MISS  expected=%-5s rate=%.2f  %s" % (r["should_trigger"], r["trigger_rate"], r["query"][:88]))
print("STATUS: measured")
PY
