#!/usr/bin/env python3
"""Write a blank, valid PrestaShop 9 module — the skeleton a rewrite starts from.

The agent then writes the real logic into it (hooks, data, controllers), following
references/module-standards.md. The skeleton holds what is easy to get wrong and breaks only later:
the folder, the file and the `name` property equal and lower case; the `_PS_VERSION_` guard in
every PHP file; an `index.php` in every folder; the PSR-4 autoloader the `src/` classes need
(without it the back office answers 500); `ps_versions_compliancy` from 9.0.0; and, with
--admin-controller, a back-office controller on PrestaShop 9's base class,
`PrestaShopAdminController`, with the `#[AdminSecurity]` attribute.

Usage:
  scaffold_module.py <name> "<Display name>" --dest <modules dir>
                     [--author "<who maintains it>"] [--admin-controller]

  <name>   the module's identity and folder: lower case, starting with a letter, [a-z0-9], at
           least 3 characters
  --dest   the folder that holds the modules (the project's modules/); the module is written in
           <dest>/<name>

STATUS values:
    bad-args — missing or invalid argument
    exists   — <dest>/<name> is already there; nothing was written
    ok       — the skeleton is written (its files listed)

Exit code: 0 for ok, 1 otherwise.
"""
import os
import re
import sys

NAME = re.compile(r"^[a-z][a-z0-9]{2,}$")

GUARD = "<?php\nheader('Location: ../');\nexit;\n"

MAIN = '''<?php
/**
 * {display} — rewritten for PrestaShop 9.
 * The specification is in the project's migration/02-modules.md.
 */
if (!defined('_PS_VERSION_')) {{
    exit;
}}

// Required as soon as the module ships classes under src/: without it the Symfony container
// cannot load them and the back office answers 500.
require_once __DIR__ . '/vendor/autoload.php';

class {klass} extends Module
{{
    public function __construct()
    {{
        $this->name = '{name}';
        $this->tab = 'front_office_features';
        $this->version = '1.0.0';
        $this->author = '{author}';
        $this->need_instance = 0;
        $this->ps_versions_compliancy = ['min' => '9.0.0', 'max' => _PS_VERSION_];
        $this->bootstrap = true;

        parent::__construct();

        $this->displayName = $this->trans('{display}', [], 'Modules.{klass}.Admin');
        $this->description = $this->trans('{display}', [], 'Modules.{klass}.Admin');
    }}

    public function isUsingNewTranslationSystem()
    {{
        return true;
    }}

    public function install()
    {{
        // Keep install() and uninstall() symmetric: every hook, tab, table and configuration key
        // added here is removed below (parent::uninstall() unregisters the hooks).
        return parent::install()
            && $this->registerHook('displayBeforeBodyClosingTag');
    }}

    public function uninstall()
    {{
        return parent::uninstall();
    }}

    /**
     * Placeholder hook — replace it with the hooks of the specification.
     */
    public function hookDisplayBeforeBodyClosingTag(array $params)
    {{
        return '';
    }}
}}
'''

AUTOLOAD = '''<?php
if (!defined('_PS_VERSION_')) {{
    exit;
}}
// Minimal PSR-4 autoloader for src/ — replace it with `composer dump-autoload` when the module
// gets a composer.json. chr(92) is the namespace separator.
spl_autoload_register(function ($class) {{
    $prefix = 'PrestaShop' . chr(92) . 'Module' . chr(92) . '{klass}' . chr(92);
    if (strncmp($prefix, $class, strlen($prefix)) !== 0) {{
        return;
    }}
    $file = __DIR__ . '/../src/' . str_replace(chr(92), '/', substr($class, strlen($prefix))) . '.php';
    if (is_file($file)) {{
        require $file;
    }}
}});
'''

SERVICES = '''services:
  _defaults:
    public: true
  # The module's services. A back-office controller is a service tagged
  # controller.service_arguments.
'''

SERVICES_ADMIN = '''
  PrestaShop\\Module\\{klass}\\Controller\\Admin\\ConfigController:
    autowire: true
    autoconfigure: true
    tags: ['controller.service_arguments']
'''

ROUTES = '''admin_{name}_config:
  path: /{name}/config
  methods: [GET, POST]
  defaults:
    _controller: 'PrestaShop\\Module\\{klass}\\Controller\\Admin\\ConfigController::indexAction'
    _legacy_controller: Admin{klass}Config
    _legacy_link: Admin{klass}Config
'''

CONTROLLER = '''<?php

declare(strict_types=1);

namespace PrestaShop\\Module\\{klass}\\Controller\\Admin;

if (!defined('_PS_VERSION_')) {{
    exit;
}}

use PrestaShopBundle\\Controller\\Admin\\PrestaShopAdminController;
use PrestaShopBundle\\Security\\Attribute\\AdminSecurity;
use Symfony\\Component\\HttpFoundation\\Response;

class ConfigController extends PrestaShopAdminController
{{
    /**
     * Settings page — replace with the form of the specification.
     */
    #[AdminSecurity("is_granted('read', request.get('_legacy_controller'))")]
    public function indexAction(): Response
    {{
        return new Response('{display}');
    }}
}}
'''


class BadArgs(Exception):
    pass


def parse(argv):
    opts, pos, i = {"--author": "", "--admin-controller": False}, [], 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--admin-controller":
            opts[arg] = True
        elif arg in ("--dest", "--author"):
            if i + 1 >= len(argv):
                raise BadArgs("%s needs a value" % arg)
            opts[arg] = argv[i + 1]
            i += 1
        elif arg.startswith("--"):
            raise BadArgs("unknown option %s" % arg)
        else:
            pos.append(arg)
        i += 1
    if len(pos) != 2:
        raise BadArgs('usage: scaffold_module.py <name> "<Display name>" --dest <dir>')
    name, display = pos
    if not NAME.match(name):
        raise BadArgs("name %r: lower case, a letter first, [a-z0-9], at least 3 characters — it "
                      "is the folder and the module's identity" % name)
    if not opts.get("--dest") or not os.path.isdir(opts["--dest"]):
        raise BadArgs("--dest must be an existing folder (the project's modules/)")
    if "'" in display or "'" in opts["--author"]:
        raise BadArgs("display name and author cannot hold a single quote")
    return name, display, opts


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def main(argv):
    try:
        name, display, opts = parse(argv)
    except BadArgs as exc:
        print("STATUS: bad-args (%s)" % exc)
        return 1
    root = os.path.join(opts["--dest"], name)
    if os.path.exists(root):
        print("STATUS: exists (%s is already there; nothing was written)" % root)
        return 1
    admin = opts["--admin-controller"]
    klass = name[0].upper() + name[1:]
    values = {"name": name, "klass": klass, "display": display,
              "author": opts["--author"] or "<who maintains it>"}
    files = {
        name + ".php": MAIN.format(**values),
        "vendor/autoload.php": AUTOLOAD.format(**values),
        "config/services.yml": SERVICES + (SERVICES_ADMIN.format(**values) if admin else ""),
    }
    if admin:
        files["config/routes.yml"] = ROUTES.format(**values)
        files["src/Controller/Admin/ConfigController.php"] = CONTROLLER.format(**values)
    for rel, text in files.items():
        write(os.path.join(root, rel), text)
    # An index.php guard in every folder of the module.
    for folder, _, _ in os.walk(root):
        guard = os.path.join(folder, "index.php")
        if not os.path.exists(guard):
            write(guard, GUARD)
    written = sorted(os.path.relpath(os.path.join(d, f), root)
                     for d, _, fs in os.walk(root) for f in fs)
    print("MODULE=%s CLASS=%s ADMIN_CONTROLLER=%s" % (name, klass, "yes" if admin else "no"))
    for rel in written:
        print("  %s" % rel)
    print("DEST=%s" % root)
    print("STATUS: ok (skeleton written; write the specification's logic into it)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
