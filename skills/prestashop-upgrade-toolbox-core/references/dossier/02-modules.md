# 02 — Modules

<!-- step: 02-modules · skill: prestashop-upgrade-toolbox-modules · status: not-started -->
<!-- status is one of not-started, in-progress, blocked, done. Change it in this comment; `dossier.py check --write` copies it into the README. done requires every gate row proven. -->

| Field | Value |
|---|---|
| Owner | |
| Started | |
| Last update | |
| Blocked by | |

## Gate

`dossier.py run --step 02-modules` executes these commands on the capture
`dossier.py capture --env staging --label modules --only module-state-sets`. Both lists are written
in advance from the SOURCE (`dossier.py capture --env source --label modules-source --only
module-state-sets`), then changed only by a written decision. In a gate cell `?` stands for the `|`
that separates the fields of an entry, which a table cell cannot hold:
- `payment-modules.expected` — from the source's `displayPayment` entries, one module per line:
  `paymentOptions?<module>?*`;
- `carriers.expected` — from the source's enabled carriers, one per line:
  `<id_reference>?<name>?<module or ->?enabled`;
- `module-decisions.tsv` — one line per module of the source in the `state_diff.py` decisions
  format (`modules`, `-` or `+`, `<name>|*`, the decision in words, who and when): every module
  that changed between the source and the new shop is decided, and a line matching nothing is
  stale.
A row run by hand cites its output saved under `logs/`: a result without its log is not a proof.

| Control | Command | Expected | Result |
|---|---|---|---|
| Modules on the payment hook exactly the expected ones | `state_diff.py expect {captures}/modules/module-state-sets --set hook_modules --filter paymentOptions?* --expected {dossier}/payment-modules.expected` | as-expected | |
| Carriers offered exactly the expected ones | `state_diff.py expect {captures}/modules/module-state-sets --set carriers --filter *?enabled --expected {dossier}/carriers.expected` | as-expected | |
| Every module of the source decided | `state_diff.py compare {captures}/modules-source/module-state-sets {captures}/modules/module-state-sets --only modules --decisions {dossier}/module-decisions.tsv` | decided | |

## Decisions

Each module that encashes, writes somewhere or notifies has a journey played to its end — an
order reaching its status, the e-mail received, the file produced, the dry-run payload — and its
log in the last column; the step is not done while one is empty.

One row per module installed on the source, and one per folder of `modules/` that was never
installed. Hooks: those of the source found on the target by name or alias, or the replacement
chosen. Day-J script: the data conversion of the module's own, replayed on the cutover, if any.

| Module or folder | Role | Decision (keep · update · rewrite · replace · drop) | Decided by, date | Hooks | Day-J script | Port done | Proof by effect (log) |
|---|---|---|---|---|---|---|---|

## Overrides

| Override | What it changes | Fate on the target | Done |
|---|---|---|---|

## Open questions
