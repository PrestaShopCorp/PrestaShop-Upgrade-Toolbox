#!/usr/bin/env python3
"""Prove that customer passwords survive the migration — the control that can kill one.

Why this exists: a legacy shop hashes passwords as md5(<cookie key> . <password>), so the salt
is the SHOP'S OWN cookie key. PrestaShop 9 still verifies that format and re-hashes to bcrypt
on the first successful login — but only if the cookie key is unchanged. A fresh install
generates a new one by default, and with a new key EVERY customer account becomes unusable,
repairable only by a mass password reset. See ../references/landing-the-data.md.

Verified in 9.1.4:
  src/Core/Crypto/Hashing.php  — checkHash($passwd, $hash, $staticSalt = _COOKIE_KEY_) walks
                                 bcrypt then md5($staticSalt . $passwd)
  classes/Customer.php         — getByEmail() re-hashes with $crypto->hash() and update()s the
                                 row when isFirstHash() is false, i.e. on the first login
  config/bootstrap.php         — define('_COOKIE_KEY_', $config['parameters']['cookie_key'])

THREE checks, deliberately of different strength:
  (b) FILE LEVEL — the target's cookie key and IV are identical to the LEGACY SHOP's, compared
      by fingerprint; the secret is never printed. Note the direction: comparing the target to
      the dump it was written from proves nothing, so the source of truth here is the legacy
      shop's own configuration file.
  (e) EFFECTIVE LEVEL — the key PHP actually RESOLVES on the target is the source's. This is
      not the same question as (b), and (b) cannot answer it:
        🔴 PS 9 caches app/config/parameters.php into var/cache/<env>/appParameters.php and only
           regenerates it when the file's mtime is NEWER (config/bootstrap.php). Restore that
           file with `cp -p`, `rsync -t`, or out of a backup that kept its timestamps — exactly
           what the rollback step of the cutover runbook prescribes — and the shop keeps serving
           the INSTALLER'S key while the file on disk reads correct. (b) goes green, the shop is
           broken. The probe therefore reports sha256(_COOKIE_KEY_) as PHP sees it and this
           script compares that digest to the source key's.
  (c) END TO END — a hash built with the SOURCE version's formula is accepted by the TARGET's
      own verifier, and a wrong password is rejected. It needs no customer password.
      (c) is only a proof BECAUSE (e) established that the key in force is the source's: a probe
      that hashes with the target's key and verifies with the target's key is a tautology, and
      that is the mistake this file used to make.

(c)+(e) can be skipped only EXPLICITLY, with --no-e2e: a control that quietly downgrades itself
when its dependency is missing is not a control (see prestashop-upgrade-toolbox-core,
references/control-self-audit.md).

Usage:
  check-password-lineage.py --source-config <file> --target-config <file>
                            [--target-php <command>] [--target-root <dir>] [--no-e2e]

  --source-config  legacy shop's settings file, the one defining _COOKIE_KEY_ / _COOKIE_IV_
  --target-config  target's parameters file, the one holding cookie_key / cookie_iv
  --target-php     command that runs PHP with access to the target (default: "php").
                   For a containerised target, pass the exec form your stack uses. It is split
                   like a shell command line (quotes respected), never run through a shell.
  --target-root    document root as that PHP sees it (default: /var/www/html)
  --no-e2e         run (b) only, and say so in the output

STATUS values:
  bad-args               — missing or unreadable argument
  source-key-missing     — no cookie key found in the source config
  target-key-missing     — no cookie key found in the target config
  keys-differ            — 🔴 lineage broken in the FILE: every customer password would be invalid
  effective-key-differs  — 🔴 the file is right but PHP resolves another key (stale parameters
                           cache, or another config file wins): the shop is broken anyway
  e2e-failed             — the key is right but the target does not accept a source-formula hash
  file-only              — --no-e2e: the file keys are identical, nothing else was checked. Not a
                           pass of the gate: a stale parameters cache passes this and breaks the shop
  ok                     — file key, effective key and the end-to-end proof all agree
"""
import hashlib
import os
import re
import shlex
import subprocess
import sys

# Legacy form:  define('_COOKIE_KEY_', '…');      Target form:  'cookie_key' => '…',
SRC = r"define\('%s',[ \t\r\f\v]*'([^'\n]*)'"
TGT = r"'%s'[ \t\r\f\v]*=>[ \t\r\f\v]*'([^'\n]*)'"
PROBE = r'''
require_once "%s/config/config.inc.php";
$h = new PrestaShop\PrestaShop\Core\Crypto\Hashing();
$plain  = "lineage-probe-not-a-real-password";
$legacy = md5(_COOKIE_KEY_ . $plain);
$good = $h->checkHash($plain, $legacy) ? 1 : 0;
$bad  = $h->checkHash("definitely-not-the-same", $legacy) ? 1 : 0;
echo "GOOD=" . $good . " BAD=" . $bad . " EFF=" . hash("sha256", _COOKIE_KEY_) . "\n";
'''


class Stop(Exception):
    def __init__(self, status, reason):
        super().__init__(status)
        self.status, self.reason = status, reason


def last(pattern, text):
    found = re.findall(pattern, text)
    return found[-1] if found else ""


def sha256(value):
    """Fingerprint of a secret: the secret itself is never printed."""
    return hashlib.sha256(value.encode("utf-8", "surrogateescape")).hexdigest()


def tail(text, n=5):
    for line in text.rstrip("\n").split("\n")[-n:]:
        print(line)


def main(argv):
    src = tgt = ""
    php, root, e2e, i = "php", "/var/www/html", True, 0
    while i < len(argv):
        arg = argv[i]
        value = argv[i + 1] if i + 1 < len(argv) else ""
        if arg == "--no-e2e":
            e2e = False
            i += 1
            continue
        if arg == "--source-config":
            src = value
        elif arg == "--target-config":
            tgt = value
        elif arg == "--target-php":
            php = value
        elif arg == "--target-root":
            root = value
        else:
            raise Stop("bad-args", "unknown option %s" % arg)
        i += 2
    if not src or not tgt:
        raise Stop("bad-args", "--source-config and --target-config are both required")
    texts = []
    for path in (src, tgt):
        if not os.path.isfile(path) or not os.access(path, os.R_OK):
            raise Stop("bad-args", "%s is not readable" % path)
        with open(path, encoding="utf-8", errors="surrogateescape") as fh:
            texts.append(fh.read())

    src_key, src_iv = last(SRC % "_COOKIE_KEY_", texts[0]), last(SRC % "_COOKIE_IV_", texts[0])
    tgt_key, tgt_iv = last(TGT % "cookie_key", texts[1]), last(TGT % "cookie_iv", texts[1])
    if not src_key:
        raise Stop("source-key-missing", "no _COOKIE_KEY_ in %s" % src)
    if not tgt_key:
        raise Stop("target-key-missing", "no cookie_key in %s" % tgt)

    src_sha = sha256(src_key)
    print("SOURCE_KEY_FP=%s" % src_sha[:12])
    print("TARGET_KEY_FP=%s" % sha256(tgt_key)[:12])
    print("KEY_MATCH=%d" % (src_key == tgt_key))
    # The IV never salted a password: report it, do not gate on it.
    print("IV_MATCH=%s" % (int(src_iv == tgt_iv) if src_iv and tgt_iv else "na"))
    if src_key != tgt_key:
        raise Stop("keys-differ", "the target's cookie key is not the source's — every customer "
                   "password would be invalid; reinstall the target with the source key before "
                   "going any further")

    if not e2e:
        print("EFFECTIVE_KEY=skipped")
        print("E2E=skipped")
        return "file-only", ("file keys identical; the EFFECTIVE key and the end-to-end proof were "
                      "SKIPPED on request — this is a check on a text file, not on the running "
                      "shop")

    # --- (e) + (c): through the target's own runtime and its own verifier ---
    # Positive AND negative: a verifier that accepts everything would pass a positive-only test.
    # EFF is a DIGEST of the key PHP resolved — the secret itself never leaves the target, and it
    # is never passed on a command line where the process table would show it. The root is
    # interpolated, not passed as an environment variable: an env var does not cross a container
    # exec unless the caller forwards it, and this must work with any exec form.
    try:
        proc = subprocess.run(shlex.split(php) + ["-r", PROBE % root], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT)
        out, rc = proc.stdout.decode("utf-8", "replace"), proc.returncode
    except OSError as exc:
        out, rc = str(exc), 127
    good, bad = last(r"GOOD=([01])", out), last(r"BAD=([01])", out)
    eff = last(r"EFF=([0-9a-f]{64})", out)

    # (e) first: without it, (c) is a tautology and proves only that the md5 fallback exists.
    if rc != 0 or not eff:
        print("EFFECTIVE_KEY=unreadable")
        tail(out)
        raise Stop("e2e-failed", "the probe did not run on the target, so neither the effective "
                   "key nor the end-to-end proof was obtained — this is a failure, not a skip")
    print("EFFECTIVE_KEY_FP=%s" % eff[:12])
    if eff != src_sha:
        print("EFFECTIVE_KEY_MATCH=0")
        raise Stop("effective-key-differs", "the configuration FILE holds the source's key, but "
                   "PHP resolves a different one — on 9 the usual cause is a stale "
                   "var/cache/<env>/appParameters.php, which is only refreshed when parameters.php "
                   "has a NEWER mtime: touch the file and clear that cache, then re-run")
    print("EFFECTIVE_KEY_MATCH=1")

    # A legacy-formula hash must be ACCEPTED, and a wrong password REJECTED. Anything else —
    # including no parseable answer at all, which is what a broken exec looks like — is a failure,
    # not a skip.
    if good != "1" or bad != "0":
        print("E2E=failed")
        tail(out)
        raise Stop("e2e-failed", "the target did not accept a source-formula hash, or accepted a "
                   "wrong password")
    print("E2E=passed")
    return "ok", None


if __name__ == "__main__":
    try:
        status, reason = main(sys.argv[1:])
    except Stop as stop:
        print("STATUS: %s (%s)" % (stop.status, stop.reason))
        sys.exit(1)
    print("STATUS: %s%s" % (status, " (%s)" % reason if reason else ""))
    sys.exit(0)
