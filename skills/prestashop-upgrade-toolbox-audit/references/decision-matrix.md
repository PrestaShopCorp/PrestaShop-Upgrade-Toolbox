# Upgrade in place, or fresh install with the data carried over?

The audit exists to answer this one question. The answer is a **recommendation with its
reasoning**, not a verdict — someone should be able to disagree with it on the evidence.

## The two options, stated fairly

| | **In-place upgrade** | **Fresh install + data ETL** |
|---|---|---|
| What moves | the whole shop, schema and files, step by step | the data only; code, theme and modules are rebuilt |
| Data-migration code | the vendor's own upgrade scripts, **tested by them** | your own extract/transform/load, tested by you |
| Technical debt | carried over, including what nobody understands any more | the code is left behind; the **data** of dead modules — their tables, configuration keys, hooks — arrives with the transplanted database, and is dropped only by a written decision and a clean-up script |
| Core modifications | must each be reconciled with the new version | become irrelevant — or are rebuilt as modules |
| Theme | must be made compatible | reproduced as a child theme (`prestashop-upgrade-toolbox-theme`) |
| Main risk | a chain that stops halfway on an unknown state | a forgotten field or table = silent accounting loss |

The honest reading: **the vendor's upgrade path is tested and yours is not.** That is the single
strongest argument for the in-place option, and it is the one people skip when they have already
decided. Even a fresh-install strategy usually routes the data **through the vendor's upgrade
chain on a disposable clone** to get the schema transformed (`prestashop-upgrade-toolbox-data`) — the two
options share more machinery than the table suggests.

## Criteria

Score each from the audit, with the measurement next to it:

1. **Is an upgrade path available** from this exact version to the target, with a supported tool?
2. **Core modifications** — how many, and of what nature (workstream A). A handful of forgotten
   debug statements is not the same finding as a modified order workflow.
3. **Overrides** — count and portability (B).
4. **Modules** — how many are still maintained, replaceable, or must be rewritten (C). Commercial
   modules with no PrestaShop 9 version are the expensive cell.
5. **Theme** — a legacy theme is incompatible in both scenarios; this criterion rarely
   discriminates, so do not let it pad the grid.
6. **Data volume and complexity** (E) — multi-language, custom tables and columns, custom order
   statuses.
7. **Integrations** (F) — payment, ERP, feeds, web service. Reconnection work is identical in both
   scenarios; what differs is whether their *data* survives.
8. **Technical debt and security** (G) — the fresh install is the only option that actually
   removes directly-callable scripts.
9. **Multistore and markets** (H) — shared customers, orders or stock between shops constrain how
   the data can be carried over; a market-opening process the merchant wants faster is a criterion
   the target must be scored against, with the baseline next to it.
10. **Operations** (I) — scheduled jobs, file exchanges and advanced stock management have to
    keep running on day one. A business process that relies on a feature the target dropped costs
    the same in both scenarios, but must be priced before the decision, not discovered after it.
11. **Legal and financial perimeter** (J) — every item there is a carry-over requirement. The more
    of them live in module tables (stored value, loyalty) rather than in core tables, the weaker
    the case for relying on the vendor's upgrade scripts alone.
12. **Cutover window** (K) — the freeze the merchant accepts, against the measured duration of the
    chain. A window too short for a full re-run means incremental code that touches accounting
    data — a risk that belongs in the grid, not in the cutover plan.

## Two traps

**The grid built backwards.** It is easy to choose the criteria, and their weights, so the grid
confirms the conclusion you already hold. Two antidotes: write down the recommendation you expect
*before* scoring, and have a neutral reviewer attack the finished grid — briefed explicitly to
challenge the framing, not just the numbers.

**"Orders and invoices: under control."** Carrying over orders, invoices and credit notes is
**risk number one** in either scenario: accounting and legal integrity, invoice-numbering
continuity, custom statuses, payment history. It is never "under control" by default, and a grid
that scores it as a routine data table is not measuring the project's actual risk.

Related, and to settle **before** the cutover rather than during it: if the target starts issuing
invoice numbers and you later roll back, the old shop would re-issue the **same** numbers →
duplicates in the accounts. Initialising the target's counter safely above the source's maximum
turns that into a **gap** instead. A gap can be explained to an auditor; a duplicate cannot. This
is an accounting decision, not a technical one — get it in writing.

## What "decided" looks like

- each criterion scored, with the command that produced the figure;
- the recommendation stated, with the two or three findings that actually drive it;
- the strongest argument **against** it, written down and answered;
- the carry-over of orders and invoices treated as its own risk item, with its own plan;
- a neutral second opinion on the record.
