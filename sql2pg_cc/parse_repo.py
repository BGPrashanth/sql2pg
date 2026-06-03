"""
parse_repo — Parse a SQL Server git repository and apply mechanical rewrites.

Called via: sql2pg-cc parse --config migration.yaml

Reads:
  migration.yaml  (source.git_repo_path, source.sql_patterns)

Writes:
  .sql2pg/state/objects_index.json           — compact list (no bodies)
  .sql2pg/state/objects/<type>/<name>.json   — one file per object (with body_preprocessed)

No LLM calls. All rewrites are deterministic regex substitutions.
"""
from __future__ import annotations

import glob as _glob
import json
import re
import zipfile
from pathlib import Path
from typing import Any

import yaml
from rich.console import Console
from rich.table import Table

console = Console()

# ─── object extraction regex ─────────────────────────────────────────────────

_OBJECT_PATTERN = re.compile(
    r"CREATE\s+(?:OR\s+REPLACE\s+)?"
    r"(TABLE|PROC|PROCEDURE|FUNCTION|VIEW|TRIGGER|INDEX)\s+"
    r"(?:\[?(\w+)\]?\.)?\[?(\w+)\]?",
    re.IGNORECASE | re.MULTILINE,
)

# ─── type normalisation ───────────────────────────────────────────────────────

_TYPE_NORM = {
    "PROC": "procedure",
    "PROCEDURE": "procedure",
    "TABLE": "table",
    "FUNCTION": "function",
    "VIEW": "view",
    "TRIGGER": "trigger",
    "INDEX": "index",
}

# ─── plugin rewrite functions ─────────────────────────────────────────────────

def _apply_dbo_schema(sql: str) -> tuple[str, list[str]]:
    """dbo. → public."""
    notes: list[str] = []
    result = re.sub(r"\bdbo\.", "public.", sql, flags=re.IGNORECASE)
    if result != sql:
        notes.append("Replaced dbo. schema references with public.")
    return result, notes


def _apply_nolock(sql: str) -> tuple[str, list[str]]:
    """Remove WITH(NOLOCK), WITH(READPAST), WITH(READUNCOMMITTED); convert WITH(UPDLOCK) → FOR UPDATE."""
    notes: list[str] = []
    result = sql

    new = re.sub(
        r"\bWITH\s*\(\s*(?:NOLOCK|READPAST|READUNCOMMITTED)\s*\)",
        "",
        result,
        flags=re.IGNORECASE,
    )
    if new != result:
        notes.append("Removed NOLOCK/READPAST/READUNCOMMITTED hints")
        result = new

    new = re.sub(r"\bWITH\s*\(\s*UPDLOCK\s*\)", "FOR UPDATE", result, flags=re.IGNORECASE)
    if new != result:
        notes.append("Converted WITH(UPDLOCK) → FOR UPDATE")
        result = new

    return result, notes


def _apply_identity(sql: str) -> tuple[str, list[str]]:
    """INT IDENTITY(seed,inc) → INTEGER GENERATED ALWAYS AS IDENTITY."""
    notes: list[str] = []
    _TYPE_MAP = {
        "TINYINT": "SMALLINT",
        "SMALLINT": "SMALLINT",
        "INT": "INTEGER",
        "BIGINT": "BIGINT",
        "DECIMAL": "NUMERIC",
        "NUMERIC": "NUMERIC",
    }
    _IDENTITY_RE = re.compile(
        r"\b(TINYINT|SMALLINT|INT|BIGINT|DECIMAL|NUMERIC)\s+IDENTITY\s*(?:\(\s*\d+\s*,\s*\d+\s*\))?",
        re.IGNORECASE,
    )

    def _replace(m: re.Match) -> str:
        pg_type = _TYPE_MAP.get(m.group(1).upper(), "INTEGER")
        notes.append(f"Converted {m.group(0).strip()} → {pg_type} GENERATED ALWAYS AS IDENTITY")
        return f"{pg_type} GENERATED ALWAYS AS IDENTITY"

    result = _IDENTITY_RE.sub(_replace, sql)
    return result, notes


def _apply_isnull(sql: str) -> tuple[str, list[str]]:
    """ISNULL(a, b) → COALESCE(a, b)."""
    notes: list[str] = []
    result = re.sub(r"\bISNULL\s*\(", "COALESCE(", sql, flags=re.IGNORECASE)
    if result != sql:
        notes.append("Converted ISNULL() → COALESCE()")
    return result, notes


def _apply_datetime(sql: str) -> tuple[str, list[str]]:
    """Date/time function rewrites."""
    notes: list[str] = []
    result = sql
    rewrites = [
        (re.compile(r"\bGETDATE\(\)", re.IGNORECASE), "NOW()", "GETDATE() → NOW()"),
        (re.compile(r"\bGETUTCDATE\(\)", re.IGNORECASE), "(NOW() AT TIME ZONE 'UTC')", "GETUTCDATE() → NOW() AT TIME ZONE 'UTC'"),
        (re.compile(r"\bSYSDATETIME\(\)", re.IGNORECASE), "CLOCK_TIMESTAMP()", "SYSDATETIME() → CLOCK_TIMESTAMP()"),
        (re.compile(r"\bCURRENT_TIMESTAMP\b", re.IGNORECASE), "NOW()", "CURRENT_TIMESTAMP → NOW()"),
        (re.compile(r"\bYEAR\s*\(([^)]+)\)", re.IGNORECASE), r"EXTRACT(YEAR FROM \1)::INTEGER", "YEAR(x) → EXTRACT(YEAR FROM x)::INTEGER"),
        (re.compile(r"\bMONTH\s*\(([^)]+)\)", re.IGNORECASE), r"EXTRACT(MONTH FROM \1)::INTEGER", "MONTH(x) → EXTRACT(MONTH FROM x)::INTEGER"),
        (re.compile(r"\bDAY\s*\(([^)]+)\)", re.IGNORECASE), r"EXTRACT(DAY FROM \1)::INTEGER", "DAY(x) → EXTRACT(DAY FROM x)::INTEGER"),
    ]
    for pattern, repl, desc in rewrites:
        new = pattern.sub(repl, result)
        if new != result:
            notes.append(desc)
            result = new

    # DATEADD — must handle variable N (not just literals)
    _dateadd_year = re.compile(r"\bDATEADD\s*\(\s*(?:year|yy|yyyy)\s*,\s*([^,]+?)\s*,\s*([^)]+?)\s*\)", re.IGNORECASE)
    new = _dateadd_year.sub(lambda m: f"({m.group(2).strip()} + INTERVAL '{m.group(1).strip()} year')", result)
    if new != result:
        notes.append("DATEADD(year,...) → interval expression")
        result = new

    _dateadd_month = re.compile(r"\bDATEADD\s*\(\s*(?:month|mm|m)\s*,\s*([^,]+?)\s*,\s*([^)]+?)\s*\)", re.IGNORECASE)
    new = _dateadd_month.sub(lambda m: f"({m.group(2).strip()} + INTERVAL '{m.group(1).strip()} month')", result)
    if new != result:
        notes.append("DATEADD(month,...) → interval expression")
        result = new

    _dateadd_day = re.compile(r"\bDATEADD\s*\(\s*(?:day|dd|d)\s*,\s*([^,]+?)\s*,\s*([^)]+?)\s*\)", re.IGNORECASE)
    new = _dateadd_day.sub(lambda m: f"({m.group(2).strip()} + INTERVAL '{m.group(1).strip()} day')", result)
    if new != result:
        notes.append("DATEADD(day,...) → interval expression")
        result = new

    _datediff_day = re.compile(r"\bDATEDIFF\s*\(\s*(?:day|dd|d)\s*,\s*([^,]+?)\s*,\s*([^)]+?)\s*\)", re.IGNORECASE)
    new = _datediff_day.sub(lambda m: f"EXTRACT(DAY FROM ({m.group(2).strip()} - {m.group(1).strip()}))", result)
    if new != result:
        notes.append("DATEDIFF(day,...) → EXTRACT(DAY FROM ...)")
        result = new

    return result, notes


def _apply_string_functions(sql: str) -> tuple[str, list[str]]:
    """String function rewrites."""
    notes: list[str] = []
    result = sql

    # CHARINDEX(needle, haystack) → STRPOS(haystack, needle)  — NOTE: args swapped!
    _charindex_re = re.compile(r"\bCHARINDEX\s*\(\s*([^,]+?)\s*,\s*([^)]+?)\s*\)", re.IGNORECASE)
    new = _charindex_re.sub(lambda m: f"STRPOS({m.group(2).strip()}, {m.group(1).strip()})", result)
    if new != result:
        notes.append("Converted CHARINDEX(needle, haystack) → STRPOS(haystack, needle)")
        result = new

    # IIF(cond, a, b) → CASE WHEN cond THEN a ELSE b END  — simple 1-level only
    _iif_re = re.compile(r"\bIIF\s*\(\s*([^,]+?)\s*,\s*([^,]+?)\s*,\s*([^)]+?)\s*\)", re.IGNORECASE)
    new = _iif_re.sub(lambda m: f"CASE WHEN {m.group(1).strip()} THEN {m.group(2).strip()} ELSE {m.group(3).strip()} END", result)
    if new != result:
        notes.append("Converted IIF(cond, a, b) → CASE WHEN ... THEN ... ELSE ... END")
        result = new

    # LTRIM(RTRIM(x)) and RTRIM(LTRIM(x)) → TRIM(x)
    new = re.sub(r"\bLTRIM\s*\(\s*RTRIM\s*\(([^)]+)\)\s*\)", r"TRIM(\1)", result, flags=re.IGNORECASE)
    if new != result:
        notes.append("Converted LTRIM(RTRIM(x)) → TRIM(x)")
        result = new
    new = re.sub(r"\bRTRIM\s*\(\s*LTRIM\s*\(([^)]+)\)\s*\)", r"TRIM(\1)", result, flags=re.IGNORECASE)
    if new != result:
        notes.append("Converted RTRIM(LTRIM(x)) → TRIM(x)")
        result = new

    simple_rewrites = [
        (re.compile(r"\bLEN\s*\(", re.IGNORECASE), "LENGTH(", "LEN() → LENGTH()"),
        (re.compile(r"\bSUBSTRING\s*\(", re.IGNORECASE), "SUBSTR(", "SUBSTRING() → SUBSTR()"),
        (re.compile(r"\bNEWID\(\)", re.IGNORECASE), "gen_random_uuid()", "NEWID() → gen_random_uuid()"),
        (re.compile(r"\bCONVERT\s*\(\s*VARCHAR\s*(?:\([^)]+\))?\s*,\s*([^)]+)\)", re.IGNORECASE), r"\1::TEXT", "CONVERT(VARCHAR, x) → x::TEXT"),
        (re.compile(r"\bSET\s+NOCOUNT\s+ON\b", re.IGNORECASE), "-- SET NOCOUNT ON removed", "SET NOCOUNT ON → removed"),
        (re.compile(r"\b@@ROWCOUNT\b", re.IGNORECASE), "_row_count", "@@ROWCOUNT → _row_count"),
        (re.compile(r"\bTHROW\s*;", re.IGNORECASE), "RAISE;", "THROW; → RAISE;"),
    ]
    for pattern, repl, desc in simple_rewrites:
        new = pattern.sub(repl, result)
        if new != result:
            notes.append(desc)
            result = new

    return result, notes


def _apply_top_to_limit(sql: str) -> tuple[str, list[str]]:
    """SELECT TOP N ... → SELECT ... LIMIT N (appended at end of statement).

    Strategy: capture N, replace 'SELECT TOP N' with 'SELECT', then append
    '-- __LIMIT__ N' marker at end of statement, which is resolved to LIMIT N.
    For simple single-statement cases we can do this properly.
    """
    notes: list[str] = []
    result = sql

    _top_re = re.compile(r"\bSELECT\s+TOP\s+(\d+)\b", re.IGNORECASE)

    def _replace_top(m: re.Match) -> str:
        n = m.group(1)
        notes.append(f"Converted SELECT TOP {n} → SELECT ... LIMIT {n}")
        return f"SELECT /* __LIMIT_{n}__ */"

    new = _top_re.sub(_replace_top, result)
    if new != result:
        result = new
        # Now resolve the limit markers — append LIMIT before the next semicolon or end
        _limit_marker = re.compile(r"/\* __LIMIT_(\d+)__ \*/")
        # We need to insert LIMIT N before the ORDER BY or at end of statement
        def _resolve_limit(sql_block: str) -> str:
            m = _limit_marker.search(sql_block)
            if not m:
                return sql_block
            n = m.group(1)
            # Remove the marker from SELECT clause
            cleaned = _limit_marker.sub("", sql_block, count=1)
            # Find end of statement (semicolon or end-of-string)
            semi_pos = cleaned.rfind(";")
            if semi_pos >= 0:
                return cleaned[:semi_pos] + f"\nLIMIT {n}" + cleaned[semi_pos:]
            else:
                return cleaned.rstrip() + f"\nLIMIT {n}"
        result = _resolve_limit(result)

    return result, notes


def _apply_type_mapping(sql: str) -> tuple[str, list[str]]:
    """Apply data type mapping for standalone type names in DDL."""
    notes: list[str] = []
    result = sql

    # NVARCHAR(MAX) / VARCHAR(MAX) first (more specific)
    new = re.sub(r"\bNVARCHAR\s*\(\s*MAX\s*\)", "TEXT", result, flags=re.IGNORECASE)
    if new != result:
        notes.append("NVARCHAR(MAX) → TEXT")
        result = new

    new = re.sub(r"\bVARCHAR\s*\(\s*MAX\s*\)", "TEXT", result, flags=re.IGNORECASE)
    if new != result:
        notes.append("VARCHAR(MAX) → TEXT")
        result = new

    new = re.sub(r"\bVARBINARY\s*\(\s*MAX\s*\)", "BYTEA", result, flags=re.IGNORECASE)
    if new != result:
        notes.append("VARBINARY(MAX) → BYTEA")
        result = new

    simple_types = [
        (r"\bNVARCHAR\b", "VARCHAR"),
        (r"\bNCHAR\b", "CHAR"),
        (r"\bNTEXT\b", "TEXT"),
        (r"\bDATETIME2\b", "TIMESTAMP WITHOUT TIME ZONE"),
        (r"\bDATETIMEOFFSET\b", "TIMESTAMP WITH TIME ZONE"),
        (r"\bSMALLDATETIME\b", "TIMESTAMP WITHOUT TIME ZONE"),
        (r"\bDATETIME\b", "TIMESTAMP WITHOUT TIME ZONE"),
        (r"\bUNIQUEIDENTIFIER\b", "UUID"),
        (r"\bBIT\b", "BOOLEAN"),
        (r"\bTINYINT\b", "SMALLINT"),
        (r"\bMONEY\b", "NUMERIC(19,4)"),
        (r"\bSMALLMONEY\b", "NUMERIC(10,4)"),
        (r"\bIMAGE\b", "BYTEA"),
        (r"\bVARBINARY\b", "BYTEA"),
        (r"\bROWVERSION\b", "BYTEA"),
    ]
    for pattern, repl in simple_types:
        new = re.sub(pattern, repl, result, flags=re.IGNORECASE)
        if new != result:
            notes.append(f"Type mapped: {pattern[2:].rstrip(r'b')} → {repl}")
            result = new

    return result, notes


def _apply_all_plugins(sql: str) -> tuple[str, list[str], float]:
    """Apply all plugin rewrites in order. Returns (preprocessed_sql, all_notes, confidence_delta)."""
    all_notes: list[str] = []
    delta = 0.0

    sql, notes = _apply_dbo_schema(sql)
    all_notes.extend(notes)
    if notes:
        delta += 0.03

    sql, notes = _apply_nolock(sql)
    all_notes.extend(notes)
    if notes:
        delta += 0.05

    sql, notes = _apply_identity(sql)
    all_notes.extend(notes)
    if notes:
        delta += 0.06

    sql, notes = _apply_isnull(sql)
    all_notes.extend(notes)
    if notes:
        delta += 0.06

    sql, notes = _apply_datetime(sql)
    all_notes.extend(notes)
    if notes:
        delta += 0.05

    sql, notes = _apply_string_functions(sql)
    all_notes.extend(notes)
    if notes:
        delta += 0.05

    sql, notes = _apply_top_to_limit(sql)
    all_notes.extend(notes)
    if notes:
        delta += 0.03

    sql, notes = _apply_type_mapping(sql)
    all_notes.extend(notes)
    if notes:
        delta += 0.04

    return sql, all_notes, delta


# ─── SQL file parser ───────────────────────────────────────────────────────────

def _extract_create_block(content: str, start: int) -> str:
    """Extract a CREATE ... statement from start position to its natural end.

    Uses a simple heuristic: scan for the next CREATE at top level, or END; / GO
    boundary. For brevity we capture up to 5000 characters or next top-level CREATE.
    """
    # Find next top-level CREATE after start
    next_create = _OBJECT_PATTERN.search(content, start + 1)
    if next_create:
        return content[start:next_create.start()].strip()
    return content[start:].strip()


def _parse_sql_file(path: Path) -> list[dict[str, Any]]:
    """Extract SQL objects from a .sql file."""
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return []
    objects = []
    for m in _OBJECT_PATTERN.finditer(content):
        raw_type = m.group(1).upper()
        obj_type = _TYPE_NORM.get(raw_type, raw_type.lower())
        schema = (m.group(2) or "dbo").lower()
        name = m.group(3)
        body = _extract_create_block(content, m.start())
        objects.append({
            "type": obj_type,
            "name": name,
            "schema": schema,
            "body": body,
            "source_file": str(path),
            "line": content[:m.start()].count("\n") + 1,
        })
    return objects


# ─── DACPAC parser ────────────────────────────────────────────────────────────

_DAC_NS = "{http://schemas.microsoft.com/sqlserver/dac/Serialization/2012/02}"
_DAC_TYPE_MAP = {
    "SqlTable": "table",
    "SqlProcedure": "procedure",
    "SqlFunction": "function",
    "SqlView": "view",
    "SqlTrigger": "trigger",
    "SqlIndex": "index",
}


def _parse_dacpac(path: Path) -> list[dict[str, Any]]:
    """Parse a .dacpac ZIP file, extract objects from model.xml."""
    objects: list[dict[str, Any]] = []
    try:
        with zipfile.ZipFile(path) as zf:
            if "model.xml" not in zf.namelist():
                return []
            import xml.etree.ElementTree as ET
            xml_bytes = zf.read("model.xml")
            root = ET.fromstring(xml_bytes)
    except Exception:
        return []

    for element in root.iter():
        # Strip namespace prefix for tag comparison
        tag = element.tag.replace(_DAC_NS, "")
        obj_type = _DAC_TYPE_MAP.get(tag)
        if obj_type is None:
            continue
        name_attr = element.get("Name", "")
        # Name is typically [schema].[name]
        parts = name_attr.strip("[]").split("].[")
        if len(parts) == 2:
            schema, name = parts[0], parts[1]
        else:
            schema, name = "dbo", name_attr.strip("[]")

        # Try to get DDL body from child Script or Body element
        body_parts = []
        for child in element:
            child_tag = child.tag.replace(_DAC_NS, "")
            if child_tag in ("Script", "Body", "Definition") and child.text:
                body_parts.append(child.text)
        body = "\n".join(body_parts) or f"-- {obj_type}: {name} (extracted from DACPAC)"

        objects.append({
            "type": obj_type,
            "name": name,
            "schema": schema.lower(),
            "body": body,
            "source_file": str(path),
            "line": 0,
        })
    return objects


# ─── EF migration parser ──────────────────────────────────────────────────────

_EF_CREATE_TABLE_RE = re.compile(
    r'migrationBuilder\.CreateTable\s*\(\s*name:\s*"([^"]+)"',
    re.IGNORECASE | re.DOTALL,
)
_EF_CREATE_INDEX_RE = re.compile(
    r'migrationBuilder\.CreateIndex\s*\(\s*name:\s*"([^"]+)".*?table:\s*"([^"]+)"',
    re.IGNORECASE | re.DOTALL,
)
_EF_SQL_RE = re.compile(
    r'migrationBuilder\.Sql\s*\(\s*@?"([^"]+)"\s*\)',
    re.IGNORECASE | re.DOTALL,
)


def _parse_ef_migration(path: Path) -> list[dict[str, Any]]:
    """Parse EF Core migration .cs files and synthesise DDL stubs."""
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return []
    objects: list[dict[str, Any]] = []

    for m in _EF_CREATE_TABLE_RE.finditer(content):
        table_name = m.group(1)
        objects.append({
            "type": "table",
            "name": table_name,
            "schema": "dbo",
            "body": f"-- EF Core CreateTable: {table_name}\n-- Synthesised from {path.name}",
            "source_file": str(path),
            "line": content[:m.start()].count("\n") + 1,
        })

    for m in _EF_CREATE_INDEX_RE.finditer(content):
        idx_name = m.group(1)
        tbl_name = m.group(2)
        objects.append({
            "type": "index",
            "name": idx_name,
            "schema": "dbo",
            "body": f"-- EF Core CreateIndex: {idx_name} ON {tbl_name}",
            "source_file": str(path),
            "line": content[:m.start()].count("\n") + 1,
        })

    for m in _EF_SQL_RE.finditer(content):
        raw_sql = m.group(1)
        sub_m = _OBJECT_PATTERN.search(raw_sql)
        if sub_m:
            raw_type = sub_m.group(1).upper()
            obj_type = _TYPE_NORM.get(raw_type, raw_type.lower())
            name = sub_m.group(3)
            objects.append({
                "type": obj_type,
                "name": name,
                "schema": sub_m.group(2) or "dbo",
                "body": raw_sql,
                "source_file": str(path),
                "line": content[:m.start()].count("\n") + 1,
            })

    return objects


# ─── main entry point ─────────────────────────────────────────────────────────

def parse_repo(config_path: str = "migration.yaml") -> None:
    """Main entry point: read config, discover files, parse, apply plugins, write output."""
    with open(config_path, encoding="utf-8") as f:
        config: dict[str, Any] = yaml.safe_load(f)

    source = config.get("source", {})
    repo_root = Path(source.get("git_repo_path", ".")).resolve()
    sql_patterns: list[str] = source.get("sql_patterns", ["**/*.sql"])

    console.print(f"[bold]Parsing repository:[/] {repo_root}")

    # Discover files
    discovered: list[Path] = []
    for pattern in sql_patterns:
        for match in _glob.glob(str(repo_root / pattern), recursive=True):
            p = Path(match)
            if p not in discovered:
                discovered.append(p)

    console.print(f"Found [bold]{len(discovered)}[/] source files")

    # Parse files
    all_raw: list[dict[str, Any]] = []
    for path in discovered:
        suffix = path.suffix.lower()
        if suffix == ".dacpac":
            all_raw.extend(_parse_dacpac(path))
        elif suffix == ".cs":
            all_raw.extend(_parse_ef_migration(path))
        else:
            all_raw.extend(_parse_sql_file(path))

    # Deduplicate by type:name (last wins)
    seen: dict[str, dict[str, Any]] = {}
    for obj in all_raw:
        key = f"{obj['type']}:{obj['name']}"
        seen[key] = obj
    deduped = list(seen.values())

    console.print(f"Extracted [bold]{len(deduped)}[/] unique objects")

    # Apply plugins
    state_dir = Path(".sql2pg/state")
    state_dir.mkdir(parents=True, exist_ok=True)
    objects_dir = state_dir / "objects"

    index_entries: list[dict[str, Any]] = []

    for obj in deduped:
        body = obj["body"]
        body_preprocessed, plugin_notes, plugin_confidence_delta = _apply_all_plugins(body)

        obj_type = obj["type"]
        obj_name = obj["name"]

        # Write per-object JSON
        type_dir = objects_dir / obj_type
        type_dir.mkdir(parents=True, exist_ok=True)
        # Sanitise name for filesystem
        safe_name = re.sub(r"[^\w\-]", "_", obj_name)
        obj_file = type_dir / f"{safe_name}.json"
        obj_data: dict[str, Any] = {
            "type": obj_type,
            "name": obj_name,
            "schema": obj.get("schema", "dbo"),
            "body": body,
            "body_preprocessed": body_preprocessed,
            "source_file": obj.get("source_file", ""),
            "line": obj.get("line", 0),
            "plugin_notes": plugin_notes,
            "plugin_confidence_delta": plugin_confidence_delta,
        }
        obj_file.write_text(json.dumps(obj_data, indent=2, ensure_ascii=False), encoding="utf-8")

        # Index entry (no body)
        index_entries.append({
            "type": obj_type,
            "name": obj_name,
            "schema": obj.get("schema", "dbo"),
            "source_file": obj.get("source_file", ""),
            "line": obj.get("line", 0),
            "plugin_notes": plugin_notes,
            "plugin_confidence_delta": plugin_confidence_delta,
        })

    # Write index
    index_file = state_dir / "objects_index.json"
    index_file.write_text(json.dumps(index_entries, indent=2, ensure_ascii=False), encoding="utf-8")

    # Print summary table
    from collections import Counter
    type_counts = Counter(o["type"] for o in index_entries)
    table = Table(title="Object Summary")
    table.add_column("Type", style="cyan")
    table.add_column("Count", justify="right")
    for t in ["table", "view", "procedure", "function", "trigger", "index", "constraint", "sequence"]:
        if type_counts.get(t, 0) > 0:
            table.add_row(t, str(type_counts[t]))
    # catch-all for any other types
    for t, c in type_counts.items():
        if t not in {"table", "view", "procedure", "function", "trigger", "index", "constraint", "sequence"}:
            table.add_row(t, str(c))
    console.print(table)

    console.print(f"\n[green]✓[/] Objects index written → {index_file}")
    console.print(f"[green]✓[/] Per-object files written → {objects_dir}/")
    console.print("\n[bold]Next:[/] open in VS Code with Claude Code and run [cyan]/sql2pg-assess[/]")
