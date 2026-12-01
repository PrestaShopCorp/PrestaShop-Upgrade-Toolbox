#!/usr/bin/env python3
"""Stubbed tests for check-password-lineage.py — no container, no real PHP, no shop.

These cases exist to show the script going RED, not just green: a lineage check that cannot fail
would be worse than none, because it would authorise a cutover that invalidates every customer
password.

The target PHP is a fake executable whose output we choose, so three cases can be forced that a
real target would not hand us on demand:
  * the broken exec — the one a real run is most likely to hit, and the one a naive script
    reports as a skip;
  * a verifier that accepts anything, which a positive-only probe would call a pass;
  * 🔴 the STALE EFFECTIVE KEY: the configuration file holds the right key and PHP resolves a
    different one. That is what a `cp -p` restore of parameters.php does on 9, because the
    cached var/cache/<env>/appParameters.php is only refreshed on a newer mtime. The file-level
    check goes green on it, which is exactly why the effective-key check exists.

Run: python3 -I test_check_password_lineage.py
"""
import hashlib
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SUT = os.path.join(HERE, "..", "scripts", "check-password-lineage.py")
KEY = "a" * 32
OTHER = "b" * 32
KEY_SHA = hashlib.sha256(KEY.encode()).hexdigest()
OTHER_SHA = hashlib.sha256(OTHER.encode()).hexdigest()


def status_of(out):
    found = re.findall(r"^STATUS: ([a-z0-9-]+)", out, re.M)
    return found[-1] if found else None


class Lineage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.src = os.path.join(self.tmp, "settings.inc.php")
        self.tgt = os.path.join(self.tmp, "parameters.php")
        self.php = os.path.join(self.tmp, "fake-php.py")
        self.source(KEY)
        self.target(KEY)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def source(self, key):
        with open(self.src, "w") as fh:
            fh.write("<?php\n%sdefine('_COOKIE_IV_', 'iviviviv');\n"
                     % ("define('_COOKIE_KEY_', '%s');\n" % key if key else ""))

    def target(self, key):
        with open(self.tgt, "w") as fh:
            fh.write("<?php return array(\n%s  'cookie_iv' => 'iviviviv',\n);\n"
                     % ("  'cookie_key' => '%s',\n" % key if key else ""))

    def fake_php(self, prints, rc=0):
        """What the target's PHP answers, and its exit code."""
        with open(self.php, "w") as fh:
            fh.write("import sys\nsys.stdout.write(%r)\nsys.exit(%d)\n"
                     % (prints + "\n" if prints else "", rc))

    def run_sut(self, *args, php=True):
        argv = [sys.executable, SUT, "--source-config", self.src, "--target-config", self.tgt]
        if php:
            argv += ["--target-php", "%s %s" % (shlex.quote(sys.executable), shlex.quote(self.php))]
        proc = subprocess.run(argv + list(args), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return proc.returncode, proc.stdout.decode()

    def expect(self, status, rc, *args, **kw):
        code, out = self.run_sut(*args, **kw)
        self.assertEqual((status_of(out), code), (status, rc), out)
        return out

    # --- The green path, and it must be the ONLY green one ---
    def test_keys_match_and_e2e_proves_it(self):
        self.fake_php("GOOD=1 BAD=0 EFF=%s" % KEY_SHA)
        out = self.expect("ok", 0)
        self.assertIn("E2E=passed", out)
        self.assertNotIn(KEY, out)                 # the secret is never printed

    # --- 🔴 The failure this control exists for ---
    def test_keys_differ_in_the_file(self):
        self.target(OTHER)
        self.fake_php("GOOD=1 BAD=0 EFF=%s" % OTHER_SHA)
        self.expect("keys-differ", 1)

    # --- 🔴 The failure the FILE check cannot see: right file, wrong key in force ---
    def test_stale_effective_key(self):
        self.fake_php("GOOD=1 BAD=0 EFF=%s" % OTHER_SHA)
        out = self.expect("effective-key-differs", 1)
        # A target hashing AND verifying with its own key answers GOOD=1 whatever the lineage.
        self.assertIn("EFFECTIVE_KEY_MATCH=0", out)

    # --- Missing inputs must not read as "nothing wrong" ---
    def test_source_key_absent(self):
        self.source("")
        self.expect("source-key-missing", 1, php=False)

    def test_target_key_absent(self):
        self.target("")
        self.expect("target-key-missing", 1, php=False)

    # --- The verifier's own failures ---
    def test_verifier_rejects_legacy(self):
        self.fake_php("GOOD=0 BAD=0 EFF=%s" % KEY_SHA)
        self.expect("e2e-failed", 1)

    def test_verifier_accepts_anything(self):
        self.fake_php("GOOD=1 BAD=1 EFF=%s" % KEY_SHA)
        self.expect("e2e-failed", 1)

    # --- 🔴 A broken exec is a FAILURE, never a skip ---
    def test_broken_exec(self):
        self.fake_php("PHP Fatal error: could not open input file", 255)
        self.expect("e2e-failed", 1)

    def test_empty_answer(self):
        self.fake_php("")
        self.expect("e2e-failed", 1)

    def test_missing_php_command(self):
        proc = subprocess.run(
            [sys.executable, SUT, "--source-config", self.src, "--target-config", self.tgt,
             "--target-php", os.path.join(self.tmp, "no-such-php")],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        out = proc.stdout.decode()
        self.assertEqual((status_of(out), proc.returncode), ("e2e-failed", 1), out)

    def test_no_effective_key_reported(self):
        # (c) alone would be a tautology, so this fails too.
        self.fake_php("GOOD=1 BAD=0")
        self.expect("e2e-failed", 1)

    # --- The only legitimate downgrade is explicit, and it says so ---
    def test_explicit_no_e2e(self):
        # A file-level check only: never the status the gate expects (ok).
        out = self.expect("file-only", 0, "--no-e2e", php=False)
        self.assertIn("E2E=skipped", out)
        self.assertIn("SKIPPED on request", out)

    # --- Bad arguments ---
    def test_bad_args(self):
        for argv in (["--nope"], [], ["--source-config", os.path.join(self.tmp, "nope.php"),
                                      "--target-config", self.tgt]):
            proc = subprocess.run([sys.executable, SUT] + argv, stdout=subprocess.PIPE)
            out = proc.stdout.decode()
            self.assertEqual((status_of(out), proc.returncode), ("bad-args", 1), out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
