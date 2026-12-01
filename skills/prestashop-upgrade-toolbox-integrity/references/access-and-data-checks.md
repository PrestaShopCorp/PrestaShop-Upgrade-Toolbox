# Access continuity, residual personal data, secrets

Two families of control to pass **after** the data has landed and **before** the switch. The
first can invalidate a whole migration strategy; the second is a legal and security matter that
outlives the project.

---

## 1. Customer access continuity

Covered in full by `prestashop-upgrade-toolbox-data/references/landing-the-data.md`, because the decision it
drives — the target's cookie key — is taken at install time, long before acceptance. What belongs
here is **when** to check and **what to do** if it fails.

**When:** immediately after the data lands, before any other acceptance work. A failure here
questions the installation strategy itself, so finding it late wastes everything built on top.

**How:** `prestashop-upgrade-toolbox-data/scripts/check-password-lineage.py` — it compares the target's
cookie key to the **legacy shop's own configuration** (not to the dump it was written from, which
would prove nothing) and then submits a source-formula hash to the target's verifier.

**If it fails:** the target must be reinstalled with the source's key. There is no repair on the
data side: hashes are irreversible by design. The alternative is a mass password reset — an e-mail
to the entire customer base, which is exactly what a migration is meant to avoid.

**What to tell the merchant when it passes:** nothing is lost — *because* the cookie key was
preserved. Say the "because": it was not a given, and it is the reason the answer is good.

---

## 2. Residual personal data

### The trap

Anonymising an import concentrates on the customer table and forgets the periphery. A perfectly
anonymised customer table can sit next to tens of thousands of real e-mail addresses elsewhere in
the same database.

### The sweep

Do not target the tables you think you know. **Generate the query from `information_schema`** and
sweep every text column:

```sql
-- Build a UNION ALL over all text columns, then run it in one go.
SELECT '<table>.<column>' AS col, COUNT(*) FROM `<table>`
 WHERE `<column>` LIKE '%@%.%'
   AND `<column>` NOT LIKE '%<your anonymised domain>'   -- exclude the anonymised addresses
   AND `<column>` NOT LIKE '% %'
   AND `<column>` LIKE '_%@_%._%'
```

> **Implementation trap:** do not try to push a regular expression through a container exec, a
> shell wrapper and a database client. The escaping is lost silently and the sweep returns zero
> results — a false negative that looks like a clean bill of health. Write the SQL to a file and
> pipe the file.

### Where it hides — the families to check systematically

| Family | Why |
|---|---|
| **Mail send log** | the biggest one by far, never anonymised, and usually purgeable with no loss |
| Payment module tables | some keep a customer-side record with an e-mail |
| Module-owned subscriber tables | outside the scope of any standard anonymisation script |
| Address free-text fields (alias, "other") | customers type their e-mail into free fields |

The point is the **method**, not the list: derive the columns from the schema, because the next
shop's periphery will be different.

---

## 3. Plain-text secrets

Sweep the configuration table as well. SaaS and payment modules store their credentials **in
clear text** there, and those survive the module being disabled.

Expect to find production API keys and tokens belonging to a mail router, an analytics account, a
payment provider or an ERP — with the module long since switched off.

**What to do about it.** Clean the working copy, and treat the **dump and its copies** as
carrying live credentials: they do not belong in version control, in a shared drive, or on a
machine after the project ends.

Rotating those credentials on the production side is the textbook answer, and usually **not worth
prescribing**: they are spread across provider consoles nobody on the project controls, and
re-issuing them means coordinating every integration that consumes them. Report the exposure as a
fact and let the shop's owner decide — do not turn it into a migration task.

---

## When to run these

- **Access continuity:** right after the data lands, before any acceptance work.
- **Personal-data and secret sweeps:** after anonymisation, and **again after every further
  import**. These are **non-regression** controls, not one-off passes: a fresh import restores
  what the previous sweep cleaned.
