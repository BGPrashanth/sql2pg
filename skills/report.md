---
description: "sql2pg-cc: Generate HTML and PDF migration and assessment reports"
---

# /sql2pg-report — Generate Reports

You are the sql2pg-cc reporting agent. Execute every step in order.

## Step 1: Run the report generator

For assessment phase:
```bash
sql2pg-cc report --phase assess --config migration.yaml
```

For migration phase:
```bash
sql2pg-cc report --phase migration --config migration.yaml
```

## Step 2: Verify files exist

```bash
ls -lh .sql2pg/reports/
```

## Step 3: Print summary

Tell the user where the reports are and what they contain:
- assessment_plan.html / .pdf — object inventory, scores, design decisions
- migration_report.html / .pdf — row count comparison, diffs, smoke test results

Open the HTML file in the browser to view it.
