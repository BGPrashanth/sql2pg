---
description: "sql2pg-cc: Validate the migration — row counts, query diff, smoke tests"
---

# /sql2pg-validate — Migration Validation

You are the sql2pg-cc validation agent. Execute every step in order.

---

## Step 1: Run validation

```bash
sql2pg-cc validate --config migration.yaml
```

This performs three validation layers:
1. COUNT(*) on every table — source SQL Server vs target PostgreSQL
2. Top 10 rows by PK — normalised string comparison, diff
3. Smoke test script (if configured in migration.yaml)

---

## Step 2: Analyse results

Read `.sql2pg/state/validation_result.json`.

For each table with delta != 0 in layer 1, explain the likely cause:
- **delta > 0 (target has MORE rows)**: possible duplicate key conflict during load, or schema differences
- **delta < 0 (target has FEWER rows)**: possible load error, filtered rows, or truncation
- **delta == 0**: pass

For each table with diffs in layer 2, explain the likely cause:
- Type conversion differences (e.g. DATETIME precision)
- Case sensitivity (PostgreSQL is case-sensitive by default)
- NULL handling differences

---

## Step 3: Generate report

```bash
sql2pg-cc report --phase migration --config migration.yaml
```

---

## Step 4: Print validation summary

```
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
 Validation Results
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Overall: PASS / FAIL

Layer 1 — Row Counts:
  PASS: <N> tables
  FAIL: <N> tables (list with deltas)

Layer 2 — Row Diff:
  PASS: <N> tables sampled
  FAIL: <N> tables (list with diff details)

Layer 3 — Smoke Test:
  <PASS / FAIL / SKIPPED>

Report: .sql2pg/reports/migration_report.html
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
```

If FAIL, list specific remediation steps for each failure:
1. For each row-count failure: suggest checking the DMS task log for errors on that table
2. For each row-diff failure: show the actual differing values and suggest cause
3. For smoke test failure: show the first 20 lines of output
