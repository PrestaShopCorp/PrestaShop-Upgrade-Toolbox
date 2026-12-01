#!/usr/bin/env python3
"""Search the new production for what acceptance left behind: the staging domain, and every value
that is only right on a test shop.

WHY THIS EXISTS
---------------
On the day, the staging configuration is carried onto the freshly migrated database. With it come
values that were right on the staging shop and are wrong in production, and nothing else looks for
them:

  * the staging domain, in a module setting, a CMS page, a menu link, a theme file, a sitemap —
    links that send customers and search engines to a shop that will be switched off, or that
    expose it;
  * a `robots.txt` still carrying the staging shop's `Disallow: /`, which takes the whole new shop
    out of the search engines without a single error;
  * the values of acceptance: a fake bank account in the payment settings, a debugging module
    left enabled, a payment module still in test mode, a partner integration still on its test
    endpoint.

The list of forbidden values is kept in the dossier and completed during acceptance, each time a
test value is typed somewhere. This script searches every text column of the database, the theme
and module files, and reads `robots.txt`. Expected: nothing found.

Usage:
  forbidden_values.py --values <tsv> --sql-cmd <cmd> [--shell-cmd <cmd> --root <dir>]
                      [--base <url>]

  --values     TSV, one value per line: <label> <TAB> <value>; '#' comments ignored. Put the
               staging domain first. The labels are printed, never the values — a test bank
               account is still a bank account number. Keep it as a .local.tsv if a value is
               sensitive.
  --sql-cmd    the new production's database client, reading a query on stdin, printing bare rows
  --shell-cmd  a shell where the shop's files are, reading commands on stdin (sh -s, or docker
               exec -i <app container> sh -s); --root is the document root it sees. themes/,
               modules/, mails/ (templates carry the address of the shop that generated them)
               and the root's own files are searched (caches excluded)
  --base       the shop's base URL: `robots.txt` must not disallow the whole site, and each of its
               Sitemap lines must point at this host
  Commands are split like a shell command line, never run through a shell.

STATUS values:
  bad-args      — missing argument, unreadable or empty list of values
  probe-error   — a query, the file search or robots.txt failed, or the database holds no table
  found         — a forbidden value is in the database or the files (label, table or file listed)
  robots-wrong  — robots.txt disallows the whole site or declares a sitemap on another host
  clean         — nothing found

Exit code: 0 for clean; 1 otherwise.
"""
import re
import shlex
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

TEXT_TYPES = ("char", "varchar", "tinytext", "text", "mediumtext", "longtext")
LIST_CAP = 40


class Stop(Exception):
    def __init__(self, status, lines):
        super().__init__(status)
        self.status, self.lines = status, lines


class BadArgs(Exception):
    pass


def run(cmd, stdin, timeout=600):
    try:
        res = subprocess.run(shlex.split(cmd), input=stdin, capture_output=True, text=True,
                             timeout=timeout)
    except Exception as exc:
        return False, str(exc), 1
    if res.returncode not in (0, 1) or (res.returncode == 1 and res.stderr.strip()):
        return False, ((res.stderr or "").strip().splitlines() or ["exit %d" % res.returncode])[-1], \
            res.returncode
    return True, res.stdout.strip(), res.returncode


def sql_literal(value):
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def like_literal(value):
    esc = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return "'%" + esc.replace("'", "\\'") + "%'"


def read_values(path):
    try:
        with open(path, encoding="utf-8") as fh:
            raw = fh.read().splitlines()
    except OSError as exc:
        raise BadArgs("%s is not readable (%s)" % (path, exc.strerror))
    values = []
    for number, line in enumerate(raw, 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) != 2 or not cols[0].strip() or len(cols[1].strip()) < 4:
            raise BadArgs("%s:%d: expected <label> TAB <value of at least 4 characters>"
                          % (path, number))
        values.append((cols[0].strip(), cols[1].strip()))
    if not values:
        raise BadArgs("%s lists no value" % path)
    return values


def search_database(sql_cmd, values):
    ok, rows, _ = run(sql_cmd, "SELECT TABLE_NAME, COLUMN_NAME FROM information_schema.COLUMNS "
                               "WHERE TABLE_SCHEMA = DATABASE() AND DATA_TYPE IN (%s) "
                               "ORDER BY TABLE_NAME, ORDINAL_POSITION;\n"
                      % ", ".join(sql_literal(t) for t in TEXT_TYPES))
    if not ok:
        raise Stop("probe-error", ["  ERROR listing the text columns: %s" % rows])
    columns = {}
    for row in rows.splitlines():
        if "\t" in row:
            table, column = row.split("\t", 1)
            columns.setdefault(table, []).append(column)
    if not columns:
        raise Stop("probe-error", ["  the database has no text column: wrong database"])
    hits = []
    for table, cols in sorted(columns.items()):
        # One query per table: for each value, the number of rows holding it in any text column.
        haystack = "CONCAT_WS(' ', %s)" % ", ".join("`%s`" % c.replace("`", "``") for c in cols)
        sums = ", ".join("SUM(%s LIKE %s)" % (haystack, like_literal(v)) for _, v in values)
        ok, answer, _ = run(sql_cmd, "SELECT %s FROM `%s`;\n" % (sums, table.replace("`", "``")))
        if not ok:
            raise Stop("probe-error", ["  ERROR reading %s: %s" % (table, answer)])
        counts = answer.split("\t") if answer else []
        for (label, _), n in zip(values, counts):
            if n.strip() not in ("", "0", "NULL"):
                hits.append("  FOUND %s in table %s (%s row(s))" % (label, table, n.strip()))
    return len(columns), hits


def search_files(shell_cmd, root, values):
    hits = []
    root = root.rstrip("/")
    for label, value in values:
        script = ("cd %s || exit 2; grep -rlIF --exclude-dir=cache --exclude-dir=.git -- %s "
                  "themes modules mails $(ls -p | grep -v / ) 2>/dev/null | head -n %d\n"
                  % (shlex.quote(root), shlex.quote(value), LIST_CAP))
        ok, out, code = run(shell_cmd, script)
        if code == 2 or not ok:
            raise Stop("probe-error", ["  ERROR searching the files under %s: %s" % (root, out)])
        hits.extend("  FOUND %s in file %s" % (label, f) for f in out.splitlines() if f.strip())
    return hits


def read_robots(base):
    url = base.rstrip("/") + "/robots.txt"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "prestashop-upgrade-toolbox/robots"})
        with urllib.request.urlopen(req, timeout=60) as res:
            text = res.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        raise Stop("probe-error", ["  robots.txt answered %d" % exc.code])
    except Exception as exc:
        raise Stop("probe-error", ["  robots.txt unreachable (%s)" % exc])
    host = (urllib.parse.urlsplit(base).hostname or "").lower()
    problems, agent_all = [], False
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        key, _, value = line.partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            agent_all = value == "*"
        elif key == "disallow" and agent_all and value == "/":
            problems.append("  ROBOTS disallows the whole site for every crawler")
        elif key == "sitemap":
            there = (urllib.parse.urlsplit(value).hostname or "").lower()
            if there != host:
                problems.append("  ROBOTS declares a sitemap on %s, not %s" % (there or "?", host))
    return problems


def main(argv):
    opts, i = {}, 0
    known = ("--values", "--sql-cmd", "--shell-cmd", "--root", "--base")
    reasons = {"probe-error": "a search could not run",
               "found": "a forbidden value is still in production",
               "robots-wrong": "robots.txt blocks the shop or points at another host",
               "clean": "no forbidden value in the database or the files, robots.txt right"}
    try:
        while i < len(argv):
            if argv[i] not in known or i + 1 >= len(argv):
                raise BadArgs("unexpected argument %s" % argv[i])
            opts[argv[i]] = argv[i + 1]
            i += 2
        if not opts.get("--values") or not opts.get("--sql-cmd"):
            raise BadArgs("--values and --sql-cmd are required")
        if bool(opts.get("--shell-cmd")) != bool(opts.get("--root")):
            raise BadArgs("--shell-cmd and --root go together")
        values = read_values(opts["--values"])
        try:
            tables, hits = search_database(opts["--sql-cmd"], values)
            out = ["VALUES=%d TABLES_SEARCHED=%d" % (len(values), tables)]
            if opts.get("--shell-cmd"):
                hits += search_files(opts["--shell-cmd"], opts["--root"], values)
                out.append("FILES_SEARCHED=themes,modules,mails,root")
            robots = read_robots(opts["--base"]) if opts.get("--base") else []
            out.append("FOUND=%d ROBOTS_PROBLEMS=%d" % (len(hits), len(robots)))
            if hits:
                raise Stop("found", out + hits[:LIST_CAP] + robots)
            if robots:
                raise Stop("robots-wrong", out + robots)
            status = "clean"
        except Stop as stop:
            status, out = stop.status, stop.lines
    except BadArgs as exc:
        print("STATUS: bad-args (%s)" % exc)
        return 1
    for line in out:
        print(line)
    print("STATUS: %s (%s)" % (status, reasons[status]))
    return 0 if status == "clean" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
