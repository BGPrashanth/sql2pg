# sql2pg-cc — SQL Server → PostgreSQL Migration Accelerator

**Claude Code native. No Anthropic API key. No per-token cost.**

sql2pg-cc uses the **Claude Code VS Code extension** as its reasoning engine. Claude Code reads your SQL files directly inside VS Code, reasons about each object, and writes the converted PostgreSQL DDL — all using your existing Claude subscription.

---

## Contents

1. [How it works](#1-how-it-works)
2. [Comparison with sql2pg](#2-comparison-with-sql2pg)
3. [Prerequisites](#3-prerequisites)
4. [Step 1 — Install sql2pg-cc](#4-step-1--install-sql2pg-cc)
5. [Step 2 — Install the Claude Code skills](#5-step-2--install-the-claude-code-skills)
6. [Step 3 — Set up your DB project](#6-step-3--set-up-your-db-project)
7. [Step 4 — Edit migration.yaml](#7-step-4--edit-migrationyaml)
8. [Step 5 — Open VS Code](#8-step-5--open-vs-code)
9. [Phase 1 — Assessment (/sql2pg-assess)](#9-phase-1--assessment-sql2pg-assess)
10. [Human gate 1 — Review design decisions](#10-human-gate-1--review-design-decisions)
11. [Human gate 2 — Approve migration](#11-human-gate-2--approve-migration)
12. [Phase 2 — Schema Conversion (/sql2pg-convert)](#12-phase-2--schema-conversion-sql2pg-convert)
13. [Phase 3 — Apply DDL to PostgreSQL](#13-phase-3--apply-ddl-to-postgresql)
14. [Phase 4 — Data Migration (/sql2pg-migrate-data)](#14-phase-4--data-migration-sql2pg-migrate-data)
15. [Phase 5 — Validation (/sql2pg-validate)](#15-phase-5--validation-sql2pg-validate)
16. [Human gate 3 — App regression sign-off](#16-human-gate-3--app-regression-sign-off)
17. [Phase 6 — Reports (/sql2pg-report)](#17-phase-6--reports-sql2pg-report)
18. [Eval — Testing conversion quality](#18-eval--testing-conversion-quality)
19. [Resume after interruption](#19-resume-after-interruption)
20. [Data type reference](#20-data-type-reference)
21. [Stored procedure routing reference](#21-stored-procedure-routing-reference)
22. [T-SQL → PL/pgSQL quick reference](#22-t-sql--plpgsql-quick-reference)
23. [Project layout (what init creates)](#23-project-layout-what-init-creates)
24. [Package layout (the sql2pg-cc tool itself)](#24-package-layout-the-sql2pg-cc-tool-itself)
25. [Troubleshooting](#25-troubleshooting)
26. [FAQ](#26-faq)

---

## 1. How it works

```
Your DB repo (SQL Server .sql / .dacpac / EF migrations)
    │
    ▼
sql2pg-cc init          ← scaffolds migration.yaml, CLAUDE.md, .sql2pg/ into your repo
sql2pg-cc parse         ← parses all SQL objects, applies 7 deterministic rewrites,
                           writes one .json file per object to .sql2pg/state/objects/
    │
    ▼
VS Code Claude Code     ← reads the per-object JSON files in batches of 25
/sql2pg-assess          ← scores every object, detects design issues, asks you questions
/sql2pg-convert         ← converts T-SQL → PL/pgSQL inline, writes converted DDL files
/sql2pg-validate        ← reads validation results, explains issues, suggests fixes
    │
    ▼
.sql2pg/converted_objects/    ← output PostgreSQL DDL (review and commit to git)
.sql2pg/reports/              ← HTML/PDF assessment and migration reports
```

**Claude Code is the reasoning engine.** Skills (`.md` files) contain all the conversion knowledge — type mappings, T-SQL→PL/pgSQL transform tables, SP routing rules, scoring rubric. Claude Code reads SQL objects in batches of 25 (never all at once), writes results after each batch, and picks up where it left off if interrupted.

The Python package (`sql2pg-cc`) handles only mechanical I/O: parsing files, applying deterministic rewrites, running AWS DMS, applying DDL to PostgreSQL, rendering reports.

---

## 2. Comparison with sql2pg

| Feature | sql2pg | sql2pg-cc |
|---|---|---|
| Reasoning engine | Anthropic API (Python SDK) | Claude Code (VS Code) |
| API key required | Yes (`ANTHROPIC_API_KEY`) | No |
| Per-token cost | Yes | No (uses your subscription) |
| VS Code integration | CLI only | Native slash commands |
| Assessment skill | `/sql2pg-assess` (thin wrapper) | `/sql2pg-assess` (full inline reasoning) |
| Schema conversion | `/sql2pg-convert` (thin wrapper) | `/sql2pg-convert` (full inline conversion) |
| Plugin rewrites | Separate plugin system | Inline in `parse_repo.py` |
| Resume support | `.completed_objects` | `.completed_objects` (same) |
| Self-learning | `learner.py` → `rules/` | Claude Code appends to `rules/` directly |
| Context management | `context_manager.py` | Per-object `.json` files, batches of 25 |

---

## 3. Prerequisites

| Requirement | Needed for |
|---|---|
| Python 3.11+ | Running the CLI helper commands |
| pip | Installing the package |
| [Claude Code VS Code extension](https://marketplace.visualstudio.com/items?itemName=Anthropic.claude-code) | Assessment, conversion, validation |
| Active Claude subscription | Assessment, conversion, validation |
| AWS CLI configured | Data migration only (`migrate-data`) |
| psycopg2-binary | Apply DDL, validation |
| pymssql | Validation (SQL Server row-count comparison) |
| WeasyPrint *(optional)* | PDF reports (HTML reports always work) |

**Assessment and schema conversion require NO database connection.** You only need source + target DB access for `migrate-data` and `validate`.

---

## 4. Step 1 — Install sql2pg-cc

Clone or copy the package, then install it globally so the `sql2pg-cc` CLI is available everywhere:

```bash
# From the directory containing pyproject.toml
pip install -e .
```

Verify:

```bash
sql2pg-cc --version
```

You should see `sql2pg-cc, version 0.1.0`.

> **Note:** Run this once on your machine, not inside each DB project. After install, `sql2pg-cc` is available in any terminal.

---

## 5. Step 2 — Install the Claude Code skills

The skills are `.md` files that VS Code Claude Code reads as slash commands. Install them once:

```bash
sql2pg-cc install-skills
```

This copies the skills to `~/.claude/skills/sql2pg/`:

```
Installed 6 skills:
  /sql2pg-assess       — score every SQL object, design Q&A, assessment plan
  /sql2pg-convert      — convert T-SQL objects to PostgreSQL DDL
  /sql2pg-migrate-data — apply DDL + run AWS DMS migration
  /sql2pg-validate     — validate row counts, query diff, smoke tests
  /sql2pg-report       — generate HTML/PDF migration reports
  /sql2pg-eval         — conversion fixture eval (regression testing)
```

**Restart VS Code** after installing skills so Claude Code picks them up.

> If you update sql2pg-cc later, run `sql2pg-cc install-skills` again and restart VS Code.

---

## 6. Step 3 — Set up your DB project

Navigate to the root of your SQL Server repository (the repo that contains your `.sql`, `.dacpac`, or EF migration files):

```bash
cd /path/to/your-database-project
sql2pg-cc init
```

Output:

```
✓ Created .sql2pg/ directory structure
✓ Copied migration.yaml — edit this for your database
✓ Copied CLAUDE.md — this file guides the Claude Code agent
✓ Copied rules/type_mapping.yaml
✓ Copied rules/function_rewrites.yaml
✓ Copied rules/confidence_thresholds.yaml
✓ Appended .sql2pg/ to .gitignore

Next steps:
  1. Edit migration.yaml — set source.git_repo_path and database_name
  2. Open this folder in VS Code with Claude Code extension
  3. Run /sql2pg-assess to start the assessment
```

What `init` creates in your DB project:

```
YourDBProject/
├── migration.yaml          ← NEW — edit this with your DB details
├── CLAUDE.md               ← NEW — agent instructions (VS Code reads this automatically)
├── rules/                  ← NEW — type mappings and rewrite patterns
│   ├── type_mapping.yaml
│   ├── function_rewrites.yaml
│   └── confidence_thresholds.yaml
├── .gitignore              ← UPDATED — .sql2pg/ appended
└── .sql2pg/                ← NEW — working state (gitignored)
    ├── state/
    ├── converted_objects/
    ├── audit/
    └── reports/
```

Your existing `.sql` files are **never modified** — all output goes into `.sql2pg/`.

---

## 7. Step 4 — Edit migration.yaml

Open `migration.yaml` and fill in your details:

```yaml
source:
  # Path to the root of the SQL Server repo
  # Use "." if you ran sql2pg-cc init from the repo root
  git_repo_path: .

  # Glob patterns to find your SQL files
  sql_patterns:
    - "**/*.sql"           # catches all .sql files recursively
    - "**/*.dacpac"        # if you have DACPAC files
    - "Migrations/**/*.cs" # if you have EF Core migrations

  database_name: MyDatabase  # used in reports

  # ── live connection (only needed for migrate-data + validate) ──
  # Leave these blank for assess + convert (no DB needed)
  secret_arn: ""   # AWS Secrets Manager ARN for SQL Server credentials
  host: ""         # e.g. mydb.us-east-1.rds.amazonaws.com
  port: 1433

target:
  secret_arn: ""   # AWS Secrets Manager ARN for PostgreSQL credentials
  host: ""         # e.g. mypg.us-east-1.rds.amazonaws.com
  port: 5432
  database: mydb_pg

options:
  confidence_threshold: 0.80   # objects below this score are FLAGGED
  parallel_tables: 4           # DMS parallel table tasks

aws:
  region: us-east-1
  dms_replication_instance_class: dms.r5.large
```

**For assessment and conversion only:** You only need to set `git_repo_path`, `sql_patterns`, and `database_name`. Leave all connection details blank.

---

## 8. Step 5 — Open VS Code

Open your DB project folder in VS Code:

```bash
code .
```

Make sure the **Claude Code extension** is active (you should see the Claude icon in the sidebar or Activity Bar). Open the Claude Code chat panel.

Because `init` placed a `CLAUDE.md` at your project root, VS Code Claude Code reads it automatically — Claude already knows all the conversion rules, type mappings, file paths, and operating constraints before you type anything.

---

## 9. Phase 1 — Assessment (`/sql2pg-assess`)

### 9.1 Run the parser first

In the VS Code terminal:

```bash
sql2pg-cc parse --config migration.yaml
```

This walks your repo, extracts every SQL object (tables, views, procedures, functions, triggers, indexes), applies 7 deterministic rewrites (removes NOLOCK, converts IDENTITY, maps ISNULL→COALESCE, etc.) and writes one JSON file per object to `.sql2pg/state/objects/`.

Output:

```
Parsed 247 objects:
  tables:      89
  procedures:  94
  views:       31
  functions:   18
  triggers:    12
  indexes:     3
Written: .sql2pg/state/objects_index.json
Written: .sql2pg/state/objects/procedure/usp_GetOrders.json
Written: .sql2pg/state/objects/table/Orders.json
...
```

### 9.2 Run the assessment skill

In the Claude Code chat panel in VS Code:

```
/sql2pg-assess
```

Claude Code will:

1. **Read** `migration.yaml`, `objects_index.json`, and all rules files
2. **Load object files in batches of 25** — reads each object, checks for T-SQL compatibility issues (cursors, MERGE, dynamic SQL, TRY/CATCH, etc.), applies the scoring rubric
3. **Score and classify** every object:
   - `AUTO_CONVERT` — score ≥ threshold, can be converted automatically
   - `FLAGGED` — score below threshold, needs human review
   - `MANUAL` — has linked servers, CLR, cross-database refs, or unsupported types
4. **Write results** after each batch of 25 to `.sql2pg/state/assessment_result.json`
5. **Append audit entries** to `.sql2pg/audit/audit.jsonl`
6. **Analyse schema health** — detects missing PKs, wide tables (>30 cols), EAV patterns, repeating column groups
7. **Detect bounded contexts** — groups tables by co-access patterns in stored procedures
8. **Present findings and ask you up to 6 design questions** in the chat:
   - Single database or split by bounded context?
   - Naming convention (snake_case vs preserve original)?
   - EAV tables → JSONB?
   - Stored procedure disposition
   - Partition candidates
   - PostgreSQL extensions to enable
9. **Write** `.sql2pg/state/design_decisions_draft.yaml` with your answers
10. **Generate** an assessment HTML report

**Example chat interaction:**

```
[sql2pg-assess] Analysis complete.

Found 247 objects: 89 tables, 94 procedures, 31 views, 18 functions, 12 triggers

AUTO_CONVERT: 187 (76%)
FLAGGED:       48 (19%) — top issues: CURSOR (12), TRY/CATCH (21), Dynamic SQL (15)
MANUAL:        12  (5%) — linked servers, CLR functions

Schema health findings:
• 3 tables missing obvious primary keys: EventLog, TempImport, StagingQueue
• 2 wide tables (>30 cols): CustomerProfile (47), OrderSummary (38)
• 1 EAV pattern table: AttributeValues

Bounded contexts detected:
• Orders: [orders, order_items, order_status, shipments] (cohesion: 0.91)
• Customers: [customers, addresses, contacts] (cohesion: 0.87)
• Inventory: [products, stock, warehouses] (cohesion: 0.83)

I have 5 design questions before generating the final plan.

Do you want to migrate as a single PostgreSQL database, or split into separate
databases per bounded context?
  [1] Single database (recommended — simpler, lower risk)
  [2] Split by bounded context (microservice-ready, higher effort)
  [3] Custom — I'll describe what I want

Answer:
```

Type your answer in the chat. Claude will ask all questions then write the design draft.

---

## 10. Human gate 1 — Review design decisions

After `/sql2pg-assess` completes, review the generated design draft:

```bash
# Open in VS Code editor
code .sql2pg/state/design_decisions_draft.yaml
```

Example draft:

```yaml
# Generated by sql2pg-cc assess on 2026-06-02
# Edit this file if needed, then run: sql2pg-cc approve-design

architecture:
  split_strategy: single_database
  contexts:
    - name: Orders
      tables: [orders, order_items, order_status, shipments]
      target_schema: public

naming_convention:
  tables: snake_case
  columns: snake_case
  functions: snake_case

schema_changes:
  eav_to_jsonb: [attribute_values]
  partition_tables: []

sp_routing:
  prefer_functions: true
  flag_complex: false

extensions_required:
  - pgcrypto
```

Make any edits you want, then promote the draft:

```bash
sql2pg-cc approve-design
```

This validates the YAML schema and writes `.sql2pg/state/design_decisions.json`.

---

## 11. Human gate 2 — Approve migration

Before any live database phases run, record your approval:

```bash
sql2pg-cc approve --signed-by "Your Name"
```

This writes `.sql2pg/state/approval.json`. Without this file, `apply-ddl`, `migrate-data`, and `validate` will refuse to run.

---

## 12. Phase 2 — Schema Conversion (`/sql2pg-convert`)

In the Claude Code chat panel:

```
/sql2pg-convert
```

Claude Code will:

1. **Check** that `approval.json` and `design_decisions.json` exist
2. **Read** the assessment result and rules files
3. **Convert objects in topological order**: tables → indexes → constraints → views → functions → procedures → triggers → sequences
4. **For each AUTO_CONVERT object** (batches of 25):
   - Read the object JSON
   - Apply the full type mapping (30+ type conversions)
   - Apply all T-SQL → PL/pgSQL transforms
   - Route stored procedures to FUNCTION or PROCEDURE using deterministic 4-case routing
   - Convert TRY/CATCH → `BEGIN...EXCEPTION WHEN OTHERS THEN`
   - Convert cursors → `FOR row IN query LOOP`
   - Convert OUTPUT params → `FUNCTION...RETURNS RECORD` with OUT params
   - Write converted DDL to `.sql2pg/converted_objects/<type>/<name>.sql`
   - Append to `.sql2pg/state/.completed_objects`
5. **Write stubs** for FLAGGED and MANUAL objects (with TODO comments explaining what needs manual work)
6. **Self-learn** — after all objects are processed, reviews what patterns it applied that aren't already in `rules/function_rewrites.yaml` and appends new patterns as YAML entries
7. **Print a git upload guide** showing which files to review and commit

**Converted file example** (`.sql2pg/converted_objects/procedure/usp_get_orders.sql`):

```sql
-- ============================================================
-- Converted by sql2pg-cc (Claude Code) on 2026-06-02
-- Source:     StoredProcedures/usp_GetOrders.sql
-- Object:     procedure  usp_GetOrders  (dbo)
-- Confidence: 0.82 → AUTO_CONVERT
-- SP routing: FUNCTION RETURNS TABLE (has SELECT result set)
-- Plugin notes:
--   • dbo. → public.
--   • NOLOCK hints removed
--   • GETDATE() → NOW()
-- ============================================================
CREATE OR REPLACE FUNCTION public.usp_get_orders(
    p_customer_id INTEGER,
    p_start_date  TIMESTAMP WITHOUT TIME ZONE DEFAULT NULL
)
RETURNS TABLE (
    order_id    INTEGER,
    order_date  TIMESTAMP WITHOUT TIME ZONE,
    total       NUMERIC(19,4)
)
LANGUAGE plpgsql AS $$
BEGIN
    RETURN QUERY
    SELECT o.order_id, o.order_date, o.total
    FROM   public.orders o
    WHERE  o.customer_id = p_customer_id
    AND    (p_start_date IS NULL OR o.order_date >= p_start_date);
END;
$$;
```

**Reviewing converted files:**

The converted files are written to `.sql2pg/converted_objects/`. Review them in VS Code, then copy or move them to the appropriate location in your repo to commit:

```bash
# Review all converted procedures
ls .sql2pg/converted_objects/procedure/

# Open a specific file
code .sql2pg/converted_objects/procedure/usp_get_orders.sql
```

---

## 13. Phase 3 — Apply DDL to PostgreSQL

Once you've reviewed the converted DDL, apply it to your target PostgreSQL:

```bash
# Dry run first — applies DDL then rolls back
sql2pg-cc apply-ddl --dry-run --config migration.yaml

# Apply for real
sql2pg-cc apply-ddl --config migration.yaml
```

Objects are applied in topological order (tables before views before procedures before triggers). Any DDL error is logged with the full error message and the apply halts — fix the DDL and re-run.

> **Credentials note:** Connection credentials are fetched at runtime from AWS Secrets Manager (set `target.secret_arn` in `migration.yaml`). They are never written to disk.

---

## 14. Phase 4 — Data Migration (`/sql2pg-migrate-data`)

In the Claude Code chat panel:

```
/sql2pg-migrate-data
```

Claude Code runs the data migration helper and monitors progress:

```bash
sql2pg-cc migrate-data --config migration.yaml
```

Under the hood:
1. Creates an AWS DMS replication instance (or reuses an existing one tagged `sql2pg:run_id`)
2. Creates source (SQL Server) and target (PostgreSQL) endpoints
3. Creates a DMS full-load replication task for each table
4. Runs tables in parallel batches (`options.parallel_tables`, default 4)
5. Falls back to pgloader if DMS is not available

Claude Code reads the migration result JSON and reports progress in the chat.

---

## 15. Phase 5 — Validation (`/sql2pg-validate`)

```
/sql2pg-validate
```

Claude Code runs:

```bash
sql2pg-cc validate --config migration.yaml
```

Three validation layers:

1. **Row count comparison** — SELECT COUNT(*) on every table in both source and target. Reports mismatches.
2. **Query diff** — runs top-10 row queries on source and target, normalises and compares results. Reports data differences.
3. **Smoke tests** — if `options.smoke_test_script` is set in `migration.yaml`, runs that script and reports results.

Claude Code reads `.sql2pg/state/validation_result.json`, explains any issues found, and suggests remediation steps in the chat.

---

## 16. Human gate 3 — App regression sign-off

After your application regression test suite passes against the migrated PostgreSQL database, record the sign-off:

```bash
sql2pg-cc sign-off --results-file path/to/junit.xml --signed-by "Your Name"
```

This parses the JUnit XML, calculates pass/fail counts, and writes `.sql2pg/state/sign_off.json`:

```
PASS — 1,247/1,247 tests passed
✓ Sign-off written → .sql2pg/state/sign_off.json
```

---

## 17. Phase 6 — Reports (`/sql2pg-report`)

```
/sql2pg-report
```

Or generate directly from the terminal:

```bash
# Assessment report
sql2pg-cc report --phase assess --config migration.yaml

# Migration summary report
sql2pg-cc report --phase migration --config migration.yaml
```

Reports are written to `.sql2pg/reports/`:
- `assessment_plan.html` — object inventory, confidence scores, design decisions, bounded contexts
- `migration_report.html` — conversion summary, data migration results, validation results, sign-off status
- PDF versions if WeasyPrint is installed

---

## 18. Eval — Testing conversion quality

### Plugin eval (fast, CI-friendly — no Claude required)

Tests that the 7 deterministic plugin rewrites work correctly:

```bash
sql2pg-cc eval --plugin
```

Runs each fixture in `evals/plugin/fixtures/` through the plugin rewrites and compares the output to `evals/plugin/expected/`. Prints PASS/FAIL per fixture with a unified diff on failure. Exit code 0 = all pass.

Add this to your CI pipeline:

```yaml
# GitHub Actions example
- name: Plugin eval
  run: sql2pg-cc eval --plugin
```

### Conversion eval (inside VS Code — tests Claude's reasoning)

Opens a Claude Code session and converts the fixture files in `evals/conversion/`, then diffs each result against the expected output:

```
/sql2pg-eval
```

Claude Code will:
1. Read each `.tsql` file in `evals/conversion/`
2. Convert it inline using the same logic as `/sql2pg-convert`
3. Compare the output against the corresponding `.expected.pg.sql` file
4. Write a pass/fail report to `.sql2pg/reports/eval_report.md`

Fixtures included:
- `sp_with_output` — OUTPUT params → FUNCTION with OUT params
- `sp_result_set` — SELECT result set → FUNCTION RETURNS TABLE
- `sp_pure_dml` — pure DML → PROCEDURE
- `sp_try_catch` — TRY/CATCH → EXCEPTION WHEN OTHERS THEN

---

## 19. Resume after interruption

All skills are safe to interrupt and resume. Completed object keys (`type:name`) are written to `.sql2pg/state/.completed_objects` immediately after each object is processed.

If Claude Code is interrupted mid-run:
1. Re-run the same skill in VS Code chat
2. The skill reads `.completed_objects` at startup and skips all already-completed objects
3. Processing resumes from where it left off

```bash
# See what's been completed so far
cat .sql2pg/state/.completed_objects

# Count remaining
wc -l .sql2pg/state/.completed_objects
```

---

## 20. Data type reference

| SQL Server | PostgreSQL | Notes |
|---|---|---|
| `TINYINT` | `SMALLINT` | |
| `SMALLINT` | `SMALLINT` | |
| `INT` | `INTEGER` | |
| `BIGINT` | `BIGINT` | |
| `BIT` | `BOOLEAN` | |
| `DECIMAL(p,s)` | `NUMERIC(p,s)` | |
| `NUMERIC(p,s)` | `NUMERIC(p,s)` | |
| `MONEY` | `NUMERIC(19,4)` | |
| `SMALLMONEY` | `NUMERIC(10,4)` | |
| `FLOAT` | `DOUBLE PRECISION` | |
| `REAL` | `REAL` | |
| `CHAR(n)` | `CHAR(n)` | |
| `VARCHAR(n)` | `VARCHAR(n)` | |
| `VARCHAR(MAX)` | `TEXT` | |
| `NCHAR(n)` | `CHAR(n)` | N-prefix dropped |
| `NVARCHAR(n)` | `VARCHAR(n)` | N-prefix dropped |
| `NVARCHAR(MAX)` | `TEXT` | |
| `TEXT` | `TEXT` | |
| `NTEXT` | `TEXT` | |
| `DATETIME` | `TIMESTAMP WITHOUT TIME ZONE` | |
| `DATETIME2` | `TIMESTAMP WITHOUT TIME ZONE` | |
| `SMALLDATETIME` | `TIMESTAMP WITHOUT TIME ZONE` | |
| `DATETIMEOFFSET` | `TIMESTAMP WITH TIME ZONE` | |
| `DATE` | `DATE` | |
| `TIME` | `TIME` | |
| `UNIQUEIDENTIFIER` | `UUID` | |
| `VARBINARY(n)` | `BYTEA` | |
| `VARBINARY(MAX)` | `BYTEA` | |
| `IMAGE` | `BYTEA` | |
| `BINARY(n)` | `BYTEA` | |
| `XML` | `XML` | |
| `IDENTITY(seed,inc)` | `GENERATED ALWAYS AS IDENTITY` | |
| `ROWVERSION` | `BYTEA` | |
| `GEOGRAPHY` | `GEOMETRY` (PostGIS) | requires PostGIS extension |
| `GEOMETRY` | `GEOMETRY` (PostGIS) | requires PostGIS extension |
| `HIERARCHYID` | — | MANUAL — no direct equivalent |
| `SQL_VARIANT` | — | MANUAL — no direct equivalent |

---

## 21. Stored procedure routing reference

SP type routing is **deterministic** — checked in this order, first match wins:

| SP characteristic | PostgreSQL target | How caller invokes |
|---|---|---|
| Has `@Param TYPE OUTPUT` in params | `FUNCTION` with `OUT` params, `RETURNS RECORD` | `SELECT * FROM sp(args)` |
| Has `RETURN <expr>` (not bare `RETURN;`) in body | `FUNCTION RETURNS INTEGER` | `SELECT sp(args)` |
| Has `SELECT` without `INTO` in body | `FUNCTION RETURNS TABLE(...)` with `RETURN QUERY` | `SELECT * FROM sp(args)` |
| None of the above — pure DML | `PROCEDURE` | `CALL sp(args)` |

**Example — OUTPUT params:**

```sql
-- SQL Server
CREATE PROCEDURE usp_GetOrderCount
    @CustomerId INT,
    @Count      INT OUTPUT
AS
    SELECT @Count = COUNT(*) FROM orders WHERE customer_id = @CustomerId;
```

```sql
-- PostgreSQL
CREATE OR REPLACE FUNCTION public.usp_getordercount(
    p_customerid INTEGER,
    OUT p_count  INTEGER
) RETURNS RECORD LANGUAGE plpgsql AS $$
BEGIN
    SELECT COUNT(*) INTO p_count
    FROM   public.orders
    WHERE  customer_id = p_customerid;
END;
$$;
```

---

## 22. T-SQL → PL/pgSQL quick reference

| T-SQL | PL/pgSQL | Notes |
|---|---|---|
| `GETDATE()` | `NOW()` | |
| `GETUTCDATE()` | `NOW() AT TIME ZONE 'UTC'` | |
| `ISNULL(a, b)` | `COALESCE(a, b)` | |
| `LEN(x)` | `LENGTH(x)` | |
| `CHARINDEX(needle, haystack)` | `STRPOS(haystack, needle)` | **args are swapped** |
| `SUBSTRING(s, start, len)` | `SUBSTRING(s FROM start FOR len)` | |
| `NEWID()` | `gen_random_uuid()` | requires pgcrypto |
| `@@ROWCOUNT` | `GET DIAGNOSTICS _rc = ROW_COUNT` | declare `_rc BIGINT` first |
| `@@TRANCOUNT` | use savepoints | |
| `WITH (NOLOCK)` | *(remove)* | not needed in PG |
| `WITH (UPDLOCK)` | `FOR UPDATE` | |
| `dbo.` | `public.` | |
| `#TempTable` | regular table or CTE | or `CREATE TEMP TABLE` |
| `SELECT TOP N` | `SELECT ... LIMIT N` | |
| `IIF(cond, a, b)` | `CASE WHEN cond THEN a ELSE b END` | |
| `RAISERROR('msg', 16, 1)` | `RAISE EXCEPTION 'msg'` | |
| `PRINT 'msg'` | `RAISE NOTICE 'msg'` | |
| `YEAR(d)` | `EXTRACT(YEAR FROM d)` | |
| `MONTH(d)` | `EXTRACT(MONTH FROM d)` | |
| `DAY(d)` | `EXTRACT(DAY FROM d)` | |
| `DATEADD(day, n, d)` | `d + (n \|\| ' days')::INTERVAL` | |
| `DATEDIFF(day, a, b)` | `EXTRACT(DAY FROM b - a)` | |
| `CONVERT(INT, x)` | `x::INTEGER` | |
| `CAST(x AS INT)` | `x::INTEGER` | |
| `BEGIN TRY...END CATCH` | `BEGIN...EXCEPTION WHEN OTHERS THEN` | |
| `DECLARE cur CURSOR FOR ...` | `FOR row IN query LOOP` | |
| `INSERTED` (trigger) | `NEW` | |
| `DELETED` (trigger) | `OLD` | |
| `EXEC sp_name @p = val` | `CALL sp_name(val)` or `SELECT * FROM sp_name(val)` | depends on SP type |
| `EXEC(@sql)` | `EXECUTE sql_var` | dynamic SQL |
| `sp_executesql @sql` | `EXECUTE sql_var USING param1, param2` | parameterised dynamic SQL |

---

## 23. Project layout (what init creates)

After `sql2pg-cc init` and running the assessment + conversion, your DB project looks like:

```
YourDBProject/              ← your SQL Server repo (open in VS Code)
│
├── Schema/Tables/*.sql     ← your existing SQL files (untouched)
├── Schema/StoredProcedures/*.sql
├── Schema/Views/*.sql
│
├── migration.yaml          ← created by init — your migration config
├── CLAUDE.md               ← created by init — agent instructions for Claude Code
├── rules/                  ← created by init — conversion rules
│   ├── type_mapping.yaml
│   ├── function_rewrites.yaml
│   └── confidence_thresholds.yaml
│
├── .gitignore              ← .sql2pg/ appended by init
│
└── .sql2pg/                ← all working state (gitignored)
    ├── state/
    │   ├── objects_index.json          ← compact index of all parsed objects
    │   ├── objects/                    ← one JSON file per SQL object
    │   │   ├── procedure/
    │   │   │   └── usp_GetOrders.json
    │   │   ├── table/
    │   │   │   └── Orders.json
    │   │   └── ...
    │   ├── assessment_result.json      ← scores + classifications
    │   ├── design_decisions_draft.yaml ← from Q&A (edit before approving)
    │   ├── design_decisions.json       ← promoted by approve-design
    │   ├── approval.json               ← written by sql2pg-cc approve
    │   ├── .completed_objects          ← resume checkpoint (one key per line)
    │   ├── data_migration_result.json
    │   └── validation_result.json
    │
    ├── converted_objects/              ← output PostgreSQL DDL ← review + commit these
    │   ├── table/Orders.sql
    │   ├── view/vw_ActiveOrders.sql
    │   ├── function/fn_CalculateTax.sql
    │   ├── procedure/usp_GetOrders.sql
    │   ├── trigger/trg_OrderAudit.sql
    │   └── flagged/usp_ComplexProc.sql  ← has TODO comments
    │
    ├── audit/
    │   └── audit.jsonl                 ← append-only log of every agent action
    │
    └── reports/
        ├── assessment_plan.html
        ├── assessment_plan.pdf
        ├── migration_report.html
        └── migration_report.pdf
```

> `.sql2pg/` is gitignored. When you're happy with the converted DDL in `.sql2pg/converted_objects/`, move or copy those files to the appropriate location in your repo and commit them.

---

## 24. Package layout (the sql2pg-cc tool itself)

```
sql2pg-cc/                      ← the package source (C:\BG\sql2pg-cc)
│
├── sql2pg_cc/                  ← Python package
│   ├── cli.py                  ← Click CLI — all commands
│   ├── parse_repo.py           ← SQL/DACPAC/EF parser + 7 plugin rewrites
│   ├── apply_ddl.py            ← Apply converted DDL to target PostgreSQL
│   ├── run_dms.py              ← AWS DMS full-load + pgloader fallback
│   ├── validate.py             ← Row counts + query diff + smoke tests
│   ├── render_report.py        ← Jinja2 HTML + WeasyPrint PDF reports
│   ├── secrets.py              ← AWS Secrets Manager (lru_cache, never to disk)
│   ├── approve.py              ← Write approval.json
│   ├── approve_design.py       ← Validate + promote design draft
│   └── eval_plugins.py         ← Plugin eval runner
│
├── skills/                     ← Claude Code slash commands
│   ├── assess.md               → /sql2pg-assess  (500+ lines)
│   ├── convert.md              → /sql2pg-convert  (600+ lines)
│   ├── migrate-data.md         → /sql2pg-migrate-data
│   ├── validate.md             → /sql2pg-validate
│   ├── report.md               → /sql2pg-report
│   └── eval.md                 → /sql2pg-eval
│
├── templates/                  ← Copied into DB projects by sql2pg-cc init
│   ├── migration.yaml          ← Config template
│   └── CLAUDE.md               ← 650-line Claude Code agent instructions
│
├── rules/                      ← Default rules (copied into DB projects)
│   ├── type_mapping.yaml
│   ├── function_rewrites.yaml
│   └── confidence_thresholds.yaml
│
├── evals/
│   ├── plugin/                 ← Plugin eval fixtures (CI, no Claude)
│   │   ├── fixtures/           ← input .sql files
│   │   └── expected/           ← expected .expected.sql outputs
│   └── conversion/             ← Conversion eval fixtures (run in Claude Code)
│       ├── sp_with_output.tsql + .expected.pg.sql
│       ├── sp_result_set.tsql  + .expected.pg.sql
│       ├── sp_pure_dml.tsql    + .expected.pg.sql
│       └── sp_try_catch.tsql   + .expected.pg.sql
│
├── pyproject.toml              ← Package config (no anthropic dependency)
├── requirements.txt
└── README.md
```

### All CLI commands

| Command | DB required? | What it does |
|---|---|---|
| `sql2pg-cc init` | No | Scaffold migration.yaml, CLAUDE.md, .sql2pg/, rules/ into current project |
| `sql2pg-cc install-skills` | No | Copy skills/ → ~/.claude/skills/sql2pg/ |
| `sql2pg-cc parse` | No | Parse repo + apply plugins → .sql2pg/state/objects* |
| `sql2pg-cc approve-design` | No | Validate + promote design_decisions_draft.yaml |
| `sql2pg-cc approve` | No | Write .sql2pg/state/approval.json |
| `sql2pg-cc apply-ddl [--dry-run]` | Target only | Apply .sql2pg/converted_objects/ DDL to PostgreSQL |
| `sql2pg-cc migrate-data` | Source + Target | AWS DMS full-load with pgloader fallback |
| `sql2pg-cc validate` | Source + Target | Row counts + query diff + smoke tests |
| `sql2pg-cc report [--phase assess\|migration]` | No | Generate HTML/PDF reports |
| `sql2pg-cc sign-off --results-file junit.xml` | No | Record app regression sign-off |
| `sql2pg-cc eval --plugin` | No | Plugin eval (CI-friendly, no Claude) |

### All Claude Code slash commands

| Slash command | Installed from | What Claude Code does |
|---|---|---|
| `/sql2pg-assess` | `skills/assess.md` | Parse, score, design Q&A, write assessment + design draft |
| `/sql2pg-convert` | `skills/convert.md` | Convert T-SQL → PL/pgSQL, write converted_objects/, self-learn |
| `/sql2pg-migrate-data` | `skills/migrate-data.md` | Run apply-ddl + migrate-data, monitor progress |
| `/sql2pg-validate` | `skills/validate.md` | Run validate, read results, explain issues |
| `/sql2pg-report` | `skills/report.md` | Run report, show output paths |
| `/sql2pg-eval` | `skills/eval.md` | Convert eval fixtures inline, diff against expected |

---

## 25. Troubleshooting

**`sql2pg-cc: command not found`**

```bash
pip install -e /path/to/sql2pg-cc
```

Make sure the pip scripts directory is in your PATH. On Windows: `%APPDATA%\Python\Scripts`. On macOS/Linux: `~/.local/bin`.

---

**Skill not found in VS Code (`/sql2pg-assess` does nothing)**

1. Run `sql2pg-cc install-skills`
2. Restart VS Code completely (not just reload window)
3. Check that `~/.claude/skills/sql2pg/assess.md` exists

---

**`parse` finds 0 objects**

Check `source.sql_patterns` in `migration.yaml` matches your file layout. Run:

```bash
# Test the glob manually from your repo root
python -c "import glob; print(glob.glob('**/*.sql', recursive=True))"
```

If your SQL files are nested under a subfolder, adjust the pattern:
```yaml
sql_patterns:
  - "src/Database/**/*.sql"
```

---

**`approval.json missing` error from apply-ddl / migrate-data**

Run:
```bash
sql2pg-cc approve --signed-by "Your Name"
```

---

**Claude Code says "skill not found" or reads the wrong skill**

Skills are installed to `~/.claude/skills/sql2pg/`. Each skill filename maps to its slash command:

| File | Command |
|---|---|
| `~/.claude/skills/sql2pg/assess.md` | `/sql2pg-assess` |
| `~/.claude/skills/sql2pg/convert.md` | `/sql2pg-convert` |

Run `sql2pg-cc install-skills` to check what was installed.

---

**Assessment stops mid-way**

Re-run `/sql2pg-assess` in VS Code. The skill reads `.sql2pg/state/.completed_objects` and skips already-scored objects. You won't lose any work.

---

**Converted DDL fails to apply (syntax error)**

1. Open the failing file: `.sql2pg/converted_objects/<type>/<name>.sql`
2. Fix the syntax manually
3. Re-run `sql2pg-cc apply-ddl`

Or run the dry-run first to see all errors before applying:

```bash
sql2pg-cc apply-ddl --dry-run --config migration.yaml
```

---

**DMS task fails to create**

Ensure your AWS IAM user/role has these permissions:
- `dms:CreateReplicationInstance`
- `dms:CreateEndpoint`
- `dms:CreateReplicationTask`
- `dms:StartReplicationTask`
- `dms:DescribeReplicationTasks`

Also ensure a DMS replication subnet group exists in your VPC.

---

**WeasyPrint PDF not generating**

HTML reports always work without WeasyPrint. To get PDFs on macOS:
```bash
brew install weasyprint
```

On Ubuntu/Debian:
```bash
sudo apt install python3-weasyprint
```

---

## 26. FAQ

**Q: Does this require an Anthropic API key?**

No. sql2pg-cc uses Claude Code running on your Claude subscription (VS Code extension or Claude Code CLI). There is no `ANTHROPIC_API_KEY` anywhere in the codebase and no calls to the Anthropic API.

---

**Q: What Claude model is used?**

Whatever model Claude Code uses in your subscription. As of 2026, Claude Code defaults to Claude Sonnet for most tasks. The skills are written to work with any recent Claude model.

---

**Q: How is conversion quality compared to calling the API directly?**

The same Claude model is used either way. Quality is equivalent. The difference is that sql2pg-cc skills include a comprehensive inline reference (type mappings, transform examples, SP routing logic, scoring rubric) that guides Claude's reasoning — this often produces better results than a blank API call.

---

**Q: Can I run assessment on a repo without a live database?**

Yes. `parse`, `approve`, `approve-design`, `apply-ddl` and `report` all work offline. Assessment and conversion only need VS Code Claude Code (internet required for the LLM, but not for DB access).

---

**Q: What if a stored procedure is too complex to auto-convert?**

It's classified `FLAGGED` (score below threshold) or `MANUAL` (linked server, CLR, etc.). A stub file is written to `.sql2pg/converted_objects/flagged/<name>.sql` with TODO comments explaining exactly what needs manual work. You complete it manually.

---

**Q: How does resume work if VS Code crashes mid-conversion?**

Each object's key (`type:name`) is written to `.sql2pg/state/.completed_objects` immediately after processing. Re-running `/sql2pg-convert` skips all keys already in that file. You won't re-process anything that was already converted.

---

**Q: What PostgreSQL version is targeted?**

PostgreSQL 14+ (Amazon RDS default as of 2026). Syntax like `GENERATED ALWAYS AS IDENTITY`, `\COPY`, and `gen_random_uuid()` is used throughout.

---

**Q: Can I add custom conversion rules?**

Yes. Edit `rules/function_rewrites.yaml` in your DB project. The `/sql2pg-convert` skill reads this file at startup and applies matching patterns before doing deeper reasoning. The self-learning step at the end of `/sql2pg-convert` also appends new patterns automatically.

---

**Q: Will credentials ever be written to disk?**

No. Credentials are fetched at runtime from AWS Secrets Manager via `boto3` and held in memory with `@lru_cache`. They are never written to `migration.yaml`, audit logs, or any file. The only things written to disk are SQL DDL, JSON state files, and audit entries — none of which contain credentials.

---

**Q: Can I use this without AWS?**

Yes for assessment and schema conversion — these phases have no AWS dependency. For data migration, you need either AWS DMS (preferred) or pgloader installed locally as a fallback. For credential management, the tool expects AWS Secrets Manager, but you can modify `secrets.py` to fetch from any source.
