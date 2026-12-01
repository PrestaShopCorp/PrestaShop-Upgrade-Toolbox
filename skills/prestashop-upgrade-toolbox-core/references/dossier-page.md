# The page of the dossier

`dossier.py check --write` writes `migration/dossier.html`: one self-contained page that the
merchant, the agency and the host can read without opening a Markdown file. It opens offline; it
fetches no font, script or image.

## What the page reads, and who writes it

| Part | Read from | Written by |
|---|---|---|
| Title, versions, last date written | the README (first heading, `<!-- dossier: … -->` marker) | `init` |
| Step table of the summary, each step's status | the `<!-- step: … · status: … -->` marker of each step file | the skill, in the step file |
| Gate of each step: every row's state, its result, its log | the gate table of the step file and `logs/` | `dossier.py run`, or the skill (a row run by hand) |
| Checks before and after, J+1 (step 05) | the tables between their markers in `05-cutover.md` | the skill, in the step file |
| Journal | `journal.md` | every skill |
| Summary: recommendation, what blocks, the points that matter most | `page/summary.html` | the skill that changed them |
| Each step's findings, figures, decisions, requests | `page/<step>.html` (`page/01-data.html` … `page/05-cutover.html`; the audit writes its report instead) | the step's skill |

A row's state on the page is computed the way `check` computes it: **proven** only with a dated
passing `STATUS:` confirmed by the log it cites; **n/a** with its reason; **failing** when the last
`STATUS:` is not a passing one; **not proven** for anything else written; **to do** when empty.
A fragment never restates a gate's state: the page already shows the real one, and a fragment that
says "passed" next to a gate that is not would put two verdicts on the same page.

## When to write a fragment

Light: at the moments that change what a reader must know, not at every line of the step file.

- a finding that changes the plan or the risk (a critical security finding, a blocking data
  issue);
- a decision, with who and when, and the argument against it;
- a request to the merchant or the host, and its answer;
- the end of a step: the step's summary as a reader should take it away.

Then run `dossier.py check --dir migration --write`: the page follows, and so does each report
already written (`audit-report.html`). Without `--write`, `check` reports `drift` while the page
or the report is stale.

## What a fragment may hold

The same as a committed step file, and no more: **no secret, no personal datum, nothing from a
`*.local.*` file**. The page reads only the fixed names above, never a local file, a capture or the
content of a log — what a fragment copies into itself is the skill's responsibility. When the page
is shown beyond the agency, a fragment that reports a flaw names files, modules, accounts and keys
by neutral aliases (`File XXXX-3`, `Module XXXX-5`) and describes it by its impact, not its
mechanism; the details stay with the agency and the host.

The page is a local file. Publishing it anywhere (a shared drive, a hosted page) sends the client's
data out of the machine: only when the operator asks for it.

## The vocabulary of a fragment

Plain HTML, inserted as is inside the step's `<section>` (after its gate) or after the summary
table. Headings start at `<h3>`: the step's `<h2>` is generated. An element with an `id` and a
`data-toc` attribute gets an entry in the contents, under its step:
`<h3 id="a-core" data-toc="A Core">…</h3>`.

| Class | What it is |
|---|---|
| `panel` | a framed block; `grid2` / `grid3` lay several side by side |
| `alert` | a block that must be seen: red by default, `alert wait` amber, `alert ok` green |
| `kpis` > `kpi` > `v` + `l` | key figures: value and label; `kpi k-crit` / `k-high` / `k-med` / `k-low` / `k-off` / `k-ok` colours the value |
| `pill` + `crit` `high` `med` `low` `ok` `wait` `off` `info` | a status or severity pill |
| `fix` | a "corrected" tag next to a figure corrected during the step |
| `tw` > `table` | a table that scrolls sideways on a phone; `td.n` right-aligned figures, `td.id` an identifier |
| `details.card` > `summary` + `.body` | a collapsible block: a long register, a detail |
| `top5` | a numbered list of the points that matter most |
| `todo` | a list whose items start with a pill |
| `dl` | a definition list, two columns |
| `bars` > `bar` > label, `track` > `fill` (width in %), `n` | horizontal bars |
| `lead`, `caption` | muted text: an introduction, a note under a table |
| `restricted` | a "restricted distribution" tag |

Example, the end of an audit:

```html
<div class="kpis">
  <div class="kpi"><span class="v">5</span><span class="l">core files modified</span></div>
  <div class="kpi k-high"><span class="v">21</span><span class="l">dead modules</span></div>
</div>
<div class="grid2">
  <div class="panel"><h3 id="decision" data-toc="Decision">Recommendation</h3><p>…</p></div>
  <div class="panel"><h3>The argument against it</h3><p>…</p></div>
</div>
<div class="alert wait"><h4>Requests to the merchant</h4><ul><li>…</li></ul></div>
```

Fragments are written in the dossier's language, like the step files.

## The end-of-audit report

`dossier.py report --dir migration` writes `migration/audit-report.html` with the same template and
the same vocabulary: the deliverable of the audit, for the merchant. It is laid out when the
audit's phase 2 starts and filled as each workstream closes: the merchant follows the audit on it. Its outline is fixed by
`REPORT_SECTIONS` in `dossier.py`; titles, badges and the contents with its groups are generated.

| Section | Read from | Written by the audit |
|---|---|---|
| Masthead | the README (shop, versions), the newest date of the journal's Date column and of the Last update field of step 00 — never a date typed in free text | `page/report/intro.html`: authors, readers, where the figures come from |
| Summary | each step's status, gate count and "Blocked by" field | `page/summary.html` (also on `dossier.html`) |
| 00 Workstreams | the gate of 00, the Workstreams table of `00-audit.md` (state, key figures), E′ a row of its own, its state also shown on E's section | — |
| A → K, SEO | the workstream's state, from the same table | `page/report/a-core.html` … `k-cutover.html`, `seo.html` |
| CFG, COV, REF | — | `page/report/configuration.html`, `coverage.html`, `reference-copy.html` |
| D1, RC, M | — | `page/report/decision.html`, `review.html`, `requests.html` |
| Journal | `journal.md` | — |

The first `report` lays out every fragment the audit has not started from its skeleton
(`references/dossier/report/<name>.html`): the components each section uses, with placeholders
and a comment saying what goes there. It never overwrites a fragment. A fragment whose text still
holds `<!-- report:skeleton -->` is a form, not content: the report shows its section as unwritten
and lists it (`STATUS: unwritten`), and `dossier.html` ignores it. Delete the line once the section
is written; `STATUS: reported` means none is left. Once written, the report follows its files
like the page: `check` reports `drift` when a file it reads changed since, and
`check --write` rewrites it.

A fragment never restates what the report reads from the files: a gate count typed in
`summary.html` would sit next to the counted one, and disagree with it the day a row is proven.
