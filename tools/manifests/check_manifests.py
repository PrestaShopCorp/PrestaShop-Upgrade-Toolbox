#!/usr/bin/env python3
"""Check that every agent host's manifest points at the same plugin, and at something.

WHY THIS EXISTS
---------------
The repository installs into several coding agents, each through its own manifest: Claude Code
(`.claude-plugin/`), Cursor (`.cursor-plugin/`) and Codex (`.codex-plugin/`, `.agents/plugins/`);
`npx skills` reads `skills/` and Gemini CLI a copy of it in `.agents/skills/`, with no manifest.
Each manifest is a few lines nobody runs on this machine, and each fails silently:

  * a `skills` path that points nowhere installs an empty plugin on that host — no error, no skill;
  * a version left behind on one host means that host never offers the update;
  * a SKILL.md outside the Agent Skills format (agentskills.io/specification) — a name that is
    not the folder's, or a description over 1,024 characters — may be skipped by a host that
    checks the format, while the host this repository is tried on loads it.

Usage:
  check_manifests.py [<plugin root>]      (default: the repository this script lives in)

STATUS values:
    unreadable     — a manifest is missing or is not valid JSON (listed)
    no-skills      — a manifest's skills path holds no SKILL.md, or not the same skills as skills/
    bad-skill      — a SKILL.md's name or description breaks the Agent Skills format (listed)
    drift          — name, version or description differ between manifests (listed)
    consistent     — every manifest names the same plugin and points at the full skill set

Exit code: 0 for consistent, 1 otherwise.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))

PLUGIN_MANIFESTS = [
    ".claude-plugin/plugin.json",
    ".cursor-plugin/plugin.json",
    ".codex-plugin/plugin.json",
]
MARKETPLACES = [
    ".claude-plugin/marketplace.json",
    ".agents/plugins/marketplace.json",
]


def skill_names(path):
    """Names of the folders under `path` that hold a SKILL.md."""
    if not os.path.isdir(path):
        return set()
    return {d for d in os.listdir(path) if os.path.isfile(os.path.join(path, d, "SKILL.md"))}


NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def frontmatter(path):
    """name and description of a SKILL.md, a folded or multi-line value joined on one line."""
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    if not text.startswith("---"):
        return {}
    block = text.split("---", 2)[1]
    fields, key = {}, None
    for line in block.splitlines():
        m = re.match(r"^([A-Za-z][\w-]*):\s*(.*)$", line)
        if m:
            key = m.group(1)
            value = m.group(2).strip()
            fields[key] = "" if value in (">", "|", ">-", "|-") else value
        elif key and line.strip():
            fields[key] = (fields[key] + " " + line.strip()).strip()
    return fields


def skill_format(skills_dir, names):
    """One line per SKILL.md that breaks the Agent Skills format."""
    bad = []
    for folder in sorted(names):
        fields = frontmatter(os.path.join(skills_dir, folder, "SKILL.md"))
        name, description = fields.get("name", ""), fields.get("description", "")
        if name != folder or len(name) > 64 or not NAME.match(name):
            bad.append("%s: name %r must be the folder's name, lowercase words joined by single "
                       "hyphens, at most 64 characters" % (folder, name))
        if not 1 <= len(description) <= 1024:
            bad.append("%s: description of %d characters, the format allows 1 to 1024"
                       % (folder, len(description)))
    return bad


def check(root):
    """Return (status, detail lines)."""
    loaded = {}
    bad = []
    for rel in PLUGIN_MANIFESTS + MARKETPLACES:
        try:
            with open(os.path.join(root, rel), encoding="utf-8") as fh:
                loaded[rel] = json.load(fh)
        except (OSError, ValueError) as exc:
            bad.append("%s: %s" % (rel, exc))
    if bad:
        return "unreadable", bad

    reference = skill_names(os.path.join(root, "skills"))
    if not reference:
        return "no-skills", ["skills/ holds no SKILL.md"]
    bad = skill_format(os.path.join(root, "skills"), reference)
    if bad:
        return "bad-skill", bad
    for rel in PLUGIN_MANIFESTS:
        declared = loaded[rel].get("skills")
        if declared is None:
            continue
        found = skill_names(os.path.normpath(os.path.join(root, declared)))
        if found != reference:
            return "no-skills", ["%s: skills %r holds %d of the %d skills of skills/"
                                 % (rel, declared, len(found & reference), len(reference))]

    fields = {}
    for rel in PLUGIN_MANIFESTS:
        for key in ("name", "version", "description"):
            fields.setdefault(key, {})[rel] = loaded[rel].get(key)
    for rel in MARKETPLACES:
        entries = loaded[rel].get("plugins") or [{}]
        for key in ("name", "version", "description"):
            fields[key]["%s plugins[0]" % rel] = entries[0].get(key)
    drift = []
    for key, by_file in fields.items():
        if len(set(by_file.values())) > 1:
            drift.append("%s: %s" % (key, "; ".join("%s=%r" % kv for kv in by_file.items())))
    if drift:
        return "drift", drift

    longest = max(len(frontmatter(os.path.join(root, "skills", d, "SKILL.md"))["description"])
                  for d in reference)
    return "consistent", ["SKILLS=%d" % len(reference), "LONGEST_DESCRIPTION=%d/1024" % longest,
                          "MANIFESTS=%d" % len(loaded)]


def main(argv):
    root = argv[1] if len(argv) > 1 else DEFAULT_ROOT
    status, detail = check(root)
    for line in detail:
        print(line)
    print("STATUS: %s" % status)
    return 0 if status == "consistent" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
