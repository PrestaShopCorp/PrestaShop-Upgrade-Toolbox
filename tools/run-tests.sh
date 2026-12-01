#!/usr/bin/env bash
# Run every test suite of the project.
# Exit 0 only if everything passes.

set -euo pipefail
cd "$(dirname "$0")/.."

failed=0

echo "=== Test suites (skills and tools) ==="
for t in skills/*/tests/*.py tools/*/tests/*.py; do
  echo "--- $t ---"
  python3 -I "$t" || failed=1
done

echo ""
echo "=== Trigger-eval stub tests ==="
result="$(bash tools/trigger-eval/run-set.test.sh | tail -1)"
echo "$result"
case "$result" in *"STATUS: ok"*) ;; *) failed=1 ;; esac

echo ""
echo "=== Neutrality ==="
tools/check-neutrality.sh "$@" || failed=1

if [ "$failed" -eq 0 ]; then
  echo ""
  echo "All green."
else
  echo ""
  echo "SOME TESTS FAILED."
fi
exit $failed
