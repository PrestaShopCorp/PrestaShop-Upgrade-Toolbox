#!/usr/bin/env python3
"""Compare two captures produced by capture-metrics.py, and return a VERDICT.

Why this is a separate script: a control that captures without comparing is not a control. It
is easy to build a capture tool, look at its output, and believe the comparison happened.

Three refusals, each of which used to be a silent pass:
  🔴 DIFFERENT METRIC SETS — comparing unequal sets is not a comparison. When a metric is added
     to the declaration, older captures no longer contain it: the honest answer is to fail and
     demand a re-capture, not to compare the intersection and report success.
  🔴 AN EMPTY VALUE on either side — two hollow captures compare as equivalent.
  🔴 A METRIC PRESENT ON ONE SIDE ONLY — iterating over the reference alone silently ignores an
     orphan metric on the other side.

What a green result does and does not mean: it proves the two captures agree on the DECLARED
metrics. It says nothing about what is not declared. Keep the declaration honest — cross your
metric sets against the KINDS of damage possible (rows, schema, files, configuration, routes,
permissions) and treat every empty cell as a hole. See prestashop-upgrade-toolbox-core,
references/control-self-audit.md.

Two more refusals, for captures that agree because they measured nothing:
  🔴 THE SAME FILE twice, or two captures whose `# side` header contradicts --sides (a reference
     taken on the target, a profile copied without being repointed).
  🔴 A HOLLOW CAPTURE — every value 0, NULL or the MD5 of nothing: what an empty or wrong database
     returns. Two of them are identical, and identical is not equivalent.

Usage: compare-captures.py <reference.tsv> <candidate.tsv> [--sides <ref side>:<cand side>]
                           [--quiet]

  --sides   the sides the two captures must have been taken on, read from their `# side` header —
            `source:target` for a reconciliation. Without it, the headers are not checked.

STATUS values:
  bad-args           — a file is missing or unreadable, the same file is given twice, or a
                       capture's side contradicts --sides
  no-metrics         — a capture holds no metric
  hollow             — every value of a capture is 0, NULL or the hash of nothing
  metric-sets-differ — the two captures do not declare the same metrics (listed)
  empty-value        — a metric is empty on one side (listed)
  differences        — same metric set, at least one value differs (listed)
  equivalent         — same metric set, every value equal
"""
import collections
import os
import sys


class Stop(Exception):
    def __init__(self, status, reason):
        super().__init__(status)
        self.status, self.reason = status, reason


EMPTY_VALUES = {"0", "NULL", "d41d8cd98f00b204e9800998ecf8427e"}


def read_capture(path, header=None):
    """Metric names in file order (duplicates kept) and the FIRST value of each name; `header`,
    when given, receives the `# key<TAB>value` lines."""
    names, values = [], {}
    with open(path, "rb") as fh:
        for raw in fh.read().split(b"\n"):
            line = raw.decode("utf-8", "replace")
            if line.startswith("#"):
                if header is not None and "\t" in line:
                    key, _, value = line[1:].strip().partition("\t")
                    header[key.strip()] = value.strip()
                continue
            name, _, value = line.partition("\t")
            if not name:
                continue
            names.append(name)
            values.setdefault(name, value)
    return names, values


def main(argv):
    quiet, files, sides, i = False, [], None, 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--quiet":
            quiet = True
        elif arg == "--sides":
            sides = (argv[i + 1] if i + 1 < len(argv) else "").split(":")
            if len(sides) != 2 or not all(s in ("source", "target") for s in sides):
                raise Stop("bad-args", "--sides takes <source|target>:<source|target>")
            i += 1
        elif len(files) < 2:
            files.append(arg)
        else:
            raise Stop("bad-args", "unexpected argument %s" % arg)
        i += 1
    if len(files) != 2:
        raise Stop("bad-args", "usage: compare-captures.py <reference.tsv> <candidate.tsv>")
    for path in files:
        if not os.path.isfile(path) or not os.access(path, os.R_OK):
            raise Stop("bad-args", "%s is not readable" % path)
    ref, cand = files
    if os.path.realpath(ref) == os.path.realpath(cand):
        raise Stop("bad-args", "the same capture is given twice — it can only agree with itself")
    ref_head, cand_head = {}, {}
    ref_names, ref_values = read_capture(ref, ref_head)
    cand_names, cand_values = read_capture(cand, cand_head)
    if sides:
        for path, head, want in ((ref, ref_head, sides[0]), (cand, cand_head, sides[1])):
            if head.get("side") != want:
                raise Stop("bad-args", "%s was captured on side %s, --sides wants %s — a profile "
                           "pointed at the wrong database" % (path, head.get("side", "(none)"), want))
    print("REFERENCE=%s METRICS=%d" % (ref, len(ref_names)))
    print("CANDIDATE=%s METRICS=%d" % (cand, len(cand_names)))

    # n = 0 is a coverage failure, not a pass.
    if not ref_names or not cand_names:
        raise Stop("no-metrics", "a capture holds no metric — nothing could be compared")

    for path, values in ((ref, ref_values), (cand, cand_values)):
        if values and all(v in EMPTY_VALUES for v in values.values()):
            raise Stop("hollow", "every value of %s is 0, NULL or the hash of nothing — an empty or "
                       "wrong database; two of them agree, which proves nothing" % path)

    only_ref = sorted((collections.Counter(ref_names) - collections.Counter(cand_names)).elements())
    only_cand = sorted((collections.Counter(cand_names) - collections.Counter(ref_names)).elements())
    if only_ref or only_cand:
        for name in only_ref:
            print("  only in reference: %s" % name)
        for name in only_cand:
            print("  only in candidate: %s" % name)
        raise Stop("metric-sets-differ", "re-capture both sides with the current declaration — "
                   "comparing unequal sets is not a comparison")

    same = diff = 0
    for name in sorted(ref_names):
        a, b = ref_values.get(name, ""), cand_values.get(name, "")
        if not a or not b:
            print("  EMPTY %-28s reference=%s candidate=%s" % (name, a or "<empty>", b or "<empty>"))
            raise Stop("empty-value", "a metric is empty — two hollow captures would compare as "
                       "equivalent")
        if a == b:
            same += 1
            if not quiet:
                print("  ok   %-28s %s" % (name, a[:60]))
        else:
            diff += 1
            print("  DIFF %-28s" % name)
            print("        reference: %s" % a[:100])
            print("        candidate: %s" % b[:100])

    print("COMPARED=%d EQUAL=%d DIFFERENT=%d" % (same + diff, same, diff))
    if diff:
        raise Stop("differences", "%d metric(s) differ — decide for each one whether it is "
                   "expected before going any further" % diff)
    return "equivalent"


if __name__ == "__main__":
    try:
        status = main(sys.argv[1:])
    except Stop as stop:
        print("STATUS: %s (%s)" % (stop.status, stop.reason))
        sys.exit(1)
    print("STATUS: %s" % status)
    sys.exit(0)
