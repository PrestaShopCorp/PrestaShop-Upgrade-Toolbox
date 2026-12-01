#!/usr/bin/env python3
"""Tests for check_manifests — a copy of the repository's manifests in a temporary tree, broken
one way per test.

The cases that matter are the RED ones:

* `test_skills_path_to_nowhere` — a host whose manifest points at an empty folder installs nothing.
* `test_version_left_behind` — one host keeps the old version and never offers the update.
* `test_broken_json` — a manifest a host cannot read.
* `test_repository_is_consistent` — the real repository, as committed.

Run: python3 test_check_manifests.py
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..")))
import check_manifests as cm  # noqa: E402

REPO = cm.DEFAULT_ROOT


class Tree(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        for rel in cm.PLUGIN_MANIFESTS + cm.MARKETPLACES:
            dst = os.path.join(self.root, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy(os.path.join(REPO, rel), dst)
        for name in cm.skill_names(os.path.join(REPO, "skills")):
            os.makedirs(os.path.join(self.root, "skills", name))
            shutil.copy(os.path.join(REPO, "skills", name, "SKILL.md"),
                        os.path.join(self.root, "skills", name, "SKILL.md"))

    def tearDown(self):
        shutil.rmtree(self.root)

    def edit_json(self, rel, change):
        path = os.path.join(self.root, rel)
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        change(data)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)

    def status(self, root=None):
        with redirect_stdout(io.StringIO()):
            code = cm.main(["check_manifests.py", root or self.root])
        status, _ = cm.check(root or self.root)
        return status, code

    def test_copy_is_consistent(self):
        self.assertEqual(self.status(), ("consistent", 0))

    def edit_skill(self, name, old, new):
        path = os.path.join(self.root, "skills", name, "SKILL.md")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn(old, text)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text.replace(old, new, 1))

    def test_description_over_the_format_limit(self):
        # A host that checks the Agent Skills format may skip this skill without a word.
        self.edit_skill("prestashop-upgrade-toolbox-core", "description:", "description: " + "x" * 1024)
        self.assertEqual(self.status(), ("bad-skill", 1))

    def test_name_other_than_the_folder(self):
        self.edit_skill("prestashop-upgrade-toolbox-core", "name: prestashop-upgrade-toolbox-core",
                        "name: prestashop_upgrade_toolbox_core")
        self.assertEqual(self.status(), ("bad-skill", 1))

    def test_skills_path_to_nowhere(self):
        self.edit_json(".codex-plugin/plugin.json", lambda d: d.update(skills="./skill/"))
        self.assertEqual(self.status(), ("no-skills", 1))

    def test_skills_path_to_a_subset(self):
        self.edit_json(".codex-plugin/plugin.json",
                       lambda d: d.update(skills="./skills/prestashop-upgrade-toolbox-core/"))
        self.assertEqual(self.status(), ("no-skills", 1))

    def test_version_left_behind(self):
        self.edit_json(".cursor-plugin/plugin.json", lambda d: d.update(version="0.0.1"))
        self.assertEqual(self.status(), ("drift", 1))

    def test_marketplace_entry_left_behind(self):
        self.edit_json(".agents/plugins/marketplace.json",
                       lambda d: d["plugins"][0].update(name="other"))
        self.assertEqual(self.status(), ("drift", 1))

    def test_broken_json(self):
        with open(os.path.join(self.root, ".cursor-plugin/plugin.json"), "w") as fh:
            fh.write("{")
        self.assertEqual(self.status(), ("unreadable", 1))

    def test_no_skills_folder(self):
        shutil.rmtree(os.path.join(self.root, "skills"))
        self.assertEqual(self.status(), ("no-skills", 1))

    def test_repository_is_consistent(self):
        self.assertEqual(self.status(REPO), ("consistent", 0))


if __name__ == "__main__":
    unittest.main()
