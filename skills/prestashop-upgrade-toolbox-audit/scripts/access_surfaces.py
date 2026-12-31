#!/usr/bin/env python3
"""List what third parties call on a shop without going through a page, and refuse every surface
nobody inventoried.

WHY THIS EXISTS
---------------
Every control that renders a page is blind to the part of a shop that no page shows: the product
feed a shopping platform downloads every night, the script an ERP calls directly, a module's front
controller polled by a logistics partner, the sitemap of a blog module, an export the accountant
fetches by URL, the scheduled jobs of every system account. Lose one in a migration and nothing on
the site looks wrong; the third party notices days later, and so does the merchant's revenue.

Asking people what is called from outside produces the list of what they remember. The access
logs produce the list of what is actually called. So this control reads the logs of the PRODUCTION
shop — weeks of them, so that weekly callers show up — and the crontabs, drops what is plainly a
page or a static asset, groups the rest into endpoints, and requires each endpoint to match a line
of an inventory that names its owner, its fate on the target and the check that proves it after
the cutover. An endpoint with no line stops the run. So does an inventory line for a surface the
target must keep or replace that the logs never showed: either the logs cover too short a window,
or the caller has already stopped, and both need to be known before the date is set.

Run it again on the TARGET's logs after the cutover with --include-errors: what third parties still
call and now get a 4xx for is the list of what the migration broke.

What counts as a page: whatever matches the --families file of url_families.py (pass the same file
to both), plus static assets by extension. Everything else is a candidate surface. Request lines
answered 4xx/5xx are ignored by default — on the source they are scans and dead links, not
surfaces; on the target they are exactly what you want, hence --include-errors.

Endpoint key: the path, with purely numeric segments folded to {n}, followed by the query keys in
sorted order — and, for the keys that select code (fc, module, controller), their value too, since
`index.php?fc=module&module=x&controller=y` is a different endpoint for every x and y.

Redirect-only endpoints: an endpoint answered only in 3xx is keyed `redirect <endpoint>` instead of
`http <endpoint>`. Some shops answer unknown paths with a redirect to the home page instead of a
404, and every scanner probe then reads as a surface; the separate key lets one inventory line
(`redirect *`, drop, with the reason) cover those probes without covering any endpoint that
answered 2xx even once. A redirect a third party follows is still a surface — an old feed URL sent
to the new one must exist on the target too — so an endpoint under `redirect` that looks like a
real caller (regular days, no scanner user agent) gets its own line. The log does not say where a
redirect points: read it before deciding.
A module's front controller (`/module/<name>/<controller>`, `fc=module`) keeps its `http` key even
when every answer was a redirect: a payment validation answers by redirecting to the order
confirmation, and `redirect *` would drop it with the probes without a word. A script called
directly under /modules/ does not: scanners probe that folder, so read those lines yourself.

Privacy: client IP addresses are counted, never printed.

Usage:
  access_surfaces.py scan (--log <file>)… [--crontab <file>]… [--system-crontab <file>]…
                     [--families <tsv>] [--skip <regex>]… [--inventory <tsv>]
                     [--min-hits <n>] [--min-days <n>] [--include-errors]

  --log            an access log in combined or common format, or Apache's vhost_combined (the
                   same line after a `vhost:port ` prefix, the Debian/Ubuntu default for virtual
                   hosts); .gz is read directly. A directory reads every file in it — a rotated log
                   of several weeks, in one argument
  --min-log-days   the logs must span at least this many distinct days (default 7): a surface
                   called once a week cannot show up in a day of logs, and an empty window is not
                   a clean one
  --crontab        a user crontab (five schedule fields, then the command)
  --system-crontab a system crontab (/etc/crontab, /etc/cron.d/*: schedule, user, command)
  --families       page families (url_families.py format); matching paths are pages, not surfaces
  --skip           extra regex of paths to ignore (repeatable) — say why in your notes
  --inventory      TSV: <surface glob> <TAB> <owner> <TAB> <keep|replace|drop> <TAB> <check after
                   the cutover, or the reason for dropping>. Globs are fnmatch patterns on the
                   surface key printed by this script (`http /feed/*`, `redirect *`,
                   `cron *export.php*`).
  --min-hits, --min-days  thresholds under which an endpoint is noise (defaults 2 and 2)

STATUS values:
    bad-args              — missing argument, unreadable file, malformed inventory line
    no-coverage           — the logs hold no line, or span fewer days than --min-log-days:
                            nothing was measured, or too little
    bad-format            — more than a fifth of the log lines are in none of the formats above,
                            and always when not one line could be read: the cause is then the
                            format, not the window
    uninventoried         — at least one surface matches no inventory line (listed, with a skeleton)
    incomplete-inventory  — an inventory line has an empty column or an unknown fate
    unseen-inventory      — a surface to keep or replace never appears in the logs or crontabs
    inventoried           — every surface is inventoried, and every kept surface was seen

Exit code: 0 for inventoried, 1 otherwise.
"""
import fnmatch
import gzip
import os
import re
import sys
import urllib.parse

LOG_LINE = re.compile(
    r'^(?:\S+:\d+ )?'  # vhost_combined: `vhost:port ` before the combined line
    r'(?P<ip>\S+) \S+ \S+ \[(?P<day>[^:\]]+)[^\]]*\] "(?P<method>[A-Z]+) (?P<target>\S+)[^"]*" '
    r'(?P<status>\d{3}) \S+(?: "[^"]*" "(?P<ua>[^"]*)")?')
STATIC = re.compile(r"\.(css|js|map|png|jpe?g|gif|webp|avif|svg|ico|woff2?|ttf|eot|otf|mp4|webm"
                    r"|mp3|pdf)$", re.I)
CODE_KEYS = ("fc", "module", "controller")
# A module's front controller, matched on a full surface key ("http /fr/module/pay/validation?..." or
# "http /index.php?...&fc=module&..."): friendly URL (any prefix: the "http " of the key, a language,
# a subfolder) or not.
MODULE_FRONT = re.compile(r"^[^?]*/module/[^/?]+/[^/?]+|\?(?:.*&)?fc=module(?:&|$)")
FATES = ("keep", "replace", "drop")
LIST_CAP = 60


class BadArgs(Exception):
    pass


def open_text(path):
    try:
        with open(path, "rb") as probe:
            gz = probe.read(2) == b"\x1f\x8b"
        if gz:
            return gzip.open(path, "rt", encoding="utf-8", errors="replace")
        return open(path, encoding="utf-8", errors="replace")
    except OSError as exc:
        raise BadArgs("%s is not readable (%s)" % (path, exc.strerror))


def endpoint(target):
    parts = urllib.parse.urlsplit(target)
    path = re.sub(r"/\d+(?=/|$)", "/{n}", parts.path or "/")
    query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    if not query:
        return path
    keys = sorted({k for k, _ in query})
    shown = []
    for k in keys:
        if k.lower() in CODE_KEYS:
            shown.append("%s=%s" % (k, ",".join(sorted({v for kk, v in query if kk == k}))))
        else:
            shown.append(k)
    return path + "?" + "&".join(shown)


def cron_command(line, system):
    line = line.strip()
    if not line or line.startswith("#") or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", line):
        return None
    fields = line.split()
    if line.startswith("@"):
        rest = fields[1:]
    else:
        rest = fields[5:]
    if system and rest:
        rest = rest[1:]
    if not rest:
        return None
    cmd = " ".join(rest)
    cmd = re.split(r"\s+[12]?>", cmd)[0].strip()
    return cmd or None


def read_inventory(path):
    lines = []
    with open_text(path) as fh:
        for number, line in enumerate(fh, 1):
            line = line.rstrip("\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            cols = line.split("\t")
            while len(cols) < 4:
                cols.append("")
            lines.append({"line": number, "glob": cols[0].strip(), "owner": cols[1].strip(),
                          "fate": cols[2].strip().lower(), "check": cols[3].strip(), "seen": 0})
    return lines


def scan(log_lines, cron_entries, page_rx, skip_rx, include_errors, days=None):
    """Return (parsed, unparsed, surfaces dict); `days`, when given, collects every day read."""
    surfaces, parsed, unparsed = {}, 0, 0
    for line in log_lines:
        if not line.strip():
            continue
        m = LOG_LINE.match(line)
        if not m:
            unparsed += 1
            continue
        parsed += 1
        if days is not None:
            days.add(m.group("day"))
        status = int(m.group("status"))
        if status >= 400 and not include_errors:
            continue
        target = m.group("target")
        path = urllib.parse.urlsplit(target).path or "/"
        if STATIC.search(path):
            continue
        if any(rx.search(target) for rx in page_rx) or any(rx.search(target) for rx in skip_rx):
            continue
        key = "http " + endpoint(target)
        s = surfaces.setdefault(key, {"hits": 0, "days": set(), "ips": set(), "statuses": set(),
                                      "ua": {}})
        s["hits"] += 1
        s["days"].add(m.group("day"))
        s["ips"].add(m.group("ip"))
        s["statuses"].add(status)
        ua = (m.group("ua") or "-")[:60]
        s["ua"][ua] = s["ua"].get(ua, 0) + 1
    for cmd in cron_entries:
        key = "cron " + cmd
        s = surfaces.setdefault(key, {"hits": 0, "days": set(), "ips": set(), "statuses": set(),
                                      "ua": {}, "cron": True})
        s["hits"] += 1
    # A list, not a generator: `surfaces` is changed inside the loop.
    for key in [k for k, s in surfaces.items() if k.startswith("http ") and s["statuses"]
                and all(300 <= x < 400 for x in s["statuses"]) and not MODULE_FRONT.search(k)]:
        surfaces["redirect " + key[len("http "):]] = surfaces.pop(key)
    return parsed, unparsed, surfaces


def verdict(parsed, unparsed, surfaces, inventory, min_hits, min_days, had_logs,
            log_days=0, min_log_days=0):
    out = []
    if had_logs:
        out.append("LOG_LINES=%d UNPARSED=%d LOG_DAYS=%d" % (parsed, unparsed, log_days))
        if parsed == 0:
            return ("bad-format" if unparsed else "no-coverage"), out
        if unparsed * 5 > parsed + unparsed:
            return "bad-format", out
        if log_days < min_log_days:
            out.append("  the logs span %d day(s), fewer than --min-log-days %d" % (log_days,
                                                                                  min_log_days))
            return "no-coverage", out
    elif not surfaces:
        return "no-coverage", out
    kept = {k: s for k, s in surfaces.items()
            if s.get("cron") or (s["hits"] >= min_hits and len(s["days"]) >= min_days)}
    out.append("SURFACES=%d (http=%d redirect=%d cron=%d) BELOW_THRESHOLD=%d"
               % (len(kept), sum(1 for k in kept if k.startswith("http ")),
                  sum(1 for k in kept if k.startswith("redirect ")),
                  sum(1 for k in kept if k.startswith("cron ")), len(surfaces) - len(kept)))
    for key in sorted(kept):
        s = kept[key]
        if s.get("cron"):
            out.append("  %s" % key)
        else:
            top_ua = max(s["ua"], key=s["ua"].get)
            out.append("  %s  hits=%d days=%d callers=%d statuses=%s ua=%s"
                       % (key, s["hits"], len(s["days"]), len(s["ips"]),
                          ",".join(str(x) for x in sorted(s["statuses"])), top_ua))
    if inventory is None:
        inventory = []
    bad = [i for i in inventory if not (i["glob"] and i["owner"] and i["check"])
           or i["fate"] not in FATES]
    if bad:
        out.extend("  INCOMPLETE inventory line %d: needs <glob> <owner> <keep|replace|drop> "
                   "<check or reason>" % i["line"] for i in bad)
        return "incomplete-inventory", out
    missing = []
    for key in sorted(kept):
        hits = [i for i in inventory if fnmatch.fnmatchcase(key, i["glob"])]
        for i in hits:
            i["seen"] += 1
        if not hits:
            missing.append(key)
    for key in surfaces:
        if key not in kept:
            for i in inventory:
                if fnmatch.fnmatchcase(key, i["glob"]):
                    i["seen"] += 1
    out.append("INVENTORY_LINES=%d UNINVENTORIED=%d" % (len(inventory), len(missing)))
    if missing:
        out.append("  # skeleton to complete (owner, fate, check), then pass it as --inventory:")
        out.extend("  %s\t<owner>\t<keep|replace|drop>\t<check after cutover>" % k
                   for k in missing[:LIST_CAP])
        if len(missing) > LIST_CAP:
            out.append("  … and %d more" % (len(missing) - LIST_CAP))
        return "uninventoried", out
    unseen = [i for i in inventory if i["seen"] == 0 and i["fate"] in ("keep", "replace")]
    if unseen:
        out.extend("  UNSEEN line %d: %s (%s) — not in the logs or crontabs read"
                   % (i["line"], i["glob"], i["fate"]) for i in unseen)
        return "unseen-inventory", out
    return "inventoried", out


def main(argv):
    try:
        if not argv or argv[0] != "scan":
            raise BadArgs("usage: access_surfaces.py scan (--log f)… [--crontab f]… "
                          "[--families f] [--inventory f]")
        logs, crons, syscrons, skips = [], [], [], []
        opts = {"--min-hits": "2", "--min-days": "2", "--min-log-days": "7"}
        include_errors = False
        rest = argv[1:]
        i = 0
        while i < len(rest):
            arg = rest[i]
            if arg == "--include-errors":
                include_errors = True
                i += 1
                continue
            if i + 1 >= len(rest):
                raise BadArgs("%s needs a value" % arg)
            val = rest[i + 1]
            if arg == "--log":
                if os.path.isdir(val):
                    logs.extend(os.path.join(val, f) for f in sorted(os.listdir(val))
                                if not f.startswith(".") and os.path.isfile(os.path.join(val, f)))
                else:
                    logs.append(val)
            elif arg == "--crontab":
                crons.append(val)
            elif arg == "--system-crontab":
                syscrons.append(val)
            elif arg == "--skip":
                skips.append(val)
            elif arg in ("--families", "--inventory", "--min-hits", "--min-days", "--min-log-days"):
                opts[arg] = val
            else:
                raise BadArgs("unknown option %s" % arg)
            i += 2
        if not logs and not crons and not syscrons:
            raise BadArgs("give at least one --log, --crontab or --system-crontab")
        try:
            min_hits, min_days = int(opts["--min-hits"]), int(opts["--min-days"])
            min_log_days = int(opts["--min-log-days"])
        except ValueError:
            raise BadArgs("--min-hits, --min-days and --min-log-days take numbers")
        page_rx = []
        if "--families" in opts:
            with open_text(opts["--families"]) as fh:
                for number, line in enumerate(fh, 1):
                    line = line.rstrip("\n")
                    if not line.strip() or line.lstrip().startswith("#"):
                        continue
                    cols = line.split("\t")
                    if len(cols) < 2:
                        raise BadArgs("%s:%d: expected <family> <TAB> <regex>"
                                      % (opts["--families"], number))
                    page_rx.append(re.compile(cols[1]))
        skip_rx = [re.compile(s) for s in skips]
        inventory = read_inventory(opts["--inventory"]) if "--inventory" in opts else None

        def log_lines():
            for path in logs:
                with open_text(path) as fh:
                    for line in fh:
                        yield line

        cron_entries = []
        for paths, system in ((crons, False), (syscrons, True)):
            for path in paths:
                with open_text(path) as fh:
                    cron_entries += [c for c in (cron_command(l, system) for l in fh) if c]
        days = set()
        parsed, unparsed, surfaces = scan(log_lines(), cron_entries, page_rx, skip_rx,
                                          include_errors, days)
    except (BadArgs, re.error) as exc:
        print("STATUS: bad-args (%s)" % exc)
        return 1
    status, report = verdict(parsed, unparsed, surfaces, inventory, min_hits, min_days,
                             bool(logs), len(days), min_log_days)
    for line in report:
        print(line)
    reasons = {
        "no-coverage": "nothing was read",
        "bad-format": "the logs are not in combined, common or vhost_combined format — nothing they "
                      "say can be trusted",
        "uninventoried": "third parties call surfaces nobody owns — complete the inventory",
        "incomplete-inventory": "an inventory line misses its owner, fate or check",
        "unseen-inventory": "a surface to keep was never seen — widen the log window or ask its caller",
        "inventoried": "every surface has an owner, a fate and a check",
    }
    print("STATUS: %s (%s)" % (status, reasons[status]))
    return 0 if status == "inventoried" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
