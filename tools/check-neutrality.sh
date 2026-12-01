#!/usr/bin/env bash
# Neutrality gate — refuse any trace of the shop a skill was written from.
#
# Why this exists: this whole ecosystem was distilled from ONE real migration. The
# first draft carried the client's name, its custom and third-party module names,
# its providers, its volumetry (customer counts, indexed-URL counts, byte sizes of
# a CMS page) and even real product and menu titles. A skill written that way is
# not reusable and not presentable — the method drowns in the anecdote. The rule is
# in prestashop-upgrade-toolbox-core: state the MECHANISM and the CHECK; the anecdote
# belongs to the client's own dossier.
#
# A control that cannot fail is not a control (references/control-self-audit.md),
# so this one is binary and narrow: every pattern below is precise enough to be
# trusted, and there is no "warn" tier that would let a hit through.
#
# Two pattern sources, deliberately separated:
#   1. STRUCTURAL patterns, shipped here — they name no one, so they are safe to
#      commit in a public repo: shop volumetry (thousand-separated numbers), a
#      shop-specific table prefix, absolute paths from a developer's machine.
#   2. An optional LOCAL deny-list of identifying tokens (client name, custom
#      module names, providers). It is NOT tracked: committing a file that names a
#      client and its payment/ERP providers would be worse than the prose this
#      gate removes. Keep it out of git and pass it with --denylist.
#
# 🔴 The extension list below includes .tsv, and that was not always true. The metric
# declarations are the likeliest place for a shop's fingerprints to land — config.tsv says in so
# many words "EXTEND THIS FILE per shop", so a table prefix or a module table name goes there
# first — and they sat OUTSIDE the gate. The default scan is the whole plugin, not just skills/,
# for the same reason: the README carries prose too. And .html, because a hand-made page
# describing the project is prose too — the first draft of one carried the origin shop's order
# count, which is precisely the kind of volumetry this gate exists to refuse.
#
# 🔴 An HTML file is scanned with its <svg> AND <style> blocks BLANKED OUT, because the gate is
# about PROSE. Adding .html to the list produced 94 hits on the first run, every one of them a
# coordinate pair inside path data — "94 214" reads as thousand-separated volumetry to the pattern
# below — plus a handful from CSS shorthand, where "flex: 1 1 260px" reads as "1 260". That is the
# "cries wolf" failure this very header warns about, and a gate that fires 94 times on correct
# content gets switched off. The blanking keeps line numbers intact (blanked lines become empty
# rather than disappearing), so a real hit is still reported at its true line.
#
# <script> is deliberately NOT blanked: on these pages the data block carries the prose that
# describes every file, which is exactly the content this gate must read.
#
# Usage: check-neutrality.sh [path…] [--denylist <file>]
#   path        files or directories to scan (default: the whole plugin, this tool's parent)
#   --denylist  file of extra regexes, one per line, '#' comments and blanks ignored
#
# STATUS values:
#   bad-args   — a given path or deny-list file does not exist
#   hits       — at least one trace found (listed as file:line:match)
#   clean      — nothing found
set -uo pipefail

SELF="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")"
DENYLIST=""
PATHS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --denylist) DENYLIST="${2:-}"; shift 2 ;;
    *) PATHS+=("$1"); shift ;;
  esac
done
if [ "${#PATHS[@]}" -eq 0 ]; then
  PATHS=("$(dirname "$SELF")/..")
fi
for p in "${PATHS[@]}"; do
  if [ ! -e "$p" ]; then echo "STATUS: bad-args ($p does not exist)"; exit 1; fi
done
if [ -n "$DENYLIST" ] && [ ! -f "$DENYLIST" ]; then
  echo "STATUS: bad-args (deny-list $DENYLIST does not exist)"; exit 1
fi

# --- Structural patterns (identify no one) ---
# Shop volumetry is the give-away: a count large enough to be written with a thousand separator
# is a fact about one shop, never about the method.
#
# Separator: a space or a non-breaking space, NOT a comma. A comma is indistinguishable from an
# HTTP code list ("301,302"), a SQL column list or a version enumeration — and a control that
# cries wolf on correct content gets itself switched off, which costs as much as a miss. The
# space form is what French and English prose actually uses for volumetry.
#
# Note the literal non-breaking space in the class below: `\xNN` is NOT an escape in ERE, so
# writing one would have put the characters x, c, 2, a and 0 in the separator class — and `0` as
# a separator made "134217728" look like volumetry. (Found by running this gate on clean files.)
PATTERNS=(
  '[0-9]{1,3}[  ][0-9]{3}([  ][0-9]{3})*'
  'ps[0-9]+_'                 # a shop's own table prefix; skills use <prefix>_
  '/Users/[A-Za-z0-9._-]+'    # absolute path from a developer machine
  '/Applications/[A-Za-z0-9._-]+'  # ditto
)

canonical() { printf '%s/%s\n' "$(cd "$(dirname "$1")" && pwd)" "$(basename "$1")"; }
DENY_CANON=""
[ -n "$DENYLIST" ] && DENY_CANON="$(canonical "$DENYLIST")"

FILES=()
while IFS= read -r f; do
  # Compare canonical paths: the scan is normally given a RELATIVE path while $SELF is absolute,
  # so a raw string comparison let this file scan itself and report its own patterns as hits.
  c="$(canonical "$f")"
  [ "$c" = "$SELF" ] && continue
  [ -n "$DENY_CANON" ] && [ "$c" = "$DENY_CANON" ] && continue
  FILES+=("$f")
done < <(find "${PATHS[@]}" -type f \( -name '*.md' -o -name '*.sh' -o -name '*.json' \
             -o -name '*.sql' -o -name '*.py' -o -name '*.tsv' -o -name '*.yml' \
             -o -name '*.yaml' -o -name '*.html' -o -name '*.php' \) ! -path '*/__pycache__/*' | sort)

echo "SCANNED_FILES=${#FILES[@]}"
if [ "${#FILES[@]}" -eq 0 ]; then
  # n = 0 is a coverage failure, not a pass: a gate that scanned nothing is green
  # for the wrong reason.
  echo "STATUS: bad-args (no scannable file under the given paths)"; exit 1
fi

if [ -n "$DENYLIST" ]; then
  while IFS= read -r line; do
    line="${line%%#*}"; line="$(printf '%s' "$line" | sed 's/[[:space:]]*$//')"
    [ -z "$line" ] && continue
    PATTERNS+=("$line")
  done < "$DENYLIST"
fi
echo "PATTERNS=${#PATTERNS[@]}"

# Prose only: an HTML file's <svg> blocks are replaced by blank lines, so coordinate pairs are
# not mistaken for volumetry while every remaining line keeps its number.
scannable() {
  case "$1" in
    *.html) awk '
        /<svg/   { s=1 } s { print ""; if (/<\/svg>/)   s=0; next }
        /<style/ { c=1 } c { print ""; if (/<\/style>/) c=0; next }
        { print }' "$1" ;;
    *)      cat "$1" ;;
  esac
}

HITS=0
for pat in "${PATTERNS[@]}"; do
  for f in "${FILES[@]}"; do
    # grep -o so the report shows WHAT matched, not a whole paragraph.
    OUT="$(scannable "$f" | grep -oniE "$pat" 2>/dev/null || true)"
    if [ -n "$OUT" ]; then
      n=$(printf '%s\n' "$OUT" | wc -l | tr -d ' ')
      HITS=$((HITS + n))
      printf '%s\n' "$OUT" | sed "s|^|  $f:|"
    fi
  done
done

echo "HITS=$HITS"
if [ "$HITS" -ne 0 ]; then
  echo "STATUS: hits ($HITS trace(s) of the origin shop — state the mechanism, not the anecdote)"
  exit 1
fi
echo "STATUS: clean"
