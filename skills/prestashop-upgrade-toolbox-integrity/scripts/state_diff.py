#!/usr/bin/env python3
"""Compare two state captures and refuse every change nobody decided — and check one captured set
against the list you expected.

WHY THIS EXISTS
---------------
An upgrade chain changes the shop's functional perimeter without asking anyone. The vendor's
upgrade tool uninstalls the modules it judges incompatible; a module that computes its own
compatibility range from the running version falls out of that range during a hop and goes with
them, files included; the tool sets global switches (overrides disabled, non-native modules
disabled) and keeps going; the new version ships modules of its own that arrive enabled. Every one
of those exits 0, and the reconciliation of orders, customers and products stays green, because no
row of business data moved. The first person to notice is the merchant, looking for a payment
method that is no longer there.

None of this is specific to a module. So the control is not a list of modules to watch: it is a
SET DIFFERENCE taken before and after each hop, where every entry that appeared or disappeared must
carry a written decision — kept, replaced by what and agreed by whom, or dropped. A change with no
decision stops the run. A decision that matches no change stops it too: it was written for another
run, or the entry it named has moved, and applying it silently to something else is how a stale
decision does damage.

`expect` is the other half: on the extension points that move money or customers (payment options,
carriers, the page header), the modules hooked there are compared to a list written in advance, so
a module that turned up on its own is caught even when no hop introduced it. Hook names are
version-specific: the payment list is `paymentOptions` from 1.7 on, but `displayPayment` (and
`displayPaymentEU`) on 1.6 — measured on a real 1.6 schema, where `paymentOptions|*` matches
nothing. Write the target's expected list from the SOURCE's `displayPayment` entries, one line per
module, and let every substitution be a decision rather than a surprise.

Capture with capture-sets.py, using metrics/module-state-sets.tsv (modules, per-shop activation,
hook attachments, global switches) or metrics/route-sets.tsv (URL routes). Compare ADJACENT
captures — before and after one hop. Across the whole chain a hook renamed by a version shows up as
noise; hop by hop it shows up once, at the hop that renamed it, and one decision line covers it.

Usage:
  state_diff.py compare <before-dir> <after-dir> [--decisions <file>] [--only <set>[,<set>…]]
  state_diff.py expect <capture-dir> --set <name> --expected <file> [--filter <glob>]

  <before-dir>, <after-dir>, <capture-dir>  outputs of capture-sets.py (one <name>.set each)
  --decisions  TSV, one line per change, '#' comments and blank lines ignored:
               <set> <TAB> <+|-> <TAB> <entry glob> <TAB> <decision, in words> <TAB> <signed by>
               '+' = present after only, '-' = present before only. The glob is an fnmatch
               pattern (`modulename|*` covers any version or state). Every column is required:
               a decision nobody signed is not a decision.
  --only       restrict the comparison to these sets (both captures must still hold them)
  --expected   one entry glob per line: the complete list of what may be there
  --filter     compare only the entries of the set matching this glob (e.g. `paymentOptions|*`)

STATUS values:
    bad-args          — missing argument, unreadable directory or file, malformed decision line
    set-lists-differ  — the two captures do not hold the same sets (listed)
    empty-set         — a set is empty on one side, so nothing could be compared for it
    undecided         — at least one change carries no decision (listed): the run stops here
    stale-decision    — a decision matches no change (listed)
    decided           — every change carries a decision (listed with it)
    identical         — no change at all, and no decision was given
    unexpected        — expect: an entry is present that the expected list does not name (listed)
    missing-expected  — expect: an expected entry is absent (listed)
    as-expected       — expect: the filtered set matches the expected list exactly

Exit code: 0 for decided, identical and as-expected; 1 otherwise.
"""
import fnmatch
import os
import sys

LIST_CAP = 50


class BadArgs(Exception):
    pass


def read_lines(path):
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as fh:
            return [line.rstrip("\n") for line in fh]
    except OSError as exc:
        raise BadArgs("%s is not readable (%s)" % (path, exc.strerror))


def read_capture(directory):
    if not os.path.isdir(directory):
        raise BadArgs("%s is not a directory" % directory)
    names = sorted(f[:-4] for f in os.listdir(directory) if f.endswith(".set"))
    if not names:
        raise BadArgs("%s holds no .set file — is it a capture-sets.py output?" % directory)
    return {n: {l for l in read_lines(os.path.join(directory, n + ".set")) if l.strip()}
            for n in names}


def read_decisions(path):
    decisions = []
    for number, line in enumerate(read_lines(path), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) < 5 or cols[1] not in ("+", "-") or not all(c.strip() for c in cols[:5]):
            raise BadArgs("%s:%d: expected five non-empty columns "
                          "<set> <+|-> <entry glob> <decision> <signed by>" % (path, number))
        decisions.append({"line": number, "set": cols[0], "sign": cols[1], "glob": cols[2],
                          "decision": cols[3], "who": cols[4], "used": 0})
    return decisions


def compare(before, after, decisions, only=None):
    """Return (status, report lines)."""
    out = []
    if only:
        for name in only:
            if name not in before or name not in after:
                return "bad-args", ["--only names %s, absent from one capture" % name]
        before = {k: v for k, v in before.items() if k in only}
        after = {k: v for k, v in after.items() if k in only}
    if set(before) != set(after):
        out.append("ONLY_BEFORE=%s" % ",".join(sorted(set(before) - set(after))))
        out.append("ONLY_AFTER=%s" % ",".join(sorted(set(after) - set(before))))
        return "set-lists-differ", out
    empty = [n for n in sorted(before) if not before[n] or not after[n]]
    if empty:
        out.append("EMPTY_SETS=%s" % ",".join(empty))
        return "empty-set", out

    undecided, decided = [], []
    for name in sorted(before):
        removed = sorted(before[name] - after[name])
        added = sorted(after[name] - before[name])
        out.append("SET=%s BEFORE=%d AFTER=%d REMOVED=%d ADDED=%d"
                   % (name, len(before[name]), len(after[name]), len(removed), len(added)))
        for sign, entries in (("-", removed), ("+", added)):
            for entry in entries:
                hits = [d for d in decisions if d["set"] == name and d["sign"] == sign
                        and fnmatch.fnmatchcase(entry, d["glob"])]
                for d in hits:
                    d["used"] += 1
                if hits:
                    decided.append("  decided   %s %s: %s  ->  %s (%s)"
                                   % (sign, name, entry, hits[0]["decision"], hits[0]["who"]))
                else:
                    undecided.append("  UNDECIDED %s %s: %s" % (sign, name, entry))

    stale = [d for d in decisions if d["used"] == 0]
    out.append("CHANGES=%d DECIDED=%d UNDECIDED=%d STALE_DECISIONS=%d"
               % (len(decided) + len(undecided), len(decided), len(undecided), len(stale)))
    if undecided:
        out.extend(undecided[:LIST_CAP])
        if len(undecided) > LIST_CAP:
            out.append("  … and %d more undecided" % (len(undecided) - LIST_CAP))
        return "undecided", out
    if stale:
        out.extend("  STALE     line %d: %s %s %s" % (d["line"], d["sign"], d["set"], d["glob"])
                   for d in stale)
        return "stale-decision", out
    if not decided:
        return "identical", out
    out.extend(decided[:LIST_CAP])
    if len(decided) > LIST_CAP:
        out.append("  … and %d more decided" % (len(decided) - LIST_CAP))
    return "decided", out


def expect(entries, expected_globs, filter_glob=None):
    """Return (status, report lines)."""
    if filter_glob:
        entries = {e for e in entries if fnmatch.fnmatchcase(e, filter_glob)}
    unexpected = sorted(e for e in entries
                        if not any(fnmatch.fnmatchcase(e, g) for g in expected_globs))
    missing = [g for g in expected_globs
               if not any(fnmatch.fnmatchcase(e, g) for e in entries)]
    out = ["ENTRIES=%d EXPECTED=%d UNEXPECTED=%d MISSING=%d"
           % (len(entries), len(expected_globs), len(unexpected), len(missing))]
    out.extend("  UNEXPECTED %s" % e for e in unexpected[:LIST_CAP])
    out.extend("  MISSING    %s" % g for g in missing[:LIST_CAP])
    if unexpected:
        return "unexpected", out
    if missing:
        return "missing-expected", out
    return "as-expected", out


def parse(argv):
    if not argv or argv[0] not in ("compare", "expect"):
        raise BadArgs("usage: state_diff.py compare <before> <after> [--decisions f] [--only s] "
                      "| expect <dir> --set s --expected f [--filter g]")
    mode, rest = argv[0], argv[1:]
    positional, opts = [], {}
    i = 0
    while i < len(rest):
        arg = rest[i]
        if arg in ("--decisions", "--only", "--set", "--expected", "--filter"):
            if i + 1 >= len(rest):
                raise BadArgs("%s needs a value" % arg)
            opts[arg] = rest[i + 1]
            i += 2
        elif arg.startswith("--"):
            raise BadArgs("unknown option %s" % arg)
        else:
            positional.append(arg)
            i += 1
    return mode, positional, opts


def main(argv):
    try:
        mode, positional, opts = parse(argv)
        if mode == "compare":
            if len(positional) != 2:
                raise BadArgs("compare needs <before-dir> <after-dir>")
            before, after = read_capture(positional[0]), read_capture(positional[1])
            decisions = read_decisions(opts["--decisions"]) if "--decisions" in opts else []
            only = [s for s in opts.get("--only", "").split(",") if s] or None
            status, report = compare(before, after, decisions, only)
        else:
            if len(positional) != 1 or "--set" not in opts or "--expected" not in opts:
                raise BadArgs("expect needs <capture-dir> --set <name> --expected <file>")
            capture = read_capture(positional[0])
            if opts["--set"] not in capture:
                raise BadArgs("set %s is not in %s" % (opts["--set"], positional[0]))
            globs = [l.strip() for l in read_lines(opts["--expected"])
                     if l.strip() and not l.lstrip().startswith("#")]
            if not globs:
                raise BadArgs("%s lists nothing — an empty expectation would accept anything"
                              % opts["--expected"])
            status, report = expect(capture[opts["--set"]], globs, opts.get("--filter"))
    except BadArgs as exc:
        print("STATUS: bad-args (%s)" % exc)
        return 1
    for line in report:
        print(line)
    reasons = {
        "set-lists-differ": "the two captures do not declare the same sets",
        "empty-set": "a set is empty on one side: nothing was compared for it",
        "undecided": "every change of the functional perimeter needs a written, signed decision",
        "stale-decision": "a decision matches no change — remove it, or find where its entry went",
        "decided": "every change carries a decision",
        "identical": "no change",
        "unexpected": "something is hooked there that nobody asked for",
        "missing-expected": "an expected entry is not there",
        "as-expected": "exactly the expected entries",
        "bad-args": "see above",
    }
    print("STATUS: %s (%s)" % (status, reasons[status]))
    return 0 if status in ("decided", "identical", "as-expected") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
