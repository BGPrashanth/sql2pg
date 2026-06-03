"""
apply_ddl — Apply converted PostgreSQL DDL files to target RDS PostgreSQL.

Called via: sql2pg-cc apply-ddl [--dry-run] --config migration.yaml

Applies files in topological order:
  table → index → constraint → view → function → procedure → trigger → sequence

Each file applied in a separate transaction (or rolled-back in dry-run mode).
On error: logs and continues — does not stop the whole run.
Writes .sql2pg/state/ddl_apply_result.json
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from rich.console import Console
from rich.table import Table

console = Console()

_APPLY_ORDER = [
    "table",
    "index",
    "constraint",
    "view",
    "function",
    "procedure",
    "trigger",
    "sequence",
]


def _load_config(config_path: str) -> dict[str, Any]:
    with open(config_path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def apply_ddl(config_path: str = "migration.yaml", dry_run: bool = False) -> None:
    """Apply all DDL files from .sql2pg/converted_objects/ to target PostgreSQL."""
    config = _load_config(config_path)

    from sql2pg_cc.secrets import get_pg_connection
    conn = get_pg_connection(config)
    conn.autocommit = False

    converted_root = Path(".sql2pg/converted_objects")
    if not converted_root.exists():
        console.print("[red]No converted_objects/ directory found.[/] Run /sql2pg-convert first.")
        return

    results: list[dict[str, Any]] = []
    total_applied = 0
    total_failed = 0

    # If dry_run, wrap everything in a single transaction we'll roll back
    if dry_run:
        console.print("[yellow]DRY RUN[/] — all changes will be rolled back")
        conn.autocommit = False

    for obj_type in _APPLY_ORDER:
        type_dir = converted_root / obj_type
        if not type_dir.exists():
            continue
        sql_files = sorted(type_dir.glob("*.sql"))
        if not sql_files:
            continue
        console.print(f"\n[bold]{obj_type.upper()}[/] — {len(sql_files)} files")

        for sql_file in sql_files:
            ddl = sql_file.read_text(encoding="utf-8")
            obj_name = sql_file.stem
            cursor = conn.cursor()
            try:
                cursor.execute(ddl)
                if dry_run:
                    conn.rollback()
                else:
                    conn.commit()
                console.print(f"  [green]✓[/] {obj_name}")
                results.append({
                    "object": obj_name,
                    "type": obj_type,
                    "file": str(sql_file),
                    "status": "applied" if not dry_run else "dry_run_ok",
                    "error": None,
                })
                total_applied += 1
            except Exception as exc:
                conn.rollback()
                error_msg = str(exc)
                console.print(f"  [red]✗[/] {obj_name}: {error_msg[:120]}")
                results.append({
                    "object": obj_name,
                    "type": obj_type,
                    "file": str(sql_file),
                    "status": "failed",
                    "error": error_msg,
                })
                total_failed += 1
            finally:
                cursor.close()

    conn.close()

    # Write result JSON
    result_data = {
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "dry_run": dry_run,
        "total_applied": total_applied,
        "total_failed": total_failed,
        "objects": results,
    }
    state_dir = Path(".sql2pg/state")
    state_dir.mkdir(parents=True, exist_ok=True)
    out = state_dir / "ddl_apply_result.json"
    out.write_text(json.dumps(result_data, indent=2), encoding="utf-8")

    # Summary table
    table = Table(title="DDL Apply Summary")
    table.add_column("Status", style="bold")
    table.add_column("Count", justify="right")
    table.add_row("[green]Applied[/]", str(total_applied))
    table.add_row("[red]Failed[/]", str(total_failed))
    console.print(table)
    console.print(f"\n[green]✓[/] Results → {out}")

    if total_failed > 0:
        console.print(f"\n[yellow]Review failed objects before running migrate-data.[/]")
