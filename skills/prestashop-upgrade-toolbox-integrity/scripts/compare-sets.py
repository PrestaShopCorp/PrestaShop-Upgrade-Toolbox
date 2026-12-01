#!/usr/bin/env python3
"""Compare two set captures and return a VERDICT — the schema comparison a hash cannot give you.

Asymmetry is deliberate, and it is the whole point:
  * MISSING (present in the reference, absent from the candidate) is a DEFECT. A vanilla table
    or column the target does not have means the upgrade chain did not finish, or a step
    dropped it. That fails the run.
  * EXTRA (present in the candidate only) is expected on a real shop: its modules created
    tables, and someone added custom ones years ago. Reported, never fatal.
Collapsing both into one boolean is what made the schema control unusable against a fresh
install: seven permanent reds and nothing to read.

--restrict-to-common <set> is what kills the remaining noise. Give it the name of the coarse set
(normally `tables`): every OTHER set is then filtered down to the entries whose owner appears in
BOTH sides' coarse set, so a module's own tables stop dragging their columns and indexes into
the report — while the coarse set itself is still compared in full. The owner is the part of an
entry before its first '.' or ':' (table.column:type, table.index:..., table:engine).

Usage: compare-sets.py <reference-dir> <candidate-dir> [--restrict-to-common <set>] [--quiet]

🔴 n = 0 IS A COVERAGE FAILURE, here as everywhere else in this ecosystem. A set that compared
zero entries must never report MISSING=0. This was a real defect, found on the first run against
two real databases: the two shops had different table prefixes, so the coarse `tables` sets had
NO intersection, --restrict-to-common filtered every other set down to nothing, and five sets out
of six announced MISSING=0 having compared 3013, 918, 334, 317 and 317 entries respectively —
that is, none. Only the coarse set's own failure kept the run red. Two guards now:
  * an EMPTY INTERSECTION on the restriction set aborts, and names the likely cause;
  * any set whose comparison covered 0 entries aborts.
The prefix itself is normalised at capture time (see metrics/schema-sets.tsv), so this guard is
the belt to that braces: it fires when the stripping did not happen.

STATUS values:
  bad-args   — a directory is missing or holds no set
  set-lists-differ — the two captures do not declare the same sets (listed)
  empty-set  — a set is empty on either side
  no-coverage — a set compared zero entries: nothing was verified for it
  missing    — at least one entry is present in the reference and absent from the candidate
  covered    — nothing missing (extras, if any, are listed)
"""
import os
import re
import sys

OWNER = re.compile(rb"[.:].*", re.S)


class Stop(Exception):
    def __init__(self, status, reason):
        super().__init__(status)
        self.status, self.reason = status, reason


def set_names(folder):
    return sorted(f[:-4] for f in os.listdir(folder)
                  if f.endswith(".set") and os.path.isfile(os.path.join(folder, f)))


def entries(path):
    """The set's non-empty lines, as bytes, in file order."""
    with open(path, "rb") as fh:
        return [line for line in fh.read().split(b"\n") if line]


def owner(entry):
    return OWNER.sub(b"", entry)


def show(raw):
    return raw.decode("utf-8", "replace")


def main(argv):
    quiet, restrict, dirs, i = False, "", [], 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--quiet":
            quiet = True
        elif arg == "--restrict-to-common":
            restrict = argv[i + 1] if i + 1 < len(argv) else ""
            i += 1
        elif len(dirs) < 2:
            dirs.append(arg)
        else:
            raise Stop("bad-args", "unexpected argument %s" % arg)
        i += 1
    if len(dirs) != 2:
        raise Stop("bad-args", "usage: compare-sets.py <reference-dir> <candidate-dir>")
    for folder in dirs:
        if not os.path.isdir(folder):
            raise Stop("bad-args", "%s is not a directory" % folder)
    ref, cand = dirs
    ref_names, cand_names = set_names(ref), set_names(cand)
    print("REFERENCE=%s SETS=%d" % (ref, len(ref_names)))
    print("CANDIDATE=%s SETS=%d" % (cand, len(cand_names)))
    if not ref_names or not cand_names:
        raise Stop("bad-args", "a capture holds no set — nothing could be compared")
    only_ref = [n for n in ref_names if n not in cand_names]
    only_cand = [n for n in cand_names if n not in ref_names]
    if only_ref or only_cand:
        for name in only_ref:
            print("  only in reference: %s" % name)
        for name in only_cand:
            print("  only in candidate: %s" % name)
        raise Stop("set-lists-differ", "re-capture both sides with the current declaration")

    owners = None
    if restrict:
        paths = [os.path.join(d, restrict + ".set") for d in dirs]
        if not all(os.path.isfile(p) and os.access(p, os.R_OK) for p in paths):
            raise Stop("bad-args", "--restrict-to-common %s: no such set on both sides" % restrict)
        common = set(entries(paths[0])) & set(entries(paths[1]))
        owners = {owner(e) for e in common} - {b""}
        print("RESTRICT_TO_COMMON=%s OWNERS=%d" % (restrict, len(owners)))
        if not owners:
            for label, path in (("reference", paths[0]), ("candidate", paths[1])):
                print("  %s sample: %s " % (label, " ".join(show(e) for e in entries(path)[:3])))
            raise Stop("no-coverage", "the '%s' sets have NO entry in common, so every other set "
                       "would be filtered down to nothing — the usual cause is a table prefix left "
                       "in the names: capture with the right --prefix so it is stripped, then "
                       "re-run" % restrict)

    total_missing = total_extra = 0
    for name in ref_names:
        ref_entries = entries(os.path.join(ref, name + ".set"))
        cand_entries = entries(os.path.join(cand, name + ".set"))
        rn, cn = len(ref_entries), len(cand_entries)
        if not rn or not cn:
            print("  EMPTY %-16s reference=%d candidate=%d" % (name, rn, cn))
            raise Stop("empty-set", "a set is empty — two empty sets would compare as identical")
        r, c = set(ref_entries), set(cand_entries)
        if owners is not None and name != restrict:
            r = {e for e in r if owner(e) in owners}
            c = {e for e in c if owner(e) in owners}
        missing, extra = sorted(r - c), sorted(c - r)
        total_missing += len(missing)
        total_extra += len(extra)
        print("SET=%-14s COMPARED=%d/%d MISSING=%d EXTRA=%d"
              % (name, len(r), rn, len(missing), len(extra)))
        # 🔴 Zero entries compared is not "nothing missing", it is "nothing checked".
        if not r:
            raise Stop("no-coverage", "set '%s' compared 0 of its %d entries — the restriction "
                       "filtered them all out, so MISSING=0 means nothing was verified" % (name, rn))
        for entry in missing[:30]:
            print("    MISSING: %s" % show(entry))
        if len(missing) > 30:
            print("    … and %d more missing" % (len(missing) - 30))
        if extra and not quiet:
            for entry in extra[:10]:
                print("    extra:   %s" % show(entry))
            if len(extra) > 10:
                print("    … and %d more extra" % (len(extra) - 10))

    print("TOTAL_MISSING=%d TOTAL_EXTRA=%d" % (total_missing, total_extra))
    if total_missing:
        raise Stop("missing", "%d entry/entries the reference has and the candidate does not — "
                   "an upgrade hop did not finish, or a step dropped them" % total_missing)
    return "covered", ("nothing missing; %d extra entry/entries, expected on a shop that has "
                       "modules and custom tables" % total_extra)


if __name__ == "__main__":
    try:
        status, reason = main(sys.argv[1:])
    except Stop as stop:
        print("STATUS: %s (%s)" % (stop.status, stop.reason))
        sys.exit(1)
    print("STATUS: %s (%s)" % (status, reason))
    sys.exit(0)
