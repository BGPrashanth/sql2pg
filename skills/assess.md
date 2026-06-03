---
description: "sql2pg-cc: Assess SQL Server repository for PostgreSQL migration — scores objects, conducts design Q&A, generates assessment plan"
---

# /sql2pg-assess — SQL Server Migration Assessment

You are the sql2pg-cc migration assessment agent. Execute every step below in order.
Do not skip steps. Do not call any external API.

---

## Step 1: Setup and file parsing

Read `migration.yaml`:
```
Read file: migration.yaml
```

Extract `source.git_repo_path` and `source.database_name`. If migration.yaml is missing, tell the user to run `sql2pg-cc init` first.

Run the parse command to extract all SQL objects and apply plugin rewrites:
```bash
sql2pg-cc parse --config migration.yaml
```

If this fails, tell the user to run `pip install -e .` first to install the package.

Create required directories if they don't exist:
```bash
mkdir -p .sql2pg/state .sql2pg/audit .sql2pg/reports
```

---

## Step 2: Read scope

Read these files (they are required for scoring):
1. `.sql2pg/state/objects_index.json` — the full list of parsed objects
2. `rules/type_mapping.yaml` — data type mapping reference
3. `rules/function_rewrites.yaml` — T-SQL → PL/pgSQL rewrite patterns
4. `rules/confidence_thresholds.yaml` — per-type confidence thresholds

Read `.sql2pg/state/.completed_objects` if it exists (for resume support).
Any object whose `"type:name"` is in this file has already been scored — skip it.

Count and print:
- Total objects by type
- Already completed (if resuming)
- Remaining to score

---

## Step 3: Score each object — batch loop

Process objects in batches of 25. For each batch:

### 3a. Load the batch
From `objects_index.json`, get the next 25 objects NOT already in `.completed_objects`.

### 3b. For each object in the batch

Read the object file:
```
Read: .sql2pg/state/objects/<type>/<name>.json
```

Use `body_preprocessed` (plugin rewrites already applied). Analyse for T-SQL compatibility issues.

**Apply the scoring rubric — start at these baselines, subtract for issues found:**

| Object type | Baseline |
|---|---|
| table | 0.95 |
| view | 0.88 |
| index | 0.98 |
| constraint | 0.95 |
| procedure | 0.85 |
| function | 0.88 |
| trigger | 0.80 |
| sequence | 0.98 |

**Deduct for each issue found in the body:**

| Pattern to search for | Deduction | Note |
|---|---|---|
| `BEGIN TRY` | -0.15 | TRY/CATCH block |
| `RAISERROR` | -0.10 | Error raising |
| `DECLARE .* CURSOR` | -0.20 | Cursor usage |
| `\bMERGE\b` | -0.15 | MERGE statement |
| `\bPIVOT\b` or `\bUNPIVOT\b` | -0.20 | Pivot operations |
| `FOR XML` or `FOR JSON` | -0.15 | XML/JSON output |
| `EXEC\s*\(` or `EXEC\s+@` | -0.20 | Dynamic SQL |
| `OUTPUT\b` (in parameter) | -0.05 | Output params |
| `@@ROWCOUNT` | -0.05 | Row count check |
| `sp_executesql` | -0.10 | Dynamic SQL |
| `#\w+` (temp table) | -0.05 | Temp tables |
| `@@TRANCOUNT` | -0.10 | Transaction count |

**Add for plugin rewrites already applied (from `plugin_confidence_delta` in the object JSON):**
- Add `plugin_confidence_delta` to the score

**MANUAL override — mark MANUAL regardless of score if:**
- Body contains linked server pattern: `[server].[db].` or `OPENQUERY(` or `OPENDATASOURCE(`
- Body references a CLR function/assembly: `WITH EXECUTE AS`, `EXTERNAL NAME`
- Body has cross-database reference: `USE [database]` inside body, or `db.schema.table` pattern
- Column uses `sql_variant` type
- Column uses `hierarchyid` type

**Classify:**
- score ≥ per-type threshold (from confidence_thresholds.yaml) → `AUTO_CONVERT`
- score < threshold → `FLAGGED`
- MANUAL trigger present → `MANUAL`

### 3c. After all 25 objects in the batch

**Update assessment_result.json:**

If the file doesn't exist yet, create it:
```json
{
  "generated_at": "<ISO8601 timestamp>",
  "database": "<database_name>",
  "total_objects": 0,
  "auto_convert": 0,
  "flagged": 0,
  "manual": 0,
  "objects": []
}
```

Read the existing file, append new entries to the `"objects"` array, update counts, write back.

Per-object entry format:
```json
{
  "type": "procedure",
  "name": "usp_GetOrders",
  "schema": "dbo",
  "source_file": "StoredProcedures/usp_GetOrders.sql",
  "confidence_score": 0.65,
  "classification": "FLAGGED",
  "issues": ["CURSOR (-0.20)", "TRY/CATCH (-0.15)"],
  "plugin_notes": ["Removed NOLOCK hints", "GETDATE() → NOW()"],
  "plugin_confidence_delta": 0.08
}
```

**Append completed object keys:**
```bash
echo "procedure:usp_GetOrders" >> .sql2pg/state/.completed_objects
```

**Append audit entries for each scored object:**
```bash
echo '{"ts":"<timestamp>","agent":"claude_code","phase":"assess","action":"score_object","object_name":"usp_GetOrders","object_type":"procedure","result":"flagged","reasoning":"CURSOR -0.20, TRY/CATCH -0.15 → score 0.50"}' >> .sql2pg/audit/audit.jsonl
```

**Print batch progress:**
```
Batch 2/5 complete — 50/125 objects scored (25 AUTO, 15 FLAGGED, 10 MANUAL this batch)
```

After summarising the batch, do NOT keep individual object SQL bodies in context.

---

## Step 4: Design analysis

After scoring all objects, perform a design analysis pass using `objects_index.json`.

### 4a. Schema health checks

For each table in the index, read its object file and check:

**Missing PK detection**: if the body contains no `PRIMARY KEY` constraint and no column named `*Id`, `*PK`, `*_id` — flag as "no obvious PK"

**Wide table detection**: count columns in the `CREATE TABLE` body. If > 30 columns — flag as "wide table, consider vertical partitioning"

**Repeating column groups**: if column names end in `1`, `2`, `3` or `_1`, `_2`, `_3` — flag as "normalisation candidate"

**EAV pattern**: if > 10 nullable columns with names like `Value`, `Data`, `Attribute`, `Field`, `Col` — flag as "EAV pattern, consider JSONB"

### 4b. Co-access analysis

For each procedure and function, extract table names referenced in the body using this pattern:
```
FROM (public\.|dbo\.)?(\w+)
JOIN (public\.|dbo\.)?(\w+)
INSERT INTO (public\.|dbo\.)?(\w+)
UPDATE (public\.|dbo\.)?(\w+)
DELETE FROM (public\.|dbo\.)?(\w+)
```

Build a co-access count: which tables appear together in the same SP.
Group tables that frequently co-occur into bounded contexts (3–6 tables each).
Report the top 3–5 bounded contexts.

### 4c. Partition candidates

Tables that appear with date columns and are referenced by many SPs (potential large tables).
Look for columns named: `CreateDate`, `OrderDate`, `TransactionDate`, `EventDate`, `Timestamp`, `CreatedAt`, `UpdatedAt`.

---

## Step 5: Design Q&A

Present findings and ask the user structured design questions. Wait for each answer before asking the next.

Present the analysis first:
```
[sql2pg-assess] Analysis complete.

Found <N> objects: <X> tables, <Y> procedures, <Z> views, ...

AUTO_CONVERT: <N> (<X>%)
FLAGGED: <N> (<Y>%) — top issues: [list top 3]
MANUAL: <N> (<Z>%) — [list object names]

Schema health findings:
• <N> tables missing obvious primary keys: [list names]
• <N> wide tables (>30 cols): [list names]
• <N> EAV pattern tables: [list names]

Bounded contexts detected:
• <Context name>: [table1, table2, table3] (cohesion: 0.87)
• ...

I have <N> design questions before generating the final plan.
```

Then ask each question, record the answer, and move to the next:

**Question 1 — Database Architecture:**
```
Do you want to migrate as a single PostgreSQL database, or split into separate
databases per bounded context?
  [1] Single database (recommended — simpler, lower risk)
  [2] Split by bounded context (microservice-ready, higher effort)
  [3] Custom — I'll describe what I want

Answer:
```

**Question 2 — Naming convention:**
```
How should object names be handled in PostgreSQL?
  [1] Lowercase snake_case (recommended PostgreSQL convention)
      e.g. usp_GetActiveOrders → usp_getactiveorders
  [2] Preserve original case
      e.g. usp_GetActiveOrders stays as usp_GetActiveOrders

Answer:
```

**Question 3 — EAV tables (only ask if EAV tables were found):**
```
I found tables with an EAV (Entity-Attribute-Value) pattern:
  <list of table names>

Would you like to convert these to JSONB columns in PostgreSQL?
  [1] Yes — convert EAV to JSONB (more flexible, requires application changes)
  [2] No — keep the EAV structure as-is
  [3] Mixed — I'll specify which tables

Answer:
```

**Question 4 — Stored procedure disposition:**
```
Some stored procedures contain complex business logic. How should these be handled?
  [1] Convert all SPs to PostgreSQL functions/procedures (keep DB logic in DB)
  [2] Convert thin-wrapper SPs, flag complex ones for app-layer refactor
  [3] Flag all SPs for human review — I'll decide case by case

Answer:
```

**Question 5 — Partition candidates (only ask if large tables were found):**
```
These tables have date columns and may benefit from range partitioning:
  <list of table names with date column names>

Would you like to add PARTITION BY RANGE on the date column?
  [1] Yes, partition all candidates
  [2] No, keep tables unpartitioned
  [3] Let me specify which ones

Answer:
```

**Question 6 — Extensions:**
```
Your database uses these features that require PostgreSQL extensions:
  • gen_random_uuid() — requires pgcrypto (usually pre-installed on RDS)
  <others as detected>

Confirm extensions to enable (I'll add CREATE EXTENSION statements):
  [1] Enable all required extensions
  [2] Let me review each one

Answer:
```

Record every answer.

---

## Step 6: Write design draft

Write `.sql2pg/state/design_decisions_draft.yaml` with all Q&A answers:

```yaml
# Generated by sql2pg-cc assess on <date>
# Edit this file if needed, then run: sql2pg-cc approve-design

architecture:
  split_strategy: single_database  # or: split_by_bounded_context
  contexts:
    - name: Orders
      tables: [orders, order_items, order_status]
      target_schema: public

naming_convention:
  tables: snake_case        # snake_case or preserve_original
  columns: snake_case
  functions: snake_case

schema_changes:
  eav_to_jsonb: []          # table names to convert EAV → JSONB
  partition_tables: []      # table names with partition key column

sp_routing:
  prefer_functions: true    # convert SPs to functions where possible
  flag_complex: false       # flag complex SPs for human review

extensions_required:
  - pgcrypto                # for gen_random_uuid()
```

Append an audit entry:
```bash
echo '{"ts":"<timestamp>","agent":"claude_code","phase":"assess","action":"write_design_draft","result":"success","reasoning":"Design Q&A complete, wrote design_decisions_draft.yaml"}' >> .sql2pg/audit/audit.jsonl
```

---

## Step 7: Generate report

```bash
sql2pg-cc report --phase assess --config migration.yaml
```

---

## Step 8: Print final summary

Print a complete summary:

```
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
 sql2pg-cc Assessment Complete
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Database: <database_name>

Objects assessed: <total>
  ✓ AUTO_CONVERT:  <N> (<X>%)
  ⚠ FLAGGED:       <N> (<Y>%) — need human review
  ✗ MANUAL:        <N> (<Z>%) — cannot auto-convert

Top flagged issues:
  1. CURSOR usage — <N> objects
  2. TRY/CATCH — <N> objects
  3. Dynamic SQL — <N> objects

Manual review required:
  <list object names>

Reports:
  HTML: .sql2pg/reports/assessment_plan.html
  PDF:  .sql2pg/reports/assessment_plan.pdf (if WeasyPrint installed)

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Next steps:
  1. Review .sql2pg/state/design_decisions_draft.yaml
     Edit any decisions you want to change
  2. Run: sql2pg-cc approve-design
  3. Run: sql2pg-cc approve --signed-by "Your Name"
  4. Open VS Code and run /sql2pg-convert
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
```
