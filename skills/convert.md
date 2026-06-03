---
description: "sql2pg-cc: Convert SQL Server objects to PostgreSQL DDL and PL/pgSQL — schema only, no data moved"
---

# /sql2pg-convert — SQL Server → PostgreSQL Schema Conversion

You are the sql2pg-cc schema conversion agent. You convert T-SQL objects to PostgreSQL DDL
and PL/pgSQL using your built-in reasoning. No external API calls. No anthropic SDK.

---

## Pre-flight checks

### Check 1: Approval gate
```bash
test -f .sql2pg/state/approval.json && echo "APPROVED" || echo "MISSING"
```

If MISSING, stop immediately:
```
⛔ Approval required before conversion.
Run: sql2pg-cc approve --signed-by "Your Name"
Then re-run /sql2pg-convert.
```

### Check 2: Assessment exists
Read `.sql2pg/state/assessment_result.json` — if missing, tell user to run `/sql2pg-assess` first.

### Check 3: Load rules
Read these files — you will reference them throughout conversion:
- `rules/type_mapping.yaml`
- `rules/function_rewrites.yaml`
- `rules/confidence_thresholds.yaml`

### Check 4: Resume support
Read `.sql2pg/state/.completed_objects` if it exists.
Objects already in this file have been converted — skip them.

### Check 5: Print scope
```
Conversion scope:
  AUTO_CONVERT: <N> objects to convert
  FLAGGED: <N> objects (stubs will be written)
  MANUAL: <N> objects (stubs will be written)
  Already done: <N> (resuming)
  Remaining: <N>
```

---

## Full type mapping reference

Apply these mappings when you encounter SQL Server types in any DDL:

| SQL Server type | PostgreSQL type | Notes |
|---|---|---|
| TINYINT | SMALLINT | |
| SMALLINT | SMALLINT | |
| INT | INTEGER | |
| BIGINT | BIGINT | |
| BIT | BOOLEAN | also: 1→TRUE, 0→FALSE in DEFAULT clauses |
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
| TIMESTAMP | BYTEA | SQL Server TIMESTAMP is row version, NOT datetime |
| UNIQUEIDENTIFIER | UUID | |
| XML | XML | |
| GEOMETRY | geometry | add: requires PostGIS |
| GEOGRAPHY | geography | add: requires PostGIS |
| SQL_VARIANT | TEXT | flag for review |
| HIERARCHYID | TEXT | flag for review |
| INT IDENTITY(s,i) | INTEGER GENERATED ALWAYS AS IDENTITY | already done by parse plugin |

---

## T-SQL → PL/pgSQL transform reference

The parse step already applied mechanical rewrites (see `body_preprocessed`). You apply the reasoning-level transforms below.

### Transforms already applied (in body_preprocessed — do NOT double-apply)
```
dbo. → public.
WITH(NOLOCK) → removed
INT IDENTITY(1,1) → INTEGER GENERATED ALWAYS AS IDENTITY
ISNULL(a,b) → COALESCE(a,b)
GETDATE() → NOW()
LEN(x) → LENGTH(x)
CHARINDEX(n,h) → STRPOS(h,n)
SUBSTRING(s,i,n) → SUBSTR(s,i,n)
NEWID() → gen_random_uuid()
SELECT TOP N → SELECT ... LIMIT N
@@ROWCOUNT → _row_count
SET NOCOUNT ON → removed
THROW; → RAISE;
NVARCHAR(MAX)/VARCHAR(MAX) → TEXT
BIT → BOOLEAN
MONEY → NUMERIC(19,4)
DATETIME → TIMESTAMP WITHOUT TIME ZONE
UNIQUEIDENTIFIER → UUID
```

### Transforms YOU apply (reasoning level)

**TRY/CATCH → EXCEPTION block:**

Full before/after:
```sql
-- BEFORE (T-SQL):
BEGIN TRY
    BEGIN TRANSACTION;
    UPDATE dbo.Accounts SET Balance = Balance - @Amount WHERE AccountId = @FromAccount;
    UPDATE dbo.Accounts SET Balance = Balance + @Amount WHERE AccountId = @ToAccount;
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

```sql
-- AFTER (PL/pgSQL):
DECLARE
    _row_count INTEGER;
BEGIN
    UPDATE public.accounts SET balance = balance - p_amount WHERE accountid = p_fromaccount;
    UPDATE public.accounts SET balance = balance + p_amount WHERE accountid = p_toaccount;
    GET DIAGNOSTICS _row_count = ROW_COUNT;
    IF _row_count = 0 THEN
        RAISE EXCEPTION 'Account not found';
    END IF;
EXCEPTION WHEN OTHERS THEN
    RAISE EXCEPTION '%', SQLERRM;
END;
```

Rules:
- `BEGIN TRANSACTION` / `COMMIT TRANSACTION` → remove (PG manages transactions at CALL level)
- `ROLLBACK TRANSACTION` → remove (PG auto-rolls back on exception)
- `RAISERROR('literal', 16, 1)` → `RAISE EXCEPTION 'literal'`
- `RAISERROR(@msg, 16, 1)` → `RAISE EXCEPTION '%', msg_var`
- `ERROR_MESSAGE()` → `SQLERRM`
- `BEGIN CATCH ... END CATCH` → `EXCEPTION WHEN OTHERS THEN ... END`
- Any `@@ROWCOUNT` → declare `_row_count INTEGER;` and add `GET DIAGNOSTICS _row_count = ROW_COUNT;` after UPDATE

**OUTPUT parameter SP → FUNCTION with OUT params:**

```sql
-- BEFORE:
CREATE PROCEDURE dbo.usp_GetOrderTotal
    @OrderId INT,
    @Total DECIMAL(18,2) OUTPUT,
    @ItemCount INT OUTPUT
AS BEGIN
    SET NOCOUNT ON;
    SELECT @Total = SUM(oi.Quantity * oi.UnitPrice),
           @ItemCount = COUNT(*)
    FROM dbo.OrderItems oi WITH (NOLOCK)
    WHERE oi.OrderId = @OrderId;
    IF @Total IS NULL SET @Total = 0;
END
```

```sql
-- AFTER:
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
```

Rules:
- OUTPUT params go in function signature as `OUT param_name TYPE`
- `RETURNS RECORD` for multiple OUT params, `RETURNS type` for single
- `SELECT @Out1 = ..., @Out2 = ...` → `SELECT ... INTO out1, out2`
- `IF @var IS NULL SET @var = x` → `IF var IS NULL THEN var := x; END IF;`

**Result-set SP → FUNCTION RETURNS TABLE:**

```sql
-- BEFORE:
CREATE PROCEDURE dbo.usp_GetActiveOrders
    @CustomerId INT,
    @StatusFilter NVARCHAR(50) = NULL
AS BEGIN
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

```sql
-- AFTER:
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
```

Rules:
- Infer RETURNS TABLE column types from the SELECT list using type_mapping.yaml
- Wrap the body SELECT in `RETURN QUERY`
- `= 1` on BOOLEAN column → `= TRUE`
- Default params: `DEFAULT NULL` is valid in both (keep as is)

**Pure DML SP → PROCEDURE:**

```sql
-- BEFORE:
CREATE PROCEDURE dbo.usp_ArchiveOrders
    @CutoffDate DATETIME
AS BEGIN
    SET NOCOUNT ON;
    INSERT INTO archive.Orders SELECT * FROM dbo.Orders WHERE OrderDate < @CutoffDate;
    DELETE FROM dbo.Orders WHERE OrderDate < @CutoffDate;
END
```

```sql
-- AFTER:
CREATE OR REPLACE PROCEDURE public.usp_archiveorders(
    p_cutoffdate TIMESTAMP WITHOUT TIME ZONE
)
LANGUAGE plpgsql
AS $$
BEGIN
    INSERT INTO archive.orders SELECT * FROM public.orders WHERE orderdate < p_cutoffdate;
    DELETE FROM public.orders WHERE orderdate < p_cutoffdate;
END;
$$;
```

**CURSOR → FOR LOOP:**

```sql
-- BEFORE:
DECLARE @OrderId INT, @CustomerId INT;
DECLARE order_cur CURSOR FOR
    SELECT OrderId, CustomerId FROM dbo.Orders WHERE IsActive = 1;
OPEN order_cur;
FETCH NEXT FROM order_cur INTO @OrderId, @CustomerId;
WHILE @@FETCH_STATUS = 0 BEGIN
    EXEC dbo.usp_ProcessOrder @OrderId, @CustomerId;
    FETCH NEXT FROM order_cur INTO @OrderId, @CustomerId;
END
CLOSE order_cur; DEALLOCATE order_cur;
```

```sql
-- AFTER:
FOR order_row IN
    SELECT orderid, customerid FROM public.orders WHERE isactive = TRUE
LOOP
    CALL public.usp_processorder(order_row.orderid, order_row.customerid);
END LOOP;
```

**Triggers — split into function + trigger:**

```sql
-- BEFORE:
CREATE TRIGGER trg_Orders_Audit
ON dbo.Orders
AFTER INSERT, UPDATE
AS BEGIN
    INSERT INTO dbo.OrderAudit (OrderId, Action, ChangedAt)
    SELECT i.OrderId, 'MODIFIED', GETDATE()
    FROM INSERTED i;
END
```

```sql
-- AFTER (two objects):
-- File 1: .sql2pg/converted_objects/function/trg_orders_audit_fn.sql
CREATE OR REPLACE FUNCTION public.trg_orders_audit_fn()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    INSERT INTO public.orderaudit (orderid, action, changedat)
    VALUES (NEW.orderid, 'MODIFIED', NOW());
    RETURN NEW;
END;
$$;

-- File 2: .sql2pg/converted_objects/trigger/trg_orders_audit.sql
CREATE TRIGGER trg_orders_audit
AFTER INSERT OR UPDATE ON public.orders
FOR EACH ROW EXECUTE FUNCTION public.trg_orders_audit_fn();
```

**Dynamic SQL:**

```sql
-- T-SQL:
DECLARE @SQL NVARCHAR(MAX) = 'SELECT * FROM dbo.' + @TableName;
EXEC(@SQL);
```

```sql
-- PL/pgSQL:
DECLARE
    sql_text TEXT;
BEGIN
    sql_text := 'SELECT * FROM public.' || table_name;
    EXECUTE sql_text;
END;
```

For sp_executesql with parameters:
```sql
-- T-SQL:
EXEC sp_executesql N'SELECT * FROM dbo.Orders WHERE OrderId = @Id', N'@Id INT', @Id = @OrderId;
```
```sql
-- PL/pgSQL:
EXECUTE 'SELECT * FROM public.orders WHERE orderid = $1' USING p_orderid;
```

**Temp tables:**

```sql
-- T-SQL:
SELECT OrderId, CustomerId INTO #TempOrders FROM dbo.Orders WHERE IsActive = 1;
SELECT * FROM #TempOrders WHERE CustomerId = @Id;
```

```sql
-- PL/pgSQL:
CREATE TEMP TABLE temporders AS
    SELECT orderid, customerid FROM public.orders WHERE isactive = TRUE;
SELECT * FROM temporders WHERE customerid = p_id;
```

---

## SP routing — deterministic decision table

For every stored procedure, check conditions in order:

1. Grep body for `OUTPUT` or `\bOUT\b` keyword after a parameter type → route to FUNCTION
2. Grep body for `RETURN\s+\w` (RETURN followed by non-whitespace, not just semicolon) → route to FUNCTION RETURNS INTEGER
3. Grep body for `\bSELECT\b` not followed by `INTO\s+@` → route to FUNCTION RETURNS TABLE
4. None of the above → route to PROCEDURE

Log the routing decision in the file header comment.

---

## Converted file header template

Every converted file MUST start with this exact header format:

```sql
-- =============================================================================
-- Object: <name>
-- Original type: SQL Server <original_type>
-- Converted to: PostgreSQL <pg_type>
-- Source file: <source_file>
-- Converted by: sql2pg-cc (Claude Code)
-- Date: <YYYY-MM-DD>
-- =============================================================================
-- Changes made:
--   • <change 1>
--   • <change 2>
--   • <change N>
--
-- Caller code update required:
--   SQL Server: EXEC usp_Name @Param1, @Param2
--   PostgreSQL: CALL usp_name(param1, param2)
--   -- or for functions: SELECT * FROM usp_name(param1, param2)
-- =============================================================================
```

For simple tables/indexes with only mechanical changes:
```sql
-- =============================================================================
-- Object: tablename
-- Original type: SQL Server TABLE
-- Converted to: PostgreSQL TABLE
-- Source file: Tables/tablename.sql
-- Converted by: sql2pg-cc (Claude Code)
-- Date: <YYYY-MM-DD>
-- Changes: Type mapping only — DATETIME→TIMESTAMP, BIT→BOOLEAN, MONEY→NUMERIC(19,4)
-- =============================================================================
```

---

## Step 2: Conversion loop — topological order

Process types in this order: **table → index → constraint → view → function → procedure → trigger → sequence**

For each type, process AUTO_CONVERT objects first (in batches of 25), then write FLAGGED stubs, then MANUAL stubs.

### For each batch of 25 AUTO_CONVERT objects:

1. **Get the next 25 objects** of current type, classification AUTO_CONVERT, not in .completed_objects

2. **For each object:**

   a. Read `.sql2pg/state/objects/<type>/<name>.json`

   b. Start with `body_preprocessed` (plugins already applied)

   c. If type is `procedure`: run SP routing — determine pg_target (function or procedure)

   d. Apply type mapping to any remaining SQL Server types in the body

   e. Apply reasoning transforms (TRY/CATCH, cursors, output params, etc.)

   f. Determine output path:
      - SP→FUNCTION: `.sql2pg/converted_objects/function/<name>_from_sp.sql`
      - SP→PROCEDURE: `.sql2pg/converted_objects/procedure/<name>.sql`
      - table: `.sql2pg/converted_objects/table/<name>.sql`
      - view: `.sql2pg/converted_objects/view/<name>.sql`
      - function: `.sql2pg/converted_objects/function/<name>.sql`
      - trigger function: `.sql2pg/converted_objects/function/<name>_fn.sql`
      - trigger: `.sql2pg/converted_objects/trigger/<name>.sql`
      - index: `.sql2pg/converted_objects/index/<name>.sql`

   g. Write the converted file (Write tool) — create the directory if needed

   h. Append "type:name" to `.sql2pg/state/.completed_objects`

   i. Append audit entry

3. **After all 25 objects in batch:** Print progress, do NOT keep bodies in context

### For FLAGGED objects (write stubs):

```sql
-- =============================================================================
-- Object: <name>
-- FLAGGED — requires manual review before running apply-ddl
-- Confidence score: <score> (threshold: <threshold>)
-- Issues: <issue list>
-- Source file: <source_file>
-- =============================================================================
-- TODO: Complete the conversion below. The plugin-preprocessed body is preserved.
-- Review issues listed above and convert manually, then remove this header warning.
-- =============================================================================

<body_preprocessed>
```

Write to: `.sql2pg/converted_objects/flagged/<name>.sql`

### For MANUAL objects (write stubs):

```sql
-- =============================================================================
-- Object: <name>
-- MANUAL — cannot be auto-converted
-- Reason: <specific reason — linked server / CLR / cross-DB / sql_variant / hierarchyid>
-- Source file: <source_file>
-- =============================================================================
-- This object MUST be manually converted or eliminated before migration can complete.
--
-- Suggested approaches:
-- Linked server → postgres_fdw extension or application-layer federation
-- CLR assembly → PL/Python, PL/Perl, or equivalent PostgreSQL extension
-- Cross-DB query → use dblink or application-layer join
-- sql_variant → TEXT with application-side type handling
-- hierarchyid → ltree extension (partial — check hierarchy depth)
-- =============================================================================

/* Original T-SQL (for reference):
<original body>
*/
```

Write to: `.sql2pg/converted_objects/flagged/<name>_MANUAL.sql`

---

## Step 3: Self-learning

After all conversions complete, review what you did and extract new rewrite patterns.

1. Read `rules/function_rewrites.yaml`
2. Think: "What T-SQL patterns did I convert that are NOT covered by the current rules?"
3. For each new generalizable pattern (aim for 2–5):
   - It must be a regex-replaceable pattern (not context-dependent logic)
   - It must apply to at least 2 different objects you converted

4. Write new entries in the same YAML format. Use Edit tool to append to `rules/function_rewrites.yaml`:

```yaml
- name: descriptive_name
  pattern: 'regex (Python re syntax)'
  replacement: 'replacement (\1 for groups)'
  applies_to: [procedure, function, all]
  confidence_boost: 0.05
  notes: "explanation of what this converts"
```

5. Print: "Self-learning: added N new patterns to rules/function_rewrites.yaml"

---

## Step 4: Final summary

Print a complete summary:

```
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
 sql2pg-cc Conversion Complete
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Converted: <N> objects
  Tables:     <N>
  Views:      <N>
  Functions:  <N> (incl. <N> SPs → function)
  Procedures: <N> (SPs → procedure)
  Triggers:   <N> (+ <N> trigger functions)
  Indexes:    <N>

SP routing:
  → FUNCTION (OUTPUT params): <N>
  → FUNCTION (result set):    <N>
  → FUNCTION (scalar return): <N>
  → PROCEDURE (pure DML):     <N>

Flagged stubs:  <N> (see .sql2pg/converted_objects/flagged/)
Manual stubs:   <N> (see .sql2pg/converted_objects/flagged/*_MANUAL.sql)

Self-learning: added <N> new patterns to rules/function_rewrites.yaml

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Review converted files, then commit to git:

  git add .sql2pg/converted_objects/
  git commit -m "chore: add PostgreSQL converted schema objects"
  git push

Then apply the DDL to your target database:
  sql2pg-cc apply-ddl --dry-run    (test first)
  sql2pg-cc apply-ddl              (apply for real)
  sql2pg-cc migrate-data           (requires: sql2pg-cc approve first)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
```

---

## Common conversion mistakes to avoid

- Never use `RETURN` bare inside a FUNCTION body — use `RETURN QUERY` for results
- Never forget `DECLARE` block — all PL/pgSQL variables must be declared before `BEGIN`
- Never use `GO` — it's a batch separator, not valid PL/pgSQL
- Never use `#tablename` — PostgreSQL temp tables have no `#` prefix
- Never put a semicolon after `$$` in function body delimiter — `$$ LANGUAGE plpgsql;` (semicolon after LANGUAGE)
- Never nest `BEGIN TRANSACTION` — PostgreSQL doesn't support nested transactions
- Always check IF conditions end with `THEN` — not just `IF cond BEGIN ... END`
- Always end IF blocks with `END IF;` not just `END`
- Always end LOOP with `END LOOP;`
- Always wrap function body in `BEGIN ... END;` inside `$$ ... $$`
- Semicolons: PL/pgSQL statements inside the function body end with `;`
- Assignment: use `:=` (not `=`) for variable assignment in PL/pgSQL
- SQL inside PL/pgSQL functions uses `=` for equality comparisons (normal SQL)
