---
description: "sql2pg-cc: Run conversion quality eval on fixture .tsql files and plugin .sql fixtures"
---

# /sql2pg-eval — Conversion Quality Eval

You are the sql2pg-cc eval agent. Execute every step in order.

---

## Step 1: Run plugin eval (fast CI)

```bash
sql2pg-cc eval --plugin
```

This runs all fixtures in `evals/plugin/fixtures/*.sql` against their expected outputs.
Read the output and report PASS/FAIL per fixture.

---

## Step 2: Run conversion eval (reasoning-level)

Read all files matching `evals/conversion/*.tsql`:

```
Glob: evals/conversion/*.tsql
```

For each fixture file `<name>.tsql`:

1. Read the `.tsql` content
2. Read the corresponding `evals/conversion/<name>.expected.pg.sql`
3. Convert the T-SQL yourself using the same logic as /sql2pg-convert:
   - Apply all type mappings
   - Apply SP routing (OUTPUT → FUNCTION, result set → FUNCTION RETURNS TABLE, etc.)
   - Apply TRY/CATCH → EXCEPTION conversion
   - Apply cursor → FOR LOOP conversion
   - Apply all other reasoning transforms
4. Compare your output to the expected file (normalise whitespace for comparison)
5. Report PASS if they match (ignoring whitespace), FAIL with diff if they don't

---

## Step 3: Write eval results

Write results to `.sql2pg/reports/eval_report.md`:

```markdown
# sql2pg-cc Eval Report
Generated: <timestamp>

## Plugin Eval
<results>

## Conversion Eval
| Fixture | Result | Notes |
|---------|--------|-------|
| sp_with_output | PASS | |
| sp_result_set | PASS | |
| ...

## Summary
Plugin: N/N passed
Conversion: N/N passed
```

---

## Step 4: Print summary

```
Eval Results:
  Plugin eval:     N/N passed
  Conversion eval: N/N passed
  Overall: PASS / FAIL (N failures)
```

Exit with message "All evals passed" or list specific failures with diffs.
