#!/usr/bin/env bash
# Stubbed tests for run-set.sh — no CLI session, no network, no API spend.
#
# Both the child CLI and the upstream harness are fakes, which is the only way to force the case
# this wrapper exists for: a harness that runs to completion and reports "2/4 passed" having
# measured nothing at all. That number was produced for real on 2026-09-09 by an expired OAuth
# session, and it is the shape of result that gets acted on — it looks like a low score, not like
# an outage. The two assertions that matter here are `preflight-failed` (and that the set was NOT
# spent) and `no-measure`.
#
# Usage: run-set.test.sh    (exit 0 = every case behaved as expected)
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RUN="$HERE/run-set.sh"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT

# Fake child CLI. FAKE_CLAUDE=dead reproduces the expired session verbatim: exit 1, and a `result`
# event whose is_error is true — with stderr empty, which is why the real harness cannot see it.
mkdir -p "$TMP/bin"
cat > "$TMP/bin/claude" << 'CLI'
#!/usr/bin/env bash
if [ "${FAKE_CLAUDE:-live}" = "dead" ]; then
  printf '{"type":"result","subtype":"success","is_error":true,"result":"Failed to authenticate: OAuth session expired and could not be refreshed"}\n'
  exit 1
fi
printf '{"type":"result","subtype":"success","is_error":false,"result":"READY"}\n'
CLI
chmod +x "$TMP/bin/claude"

# Fake harness: echoes the fixture at $FAKE_RESULT, and drops a marker so a case can prove the
# harness was never reached.
mkdir -p "$TMP/sc/scripts"
cat > "$TMP/sc/scripts/run_eval.py" << 'PY'
import os, sys, shutil
open(os.environ["HARNESS_MARKER"], "w").write("reached")
if os.environ.get("FAKE_HARNESS_RC", "0") != "0":
    sys.exit(int(os.environ["FAKE_HARNESS_RC"]))
shutil.copyfileobj(open(os.environ["FAKE_RESULT"]), sys.stdout)
PY

mkdir -p "$TMP/skill"
printf -- '---\nname: fake-skill\ndescription: >\n  a description under test\n---\n\n# fake\n' > "$TMP/skill/SKILL.md"
printf '[{"query":"q","should_trigger":true}]\n' > "$TMP/set.json"

fixture() {  # name, then python building `results`
  python3 - "$TMP/$1.json" << PY
import json, sys
$2
json.dump({"skill_name":"fake","description":"d"*400,"results":results,
           "summary":{"total":len(results),
                      "passed":sum(1 for r in results if r["pass"]),
                      "failed":sum(1 for r in results if not r["pass"])}},
          open(sys.argv[1],"w"))
PY
}
# The real dead run: positives at rate 0 (FAIL), negatives at rate 0 (counted as PASS).
fixture dead 'results=[{"query":"p%d"%i,"should_trigger":True,"trigger_rate":0.0,"runs":3,"triggers":0,"pass":False} for i in range(2)] + [{"query":"n%d"%i,"should_trigger":False,"trigger_rate":0.0,"runs":3,"triggers":0,"pass":True} for i in range(2)]'
fixture live 'results=[{"query":"p%d"%i,"should_trigger":True,"trigger_rate":1.0,"runs":3,"triggers":3,"pass":True} for i in range(3)] + [{"query":"n0","should_trigger":False,"trigger_rate":0.0,"runs":3,"triggers":0,"pass":True}]'
fixture nopos 'results=[{"query":"n%d"%i,"should_trigger":False,"trigger_rate":0.0,"runs":3,"triggers":0,"pass":True} for i in range(3)]'

export FAKE_RESULT="$TMP/dead.json"
export HARNESS_MARKER="$TMP/marker"

PASS=0; FAIL=0
expect() {  # name, wanted STATUS token (or '-' for none), wanted rc, then the command
  local name="$1" want="$2" want_rc="$3"; shift 3
  local out rc status
  rm -f "$HARNESS_MARKER"
  out="$("$@" 2>&1)"; rc=$?
  status="$(grep -oE '^STATUS: [a-z0-9-]+' <<< "$out" | tail -1 | cut -d' ' -f2)"
  [ "$want" = "-" ] && status="-" && status="${status:--}"
  if [ "$status" = "$want" ] && [ "$rc" -eq "$want_rc" ]; then
    PASS=$((PASS+1)); echo "  ok    $name"
  else
    FAIL=$((FAIL+1))
    echo "  FAIL  $name — wanted STATUS=$want rc=$want_rc, got STATUS=${status:-none} rc=$rc"
    sed 's/^/          /' <<< "$out"
  fi
}
assert() { # name, condition-description, then a command that must succeed
  local name="$1"; shift
  if "$@"; then PASS=$((PASS+1)); echo "  ok    $name"
  else FAIL=$((FAIL+1)); echo "  FAIL  $name"; fi
}

with() { env PATH="$TMP/bin:$PATH" SKILL_CREATOR="$TMP/sc" "$@"; }

echo "-- usage and setup"
expect "missing arguments"        - 1 env PATH="$TMP/bin:$PATH" "$RUN"
expect "no such set"              - 1 with "$RUN" "$TMP/nope.json" "$TMP/skill"
expect "directory without a SKILL.md" - 1 with "$RUN" "$TMP/set.json" "$TMP"
expect "harness not installed"    no-harness 1 \
  env PATH="$TMP/bin:$PATH" SKILL_CREATOR="$TMP/void" "$RUN" "$TMP/set.json" "$TMP/skill"

echo "-- preflight"
# A PATH with python3 but no claude. `command -v claude` must catch it before anything is spent.
mkdir -p "$TMP/nobin"
for t in python3 bash env grep sed cut mktemp rm; do ln -sf "$(command -v $t)" "$TMP/nobin/$t"; done
expect "no CLI on PATH"           no-cli 2 \
  env PATH="$TMP/nobin" SKILL_CREATOR="$TMP/sc" "$RUN" "$TMP/set.json" "$TMP/skill"
expect "expired session aborts"   preflight-failed 2 \
  env PATH="$TMP/bin:$PATH" SKILL_CREATOR="$TMP/sc" FAKE_CLAUDE=dead "$RUN" "$TMP/set.json" "$TMP/skill"
assert "  ...and the set was not spent" [ ! -f "$HARNESS_MARKER" ]

echo "-- verdict"
expect "a run that measured nothing" no-measure 3 with "$RUN" "$TMP/set.json" "$TMP/skill"
assert "  ...and it did reach the harness" [ -f "$HARNESS_MARKER" ]

FAKE_RESULT="$TMP/live.json" expect "a real measurement" measured 0 with "$RUN" "$TMP/set.json" "$TMP/skill"
LIVE_OUT="$(FAKE_RESULT="$TMP/live.json" with "$RUN" "$TMP/set.json" "$TMP/skill" 2>&1)"
assert "recall and specificity are reported apart" \
  bash -c 'grep -q "recall" <<< "$1" && grep -q "specificity" <<< "$1"' _ "$LIVE_OUT"

FAKE_RESULT="$TMP/nopos.json" expect "a set with no positive case" no-positives 3 with "$RUN" "$TMP/set.json" "$TMP/skill"
FAKE_HARNESS_RC=4 expect "harness crash is not a score" harness-error 1 \
  env PATH="$TMP/bin:$PATH" SKILL_CREATOR="$TMP/sc" FAKE_HARNESS_RC=4 FAKE_RESULT="$TMP/live.json" \
  HARNESS_MARKER="$HARNESS_MARKER" "$RUN" "$TMP/set.json" "$TMP/skill"

echo "CASES=$((PASS+FAIL)) PASSED=$PASS FAILED=$FAIL"
if [ "$((PASS+FAIL))" -eq 0 ]; then echo "STATUS: no-coverage"; exit 1; fi
if [ "$FAIL" -ne 0 ]; then echo "STATUS: failed"; exit 1; fi
echo "STATUS: ok"
