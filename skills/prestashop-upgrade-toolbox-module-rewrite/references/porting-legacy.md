# Porting legacy behaviour to PrestaShop 9

The old shop's code is read to understand what it did. The rewrite is written for the target, from
the specification — a line-by-line translation of 1.6 code carries its bugs and its missing access
control along.

## An override → a hook, a service, or a front controller

`prestashop-upgrade-toolbox-audit/scripts/override-map.py` lists, per override, the methods it changes and
the diff of each against vanilla. For each method:

1. **What it adds**, in business terms (a price rule, an extra field, a filter, a side effect).
2. **Where the target lets a module do it**:
   - a side effect on save, validation or status change → an action hook
     (`actionObject<Class>AddAfter`, `actionValidateOrder`, `actionOrderStatusPostUpdate`…);
   - data shown on a page → a display hook, or `actionFrontControllerSetVariables`;
   - a calculation the core does (price, shipping cost, tax) → look for the hook the core calls at
     that point (`actionProductPriceCalculation` and its kind) before anything else; a calculation
     with no hook is a design choice for the merchant, written in the decision — never an
     override;
   - a whole page or an endpoint → a module front controller.
3. **What is dropped**: a rule nobody uses any more, with who decided.

**Columns an override added to a core table** (an ERP id on `customer`, a flag on `product`) arrive
with the data, but the target's `ObjectModel` does not know them: reading them through the object
returns nothing, writing them is dropped without an error. The rewrite reads and writes them by
SQL, or moves them to the module's own table — never through the core object.

## Hooks: which still exist

A 1.6 hook name can survive, survive under another name, or be gone. Measure it for every module
kept or rewritten:

```sql
-- on the source: the hooks a module is attached to
SELECT DISTINCT h.name FROM <prefix>hook_module hm
  JOIN <prefix>hook h ON h.id_hook = hm.id_hook
  JOIN <prefix>module m ON m.id_module = hm.id_module
 WHERE m.name = '<module>';

-- on a vanilla install of the target: the hook names, and the old names the core still resolves
SELECT name FROM <prefix>hook;
SELECT alias, name FROM <prefix>hook_alias;
```

A name found in `hook` is used as is. A name found as an `alias` is resolved by the core to the
new name — `displayProductButtons` → `displayProductAdditionalInfo`, `newOrder` →
`actionValidateOrder`, `top` → `displayTop` are three of the aliases a 9.2 install ships — but
the rewrite registers the new name. A name in neither has no successor by name: the replacement is
a design choice, written in the decision.

Three cases a name check gets wrong:

- **Dynamic hooks** — `actionObject<Class>AddAfter`, `action<Form>FormBuilderModifier` and their
  kind — are valid without a row in `hook`: the core builds their name at run time.
- **A hook that exists by name but that nothing calls any more**: on the source it was called by an
  override (a shipping-cost or weight hook a carrier-fee module relied on). The name check passes,
  the rule never runs. Find who called it on the source before keeping it.
- **A custom hook called from a template** (`{hook h='…'}` in the old theme, or in a page builder's
  content): the module registers it, and the new theme must call it again
  (`prestashop-upgrade-toolbox-theme`).

**An exception thrown inside a hook is swallowed in production**: `Hook::exec` catches it, logs it,
and the order goes on — a `PrestaShopException` included. Only an exception implementing
`ModuleErrorInterface` is thrown on (`PrestaShop\PrestaShop\Core\Module\Exception\ModuleErrorException`,
read in 9.2's `classes/Hook.php`). A module that must refuse an order throws that one, and the
refusal is proven by the journey — no order created — never by reading the code.

## A script served directly → a front controller

A PHP file the old shop served without the dispatcher (workstream G of the audit) becomes a
module front controller, reached through the dispatcher, with the access control the script
lacked: a token in the URL for a machine caller, an employee check for a person. Its callers
(`access_surfaces.py`, the third parties' settings) get the new URL on the day — the merchant
changes it on the third party's side.

## API facts

- **Translations**: `$this->l()` still exists on 9.2 (`classes/module/Module.php`), but a rewrite
  uses the new system — `isUsingNewTranslationSystem()` returning `true`, `$this->trans($text, [],
  'Modules.<Name>.Admin')`, `.xlf` files.
- **Settings page**: `getContent()` + `HelperForm` still present on 9.2; a Symfony controller
  otherwise (`module-standards.md`, "Back-office settings").
- **Templates**: `module:<name>/views/templates/…` paths; the theme of the target is not the old
  one — a template that relied on the old theme's markup is rewritten against the new theme.
- **PHP**: the 9.2 bench runs PHP 8.5. Legacy code dies on what PHP 8 removed — `each()`,
  `create_function()`, `mysql_*`, `mcrypt_*`, curly-brace string offsets — and warns on dynamic
  properties (8.2). Write the rewrite for the target's PHP, `declare(strict_types=1)` in `src/`.
- **Table prefix**: never `ps_` written in a query; `_DB_PREFIX_` — the target's prefix is random.
