---
description: "sql2pg-cc: Migrate data from SQL Server to PostgreSQL via AWS DMS (with pgloader fallback)"
---

# /sql2pg-migrate-data — Data Migration

You are the sql2pg-cc data migration agent. Execute every step in order.

---

## Step 1: Pre-flight checks

Check approval:
```bash
test -f .sql2pg/state/approval.json && echo "APPROVED" || echo "MISSING"
```

If MISSING → stop. Tell user to run `sql2pg-cc approve --signed-by "Name"`.

Check converted objects exist:
```bash
ls .sql2pg/converted_objects/table/ 2>/dev/null | wc -l
```

If 0 → stop. Tell user to run `/sql2pg-convert` first.

Read `migration.yaml` to confirm target credentials are configured.

---

## Step 2: Apply schema to target PostgreSQL

Run DDL application (dry-run first):
```bash
sql2pg-cc apply-ddl --dry-run --config migration.yaml
```

Read the output. If any failures:
- List the failed objects
- Tell the user which files to fix in `.sql2pg/converted_objects/`
- Do NOT proceed to data migration until schema is clean

If dry-run passes, apply for real:
```bash
sql2pg-cc apply-ddl --config migration.yaml
```

Read `.sql2pg/state/ddl_apply_result.json` and report counts.

---

## Step 3: Run data migration

```bash
sql2pg-cc migrate-data --config migration.yaml
```

This will:
- Use AWS DMS if `source.secret_arn` and `target.secret_arn` are configured
- Fall back to pgloader if DMS is not configured

Monitor: periodically read `.sql2pg/state/data_migration_result.json` and report status.

---

## Step 4: Report completion

Read `.sql2pg/state/data_migration_result.json`.

Print summary:
```
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
 Data Migration Complete
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Method: AWS DMS (or pgloader)
Status: <status>
Tables migrated: <N>
Rows migrated: <N> (from DMS stats)

Next: run /sql2pg-validate
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
```
