#!/usr/bin/env python3
"""Capture SETS (many rows per declaration), not single cells. The other half of the capture
machinery, for the comparisons a hash cannot express.

Why this exists: collapsing a schema to an MD5 answers "different: yes/no". Against a fresh
install of the target version that answer is always "yes" — a real target carries every table
its modules created and every custom table the shop grew — and there is nothing to read. The
question that matters is a SET DIFFERENCE, and specifically the half that is a defect: present
in the vanilla reference, ABSENT from the target. See metrics/schema-sets.tsv.

Same refusals as capture-metrics.py, for the same reasons: an empty set aborts the capture,
because two empty sets compare as identical. On abort, only what this run wrote is removed — the
directory too when this run created it.

Usage: capture-sets.py --sets <file> --sql-cmd <command> --out <dir>
                       [--prefix <p>] [--schema <db>] [--label <text>] [--no-prelude]

  --sets     TSV declaration: <name><TAB><QUERY returning one value per row>
  --sql-cmd  command reading a query on stdin; split like a shell command line, never run
             through a shell
  --out      directory to write; one <name>.set per declaration, plus manifest.tsv

STATUS values:
  bad-args    — missing argument, unreadable declaration, unwritable directory
  no-sets     — the declaration is empty
  empty-set   — a query returned no row (listed, with the client's error): capture aborted
  ok          — every set captured
"""
import datetime
import os
import shlex
import shutil
import subprocess
import sys

PRELUDE = "SET SESSION group_concat_max_len=67108864;"
FLAGS = {"--no-prelude"}
OPTIONS = {"--sets", "--sql-cmd", "--out", "--prefix", "--schema", "--label"}


class Stop(Exception):
    def __init__(self, status, reason):
        super().__init__(status)
        self.status, self.reason = status, reason


def parse_args(argv):
    opts = {"--prefix": "ps_", "--schema": "prestashop"}
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg in FLAGS:
            opts[arg] = True
            i += 1
        elif arg in OPTIONS:
            opts[arg] = argv[i + 1] if i + 1 < len(argv) else ""
            i += 2
        else:
            raise Stop("bad-args", "unknown option %s" % arg)
    return opts


def declarations(path):
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\r\n").strip("\t")
            if not line or line.startswith("#"):
                continue
            name, _, query = line.partition("\t")
            yield name, query.strip("\t")


def run_query(cmd, payload):
    try:
        proc = subprocess.run(cmd, input=payload.encode("utf-8"), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE)
    except OSError as exc:
        return b"", str(exc).encode("utf-8")
    return proc.stdout, proc.stderr


def main(argv):
    opts = parse_args(argv)
    sets, sql_cmd, out = opts.get("--sets", ""), opts.get("--sql-cmd", ""), opts.get("--out", "")
    if not sets or not sql_cmd or not out:
        raise Stop("bad-args", "--sets, --sql-cmd and --out are all required")
    if not os.path.isfile(sets) or not os.access(sets, os.R_OK):
        raise Stop("bad-args", "%s is not readable" % sets)
    created = not os.path.isdir(out)
    try:
        os.makedirs(out, exist_ok=True)
    except OSError:
        raise Stop("bad-args", "%s is not writable" % out)

    cmd = shlex.split(sql_cmd)
    prelude = "" if opts.get("--no-prelude") else PRELUDE
    names, queries = [], []
    for name, query in declarations(sets):
        if not query:
            raise Stop("bad-args", "set '%s' has no query" % name)
        query = query.replace("@P@", opts["--prefix"]).replace("@SCHEMA@", opts["--schema"])
        names.append(name)
        queries.append(query)

    print("SETS_DECLARED=%d" % len(names))
    if not names:
        raise Stop("no-sets", "%s declares nothing" % sets)

    written = [os.path.join(out, "manifest.tsv")]
    manifest = ["# capture\t%s" % datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "# label\t%s" % (opts.get("--label") or "(none)"),
                "# declaration\t%s" % os.path.basename(sets)]
    for name, query in zip(names, queries):
        stdout, stderr = run_query(cmd, "%s %s;\n" % (prelude, query))
        rows = sorted({row for row in stdout.split(b"\n") if row})
        if not rows:
            print("EMPTY_SET=%s" % name)
            print("  client says:")
            said = [l for l in (stderr + stdout).decode("utf-8", "replace").splitlines()
                    if l.strip()]
            for line in said[:5]:
                print("    %s" % line)
            if created:
                shutil.rmtree(out, ignore_errors=True)
            else:
                for path in written:
                    if os.path.isfile(path):
                        os.remove(path)
            raise Stop("empty-set", "a set came back with no row — capture aborted and removed, "
                       "because two empty sets compare as identical")
        path = os.path.join(out, name + ".set")
        written.append(path)
        with open(path, "wb") as fh:
            fh.write(b"".join(row + b"\n" for row in rows))
        manifest.append("%s\t%d" % (name, len(rows)))
        print("SET=%s ROWS=%d" % (name, len(rows)))

    with open(written[0], "w", encoding="utf-8") as fh:
        fh.write("\n".join(manifest) + "\n")
    print("OUT=%s" % out)
    return "ok"


if __name__ == "__main__":
    try:
        status = main(sys.argv[1:])
    except Stop as stop:
        print("STATUS: %s (%s)" % (stop.status, stop.reason))
        sys.exit(1)
    print("STATUS: %s" % status)
    sys.exit(0)
