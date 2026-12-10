#!/usr/bin/env python3
"""Build, check, deploy and enable the child theme that reproduces the old storefront.

The new front is a child theme of hummingbird, the default theme of PrestaShop 9: it carries only
what differs from its parent (templates of the pages it reproduces, the brand CSS), so a parent
update never erases it, and enabling the parent again undoes it at once. Its source is a folder of
the shop's project, versioned with the code; this script never edits it on the shop.

  scaffold  writes the skeleton: config/theme.yml with top-level keys only (the parent/child merge
            of theme.yml is shallow — a partial meta: or theme_settings: block in the child would
            wipe the parent's and invalidate the theme), assets/css/custom.css with the two
            colour levels hummingbird needs, and one template per reproduced page, each carrying
            its marker data-mt-page="<page>" that verify_theme.py looks for on the served page.
  lint      reads the folder before it leaves the machine, for what would pass every HTTP check
            and still be wrong:
              * an absolute URL to a host not allowed — the old domain, the reference copy, a
                localhost or a staging name: the theme works where it was built and points
                elsewhere in production. Links are Smarty ({$urls…}, {url …}), assets relative;
              * a palette colour missing from custom.css, verbatim — the recolour is done by
                these values;
              * no component-level colour for .btn-primary (--bs-btn-bg): a :root override does
                not reach Bootstrap's buttons, and the add-to-cart button stays the parent's blue.
  deploy    replaces themes/<name>/ on the shop with the folder (a file removed from the source
            disappears from the shop), copies the parent's preview.png if the child has none, and
            purges the compiled Smarty templates. Run through --shell-cmd, a shell that runs where
            the shop's files are (sh -s locally, docker exec -i <app> sh -s for a container): the
            same path for a local copy, a container or a remote host.
  enable    switches the shop to the theme with bin/console prestashop:theme:enable. When the
            console dies on "Cannot build Language context" (the command prepares no language
            context), it drives the ThemeManager itself on a booted kernel, forced — unforced, the
            manager stops at the permission gate without a word. Database state: replay this
            command after every reload of the database (the transplant, the day of the cutover).

Usage:
  child_theme.py scaffold --dir <theme dir> [--display-name <name>]
                          [--pages home,category,product,cms]
  child_theme.py lint     --dir <theme dir> --palette "#hex,#hex,…" [--allow "<host> …"]
  child_theme.py deploy   --dir <theme dir> --root <shop root> [--shell-cmd <cmd>] [--owner <user>]
  child_theme.py enable   --name <theme> --php-cmd <cmd> --root <shop root>

  --dir      the theme's source folder; its last component is the theme's name ([a-z0-9_-])
  --allow    hosts an absolute URL may name (a CDN of fonts the merchant decided to keep…)
  --root     the shop's document root as the shell or PHP sees it
  --php-cmd  runs PHP where the shop is (php, or docker exec -i -u www-data <app> php). It must
             pass standard input on to PHP: enable's fallback is sent that way, and docker exec
             without -i drops it.
  Commands are split like a shell command line (quotes respected), never run through a shell.

STATUS values:
  bad-args    — missing argument, a theme name that is not a slug, no shell, no theme folder
  exists      — scaffold: the folder already holds files (nothing written)
  scaffolded  — scaffold: the skeleton was written
  issues      — lint: at least one finding (listed)
  clean       — lint: nothing found
  failed      — deploy or enable: the shop refused (its output printed)
  deployed    — deploy: the theme is in place and the Smarty cache purged
  enabled     — enable: the shop uses the theme
"""
import base64
import io
import os
import re
import shlex
import subprocess
import sys
import tarfile

SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
URL = re.compile(r"(?:https?:)?//([A-Za-z0-9.-]+\.[A-Za-z]{2,}|localhost|\d+\.\d+\.\d+\.\d+)"
                 r"(?::\d+)?[/\"')\s]")
TEXT_EXT = (".tpl", ".css", ".js", ".yml", ".yaml", ".html", ".json", ".svg")
SKIP = (".git", "node_modules", "__pycache__")
PAGES = {
    "home": ("index.tpl", "{extends file='parent:index.tpl'}\n\n"
             "{block name='page_content'}\n  <div class=\"mt-home\" data-mt-page=\"home\">\n"
             "    {* The home of the old shop, section by section, from the validated HTML "
             "template. *}\n    {$smarty.block.parent}\n  </div>\n{/block}\n"),
    "category": ("catalog/listing/category.tpl",
                 "{extends file='parent:catalog/listing/category.tpl'}\n\n"
                 "{* Own product_list_header whole (never prepend + display:none): exactly one "
                 "<h1>. *}\n{block name='product_list_header'}\n"
                 "  <div class=\"mt-category\" data-mt-page=\"category\">\n"
                 "    {$smarty.block.parent}\n  </div>\n{/block}\n"),
    "product": ("catalog/product.tpl", "{extends file='parent:catalog/product.tpl'}\n\n"
                "{* Graft with append / prepend: the buy block (variants, quantity, add to cart) "
                "is never rewritten. *}\n{block name='content' prepend}\n"
                "  <span class=\"mt-product\" data-mt-page=\"product\" hidden></span>\n{/block}\n"),
    "cms": ("cms/page.tpl", "{extends file='parent:cms/page.tpl'}\n\n"
            "{block name='cms_content' prepend}\n"
            "  <span class=\"mt-cms\" data-mt-page=\"cms\" hidden></span>\n{/block}\n"),
}
CUSTOM_CSS = """/* Brand of the old shop, reproduced. Loaded after the parent's CSS (custom.css, end of the
   cascade). Every colour below is TAKEN from the old shop (capture.py, identity.json), verbatim,
   and appears here as written in the palette: `child_theme.py lint --palette` checks it. */

:root {
  /* the template tokens (HTML templates and this file use the same names) */
  --v-primary: #000000;          /* replace: the interface colour of the old shop */
  --v-primary-rgb: 0, 0, 0;
  --v-accent: #000000;           /* replace: its call-to-action colour */
  --v-accent-rgb: 0, 0, 0;
  --v-ink: #222222;
  --v-surface-1: #ffffff;
}

/* Level 1 — Bootstrap variables at :root (links, utilities, badges) */
:root, [data-bs-theme=light] {
  --bs-primary: var(--v-primary);
  --bs-primary-rgb: var(--v-primary-rgb);
  --bs-link-color: var(--v-primary);
  --bs-link-color-rgb: var(--v-primary-rgb);
}

/* Level 2 — component variables: Bootstrap bakes literal colours into each component, which a
   :root override never reaches. The add-to-cart button is .btn-primary. */
.btn-primary {
  --bs-btn-bg: var(--v-accent);
  --bs-btn-border-color: var(--v-accent);
  --bs-btn-hover-bg: var(--v-primary);
  --bs-btn-hover-border-color: var(--v-primary);
  --bs-btn-active-bg: var(--v-primary);
  --bs-btn-active-border-color: var(--v-primary);
  --bs-btn-disabled-bg: var(--v-accent);
  --bs-btn-disabled-border-color: var(--v-accent);
  --bs-btn-focus-shadow-rgb: var(--v-accent-rgb);
}
.btn-outline-primary {
  --bs-btn-color: var(--v-primary);
  --bs-btn-border-color: var(--v-primary);
  --bs-btn-hover-bg: var(--v-primary);
  --bs-btn-hover-border-color: var(--v-primary);
  --bs-btn-active-bg: var(--v-primary);
}
.pagination { --bs-pagination-active-bg: var(--v-primary); --bs-pagination-active-border-color: var(--v-primary); }
.form-check-input:checked { background-color: var(--v-primary); border-color: var(--v-primary); }
"""
# Driving the ThemeManager when the console cannot: a booted kernel, an employee for the module
# hooks, the language id the console forgets, and enable() FORCED (an unforced call returns false at
# the permission gate, because the legacy context's employee holds no right).
FALLBACK = r"""<?php
chdir(getenv('MT_ROOT'));
require getenv('MT_ROOT') . '/config/config.inc.php';
$kernel = new AdminKernel('prod', false); $kernel->boot(); $GLOBALS['kernel'] = $kernel;
$ctx = Context::getContext();
if (!$ctx->employee) { $ctx->employee = new Employee(42); }
$container = PrestaShop\PrestaShop\Adapter\SymfonyContainer::getInstance();
$container->get(PrestaShop\PrestaShop\Core\Context\ContextBuilderPreparer::class)
  ->prepareLanguageId((int) Configuration::get('PS_LANG_DEFAULT'));
try {
  $ok = $container->get('prestashop.core.addon.theme.theme_manager')->enable(getenv('MT_THEME'), true);
  echo $ok ? "ENABLED\n" : "REFUSED\n";
} catch (Throwable $e) {
  echo get_class($e) . ': ' . $e->getMessage() . "\n";
}
"""


class Stop(Exception):
    def __init__(self, status, reason):
        super().__init__(status)
        self.status, self.reason = status, reason


def theme_dir(path, must_exist=True):
    path = os.path.abspath(path.rstrip("/"))
    name = os.path.basename(path)
    if not SLUG.match(name):
        raise Stop("bad-args", "the theme folder's name '%s' is not a slug ([a-z0-9_-])" % name)
    if must_exist and not os.path.isfile(os.path.join(path, "config", "theme.yml")):
        raise Stop("bad-args", "%s has no config/theme.yml — not a theme folder" % path)
    return path, name


def parent_of(path):
    with open(os.path.join(path, "config", "theme.yml"), encoding="utf-8") as fh:
        m = re.search(r"^parent:\s*['\"]?([a-z0-9_-]+)", fh.read(), re.M)
    return m.group(1) if m else ""


def files_of(path):
    for root, dirs, files in os.walk(path):
        dirs[:] = sorted(d for d in dirs if d not in SKIP)
        for f in sorted(files):
            if ".local." not in f:
                yield os.path.join(root, f)


def scaffold(opts):
    path, name = theme_dir(opts.get("--dir", ""), must_exist=False)
    if os.path.isdir(path) and os.listdir(path):
        raise Stop("exists", "%s already holds files — nothing written" % path)
    pages = [p.strip() for p in opts.get("--pages", "home,category,product,cms").split(",")
             if p.strip()]
    unknown = [p for p in pages if p not in PAGES]
    if unknown:
        raise Stop("bad-args", "unknown page(s) %s — one of %s" % (",".join(unknown),
                                                                   ",".join(PAGES)))
    display = opts.get("--display-name", name).replace('"', "'")
    files = {
        "config/theme.yml": "# Top-level keys only: the parent/child merge is shallow, a partial "
                            "meta: or\n# theme_settings: block here would wipe the parent's.\n"
                            "parent: hummingbird\nname: %s\ndisplay_name: \"%s\"\nversion: 1.0.0\n"
                            "author:\n  name: \"%s\"\n\nassets:\n  use_parent_assets: true\n"
                            % (name, display, display),
        "assets/css/custom.css": CUSTOM_CSS,
    }
    for page in pages:
        rel, body = PAGES[page]
        files["templates/" + rel] = body
    for rel, body in files.items():
        dest = os.path.join(path, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8") as fh:
            fh.write(body)
        print("WROTE %s" % os.path.relpath(dest, os.path.dirname(path)))
    return "scaffolded"


def lint(opts):
    path, name = theme_dir(opts.get("--dir", ""))
    palette = [c.strip().lower() for c in opts.get("--palette", "").split(",") if c.strip()]
    if not palette:
        raise Stop("bad-args", "--palette is required: the colours taken from the old shop, the "
                   "ones custom.css must carry verbatim")
    bad = [c for c in palette if not HEX.match(c)]
    if bad:
        raise Stop("bad-args", "palette colours are #rrggbb, got %s" % ",".join(bad))
    allow = {h.lower() for h in opts.get("--allow", "").split()}
    issues, scanned = [], 0
    for f in files_of(path):
        if not f.endswith(TEXT_EXT):
            continue
        scanned += 1
        rel = os.path.relpath(f, path)
        with open(f, encoding="utf-8", errors="replace") as fh:
            for n, line in enumerate(fh, 1):
                for m in URL.finditer(line + "\n"):
                    host = m.group(1).lower()
                    if host not in allow and not host.endswith(("w3.org", "schema.org")):
                        issues.append("%s:%d absolute URL to %s — use Smarty ({$urls…}, {url …}) "
                                      "or a relative path, or --allow it" % (rel, n, host))
    css_path = os.path.join(path, "assets", "css", "custom.css")
    css = open(css_path, encoding="utf-8").read().lower() if os.path.isfile(css_path) else ""
    if not css:
        issues.append("assets/css/custom.css is missing or empty")
    for color in palette:
        if css and color not in css:
            issues.append("custom.css does not carry %s verbatim" % color)
    if css and not re.search(r"\.btn-primary\s*\{[^}]*--bs-btn-bg\s*:", css):
        issues.append("custom.css sets no --bs-btn-bg on .btn-primary: the add-to-cart button "
                      "keeps the parent's colour")
    for issue in issues:
        print("  ISSUE %s" % issue)
    print("THEME=%s FILES=%d ISSUES=%d" % (name, scanned, len(issues)))
    if issues:
        raise Stop("issues", "%d finding(s) in %s" % (len(issues), name))
    return "clean"


def run(cmd, stdin, env=None):
    try:
        proc = subprocess.run(cmd, input=stdin, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              env=env)
    except OSError as exc:
        raise Stop("failed", "%s did not run: %s" % (cmd[0], exc))
    return proc.returncode, proc.stdout.decode("utf-8", "replace")


def deploy(opts):
    path, name = theme_dir(opts.get("--dir", ""))
    root = opts.get("--root", "")
    if not root:
        raise Stop("bad-args", "--root is required: the shop's document root as the shell sees it")
    owner = opts.get("--owner", "")
    if owner and not re.match(r"^[a-z_][a-z0-9_-]*(:[a-z_][a-z0-9_-]*)?$", owner):
        raise Stop("bad-args", "--owner is a user or user:group name")
    parent = parent_of(path)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for f in files_of(path):
            tar.add(f, arcname=os.path.relpath(f, path), recursive=False)
    payload = base64.encodebytes(buf.getvalue()).decode("ascii")
    q = shlex.quote
    target = "%s/themes/%s" % (root.rstrip("/"), name)
    script = "\n".join([
        "set -e",
        "test -d %s || { echo 'NO_THEMES_DIR %s'; exit 3; }" % (q(root + "/themes"),
                                                                 root + "/themes"),
        "rm -rf %s && mkdir -p %s" % (q(target + ".new"), q(target + ".new")),
        "base64 -d > %s <<'MT_PAYLOAD'" % q(target + ".tar"),
        payload.rstrip("\n"),
        "MT_PAYLOAD",
        "tar -xf %s -C %s && rm -f %s" % (q(target + ".tar"), q(target + ".new"),
                                          q(target + ".tar")),
        ("[ -f %s ] || cp %s %s 2>/dev/null || true" % (
            q(target + ".new/preview.png"), q("%s/themes/%s/preview.png" % (root, parent)),
            q(target + ".new/preview.png"))) if parent else ":",
        "rm -rf %s && mv %s %s" % (q(target), q(target + ".new"), q(target)),
        "rm -rf %s/var/cache/prod/smarty/compile/* %s/var/cache/prod/smarty/cache/*" % (
            q(root.rstrip("/")), q(root.rstrip("/"))),
        ("chown -R %s %s" % (q(owner), q(target))) if owner else ":",
        "echo DEPLOYED $(find %s -type f | wc -l)" % q(target),
    ]) + "\n"
    code, out = run(shlex.split(opts.get("--shell-cmd") or "sh -s"), script.encode("utf-8"))
    print(out.rstrip())
    if code != 0 or "DEPLOYED" not in out:
        raise Stop("failed", "the shell did not deploy %s (exit %d)" % (name, code))
    print("THEME=%s TARGET=%s" % (name, target))
    return "deployed"


def enable(opts):
    name, php, root = opts.get("--name", ""), opts.get("--php-cmd", ""), opts.get("--root", "")
    if not SLUG.match(name):
        raise Stop("bad-args", "--name is the theme's name, a slug")
    if not php or not root:
        raise Stop("bad-args", "--php-cmd and --root are required")
    cmd = shlex.split(php)
    code, out = run(cmd + ["%s/bin/console" % root.rstrip("/"), "prestashop:theme:enable", name,
                           "--env=prod"], None)
    if "[OK]" in out:
        print("ENABLED_BY=console")
        return "enabled"
    print(out.rstrip()[-1500:])
    if "Language context" not in out:
        raise Stop("failed", "bin/console refused to enable %s" % name)
    # The variables reach PHP through the environment of the command, which a docker exec does not
    # forward: they are set inside the script instead.
    code = FALLBACK.replace("getenv('MT_ROOT')", repr(root.rstrip("/"))).replace(
        "getenv('MT_THEME')", repr(name))
    rc, out = run(cmd, code.encode("utf-8"))
    print(out.rstrip()[-1500:])
    if not out.strip():
        raise Stop("failed", "the ThemeManager fallback printed nothing: does --php-cmd pass "
                             "standard input on to PHP? docker exec needs -i")
    if "ENABLED" not in out.split():
        raise Stop("failed", "the ThemeManager fallback did not enable %s either" % name)
    print("ENABLED_BY=theme-manager (the console hit the language-context gap)")
    return "enabled"


def main(argv):
    commands = {"scaffold": scaffold, "lint": lint, "deploy": deploy, "enable": enable}
    if not argv or argv[0] not in commands:
        raise Stop("bad-args", "give a command: %s" % ", ".join(commands))
    names = ("--dir", "--display-name", "--pages", "--palette", "--allow", "--root",
             "--shell-cmd", "--owner", "--name", "--php-cmd")
    opts, i = {}, 1
    while i < len(argv):
        if argv[i] not in names or i + 1 >= len(argv):
            raise Stop("bad-args", "unexpected argument %s" % argv[i])
        opts[argv[i]] = argv[i + 1]
        i += 2
    if argv[0] in ("scaffold", "lint", "deploy") and not opts.get("--dir"):
        raise Stop("bad-args", "--dir is required")
    return commands[argv[0]](opts)


if __name__ == "__main__":
    try:
        status = main(sys.argv[1:])
    except Stop as stop:
        print("STATUS: %s (%s)" % (stop.status, stop.reason))
        sys.exit(1)
    print("STATUS: %s" % status)
    sys.exit(0)
