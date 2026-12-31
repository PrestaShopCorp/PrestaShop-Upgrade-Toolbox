#!/usr/bin/env python3
"""Measure how much of a legacy shop's CORE really differs from the vanilla release — by statement,
not by line.

Why this exists: the first measurement of a core diff was taken with `diff -w` and a line count.
It reported thousands of "modified lines", and the figure was presented as the size of the core
customisation. It was mostly REFORMATTING: a JavaScript file whose braces had been moved to the
end of the line showed hundreds of changed lines for a few dozen real changes, because `-w`
ignores spaces inside a line but not a statement split across two lines. The inflated figure then
fed the upgrade-vs-fresh grid. A size that reads larger than reality is not a harmless rounding:
it is a decision taken on a wrong input.

So the comparison here is done on a NORMALISED form of each file: comments removed, every
whitespace character removed (newlines included), then the text split into statements on `;`,
`{` and `}`. Two files that differ only by formatting or comments compare equal; one changed
condition counts as one changed statement, however it is laid out.

The vanilla tree must be the EXACT release of the shop. A diff against a neighbouring version
reports the vendor's own changes between the two releases as the shop's customisation, and looks
perfectly plausible. This script therefore reads both versions and refuses to run when they
disagree (or when it cannot read them and --expect-version was not given).

The directories compared follow the version read: the 1.6 layout (`Core/` and `Adapter/` at the
root) for 1.5 and 1.6, the `src/` layout for 1.7 and later. A default list measured against the
wrong layout reads empty directories and looks complete, so the list used is printed (`DIRS=`).
The admin folder is renamed at install time (`admin<suffix>/`) while a release ships `admin/`:
`admin` in the list stands for the admin folder of each side, found as the root directory that
holds `index.php`, `init.php` and `themes/`, and the two are compared with each other.

Usage:
  core-diff.py --vanilla <dir> --shop <dir> [--dirs <d1,d2,...>] [--admin-dir <shop admin folder>]
               [--expect-version 1.6.1.24] [--diff-out <file>] [--exclude <regex>]

  --dirs       directories to compare (default: by version, see DEFAULT_DIRS_16/DEFAULT_DIRS).
               A directory named here that exists on neither side is refused; a default one is
               listed as MISSING_DIR and skipped.
  --admin-dir  the shop's admin folder, when it cannot be found alone (several candidates).

  --diff-out   append the normalised hunks of every changed file to <file>, for READING. The
               figures are the measure; the hunks are what the workstream actually reviews.
  --exclude    regex on the relative path (e.g. '^tools/(tcpdf|smarty)/' to report libraries
               separately — they are still counted, under FILES_EXCLUDED).

Output: KEY=VALUE lines, one `FILE=<statements>\t<+added>\t<-removed>\t<path>` line per changed
file (sorted, largest first), then a final STATUS: line.

STATUS values:
  bad-args          — missing or unreadable --vanilla/--shop, or an unknown option
  no-version        — 🔴 a release version could not be read on one side and --expect-version
                      was not given: the comparison would have no proven reference
  version-mismatch  — 🔴 the vanilla tree is not the shop's release: refusing to measure
  admin-unknown     — 🔴 `admin` is compared but its folder is found on one side only, or several
                      folders look like it: pass --admin-dir
  nothing-compared  — 🔴 a directory given in --dirs exists on neither side, or no file was found
                      on both sides: the figures would measure nothing
  diffed            — figures printed
"""
import argparse
import difflib
import os
import re
import sys

DEFAULT_DIRS_16 = "classes,controllers,Core,Adapter,config,js,tools,webservice,admin"
DEFAULT_DIRS = "classes,controllers,src,app,config,js,pdf,mails,tools,webservice,admin"
EXTS = (".php", ".js", ".tpl")


def read_version(root, vanilla):
    """Release version: install/install_version.php on a release, config/settings.inc.php or
    config/defines.inc.php on a shop (a 1.6 export often lacks settings.inc.php)."""
    cands = (["install/install_version.php"] if vanilla else []) + [
        "config/settings.inc.php", "config/defines.inc.php", "app/AppKernel.php"]
    pat = re.compile(r"""(?:_PS_INSTALL_VERSION_|_PS_VERSION_|const VERSION)['"]?\s*[,=]\s*['"]([0-9.]+)['"]""")
    for c in cands:
        p = os.path.join(root, c)
        if os.path.isfile(p):
            m = pat.search(open(p, encoding="utf-8", errors="ignore").read())
            if m:
                return m.group(1)
    return None


def normalise(path):
    t = open(path, encoding="utf-8", errors="ignore").read()
    t = re.sub(r"/\*.*?\*/", "", t, flags=re.S)                    # block comments
    t = re.sub(r"(?m)(^|[^:'\"\\])//[^\n]*", r"\1", t)               # line comments (approximate)
    t = re.sub(r"(?m)^\s*#[^\n]*", "", t)                           # shell-style comments
    t = re.sub(r"\{\*.*?\*\}", "", t, flags=re.S)                   # Smarty comments
    t = re.sub(r"\s+", "", t)
    return [s for s in re.split(r"(?<=[;{}])", t) if s]


def find_admin(root):
    """Root directories that look like the back office: index.php, init.php and themes/ (the
    install folder, even renamed, has index.php and init.php but theme/, not themes/)."""
    out = []
    for d in sorted(os.listdir(root)):
        p = os.path.join(root, d)
        if not os.path.isdir(p):
            continue
        if (os.path.isfile(os.path.join(p, "index.php")) and os.path.isfile(os.path.join(p, "init.php"))
                and os.path.isdir(os.path.join(p, "themes"))):
            out.append(d)
    return out


def walk(root, dirs, rename=None):
    """Relative paths of the files to compare; `rename` maps a directory of this side to the
    name it is reported under (the vanilla admin/ under the shop's admin folder name)."""
    out = set()
    for d in dirs:
        base = os.path.join(root, d)
        for dp, _, fs in os.walk(base):
            for f in fs:
                if f.endswith(EXTS):
                    rel = os.path.relpath(os.path.join(dp, f), root)
                    if rename and d in rename:
                        rel = rename[d] + rel[len(d):]
                    out.add(rel)
    return out


def main():
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--vanilla"); ap.add_argument("--shop")
    ap.add_argument("--dirs"); ap.add_argument("--admin-dir")
    ap.add_argument("--expect-version"); ap.add_argument("--diff-out"); ap.add_argument("--exclude")
    try:
        a = ap.parse_args()
    except SystemExit:
        print("STATUS: bad-args"); return 1
    if not a.vanilla or not a.shop or not os.path.isdir(a.vanilla) or not os.path.isdir(a.shop):
        print("STATUS: bad-args (--vanilla and --shop must be directories)"); return 1

    vv, sv = read_version(a.vanilla, True), read_version(a.shop, False)
    print("VANILLA_VERSION=%s" % (vv or "unknown")); print("SHOP_VERSION=%s" % (sv or "unknown"))
    if a.expect_version:
        bad = [x for x in (vv, sv) if x and x != a.expect_version]
        if bad:
            print("STATUS: version-mismatch (expected %s, read %s/%s)" % (a.expect_version, vv, sv)); return 1
    elif not vv or not sv:
        print("STATUS: no-version (pass --expect-version once you have checked both trees)"); return 1
    elif vv != sv:
        print("STATUS: version-mismatch (vanilla %s, shop %s)" % (vv, sv)); return 1

    version = a.expect_version or vv or sv
    explicit = a.dirs is not None
    dirs = [d for d in (a.dirs if explicit else
                        DEFAULT_DIRS_16 if re.match(r"1\.[0-6](\.|$)", version) else DEFAULT_DIRS).split(",") if d]
    print("DIRS=%s" % ",".join(dirs))
    vdirs, sdirs, van_to_shop = list(dirs), list(dirs), {}
    if "admin" in dirs:
        va = find_admin(a.vanilla)
        sa = [a.admin_dir] if a.admin_dir else find_admin(a.shop)
        if a.admin_dir and not os.path.isdir(os.path.join(a.shop, a.admin_dir)):
            print("STATUS: bad-args (--admin-dir %s is not a directory of the shop)" % a.admin_dir); return 1
        if not va and not sa:
            pass                                       # no admin on either side: MISSING_DIR below
        elif len(va) != 1 or len(sa) != 1:
            print("ADMIN_CANDIDATES=vanilla:%s shop:%s" % (",".join(va) or "-", ",".join(sa) or "-"))
            print("STATUS: admin-unknown (pass --admin-dir with the shop's admin folder)"); return 1
        else:
            print("ADMIN_DIR=%s -> %s" % (sa[0], va[0]))
            vdirs[vdirs.index("admin")], sdirs[sdirs.index("admin")] = va[0], sa[0]
            van_to_shop = {va[0]: sa[0]}             # vanilla "admin" -> shop "admin123abc"
    missing = [d for d, x, y in zip(dirs, vdirs, sdirs)
               if not os.path.isdir(os.path.join(a.vanilla, x)) and not os.path.isdir(os.path.join(a.shop, y))]
    for d in missing:
        print("MISSING_DIR=%s" % d)
    if explicit and missing:
        print("STATUS: nothing-compared (--dirs names %s, found on neither side)" % ",".join(missing)); return 1
    van, shop = walk(a.vanilla, vdirs, van_to_shop), walk(a.shop, sdirs)
    if not van & shop:
        print("STATUS: nothing-compared (no file found on both sides in %s)" % ",".join(dirs)); return 1
    exc = re.compile(a.exclude) if a.exclude else None
    raw_diff = comment_only = 0
    changed = []
    shop_to_van = {v: k for k, v in van_to_shop.items()}
    for rel in sorted(van & shop):
        top, _, rest = rel.partition(os.sep)
        pv = (os.path.join(a.vanilla, shop_to_van[top], rest) if top in shop_to_van
              else os.path.join(a.vanilla, rel))
        ps = os.path.join(a.shop, rel)
        if open(pv, "rb").read() == open(ps, "rb").read():
            continue
        raw_diff += 1
        x, y = normalise(pv), normalise(ps)
        if x == y:
            comment_only += 1; continue
        add = rem = 0; hunks = []
        for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, x, y, autojunk=False).get_opcodes():
            if op == "equal":
                continue
            rem += i2 - i1; add += j2 - j1
            if a.diff_out:
                hunks.append("@@ %s vanilla[%d:%d] -> shop[%d:%d]" % (op, i1, i2, j1, j2))
                hunks += ["- " + s for s in x[i1:i2]] + ["+ " + s for s in y[j1:j2]]
        changed.append((add + rem, add, rem, rel))
        if a.diff_out:
            with open(a.diff_out, "a", encoding="utf-8") as fh:
                fh.write("######## %s\n%s\n" % (rel, "\n".join(hunks)))
    added = sorted(shop - van)
    excluded = [c for c in changed if exc and exc.search(c[3])]
    kept = [c for c in changed if not (exc and exc.search(c[3]))]
    print("FILES_COMPARED=%d" % len(van & shop))
    print("FILES_DIFFERENT_BYTES=%d" % raw_diff)
    print("FILES_COMMENT_OR_FORMAT_ONLY=%d" % comment_only)
    print("FILES_CHANGED=%d" % len(kept))
    print("STATEMENTS_CHANGED=%d" % sum(c[0] for c in kept))
    print("FILES_EXCLUDED=%d" % len(excluded))
    print("STATEMENTS_EXCLUDED=%d" % sum(c[0] for c in excluded))
    print("FILES_ADDED=%d" % len(added))
    for c in sorted(kept + excluded, reverse=True):
        print("FILE=%d\t+%d\t-%d\t%s%s" % (c[0], c[1], c[2], c[3], "\t(excluded)" if c in excluded else ""))
    for f in added:
        print("ADDED=%s" % f)
    print("STATUS: diffed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
