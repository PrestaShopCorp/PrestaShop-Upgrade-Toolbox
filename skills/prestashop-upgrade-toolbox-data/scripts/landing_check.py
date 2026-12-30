#!/usr/bin/env python3
"""Prove that the upgraded database landed cleanly in the target install: the table prefix is the
target's own and no table kept the old one, nothing the legacy shop left behind still points at code
that is not there, and every file the database names in download/ is there.

WHY THIS EXISTS
---------------
The upgraded clone is imported whole into a fresh install of the same version (the transplant).
Three things then go wrong without a sound:

  * the prefix. The target is installed with a random prefix of its own (`database_prefix` in its
    parameters file); the import arrives with the source's. A rename that misses tables leaves
    them invisible to the shop — a table nobody reads is not an error, it is missing data;
  * the leftovers. Years of modules installed and removed leave rows behind: back-office menu
    entries of modules whose folder is gone (a 404 in the menu, on every page), module rows with
    no code (a "ghost" the shop tries to load), and entities with no row in a language the shop
    serves or no association with the shop — a supplier without its translation made a real
    target answer 500 on a page nobody had opened during acceptance;
  * the files of download/. The import brings the rows that name them, never the files. When the
    copy of the source lacks one too, the counts of both sides agree, and the first to see it is
    the customer who clicks the link.

  prefix     reads `database_prefix` from the target's parameters file (a local copy), then the
             tables: every one carries that prefix, none carries the old one.
  leftovers  counts the three kinds of leftover, each expected at 0: menu entries of absent
             modules, module rows with no folder, and per entity the rows missing a translation in
             an active language or an association with the shop. Run it after the clean-up, and
             again on every fresh import — the clean-up is a replayed step, not a one-off.
  downloads  every file named by `attachment.file` (documents a product page offers) and by
             `product_download.filename` (digital products) exists in the target's download/;
             each missing one is listed, with the name the customer knows it by.

Usage:
  landing_check.py prefix    --sql-cmd <cmd> --config <parameters.php> --old-prefix <p>
  landing_check.py leftovers --sql-cmd <cmd> --prefix <p> --shell-cmd <cmd> --root <dir>
                             [--shop <id>]
  landing_check.py downloads --sql-cmd <cmd> --prefix <p> --shell-cmd <cmd> --root <dir>

  --sql-cmd    the target's database client, reading a query on stdin and printing bare rows
  --config     a local copy of the target's app/config/parameters.php
  --old-prefix the prefix of the source the import came from
  --shell-cmd  a shell where the target's files are, reading commands on stdin (sh -s, or
               docker exec -i <app container> sh -s); --root is the document root it sees
  --shop       the shop the associations are counted for (default 1)
  Commands are split like a shell command line, never run through a shell.

STATUS values:
  bad-args          — missing argument, unreadable file, no database_prefix in the config file
  probe-error       — a query or the folder listing failed, or answered nothing; downloads: or
                      the rows read are not as many as the table holds
  old-prefix-left   — prefix: tables still carry the old prefix (listed)
  foreign-tables    — prefix: tables carry neither prefix (listed): another shop's, or a typo
  renamed           — prefix: every table carries the target's prefix
  leftovers         — leftovers: at least one count is not 0 (listed)
  clean             — leftovers: every count is 0
  files-missing     — downloads: at least one file the database names is not there (listed)
  files-present     — downloads: every file the database names is there

Exit code: 0 for renamed, clean and files-present; 1 otherwise.
"""
import re
import shlex
import subprocess
import sys

# Entities read by the shop in every language, and their key. Their _lang table holds one row per
# language (and per shop for some); a missing row is an entity the shop cannot display.
LANG_ENTITIES = ("product", "category", "cms", "cms_category", "manufacturer", "supplier",
                 "feature", "feature_value", "attribute_group", "attribute", "carrier",
                 "order_state", "meta")
SHOP_ENTITIES = ("product", "category", "cms", "manufacturer", "supplier", "carrier")
LANG_KEY = {"cms_category": "id_cms_category", "feature_value": "id_feature_value",
            "attribute_group": "id_attribute_group", "order_state": "id_order_state"}
# Tables whose rows name a file of download/: the label printed for a row, the count's name, the
# row's id, the file on disk, the name the customer sees.
DOWNLOADS = (("attachment", "attachment", "ATTACHMENTS", "id_attachment", "file", "file_name"),
             ("product_download", "file of product", "DIGITAL_PRODUCTS", "id_product", "filename",
              "display_filename"))
PREFIX_KEY = re.compile(r"['\"]database_prefix['\"]\s*=>\s*['\"]([^'\"]*)['\"]")


class Stop(Exception):
    def __init__(self, status, lines):
        super().__init__(status)
        self.status, self.lines = status, lines


class BadArgs(Exception):
    pass


def run(cmd, stdin, timeout=300):
    try:
        res = subprocess.run(shlex.split(cmd), input=stdin, capture_output=True, text=True,
                             timeout=timeout)
    except Exception as exc:
        return False, str(exc)
    if res.returncode != 0:
        return False, ((res.stderr or "").strip().splitlines() or ["exit %d" % res.returncode])[-1]
    return True, res.stdout.strip()


def sql(sql_cmd, query):
    return run(sql_cmd, query.rstrip().rstrip(";") + ";\n")


def key(entity):
    return LANG_KEY.get(entity, "id_" + entity)


def like(prefix):
    return prefix.replace("\\", "\\\\").replace("_", "\\_").replace("%", "\\%") + "%"


def check_prefix(sql_cmd, config, old):
    try:
        with open(config, encoding="utf-8", errors="replace") as fh:
            m = PREFIX_KEY.search(fh.read())
    except OSError as exc:
        raise BadArgs("%s is not readable (%s)" % (config, exc.strerror))
    if not m or not m.group(1):
        raise BadArgs("%s holds no database_prefix" % config)
    new = m.group(1)
    ok, rows = sql(sql_cmd, "SELECT TABLE_NAME FROM information_schema.TABLES "
                            "WHERE TABLE_SCHEMA = DATABASE() ORDER BY TABLE_NAME")
    if not ok:
        raise Stop("probe-error", ["  ERROR %s" % rows])
    tables = [t for t in rows.splitlines() if t.strip()]
    if not tables:
        raise Stop("probe-error", ["  the database holds no table"])
    ours = [t for t in tables if t.startswith(new)]
    # When one prefix starts with the other (ps_ and ps_old_), a table is the longer one's.
    longer, shorter = (old, new) if len(old) > len(new) else (new, old)
    stale = [t for t in tables if t.startswith(old)
             and not (old == shorter and t.startswith(longer))]
    foreign = [t for t in tables if not t.startswith(new) and not t.startswith(old)]
    out = ["CONFIG_PREFIX=%s OLD_PREFIX=%s TABLES=%d WITH_CONFIG_PREFIX=%d WITH_OLD_PREFIX=%d "
           "OTHER=%d" % (new, old, len(tables), len(ours), len(stale), len(foreign))]
    if new == old:
        out.append("  the target uses the source's prefix: nothing to rename")
    elif stale:
        raise Stop("old-prefix-left", out + ["  OLD %s" % t for t in stale[:50]])
    if foreign:
        raise Stop("foreign-tables", out + ["  OTHER %s" % t for t in foreign[:50]])
    if not ours:
        raise Stop("probe-error", out + ["  no table carries the prefix the config declares"])
    return "renamed", out


def names_in(shell_cmd, root, folder):
    path = "%s/%s" % (root.rstrip("/"), folder)
    ok, listing = run(shell_cmd, "ls -1 '%s'\n" % path.replace("'", "'\\''"))
    names = {l.strip() for l in listing.splitlines() if l.strip()} if ok else set()
    if not names:   # neither folder is empty on a real shop: each holds at least an index.php
        raise Stop("probe-error", ["  listing %s failed: %s" % (path, listing or "empty")])
    return names


def check_leftovers(sql_cmd, prefix, shell_cmd, root, shop):
    folders = names_in(shell_cmd, root, "modules")
    p = prefix
    counts, problems = [], []

    def ask(name, query):
        ok, value = sql(sql_cmd, query)
        if not ok:
            raise Stop("probe-error", counts + ["  ERROR %s (%s)" % (name, value)])
        return value

    names = [n for n in ask("modules", "SELECT name FROM %smodule" % p).splitlines() if n.strip()]
    if not names:
        raise Stop("probe-error", ["  no module row: wrong prefix or database"])
    ghosts = sorted(n for n in names if n not in folders)
    counts.append("GHOST_MODULES=%d" % len(ghosts))
    problems += ["  GHOST %s" % n for n in ghosts[:50]]

    tabs = ask("tabs", "SELECT DISTINCT module FROM %stab WHERE module IS NOT NULL "
                       "AND module <> ''" % p).splitlines()
    dead = sorted(m for m in (t.strip() for t in tabs) if m and m not in folders)
    counts.append("TABS_OF_ABSENT_MODULES=%d" % len(dead))
    problems += ["  DEAD-TAB module %s" % m for m in dead[:50]]

    for entity in LANG_ENTITIES:
        k = key(entity)
        n = ask(entity + "_lang",
                "SELECT COUNT(*) FROM %s%s e CROSS JOIN %slang l WHERE l.active = 1 AND NOT "
                "EXISTS (SELECT 1 FROM %s%s_lang x WHERE x.%s = e.%s AND x.id_lang = l.id_lang)"
                % (p, entity, p, p, entity, k, k))
        counts.append("%s_MISSING_LANG=%s" % (entity.upper(), n))
        if n.strip() != "0":
            problems.append("  MISSING-LANG %s: %s row(s)" % (entity, n))
    for entity in SHOP_ENTITIES:
        k = key(entity)
        n = ask(entity + "_shop",
                "SELECT COUNT(*) FROM %s%s e WHERE NOT EXISTS (SELECT 1 FROM %s%s_shop x "
                "WHERE x.%s = e.%s AND x.id_shop = %d)" % (p, entity, p, entity, k, k, shop))
        counts.append("%s_MISSING_SHOP=%s" % (entity.upper(), n))
        if n.strip() != "0":
            problems.append("  MISSING-SHOP %s: %s row(s) not associated with shop %d"
                            % (entity, n, shop))
    if problems:
        raise Stop("leftovers", counts + problems)
    return "clean", counts


def check_downloads(sql_cmd, prefix, shell_cmd, root):
    files = names_in(shell_cmd, root, "download")
    counts, problems = [], []
    for table, label, name, id_col, file_col, shown_col in DOWNLOADS:
        ok, total = sql(sql_cmd, "SELECT COUNT(*) FROM %s%s" % (prefix, table))
        if not ok or not total.isdigit():
            raise Stop("probe-error", counts + ["  ERROR %s (%s)" % (table, total or "no answer")])
        ok, listing = sql(sql_cmd, "SELECT %s, %s, %s FROM %s%s ORDER BY %s"
                          % (id_col, file_col, shown_col, prefix, table, id_col))
        if not ok:
            raise Stop("probe-error", counts + ["  ERROR %s (%s)" % (table, listing)])
        rows = [(l.split("\t", 2) + ["", ""])[:3] for l in listing.split("\n") if l.strip()]
        if len(rows) != int(total):
            raise Stop("probe-error", counts + ["  ERROR %s: %d row(s) read, the table holds %s"
                                                % (table, len(rows), total)])
        missing = [r for r in rows if r[1] not in files]
        counts.append("%s=%d MISSING=%d" % (name, len(rows), len(missing)))
        problems += ["  MISSING %s %s: %s (%s)" % (label, i, f or "no file name in the row", shown)
                     for i, f, shown in missing]
    if problems:
        raise Stop("files-missing", counts + problems)
    return "files-present", counts


def main(argv):
    reasons = {"probe-error": "a query or the folder listing failed",
               "old-prefix-left": "tables still carry the source's prefix",
               "foreign-tables": "tables carry neither prefix",
               "renamed": "every table carries the target's prefix",
               "leftovers": "rows still point at absent code or miss a translation or a shop",
               "clean": "no ghost module, no dead menu entry, no entity missing a row",
               "files-missing": "the database names files that download/ does not hold",
               "files-present": "every file the database names is in download/"}
    try:
        if not argv or argv[0] not in ("prefix", "leftovers", "downloads"):
            raise BadArgs("usage: landing_check.py prefix|leftovers|downloads …")
        mode, rest, opts, i = argv[0], argv[1:], {}, 0
        allowed = {"prefix": ("--sql-cmd", "--config", "--old-prefix"),
                   "leftovers": ("--sql-cmd", "--prefix", "--shell-cmd", "--root", "--shop"),
                   "downloads": ("--sql-cmd", "--prefix", "--shell-cmd", "--root")}[mode]
        while i < len(rest):
            if rest[i] not in allowed or i + 1 >= len(rest):
                raise BadArgs("unexpected argument %s" % rest[i])
            opts[rest[i]] = rest[i + 1]
            i += 2
        missing = [o for o in allowed if o != "--shop" and not opts.get(o)]
        if missing:
            raise BadArgs("%s required" % ", ".join(missing))
        try:
            if mode == "prefix":
                status, out = check_prefix(opts["--sql-cmd"], opts["--config"],
                                           opts["--old-prefix"])
            elif mode == "downloads":
                status, out = check_downloads(opts["--sql-cmd"], opts["--prefix"],
                                              opts["--shell-cmd"], opts["--root"])
            else:
                if not opts.get("--shop", "1").isdigit():
                    raise BadArgs("--shop takes a shop id")
                status, out = check_leftovers(opts["--sql-cmd"], opts["--prefix"],
                                              opts["--shell-cmd"], opts["--root"],
                                              int(opts.get("--shop", "1")))
        except Stop as stop:
            status, out = stop.status, stop.lines
    except BadArgs as exc:
        print("STATUS: bad-args (%s)" % exc)
        return 1
    for line in out:
        print(line)
    print("STATUS: %s (%s)" % (status, reasons[status]))
    return 0 if status in ("renamed", "clean", "files-present") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
