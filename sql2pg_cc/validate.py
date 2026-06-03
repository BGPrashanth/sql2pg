"""
validate — Three-layer validation of migrated data.

Layer 1: COUNT(*) per table — source (SQL Server) vs target (PostgreSQL)
Layer 2: Top 10 rows by PK — normalise values, diff
Layer 3: Smoke test script (if configured)

Writes .sql2pg/state/validation_result.json
"""
from __future__ import annotations

import json
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from rich.console import Console
from rich.table import Table

console = Console()


def _load_config(config_path: str) -> dict[str, Any]:
    with open(config_path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _get_table_names(pg_conn) -> list[str]:
    """Get all non-system table names from target PostgreSQL."""
    with pg_conn.cursor() as cur:
        cur.execute(
            """SELECT table_name FROM information_schema.tables
               WHERE table_schema = 'public'
               AND table_type = 'BASE TABLE'
               ORDER BY table_name"""
        )
        return [row[0] for row in cur.fetchall()]


def _count_rows_pg(pg_conn, table: str) -> int:
    with pg_conn.cursor() as cur:
        cur.execute(f"SELECT COUNT(*) FROM public.{table}")
        return cur.fetchone()[0]


def _count_rows_mssql(mssql_conn, table: str, database: str) -> int:
    with mssql_conn.cursor() as cur:
        cur.execute(f"SELECT COUNT(*) FROM [{database}].[dbo].[{table}]")
        return cur.fetchone()[0]


def _sample_rows_pg(pg_conn, table: str, limit: int = 10) -> list[tuple[Any, ...]]:
    with pg_conn.cursor() as cur:
        try:
            cur.execute(f"SELECT * FROM public.{table} ORDER BY 1 LIMIT {limit}")
            return cur.fetchall()
        except Exception:
            return []


def _sample_rows_mssql(mssql_conn, table: str, database: str, limit: int = 10) -> list[tuple[Any, ...]]:
    with mssql_conn.cursor() as cur:
        try:
            cur.execute(f"SELECT TOP {limit} * FROM [{database}].[dbo].[{table}] ORDER BY 1")
            return cur.fetchall()
        except Exception:
            return []


def _normalise_row(row: tuple[Any, ...]) -> list[str]:
    """Normalise row values to strings for comparison."""
    return [str(v).strip() if v is not None else "NULL" for v in row]


def _diff_samples(src_rows: list[tuple], tgt_rows: list[tuple]) -> list[str]:
    """Return diff lines for rows that differ between source and target."""
    diffs = []
    max_len = max(len(src_rows), len(tgt_rows))
    for i in range(max_len):
        if i >= len(src_rows):
            diffs.append(f"  + row {i+1}: target has extra row {_normalise_row(tgt_rows[i])}")
        elif i >= len(tgt_rows):
            diffs.append(f"  - row {i+1}: source has extra row {_normalise_row(src_rows[i])}")
        else:
            src_norm = _normalise_row(src_rows[i])
            tgt_norm = _normalise_row(tgt_rows[i])
            if src_norm != tgt_norm:
                diffs.append(f"  row {i+1}: src={src_norm} tgt={tgt_norm}")
    return diffs


def validate(config_path: str = "migration.yaml") -> None:
    """Main validation entry point."""
    config = _load_config(config_path)

    from sql2pg_cc.secrets import get_pg_connection, get_mssql_connection

    source_cfg = config.get("source", {})
    target_cfg = config.get("target", {})
    database = source_cfg.get("database_name", "unknown")
    options = config.get("options", {})
    smoke_script = options.get("smoke_test_script", "")

    console.print("[bold]Validation — Layer 1: Row Count Comparison[/]\n")

    pg_conn = get_pg_connection(config)
    mssql_conn = get_mssql_connection(config)

    tables = _get_table_names(pg_conn)
    console.print(f"Found {len(tables)} tables in target PostgreSQL")

    # Layer 1: row counts
    count_results: list[dict[str, Any]] = []
    for table in tables:
        try:
            pg_count = _count_rows_pg(pg_conn, table)
        except Exception as e:
            pg_count = -1
            console.print(f"  [yellow]⚠[/] {table}: PG count failed — {e}")
        try:
            src_count = _count_rows_mssql(mssql_conn, table, database)
        except Exception as e:
            src_count = -1
            console.print(f"  [yellow]⚠[/] {table}: MSSQL count failed — {e}")
        delta = pg_count - src_count if (pg_count >= 0 and src_count >= 0) else None
        count_results.append({
            "table": table,
            "source_count": src_count,
            "target_count": pg_count,
            "delta": delta,
            "status": "PASS" if delta == 0 else "FAIL" if delta is not None else "ERROR",
        })

    # Print count table
    count_table = Table(title="Row Count Comparison")
    count_table.add_column("Table")
    count_table.add_column("Source", justify="right")
    count_table.add_column("Target", justify="right")
    count_table.add_column("Delta", justify="right")
    count_table.add_column("Status")
    for r in count_results:
        status_style = "green" if r["status"] == "PASS" else "red"
        count_table.add_row(
            r["table"],
            str(r["source_count"]),
            str(r["target_count"]),
            str(r["delta"]) if r["delta"] is not None else "?",
            f"[{status_style}]{r['status']}[/{status_style}]",
        )
    console.print(count_table)

    # Layer 2: row diff
    console.print("\n[bold]Validation — Layer 2: Sample Row Diff[/]\n")
    diff_results: list[dict[str, Any]] = []
    failed_tables = [r["table"] for r in count_results if r["status"] != "PASS"]
    sample_tables = failed_tables[:10] or tables[:5]  # sample first 5 if all pass

    for table in sample_tables:
        src_rows = _sample_rows_mssql(mssql_conn, table, database)
        tgt_rows = _sample_rows_pg(pg_conn, table)
        diffs = _diff_samples(src_rows, tgt_rows)
        diff_results.append({
            "table": table,
            "status": "PASS" if not diffs else "FAIL",
            "diffs": diffs[:20],
        })
        if diffs:
            console.print(f"  [red]FAIL[/] {table}: {len(diffs)} row difference(s)")
            for d in diffs[:5]:
                console.print(f"    {d}")
        else:
            console.print(f"  [green]PASS[/] {table}")

    pg_conn.close()
    mssql_conn.close()

    # Layer 3: smoke test
    smoke_result: dict[str, Any] = {"status": "skipped", "output": ""}
    if smoke_script:
        console.print(f"\n[bold]Validation — Layer 3: Smoke Test[/] {smoke_script}\n")
        proc = subprocess.run(
            smoke_script,
            shell=True,
            capture_output=True,
            text=True,
            timeout=300,
        )
        smoke_result = {
            "status": "PASS" if proc.returncode == 0 else "FAIL",
            "returncode": proc.returncode,
            "output": (proc.stdout + proc.stderr)[-3000:],
        }
        console.print(f"  Smoke test: [{('green' if smoke_result['status'] == 'PASS' else 'red')}]{smoke_result['status']}[/]")

    # Aggregate result
    all_counts_pass = all(r["status"] == "PASS" for r in count_results)
    all_diffs_pass = all(r["status"] == "PASS" for r in diff_results)
    overall = "PASS" if (all_counts_pass and all_diffs_pass and smoke_result["status"] in ("PASS", "skipped")) else "FAIL"

    result_data: dict[str, Any] = {
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "database": database,
        "overall_status": overall,
        "layer1_row_counts": count_results,
        "layer2_row_diff": diff_results,
        "layer3_smoke_test": smoke_result,
    }

    state_dir = Path(".sql2pg/state")
    state_dir.mkdir(parents=True, exist_ok=True)
    out = state_dir / "validation_result.json"
    out.write_text(json.dumps(result_data, indent=2), encoding="utf-8")

    overall_color = "green" if overall == "PASS" else "red"
    console.print(f"\n[{overall_color}][bold]{overall}[/bold][/]")
    console.print(f"[green]✓[/] Results → {out}")

    if overall == "PASS":
        console.print("\n[bold]Next:[/] run [cyan]sql2pg-cc report[/] to generate the final report")
    else:
        console.print("\n[yellow]Review failures above, fix converted DDL or data issues, then re-validate.[/]")
