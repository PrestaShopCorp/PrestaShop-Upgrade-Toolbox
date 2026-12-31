#!/usr/bin/env python3
"""Map a legacy shop's override/ directory METHOD BY METHOD against the vanilla core.

Why this exists: the first pass on an override directory classified files and counted lines, and
was reported as "overrides audited". It answered none of the questions the decision needs. A
very large override of a utility class turned out to be ninety new helper functions and almost no
change to the core; a mid-sized override of order creation looked like one more file and was in fact
the order model itself rewritten. Size says nothing; what matters is, for each method, whether it
is NEW, whether it EXTENDS the core (calls parent::) or REPLACES it (a copy of the core method,
then edited — the dangerous kind: an in-place upgrade silently drops it, and a fresh install must
rebuild it), and how far the copy drifted from the original.

Four things a file listing never shows, all found on real shops and all flagged here:
- an override file that declares the CORE class itself (`class XxxCore`): the class index loads it
  instead of the core file, so the core file — possibly modified too — is dead code;
- blocks written by MODULES at install time (a `* module: <name>` annotation): they belong to the
  module, disappear with it, and must not be counted as the shop's own customisation;
- ORPHANS: blocks from a module whose directory no longer exists;
- an override with NO METHOD: it adds or changes only constants or properties, which a module may
  read by name (`PDF::TEMPLATE_X`), or nothing at all. Drop the file on the target and that module
  breaks, though the map counts no change in it; an empty one is dead weight to remove.

Usage:
  override-map.py --vanilla <dir> --shop <dir> [--php <php binary>]
                  [--methods-out <tsv>] [--files-out <tsv>]

Method status: NEW | EXTEND (calls parent:: and repeats little of the core method) |
REPLACE (core method copied and changed, wholly or in part) | IDENTICAL (copied unchanged: dead
weight).
EXTEND or REPLACE is decided on the statements the override's method shares with the core method,
not on its length: a wrapper can be long (it calls the parent, then reworks the result at length)
and a partial copy can be short. A method that calls parent:: is EXTEND only when
  * fewer than 30 % of the core method's statements are found in it, in order (core_shared_pct in
    --methods-out; lone braces, the statements that call parent::, and a bare return or a return
    of true, false or null are not counted), and
  * parent:: is called outside any branch (if, else, a loop, switch, catch) — or, if it is called
    only inside a branch, when no statement of the core is found in it at all: the other paths then
    run the override's own code, while a partial copy there would drift with the core. A path that
    returns before the parent:: call, without having called parent:: itself, counts the same way.
Why 30 %: the wrappers met in practice repeat at most the core's reading of its arguments and its
return; and the two errors do not cost the same. A wrapper read as REPLACE costs a reading; a
partial copy read as EXTEND drifts silently when the core changes. So the threshold is low, and a
wrapper that repeats a third of a short core method stays REPLACE.
Limit: a method that always calls parent:: and also copies less than 30 % of the core reads EXTEND,
and a branch made inside one statement (a ternary, `&&`) is not seen as a branch. Read the
core_shared_pct column: any value above 0 on an EXTEND row is a copied statement.
A method without parent:: that differs from the core is always REPLACE.
Change size = statements added + removed vs the vanilla method, after removing comments and
whitespace. A module override is compared with the module's main file in the SHOP tree.

Output: KEY=VALUE lines (totals, then one FLAG= line per finding) and a final STATUS: line. The
TSV files hold one row per method and one per file — that is the material the workstream reads.

STATUS values:
  bad-args   — missing or unreadable --vanilla/--shop, or no override/ directory in the shop
  no-php     — 🔴 no usable PHP CLI: the tokenizer is required, a regex brace counter is not
               trusted on real code (braces inside strings and comments)
  mapped     — map written
"""
import argparse
import difflib
import glob
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SPLIT = re.compile(r"(?<=[;{}])")
PLAIN_RETURN = re.compile(r"return(true|false|null)?;", re.I)   # bodies come without their spaces
SHARED_MAX = 0.3   # see "Method status" in the help


def stmts(body):
    return [s for s in SPLIT.split(body) if s]


def methods(php, path):
    r = subprocess.run([php, os.path.join(HERE, "php-methods.php"), path], capture_output=True, text=True)
    try:
        d = json.loads(r.stdout)
    except ValueError:
        return {"class": None, "extends": None, "methods": {}, "constants": [], "properties": [],
                "error": (r.stderr or "unparsable").strip()[:200]}
    if isinstance(d.get("methods"), list):
        d["methods"] = {}
    return d


def core_shared(core, body):
    """Share of the core method's statements found, in order, in the override's method. Left out:
    lone braces, which every method has and which alone would make a short method read as a copy;
    and statements that call parent::, which in the override are the call to the core method, not
    a copy of it (the core's own `parent::__construct($id);` reads the same and means another
    method); and a bare `return;` or a return of true, false or null, common in guards and in the
    core alike: sharing one says nothing about a copy."""
    def kept(stmts_):
        return [s for s in stmts_ if s not in ("{", "}") and "parent::" not in s.lower()
                and not PLAIN_RETURN.fullmatch(s)]
    c, b = kept(core), kept(body)
    if not c:
        return 0.0
    blocks = difflib.SequenceMatcher(None, c, b, autojunk=False).get_matching_blocks()
    return sum(blk.size for blk in blocks) / len(c)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vanilla"); ap.add_argument("--shop"); ap.add_argument("--php")
    ap.add_argument("--methods-out"); ap.add_argument("--files-out")
    try:
        a = ap.parse_args()
    except SystemExit:
        print("STATUS: bad-args"); return 1
    if not (a.vanilla and a.shop and os.path.isdir(a.vanilla) and os.path.isdir(os.path.join(a.shop, "override"))):
        print("STATUS: bad-args (--vanilla must be a release tree, --shop must contain override/)"); return 1
    php = a.php or shutil.which("php")
    try:
        php_ok = bool(php) and subprocess.run(
            [php, "-r", "exit(function_exists('token_get_all')?0:1);"], capture_output=True).returncode == 0
    except OSError:
        php_ok = False
    if not php_ok:
        print("STATUS: no-php (pass --php with a PHP CLI that has the tokenizer)"); return 1

    rows, files, flags = [], [], []
    tot = {"NEW": 0, "EXTEND": 0, "REPLACE": 0, "IDENTICAL": 0}
    for f in sorted(glob.glob(os.path.join(a.shop, "override", "**", "*.php"), recursive=True)):
        if os.path.basename(f) == "index.php":
            continue
        rel = os.path.relpath(f, a.shop)
        src = open(f, encoding="utf-8", errors="ignore").read()
        o = methods(php, f)
        if o.get("error"):
            flags.append("UNPARSABLE\t%s\t%s" % (rel, o["error"]))
        cls, ext = o.get("class") or "", o.get("extends") or ""
        ref = None
        if ext.endswith("Core"):
            kind = "CORE_OVERRIDE"
            cand = os.path.join(a.vanilla, rel[len("override/"):])
            ref = cand if os.path.isfile(cand) else None
        elif rel.startswith("override/modules/"):
            kind = "MODULE_OVERRIDE"
            m = rel.split("/")[2]
            cand = os.path.join(a.shop, "modules", m, m + ".php")
            ref = cand if os.path.isfile(cand) else None
        else:
            kind = "NEW_CODE"
        if cls.endswith("Core"):
            flags.append("SILENT_CORE_REPLACEMENT\t%s\tdeclares %s: the core file is not loaded" % (rel, cls))
        for mod in sorted(set(re.findall(r"\*\s*module:\s*([A-Za-z0-9_]+)", src))):
            present = os.path.isdir(os.path.join(a.shop, "modules", mod))
            flags.append("%s\t%s\tmodule %s" % ("MODULE_BLOCK" if present else "ORPHAN_MODULE_BLOCK", rel, mod))
        core = methods(php, ref)["methods"] if ref else {}
        st = {"NEW": 0, "EXTEND": 0, "REPLACE": 0, "IDENTICAL": 0}; size = 0
        for name, mm in o["methods"].items():
            b = stmts(mm["norm"])
            if name in core:
                c = stmts(core[name]["norm"])
                ops = difflib.SequenceMatcher(None, c, b, autojunk=False).get_opcodes()
                add = sum(j2 - j1 for op, i1, i2, j1, j2 in ops if op != "equal")
                rem = sum(i2 - i1 for op, i1, i2, j1, j2 in ops if op != "equal")
                shared = core_shared(c, b)
                if add + rem == 0:
                    s = "IDENTICAL"
                elif mm["parent"] and shared < SHARED_MAX and (mm.get("parent_always") or shared == 0):
                    s = "EXTEND"
                else:
                    s = "REPLACE"
            else:
                s, add, rem, shared = "NEW", len(b), 0, 0.0
            st[s] += 1; tot[s] += 1; size += add + rem
            rows.append((rel, kind, cls, name, s, mm["end"] - mm["start"] + 1, add, rem, int(bool(mm["parent"])),
                         int(round(shared * 100))))
        consts, props = o.get("constants") or [], o.get("properties") or []
        files.append((rel, kind, cls, ext, len(o["methods"]), st["NEW"], st["EXTEND"], st["REPLACE"], st["IDENTICAL"], size,
                      len(consts), len(props)))
        if kind != "NEW_CODE" and not o["methods"] and not o.get("error"):
            flags.append("NO_METHOD\t%s\tconstants: %s; properties: %s" % (
                rel, ", ".join(consts) or "none", ", ".join(props) or "none"))
        if kind == "CORE_OVERRIDE" and not ref:
            flags.append("NO_VANILLA_COUNTERPART\t%s\t%s extends %s but the release has no such file" % (rel, cls, ext))

    if a.methods_out:
        with open(a.methods_out, "w", encoding="utf-8") as fh:
            fh.write("file\tkind\tclass\tmethod\tstatus\tlines\tstmt_added\tstmt_removed\tparent_call\tcore_shared_pct\n")
            fh.writelines("\t".join(map(str, r)) + "\n" for r in rows)
    if a.files_out:
        with open(a.files_out, "w", encoding="utf-8") as fh:
            fh.write("file\tkind\tclass\textends\tmethods\tnew\textend\treplace\tidentical\tstmt_changed\t"
                     "constants\tproperties\n")
            fh.writelines("\t".join(map(str, r)) + "\n" for r in files)

    print("FILES=%d" % len(files))
    for k in ("CORE_OVERRIDE", "MODULE_OVERRIDE", "NEW_CODE"):
        print("FILES_%s=%d" % (k, sum(1 for f in files if f[1] == k)))
    print("METHODS=%d" % len(rows))
    for k, v in tot.items():
        print("METHODS_%s=%d" % (k, v))
    for fl in flags:
        print("FLAG=%s" % fl)
    print("STATUS: mapped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
