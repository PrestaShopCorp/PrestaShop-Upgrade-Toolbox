# Auditing your own controls

A migration is guarded by controls: a freeze script, a go/no-go gate, a reconciliation, an
equivalence capture, an HTTP smoke test. This document is about auditing **the controls
themselves**, not their results.

It exists because a full cutover toolkit was audited that way once, late, and every single
control had the same defect with the same cause: **it had been written, run on a healthy case,
seen green, and validated on that basis. None had ever been made to fail.** Every finding below
came out of that one pass.

> **The rule:** a control is not finished when it goes green on a good run. It is finished when
> you have seen it go **red** on a bad one. Ship every control with its proven failure case.

## The nine failure modes

Each is generic. Each was found in real code, in a toolkit its authors believed in.

### 1. The script that always succeeds

A shell script without `set -e`, discarding stderr, with no explicit exit, returns 0 whatever
happens. The freeze script was in that state: a wrong database socket left the shop **open** for
the whole cutover window while the operator read "freeze done" — precisely the lost-orders
scenario the entire apparatus exists to prevent.

**Check:** after acting, re-read the value you claim to have set, from the system of record, and
refuse to exit 0 when it is not what you announced. "I ran the command" is not "the state
changed".

### 2. The gate that signs off on steps that never ran

A gate reading step results from a log treated a **missing** step as success (no record, no
failure, return 0). Starting the chain at the gate therefore printed "all criteria green"
without evaluating a single one — and announced an absurdly short freeze window, which was the
only visible symptom.

**Check:** absence of a result is a failure, not a pass. Use an explicit sentinel for "not run"
and treat it as red. And sanity-check derived figures: a duration that is impossibly short is
the log telling you nothing happened.

### 3. The confirmation that was parsed but never read

An "assume yes" option was parsed into a variable that no code path ever consulted. The
destructive chain therefore had **no** confirmation at all, on any environment.

**Check:** grep every option your script accepts for a second occurrence. An option that appears
once is dead. Require a stronger confirmation when the target is production.

### 4. The upgrade tool that exits 0 without upgrading

An official upgrade tool can exit **0** with a message meaning "nothing to do, you already have
this version" — while the database stays on the old schema. Chained blindly, that carries an
old-schema database forward and presents it as the new target version.

**Check:** never trust an exit code as a post-condition. Re-read the version **from the
database** after every step, and detect the tool's own "nothing to do" signature. Prove the check
on a known failing run *and* on known good runs, so it has no false positives.

> And read the signature out of the tool's **own source**, not out of a document. A grep written
> from memory — for a phrase close to the real one but not it — is a control that has never been
> able to fire, and it will sit there looking like coverage. The verified strings for the
> PrestaShop upgrade module are in [version-facts.md](version-facts.md).

### 5. Substitution markers that were never substituted

A SQL file written with `{{PLACEHOLDER}}` markers was executed as-is. On production it would have
written the literal string as the shop domain and as the mail account — an unreachable shop and
dead e-mail — silently, because the SQL was perfectly valid.

**Check:** substitute from the environment, **refuse to execute a file in which any marker
remains unresolved**, and verify the written values afterwards from the database.

### 6. Controls that stay green against a dead site

Three separate defects in one HTTP smoke test: it counted matching *lines* instead of
occurrences, it compared case-sensitively where the markup was not, and it stayed green when the
HTTP client itself failed. Every "expected: 0" assertion therefore passed against an unreachable
site. Two more tests silently vanished from the run without decrementing the total.

**Check:** assert the transport succeeded before asserting on the body. Print the sample size
next to the result, and treat **n = 0 as a coverage failure**. A test suite whose total changes
between runs is lying about one of them.

Same class, in a capture-and-compare tool: an empty metric recorded silently, so two hollow
captures compared as equivalent; and a diff iterating only over the reference, so a metric
present on one side and absent on the other was ignored.

### 7. The gap between all the controls

The sharpest one, because no individual control was wrong. Reconciliation counted rows.
Equivalence compared names. Smoke tested HTTP. **Nothing compared the schema.** A database left
on the previous major version with perfectly readable data passed every control.

Adding schema fingerprints (indexes, columns, unique keys) immediately surfaced a **lost unique
constraint** on a core table: duplicate names, rows hanging off ids the application will never
resolve — including hooks that carry data-protection obligations.

**Check:** list your controls against the *kinds* of damage possible — rows, schema, files,
configuration, routes, permissions — and name which control covers each kind. Any empty cell is
a hole, and it is invisible from inside any single control.

### 8. The proof whose two sides are the same value

A control built to prove a *lineage* — that a value came from somewhere else — computed both
sides from the target. A password probe hashed a known string with the **target's** salt and
asked the **target's** verifier to accept it. It always did. The control was described as an
"end-to-end proof" and it proved only that the verifier existed.

This is the same defect as comparing a target's configuration to the dump it was just written
from, and it is harder to see because the code *does* exercise the real runtime. The tell is that
no value from the other side appears anywhere in the probe.

**Check:** for every comparison, name the two sides and find where each one enters the code. If
one of them never does, the control is measuring itself. And separate the two questions: what the
configuration **file** says, and what the runtime **resolves** — a cached parameters file, an
overriding include, or a restore that preserved mtimes will make those disagree while a
file-level check stays green.

### 9. The declaration whose marker the runner cannot substitute

A metric set declared `@NLTABLE@` and `@SAMPLE_MOD@`; the runner substituted only two other
markers. Those metrics therefore sent a query containing a literal `@NLTABLE@`, which failed —
and the failure surfaced as *"this metric came back empty"*, i.e. as **missing data**. The
operator is then looking for a lost table in the shop instead of a missing option on the command
line.

**Check:** after substitution, refuse to run anything that still matches the marker pattern, and
name the marker. And do not substitute an unset option with the empty string: `FROM @NLTABLE@`
becoming `FROM ` is the same failure with the evidence removed. On any abort, replay the command
with **stderr visible** — "the column does not exist" and "the socket moved" look identical from
inside the control and have nothing to do with each other.

## Two more traps of the same family

**A fix whose comment claims the opposite of what the code does.** A replay step documented as
"resolves the id dynamically" was in fact taking the first row of an unordered result on a name
that had several. Read what the code does, not what its comment says — especially your own.

**A link that exists only in someone's memory.** No script created a database account that two
configuration files referenced. Neither the account nor its database existed any more: a replay
would have failed at the first step with no explanation. If a step depends on a resource, it
creates it or asserts it.

## How to run this audit on your own toolkit

1. For each control, write down **the bad case it is supposed to catch**. If you cannot state it
   in one sentence, the control has no purpose.
1b. And write down **where each side of its comparison comes from**. If both come from the same
   place, it is not a comparison (mode 8).
2. **Force that bad case** — a wrong socket, a missing step, an unreachable host, an empty
   capture, a stale schema — and watch the control. Green means the control is broken.
3. Check the **post-condition**, not the exit code: re-read the state you claim to have changed.
4. Print the **sample size** with every result; `n = 0` fails.
5. Cross the controls against the kinds of damage, and hunt the empty cells. The kinds worth
   listing explicitly, because each one has been an empty cell somewhere: rows, money actually
   received, schema, **files on disk**, configuration, routes, **redirect destinations**,
   permissions, **per-shop scoping**, search index.
5b. Check that the loud controls can also be **quiet on a correct run**. A control that is red
   every time — because it compares things that legitimately differ in bulk — gets switched off,
   and a switched-off control costs exactly as much as a missing one. When two sides differ by
   design, compare **sets** and report the difference, do not compare hashes and report a boolean.
6. Re-measure every figure your documents assert. Assume they have drifted; they usually have.

A replay script, in particular, is only validated **on a freshly reloaded database** — never on
the one where the work was done. On that one its guard conditions are already satisfied, so it
skips them and looks idempotent when it is not.
