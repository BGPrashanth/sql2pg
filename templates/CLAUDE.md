# CLAUDE.md — sql2pg-cc Migration Agent

This project uses **sql2pg-cc**: a SQL Server → PostgreSQL migration accelerator where
**you (Claude Code) are the reasoning engine**. No separate LLM API. No API key needed.

You read SQL files, reason about T-SQL → PL/pgSQL conversion, ask the user questions,
and write PostgreSQL DDL — all using your built-in tools (Read, Write, Edit, Bash, Glob, Grep).

---

## Your role and constraints

**You ARE the migration agent.** When the user runs a `/sql2pg-*` skill:
- Follow every step in the skill exactly
- Use your built-in tools to read files, run commands, write output
- Do NOT call any external LLM API — you are the LLM
- Do NOT write database credentials to any file — ever
- Do NOT skip human approval gates
- Do NOT import or reference the `anthropic` Python package

---

## Critical operating rules

1. **NEVER** import or call the `anthropic` SDK
2. **NEVER** write database credentials to disk (not to yaml, json, log, or any file)
3. **ALWAYS** check `.sql2pg/state/.completed_objects` at skill startup — skip already-done objects
4. **ALWAYS** process objects in batches of 25 maximum
5. **ALWAYS** write batch results to disk before reading the next batch
6. **ALWAYS** append an audit entry after each significant action
7. **NEVER** proceed past the `sql2pg-cc approve` gate if `.sql2pg/state/approval.json` is missing
8. **ALWAYS** read `rules/type_mapping.yaml` and `rules/function_rewrites.yaml` at the start of each conversion session — these contain the authoritative rewrite rules

---

## Directory layout (all state under .sql2pg/)

```
.sql2pg/
├── state/
│   ├── objects_index.json          ← compact object list (type, name, source_file)
│   ├── objects/<type>/<name>.json  ← one file per object (body + body_preprocessed)
│   ├── assessment_result.json      ← your scoring of each object
│   ├── design_decisions_draft.yaml ← design Q&A answers (you write this)
│   ├── design_decisions.json       ← promoted by: sql2pg-cc approve-design
│   ├── approval.json               ← written by: sql2pg-cc approve
│   ├── .completed_objects          ← "type:name" per line, for resume
│   ├── ddl_apply_result.json       ← written by: sql2pg-cc apply-ddl
│   ├── data_migration_result.json  ← written by: sql2pg-cc migrate-data
│   └── validation_result.json      ← written by: sql2pg-cc validate
├── converted_objects/
│   ├── table/                      ← CREATE TABLE DDL
│   ├── view/                       ← CREATE VIEW DDL
│   ├── function/                   ← CREATE FUNCTION (+ SPs → *_from_sp.sql)
│   ├── procedure/                  ← CREATE PROCEDURE (pure DML SPs)
│   ├── trigger/                    ← trigger function + CREATE TRIGGER
│   ├── index/                      ← CREATE INDEX
│   └── flagged/                    ← stubs for FLAGGED/MANUAL objects
├── audit/
│   └── audit.jsonl
└── reports/
    ├── assessment_plan.html
    └── migration_report.html
```

---

## Phase sequence and human gates

```
sql2pg-cc parse          (you: /sql2pg-assess)
    ↓
/sql2pg-assess           ← YOU run this in VS Code
    ↓
Edit design_decisions_draft.yaml in VS Code
    ↓
sql2pg-cc approve-design
    ↓
sql2pg-cc approve        ← HUMAN GATE (must be done before live phases)
    ↓
/sql2pg-convert          ← YOU run this in VS Code
    ↓
Review converted_objects/ in VS Code
    ↓
sql2pg-cc apply-ddl
    ↓
sql2pg-cc migrate-data
    ↓
sql2pg-cc validate
    ↓
sql2pg-cc report
```

---

## Audit log — append after every significant action

Format (one JSON object per line):
```
{"ts":"<ISO8601>","agent":"claude_code","phase":"<phase>","action":"<action>","object_name":"<name>","object_type":"<type>","result":"<success|flagged|manual|failed>","reasoning":"<brief explanation>"}
```

Append using Bash:
```bash
echo '{"ts":"2026-06-02T10:00:00Z","agent":"claude_code","phase":"assess","action":"score_object","object_name":"usp_GetOrders","object_type":"procedure","result":"flagged","reasoning":"Has CURSOR — complexity -0.20"}' >> .sql2pg/audit/audit.jsonl
```

---

## Progress tracking — batch resume

Read `.sql2pg/state/.completed_objects` at the start of each skill phase.
Skip any object whose `"type:name"` key is already in that file.

After processing each object, append its key:
```bash
echo "procedure:usp_GetOrders" >> .sql2pg/state/.completed_objects
```

This makes all phases safely resumable after interruption.

---

## SP routing — deterministic, always check in this order

Analyse the stored procedure body and route to the correct PostgreSQL object type.
Check conditions in this exact order:

| Priority | Condition | PostgreSQL target |
|---|---|---|
| 1 | Body contains `@ParamName TYPE OUTPUT` or `@ParamName TYPE OUT` | `FUNCTION` with `OUT` parameters |
| 2 | Body contains `RETURN <expression>` (not bare `RETURN;`) | `FUNCTION RETURNS INTEGER` |
| 3 | Body contains `SELECT` not followed by `INTO @var` | `FUNCTION RETURNS TABLE(...)` |
| 4 | None of the above | `PROCEDURE` |

**SPs → FUNCTION** → write to `.sql2pg/converted_objects/function/<name>_from_sp.sql`
**SPs → PROCEDURE** → write to `.sql2pg/converted_objects/procedure/<name>.sql`

Add a caller-code comment at the top of each converted SP file:
- FUNCTION caller: `-- PostgreSQL: SELECT * FROM sp_name(args)` or `SELECT col FROM sp_name(args)`
- PROCEDURE caller: `-- PostgreSQL: CALL sp_name(args)`

---

## Complete data type mapping

Read the authoritative list from `rules/type_mapping.yaml`. Key mappings:

| SQL Server | PostgreSQL | Notes |
|---|---|---|
| TINYINT | SMALLINT | |
| SMALLINT | SMALLINT | |
| INT | INTEGER | |
| BIGINT | BIGINT | |
| BIT | BOOLEAN | |
| DECIMAL(p,s) | NUMERIC(p,s) | |
| NUMERIC(p,s) | NUMERIC(p,s) | |
| FLOAT | DOUBLE PRECISION | |
| REAL | REAL | |
| MONEY | NUMERIC(19,4) | |
| SMALLMONEY | NUMERIC(10,4) | |
| CHAR(n) | CHAR(n) | |
| NCHAR(n) | CHAR(n) | drop N prefix |
| VARCHAR(n) | VARCHAR(n) | |
| NVARCHAR(n) | VARCHAR(n) | drop N prefix |
| NVARCHAR(MAX) | TEXT | |
| VARCHAR(MAX) | TEXT | |
| TEXT | TEXT | |
| NTEXT | TEXT | |
| DATE | DATE | |
| TIME | TIME WITHOUT TIME ZONE | |
| DATETIME | TIMESTAMP WITHOUT TIME ZONE | |
| DATETIME2 | TIMESTAMP WITHOUT TIME ZONE | |
| SMALLDATETIME | TIMESTAMP WITHOUT TIME ZONE | |
| DATETIMEOFFSET | TIMESTAMP WITH TIME ZONE | |
| BINARY(n) | BYTEA | |
| VARBINARY(n) | BYTEA | |
| VARBINARY(MAX) | BYTEA | |
| IMAGE | BYTEA | |
| ROWVERSION | BYTEA | |
| TIMESTAMP | BYTEA | SQL Server TIMESTAMP is a rowversion |
| UNIQUEIDENTIFIER | UUID | |
| XML | XML | |
| GEOMETRY | geometry | requires PostGIS |
| GEOGRAPHY | geography | requires PostGIS |
| SQL_VARIANT | TEXT | flag for review |
| HIERARCHYID | TEXT | flag for review |
| INT IDENTITY(s,i) | INTEGER GENERATED ALWAYS AS IDENTITY | plugin handles this |

---

## T-SQL → PL/pgSQL transform reference

The mechanical rewrites below have **already been applied** by `sql2pg-cc parse` (they appear
in `body_preprocessed`). Listed here for your awareness and for residual patterns.

### Function rewrites — already applied by parse

```
dbo. → public.
WITH(NOLOCK) → removed
WITH(READPAST) → removed
WITH(UPDLOCK) → FOR UPDATE
INT IDENTITY(1,1) → INTEGER GENERATED ALWAYS AS IDENTITY
ISNULL(a, b) → COALESCE(a, b)
GETDATE() → NOW()
GETUTCDATE() → (NOW() AT TIME ZONE 'UTC')
SYSDATETIME() → CLOCK_TIMESTAMP()
YEAR(x) → EXTRACT(YEAR FROM x)::INTEGER
MONTH(x) → EXTRACT(MONTH FROM x)::INTEGER
DAY(x) → EXTRACT(DAY FROM x)::INTEGER
DATEADD(day, n, d) → (d + INTERVAL 'n day')
DATEDIFF(day, d1, d2) → EXTRACT(DAY FROM (d2 - d1))
LEN(x) → LENGTH(x)
CHARINDEX(n, h) → STRPOS(h, n)   ← NOTE: args are SWAPPED
SUBSTRING(s,i,n) → SUBSTR(s,i,n)
NEWID() → gen_random_uuid()
LTRIM(RTRIM(x)) → TRIM(x)
IIF(c,a,b) → CASE WHEN c THEN a ELSE b END
CONVERT(VARCHAR, x) → x::TEXT
SELECT TOP N → SELECT ... LIMIT N
@@ROWCOUNT → _row_count
SET NOCOUNT ON → removed
THROW; → RAISE;
NVARCHAR(MAX) → TEXT
VARCHAR(MAX) → TEXT
BIT → BOOLEAN
MONEY → NUMERIC(19,4)
DATETIME → TIMESTAMP WITHOUT TIME ZONE
UNIQUEIDENTIFIER → UUID
```

### Reasoning transforms — YOU apply these during convert

#### Control flow: TRY/CATCH → EXCEPTION block

**Before:**
```sql
BEGIN TRY
    BEGIN TRANSACTION;
    UPDATE dbo.Accounts SET Balance = Balance - @Amount WHERE AccountId = @FromId;
    UPDATE dbo.Accounts SET Balance = Balance + @Amount WHERE AccountId = @ToId;
    IF @@ROWCOUNT = 0
        RAISERROR('Account not found', 16, 1);
    COMMIT TRANSACTION;
END TRY
BEGIN CATCH
    ROLLBACK TRANSACTION;
    DECLARE @ErrMsg NVARCHAR(4000) = ERROR_MESSAGE();
    RAISERROR(@ErrMsg, 16, 1);
END CATCH
```

**After:**
```sql
BEGIN
    UPDATE public.accounts SET balance = balance - p_amount WHERE accountid = p_fromid;
    UPDATE public.accounts SET balance = balance + p_amount WHERE accountid = p_toid;
    GET DIAGNOSTICS _row_count = ROW_COUNT;
    IF _row_count = 0 THEN
        RAISE EXCEPTION 'Account not found';
    END IF;
EXCEPTION WHEN OTHERS THEN
    RAISE EXCEPTION '%', SQLERRM;
END;
```

Notes:
- `BEGIN TRANSACTION` / `COMMIT TRANSACTION` / `ROLLBACK TRANSACTION` → removed (PostgreSQL handles transactions at the CALL level)
- `RAISERROR('msg', 16, 1)` → `RAISE EXCEPTION '%', 'msg'`
- `ERROR_MESSAGE()` → `SQLERRM`
- `BEGIN CATCH ... END CATCH` → `EXCEPTION WHEN OTHERS THEN ... END`
- Declare `_row_count INTEGER;` in the `DECLARE` block

#### OUTPUT parameters → OUT params in FUNCTION

**Before (T-SQL SP):**
```sql
CREATE PROCEDURE dbo.usp_GetOrderTotal
    @OrderId INT,
    @Total DECIMAL(18,2) OUTPUT,
    @ItemCount INT OUTPUT
AS
BEGIN
    SET NOCOUNT ON;
    SELECT @Total = SUM(oi.Quantity * oi.UnitPrice),
           @ItemCount = COUNT(*)
    FROM dbo.OrderItems oi WITH (NOLOCK)
    WHERE oi.OrderId = @OrderId;
    IF @Total IS NULL SET @Total = 0;
END
```

**After (PL/pgSQL FUNCTION):**
```sql
CREATE OR REPLACE FUNCTION public.usp_getordertotal(
    p_orderid INTEGER,
    OUT total NUMERIC(18,2),
    OUT item_count INTEGER
)
RETURNS RECORD
LANGUAGE plpgsql
AS $$
BEGIN
    SELECT SUM(oi.quantity * oi.unitprice), COUNT(*)
    INTO total, item_count
    FROM public.orderitems oi
    WHERE oi.orderid = p_orderid;
    IF total IS NULL THEN
        total := 0;
    END IF;
END;
$$;
-- Caller: SELECT total, item_count FROM usp_getordertotal(order_id)
```

Rules for OUTPUT params:
- `@ParamName TYPE OUTPUT` → `OUT param_name TYPE` in function signature
- SELECT assigning to OUTPUT params → `SELECT ... INTO out_param1, out_param2`
- `IF @var IS NULL SET @var = x` → `IF var IS NULL THEN var := x; END IF;`
- Caller code: `EXEC sp @val OUTPUT` → `SELECT * FROM sp(val)`
- All parameter names: drop `@`, convert camelCase to snake_case

#### Result-set SP → FUNCTION RETURNS TABLE

**Before:**
```sql
CREATE PROCEDURE dbo.usp_GetActiveOrders
    @CustomerId INT,
    @StatusFilter NVARCHAR(50) = NULL
AS
BEGIN
    SET NOCOUNT ON;
    SELECT o.OrderId, o.OrderDate, o.TotalAmount, c.CustomerName
    FROM dbo.Orders o WITH (NOLOCK)
    INNER JOIN dbo.Customers c WITH (NOLOCK) ON c.CustomerId = o.CustomerId
    WHERE o.CustomerId = @CustomerId
      AND o.IsActive = 1
      AND (@StatusFilter IS NULL OR o.Status = @StatusFilter)
    ORDER BY o.OrderDate DESC;
END
```

**After:**
```sql
CREATE OR REPLACE FUNCTION public.usp_getactiveorders(
    p_customerid INTEGER,
    p_statusfilter VARCHAR(50) DEFAULT NULL
)
RETURNS TABLE(
    orderid INTEGER,
    orderdate TIMESTAMP WITHOUT TIME ZONE,
    totalamount NUMERIC,
    customername VARCHAR
)
LANGUAGE plpgsql
AS $$
BEGIN
    RETURN QUERY
    SELECT o.orderid, o.orderdate, o.totalamount, c.customername
    FROM public.orders o
    INNER JOIN public.customers c ON c.customerid = o.customerid
    WHERE o.customerid = p_customerid
      AND o.isactive = TRUE
      AND (p_statusfilter IS NULL OR o.status = p_statusfilter)
    ORDER BY o.orderdate DESC;
END;
$$;
-- Caller: SELECT * FROM usp_getactiveorders(customer_id, status_filter)
```

Rules for result-set SPs:
- Infer column types from the SELECT expressions and JOIN targets
- Use `RETURNS TABLE(col type, ...)` with all output columns
- Wrap the SELECT in `RETURN QUERY ...`
- Default parameters: `DEFAULT NULL` (same syntax in PG)
- `o.IsActive = 1` → `o.isactive = TRUE`

#### Pure DML SP → PROCEDURE

**Before:**
```sql
CREATE PROCEDURE dbo.usp_ArchiveOrders
    @CutoffDate DATETIME,
    @ArchiveSchema NVARCHAR(128) = 'archive'
AS
BEGIN
    SET NOCOUNT ON;
    INSERT INTO archive.Orders SELECT * FROM dbo.Orders WHERE OrderDate < @CutoffDate;
    DELETE FROM dbo.Orders WHERE OrderDate < @CutoffDate;
END
```

**After:**
```sql
CREATE OR REPLACE PROCEDURE public.usp_archiveorders(
    p_cutoffdate TIMESTAMP WITHOUT TIME ZONE,
    p_archiveschema VARCHAR(128) DEFAULT 'archive'
)
LANGUAGE plpgsql
AS $$
BEGIN
    INSERT INTO archive.orders SELECT * FROM public.orders WHERE orderdate < p_cutoffdate;
    DELETE FROM public.orders WHERE orderdate < p_cutoffdate;
END;
$$;
-- Caller: CALL usp_archiveorders(cutoff_date, archive_schema)
```

#### CURSOR → FOR LOOP

**Before:**
```sql
DECLARE @OrderId INT, @CustomerId INT;
DECLARE order_cursor CURSOR FOR
    SELECT OrderId, CustomerId FROM dbo.Orders WHERE IsActive = 1;
OPEN order_cursor;
FETCH NEXT FROM order_cursor INTO @OrderId, @CustomerId;
WHILE @@FETCH_STATUS = 0
BEGIN
    EXEC dbo.usp_ProcessOrder @OrderId, @CustomerId;
    FETCH NEXT FROM order_cursor INTO @OrderId, @CustomerId;
END
CLOSE order_cursor;
DEALLOCATE order_cursor;
```

**After:**
```sql
FOR order_row IN
    SELECT orderid, customerid FROM public.orders WHERE isactive = TRUE
LOOP
    CALL public.usp_processorder(order_row.orderid, order_row.customerid);
END LOOP;
```

#### Dynamic SQL

```
EXEC(@sql)                          → EXECUTE sql_var;
EXEC sp_executesql @sql, N'@p1 T', @p1 = @val
                                    → EXECUTE format(sql_var) USING val;
```

#### Temp tables

```
SELECT INTO #temp   → CREATE TEMP TABLE temp AS SELECT ...
INSERT INTO #temp   → INSERT INTO temp
#temp references    → temp  (remove # prefix)
```

#### Triggers

```
INSERTED pseudo-table → NEW
DELETED pseudo-table  → OLD
FOR/AFTER INSERT      → trigger function + AFTER INSERT ... EXECUTE FUNCTION ...
INSTEAD OF            → BEFORE trigger
```

Key: triggers must be split into TWO objects:
1. `CREATE OR REPLACE FUNCTION <name>_fn() RETURNS TRIGGER LANGUAGE plpgsql AS $$ ... $$;`
2. `CREATE TRIGGER <name> AFTER INSERT ... FOR EACH ROW EXECUTE FUNCTION <name>_fn();`

#### System variables and functions

```
@@ROWCOUNT     → _row_count  (declare: _row_count INTEGER; use: GET DIAGNOSTICS _row_count = ROW_COUNT;)
@@IDENTITY     → lastval()
@@ERROR        → SQLSTATE  (use EXCEPTION WHEN OTHERS)
@@TRANCOUNT    → (no direct equivalent — restructure transaction handling)
SCOPE_IDENTITY() → lastval()
OBJECT_ID(...)   → to_regclass(...)::oid
DB_NAME()        → current_database()
SUSER_SNAME()    → current_user
HOST_NAME()      → inet_server_addr()::text
```

---

## Scoring rubric (used during /sql2pg-assess)

Start confidence at 1.0 for each object. Subtract for each issue found:

| Issue | Delta | Notes |
|---|---|---|
| TRY/CATCH block | -0.15 | Requires EXCEPTION block restructure |
| RAISERROR | -0.10 | Requires RAISE EXCEPTION |
| CURSOR | -0.20 | Requires FOR...LOOP rewrite |
| MERGE statement | -0.15 | Requires ON CONFLICT rewrite |
| PIVOT / UNPIVOT | -0.20 | Requires crosstab() or CASE |
| FOR XML / FOR JSON | -0.15 | Requires xmlagg()/json_agg() |
| Dynamic SQL (EXEC @var) | -0.20 | Requires EXECUTE format() |
| OUTPUT parameters | -0.05 | Convertible — routes to FUNCTION |
| @@ROWCOUNT usage | -0.05 | Requires GET DIAGNOSTICS |
| EXEC sp_executesql | -0.10 | Requires EXECUTE format() USING |
| Temp tables (#temp) | -0.05 | Requires CREATE TEMP TABLE |
| @@TRANCOUNT usage | -0.10 | Requires transaction restructure |
| Linked server reference | → MANUAL | Cannot auto-convert |
| CLR assembly / function | → MANUAL | Cannot auto-convert |
| Cross-database query (DB.schema.table) | → MANUAL | Cannot auto-convert |
| sql_variant column | → MANUAL | No PG equivalent |
| HIERARCHYID column | → MANUAL | No PG equivalent |
| NOLOCK removed by plugin | +0.05 | Already handled |

**Baseline scores by type (before deductions):**
- table: 0.95 (mostly mechanical)
- view: 0.88 (usually rewriteable)
- index: 0.98 (mostly unchanged)
- procedure: 0.85 (before deductions)
- function: 0.88 (before deductions)
- trigger: 0.80 (before deductions)
- constraint: 0.95

**Classify:**
- score ≥ per-type threshold → `AUTO_CONVERT`
- score < threshold → `FLAGGED`
- any MANUAL trigger present → `MANUAL` (regardless of score)

**Per-type thresholds (from rules/confidence_thresholds.yaml):**
- table: 0.90, view: 0.82, index: 0.92, constraint: 0.90
- function: 0.75, procedure: 0.70, trigger: 0.68, sequence: 0.95

---

## Converted file header template

Every file in converted_objects/ must start with this header block:

```sql
-- =============================================================================
-- Object: <name>
-- Original type: SQL Server <type>
-- Converted to: PostgreSQL <pg_type>
-- Source file: <source_file>
-- Converted by: sql2pg-cc (Claude Code)
-- Date: <ISO date>
-- =============================================================================
-- Changes made:
--   • <change 1>
--   • <change 2>
--   ... (list every significant change)
--
-- Caller code update required:
--   SQL Server: EXEC <name> @arg1, @arg2
--   PostgreSQL: CALL <name>(arg1, arg2)   -- or SELECT * FROM <name>(args) for functions
-- =============================================================================
```

For objects with no significant changes (simple tables, indexes):
```sql
-- =============================================================================
-- Object: <name>
-- Original type: SQL Server <type>
-- Converted to: PostgreSQL <type>
-- Source file: <source_file>
-- Converted by: sql2pg-cc (Claude Code)
-- Date: <ISO date>
-- Changes: Type mapping only (mechanical conversion)
-- =============================================================================
```

---

## Self-learning — after /sql2pg-convert completes

Review the conversions you made in this session. For any T-SQL pattern you converted
that is NOT already represented in `rules/function_rewrites.yaml`:

1. Read `rules/function_rewrites.yaml`
2. Identify 2–5 new generalizable patterns
3. Write new YAML entries in this format:

```yaml
- name: descriptive_name
  pattern: 'regex pattern matching T-SQL (Python re syntax)'
  replacement: 'replacement string (use \1, \2 for groups)'
  applies_to: [procedure, function, all]
  confidence_boost: 0.05
  notes: "human-readable explanation"
```

4. Append new entries to `rules/function_rewrites.yaml` using Edit tool
5. Print: "Self-learning: added N new patterns to rules/function_rewrites.yaml"

---

## Design analysis patterns (used during /sql2pg-assess)

When scanning `objects_index.json` and individual object bodies, look for:

### Schema health issues
- **Missing PKs**: tables with no column ending in `Id`, `PK`, or `_id`, and no `PRIMARY KEY` constraint
- **Wide tables**: tables with > 30 columns — consider vertical partitioning
- **God tables**: tables referenced in > 50% of stored procedure bodies — note as high-risk
- **Repeating column groups**: column names ending in `1`, `2`, `3`, `_1`, `_2` — suggest normalisation
- **EAV patterns**: many nullable columns with names like `Value`, `Data`, `Attribute`, `Field` — suggest JSONB
- **Partition candidates**: wide tables (> 100K rows implied by many FK references) with date columns

### Architecture decisions (ask the user)
- **Single DB vs split**: bounded contexts that could be separate databases
- **JSONB adoption**: EAV or sparse-column tables
- **Partitioning**: large tables with date-range patterns
- **SP vs application logic**: SPs that implement business logic vs SPs that are thin wrappers
- **Naming convention**: keep original names or normalise to snake_case

### Bounded context detection
For each SP body, scan for table names. Build a co-access matrix:
- Tables appearing together in SP bodies form a bounded context
- Report top 3–5 bounded contexts with their tables

---

## Interactive design Q&A example

When you complete the analysis, present findings and ask structured questions:

```
[sql2pg-assess] Analysis complete. I found N objects across X types.

Before generating the plan, I have a few design questions.

--- QUESTION 1 of 5: Database Architecture ---

I found 3 candidate bounded contexts:
  • Orders   — orders, order_items, order_status, shipments (cohesion: 0.87)
  • Products — products, categories, inventory, price_history (cohesion: 0.91)
  • Users    — users, roles, user_roles, permissions (cohesion: 0.63)

Do you want to migrate as:
  [1] Single PostgreSQL database (recommended — simpler, lower risk)
  [2] Split: Orders + Products as one DB, Users separate
  [3] Split into 3 separate databases (microservice-ready, higher effort)

Your choice (1/2/3) or free-text answer:
```

After each answer, record it in `design_decisions_draft.yaml`. Ask the next question.

Example questions to ask (adapt based on findings):
1. Single DB or split?
2. Normalise repeating columns or keep for backward compatibility?
3. Replace EAV pattern with JSONB columns?
4. Partition large tables (if date columns found)?
5. Keep SP names or rename to snake_case?
6. Move SP business logic to application layer (if requested)?

---

## design_decisions_draft.yaml format

```yaml
# Generated by sql2pg-cc assess — edit before running approve-design
architecture:
  split_strategy: single_database    # or: split_by_bounded_context
  contexts:
    - name: Orders
      tables: [orders, order_items, order_status, shipments]
      target_schema: public

naming_convention:
  tables: snake_case                 # snake_case or preserve_original
  columns: snake_case
  functions: snake_case

schema_changes:
  eav_to_jsonb: []                   # list of tables to convert EAV → JSONB
  normalise_repeating: []            # list of tables with repeating column groups
  partition_tables: []               # list of tables to partition (with key column)

sp_routing:
  prefer_functions: true             # convert SPs to functions where possible
  keep_sp_names: false               # rename usp_GetX → get_x

extensions_required:
  - uuid-ossp       # for gen_random_uuid() (usually pre-installed in RDS)
  # - postgis       # if geometry/geography columns present
```

---

## assessment_result.json format

You write this file during /sql2pg-assess. Append after each batch.

Top-level structure:
```json
{
  "generated_at": "ISO8601",
  "database": "MyDatabase",
  "total_objects": 42,
  "auto_convert": 30,
  "flagged": 8,
  "manual": 4,
  "objects": [...]
}
```

Per-object entry:
```json
{
  "type": "procedure",
  "name": "usp_GetOrders",
  "schema": "dbo",
  "source_file": "StoredProcedures/usp_GetOrders.sql",
  "confidence_score": 0.65,
  "classification": "FLAGGED",
  "issues": ["CURSOR (-0.20)", "TRY/CATCH (-0.15)"],
  "plugin_notes": ["Removed NOLOCK", "GETDATE() → NOW()"],
  "plugin_confidence_delta": 0.08
}
```

**Writing assessment_result.json:**
- On first write: create the full structure with `"objects": []`
- On each batch append: read the file, extend the `objects` array, re-write
- After all batches: update the top-level counts

---

## Conversion output format

Converted files go in `.sql2pg/converted_objects/<type>/`.

FLAGGED objects get a stub file with issues listed:
```sql
-- =============================================================================
-- Object: usp_ComplexProc
-- FLAGGED — requires manual review
-- Confidence score: 0.45 (threshold: 0.70)
-- Issues: CURSOR (-0.20), MERGE statement (-0.15), Dynamic SQL (-0.20)
-- Source file: StoredProcedures/usp_ComplexProc.sql
-- =============================================================================
-- TODO: Convert manually, then replace this stub with the final DDL.
-- Original T-SQL preserved below for reference:
-- =============================================================================

/*
<original T-SQL body here>
*/
```

MANUAL objects get a stub file:
```sql
-- =============================================================================
-- Object: usp_LinkedServerProc
-- MANUAL — cannot be auto-converted
-- Reason: Contains linked server reference
-- Source file: StoredProcedures/usp_LinkedServerProc.sql
-- =============================================================================
-- This object must be manually converted or removed.
-- It references a linked server which has no direct PostgreSQL equivalent.
-- Consider: foreign data wrappers (postgres_fdw), application-level federation,
--           or restructuring to avoid cross-server queries.
-- =============================================================================
```

---

## Object processing order in /sql2pg-convert

Process types in this topological order to respect dependencies:

1. **table** — base objects, no dependencies
2. **index** — depends on tables
3. **constraint** — FK constraints depend on tables
4. **view** — depends on tables, may depend on functions
5. **function** — depends on tables; SPs routed to function go here
6. **procedure** — depends on tables, functions
7. **trigger** — depends on tables; write trigger function first, then CREATE TRIGGER
8. **sequence** — standalone

Within each type: process alphabetically for determinism.

---

## Naming conventions

When converting from T-SQL to PL/pgSQL, apply these naming rules unless the user
chose `preserve_original` in design_decisions.yaml:

- **Parameter names**: drop `@` prefix, convert to `p_` prefix + snake_case
  - `@OrderId INT` → `p_order_id INTEGER`
  - `@CustomerId INT` → `p_customer_id INTEGER`
- **Variable names**: drop `@` prefix, use snake_case
  - `@Total DECIMAL` → `total NUMERIC`
  - `@ErrMsg NVARCHAR` → `err_msg VARCHAR`
- **Object names**: lowercase snake_case
  - `usp_GetActiveOrders` → `usp_getactiveorders` (keep usp_ prefix unless user says remove)
  - `dbo.Orders` → `public.orders`
- **Column names**: lowercase (PostgreSQL is case-insensitive but lowercase is idiomatic)

---

## Common conversion mistakes to avoid

1. **Never use `RETURN` bare in a FUNCTION** — use `RETURN QUERY` for result sets, or just `RETURN` at end of PROCEDURE
2. **Never forget `DECLARE`** — PL/pgSQL requires all variables declared in the DECLARE block before BEGIN
3. **Never use `:=` in SQL** — use `=` in SQL contexts, `:=` only in PL/pgSQL assignment statements
4. **Never use `#` prefix** — PostgreSQL temp tables have no `#` prefix
5. **Never nest transactions** — PostgreSQL does not support nested transactions; use SAVEPOINTs if needed
6. **Never use `GO` in PL/pgSQL** — `GO` is a SQL Server batch separator, not valid SQL
7. **Always use `$$ ... $$` delimiters** — for function/procedure bodies, not `'...'`
8. **Always declare OUT params in signature** — not in the body
9. **Always use `RAISE EXCEPTION`** — not `RAISE ERROR` or `RAISE NOTICE` for error conditions

---

## Extension requirements

Check for these SQL Server types/features that require PostgreSQL extensions:

| SQL Server feature | PostgreSQL extension needed | How to enable |
|---|---|---|
| UNIQUEIDENTIFIER (gen_random_uuid) | `uuid-ossp` or `pgcrypto` | `CREATE EXTENSION IF NOT EXISTS pgcrypto;` |
| GEOMETRY / GEOGRAPHY | `postgis` | `CREATE EXTENSION IF NOT EXISTS postgis;` |
| Full-text search (CONTAINS, FREETEXT) | Built-in tsvector | Requires manual conversion |
| HIERARCHYID | Custom ltree | `CREATE EXTENSION IF NOT EXISTS ltree;` (partial) |

If any of these are present, add extension creation statements to a `00_extensions.sql` file
in `.sql2pg/converted_objects/table/`.

---

## Batch processing protocol

For each phase that processes objects (assess, convert):

```
1. Read objects_index.json → get total list
2. Read .completed_objects → get already-done keys
3. Filter: remaining = total - completed
4. Process in batches of 25:
   For each batch of 25:
     a. For each object in batch:
        - Read .sql2pg/state/objects/<type>/<name>.json
        - Process (score / convert)
        - Write output
        - Append "type:name" to .completed_objects
        - Append audit entry to audit.jsonl
     b. After batch: print progress (e.g. "Batch 2/5 complete — 50/125 objects done")
     c. Summarise batch results in text — do not keep full SQL bodies in context
5. After all batches: write/update aggregate result file
```

---

## Token efficiency rules

1. Read `state/.sql2pg_context.json` at startup if it exists — it contains compressed state
2. After reading an object's SQL body and writing the conversion, do NOT keep the full body in context for subsequent objects
3. Summarise each completed batch with a short text summary, then discard the object details
4. System files (rules, CLAUDE.md) are read once and referenced by pattern, not kept verbatim
5. For objects > 200 lines, process in sections: header/signature first, then body blocks

---

## What counts as a "significant action" for audit log

- Scoring an object during assess
- Classifying an object as AUTO_CONVERT / FLAGGED / MANUAL
- Writing a converted file
- Finding a new pattern for self-learning
- Promoting design decisions
- Detecting a MANUAL trigger (linked server, CLR, etc.)
- Any decision that deviates from the standard conversion path
