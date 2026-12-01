#!/usr/bin/env python3
"""Prove that the audit reports cite EVERY item of the shop — or list the ones they never mention.

Why this exists: an audit read workstream by workstream looks complete from the inside. Each
report covers what its author looked at; nobody sees what nobody looked at. On a large legacy shop,
the items that slipped through were not exotic: a documentation folder kept by the merchant's own
team, a patch log, files at the web root used for domain verification, an API folder left out of
the export. They were found only when somebody asked "is every item cited somewhere?". This script
asks that question mechanically, so the answer does not depend on someone thinking of it.

It does NOT judge the quality of a card. An item cited once in passing counts as cited. Its job is
the opposite failure: an item that appears in NO report at all, which is certainly not analysed.

Items checked (from the shop tree):
  modules   every directory under modules/
  overrides every PHP file under override/ (by class/file name)
  root      every non-hidden entry at the web root
  docs      every file under docs/ (and README*, *.md, *.txt at the root)
  scripts   every .php/.sh/.py under scripts/ — except migration history folders (--skip-dir)
Extra lists (database tables, configuration keys…) are passed as files, one item per line:
  --items tables=tables.txt --items config=config_keys.txt

An item is "cited" when its name appears in any report as a whole word (so `cart` is not cited
by `cartrule`). Names shorter than 2 characters, and names made only of digits (a configuration key
named `12`), are never matched: a number somewhere in a report proves nothing — such an item stays
uncited until it is excluded in writing. Reports are every *.md / *.txt / *.html file under the
--reports directories, except the --items files themselves: a list of items kept next to the
reports would cite every one of its own items, and every category would read covered.

Usage:
  coverage-check.py --shop <dir> --reports <dir> [--reports <dir> ...]
                    [--items <label>=<file> ...] [--skip-dir migrate] [--max-list 200]
                    [--strip-prefix <db_prefix_>]   # also accept `orders` for `<prefix>_orders`

Output: KEY=VALUE lines (ITEMS_<LABEL>, UNCITED_<LABEL>), then one `UNCITED=<label>\t<item>` line
per uncited item, then a final STATUS: line.

STATUS values:
  covered     every item of every category is cited at least once
  gaps        at least one item is cited nowhere — the audit is not done until each is analysed
              or explicitly excluded in writing
  no-reports  no report file found under --reports: nothing can be "covered"
  no-coverage --shop holds no config/config.inc.php, or not a single item was found in it: an
              empty or wrong tree has nothing uncited, which is not "covered"
  bad-args    missing or invalid arguments

Exit code: 0 for covered, 1 otherwise.
"""
import argparse
import os
import re
import sys

REPORT_EXT = (".md", ".txt", ".html")


def read_reports(dirs, skip=()):
    texts = []
    skip = {os.path.realpath(p) for p in skip}
    for d in dirs:
        for root, _, files in os.walk(d):
            for f in files:
                if os.path.realpath(os.path.join(root, f)) in skip:
                    print("ITEMS_FILE_NOT_A_REPORT=%s" % os.path.join(root, f))
                    continue
                if f.lower().endswith(REPORT_EXT):
                    try:
                        with open(os.path.join(root, f), encoding="utf-8", errors="ignore") as fh:
                            texts.append(fh.read())
                    except OSError:
                        pass
    return texts


def shop_items(shop, skip_dirs):
    items = {"modules": [], "overrides": [], "root": [], "docs": [], "scripts": []}
    mod = os.path.join(shop, "modules")
    if os.path.isdir(mod):
        items["modules"] = sorted(m for m in os.listdir(mod) if os.path.isdir(os.path.join(mod, m)))
    ov = os.path.join(shop, "override")
    for root, _, files in os.walk(ov):
        for f in files:
            if f.endswith(".php") and f != "index.php":
                items["overrides"].append(f[:-4])
    items["root"] = sorted(e for e in os.listdir(shop) if not e.startswith("."))
    docs = os.path.join(shop, "docs")
    for root, _, files in os.walk(docs):
        for f in files:
            if f != "index.php":
                items["docs"].append(f)
    for e in os.listdir(shop):
        if os.path.isfile(os.path.join(shop, e)) and re.match(r"(?i)(readme.*|.*\.md|.*\.txt)$", e):
            items["docs"].append(e)
    sc = os.path.join(shop, "scripts")
    for root, dirs, files in os.walk(sc):
        dirs[:] = [x for x in dirs if x not in skip_dirs]
        for f in files:
            if f.endswith((".php", ".sh", ".py")) and f != "index.php":
                items["scripts"].append(f)
    for k in items:
        items[k] = sorted(set(items[k]))
    return items


WORD_RE = re.compile(r"[A-Za-z0-9_]+")


def cited(name, corpus, words, prefix=""):
    stem = name.rsplit(".", 1)[0] if "." in name else name
    candidates = {name, stem}
    if prefix and name.startswith(prefix):
        candidates.add(name[len(prefix):])  # a table is often written without its prefix
    for candidate in candidates:
        if len(candidate) < 2 or candidate.isdigit():
            continue
        if WORD_RE.fullmatch(candidate):
            # plain word: a set lookup on the corpus tokens = the same whole-word rule, in O(1)
            if candidate in words:
                return True
            continue
        if candidate not in corpus:
            continue
        pat = r"(?<![A-Za-z0-9_])" + re.escape(candidate) + r"(?![A-Za-z0-9_])"
        if re.search(pat, corpus):
            return True
    return False


def main():
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--shop")
    ap.add_argument("--reports", action="append", default=[])
    ap.add_argument("--items", action="append", default=[])
    ap.add_argument("--skip-dir", action="append", default=["migrate"])
    ap.add_argument("--max-list", type=int, default=200)
    ap.add_argument("--strip-prefix", default="")
    a = ap.parse_args()

    if not a.shop or not os.path.isdir(a.shop) or not a.reports or not all(os.path.isdir(d) for d in a.reports):
        print("STATUS: bad-args (--shop and every --reports must be directories)")
        return 1
    extra, item_files = {}, []
    for spec in a.items:
        if "=" not in spec:
            print("STATUS: bad-args (--items expects label=file)")
            return 1
        label, path = spec.split("=", 1)
        if not os.path.isfile(path):
            print(f"STATUS: bad-args (--items file not found: {path})")
            return 1
        item_files.append(path)
        with open(path, encoding="utf-8", errors="ignore") as fh:
            extra[label] = sorted({l.split("\t")[0].strip() for l in fh if l.strip()})

    if not os.path.isfile(os.path.join(a.shop, "config", "config.inc.php")):
        print("STATUS: no-coverage (--shop %s holds no config/config.inc.php — not a PrestaShop "
              "tree)" % a.shop)
        return 1
    texts = read_reports(a.reports, item_files)
    if not texts:
        print("STATUS: no-reports")
        return 1
    corpus = "\n".join(texts)
    words = set(WORD_RE.findall(corpus))

    cats = shop_items(a.shop, set(a.skip_dir))
    cats.update(extra)
    total_uncited = 0
    uncited_lines = []
    for label, items in cats.items():
        missing = [i for i in items if not cited(i, corpus, words, a.strip_prefix)]
        total_uncited += len(missing)
        print(f"ITEMS_{label.upper()}={len(items)}")
        print(f"UNCITED_{label.upper()}={len(missing)}")
        uncited_lines += [f"UNCITED={label}\t{i}" for i in missing]
    for line in uncited_lines[: a.max_list]:
        print(line)
    if len(uncited_lines) > a.max_list:
        print(f"UNCITED_TRUNCATED={len(uncited_lines) - a.max_list}")
    if not sum(len(items) for items in cats.values()):
        print("STATUS: no-coverage (not one item found in the tree)")
        return 1
    print("STATUS: covered" if total_uncited == 0 else "STATUS: gaps")
    return 0 if total_uncited == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
