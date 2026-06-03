"""
eval_plugins — Plugin eval runner.

Runs deterministic plugin rewrites against fixture .sql files and compares
output to .expected.sql files. Reports PASS/FAIL per fixture with unified diff.

Returns exit code 0 if all pass, 1 if any fail.
"""
from __future__ import annotations

import difflib
import re
from pathlib import Path

from rich.console import Console

console = Console()


def _normalise(sql: str) -> str:
    """Normalise SQL for comparison: collapse whitespace, lowercase keywords."""
    # Collapse multiple blank lines to one
    sql = re.sub(r"\n{3,}", "\n\n", sql)
    # Normalise trailing whitespace per line
    lines = [line.rstrip() for line in sql.splitlines()]
    return "\n".join(lines).strip()


def run_plugin_eval(
    fixtures_dir: str = "evals/plugin/fixtures",
    expected_dir: str = "evals/plugin/expected",
) -> int:
    """Run all plugin evals. Returns 0 if all pass, 1 if any fail."""
    from sql2pg_cc.parse_repo import _apply_all_plugins

    fixtures_path = Path(fixtures_dir)
    expected_path = Path(expected_dir)

    if not fixtures_path.exists():
        console.print(f"[red]Fixtures directory not found:[/] {fixtures_path}")
        return 1

    fixtures = sorted(fixtures_path.glob("*.sql"))
    if not fixtures:
        console.print(f"[yellow]No .sql fixtures found in {fixtures_path}[/]")
        return 0

    total = 0
    passed = 0
    failed = 0

    console.print(f"\n[bold]Plugin Eval — {len(fixtures)} fixtures[/]\n")

    for fixture in fixtures:
        total += 1
        stem = fixture.stem
        expected_file = expected_path / f"{stem}.expected.sql"

        if not expected_file.exists():
            console.print(f"  [yellow]SKIP[/] {stem} — no expected file at {expected_file}")
            continue

        input_sql = fixture.read_text(encoding="utf-8")
        expected_sql = expected_file.read_text(encoding="utf-8")

        actual_sql, notes, _ = _apply_all_plugins(input_sql)

        actual_norm = _normalise(actual_sql)
        expected_norm = _normalise(expected_sql)

        if actual_norm == expected_norm:
            console.print(f"  [green]PASS[/] {stem}")
            passed += 1
        else:
            console.print(f"  [red]FAIL[/] {stem}")
            failed += 1
            # Show unified diff
            diff_lines = list(difflib.unified_diff(
                expected_norm.splitlines(keepends=True),
                actual_norm.splitlines(keepends=True),
                fromfile=f"{stem}.expected.sql",
                tofile=f"{stem}.actual.sql",
                n=3,
            ))
            if diff_lines:
                console.print()
                for line in diff_lines[:60]:
                    if line.startswith("+"):
                        console.print(f"    [green]{line.rstrip()}[/]")
                    elif line.startswith("-"):
                        console.print(f"    [red]{line.rstrip()}[/]")
                    else:
                        console.print(f"    {line.rstrip()}")
                if len(diff_lines) > 60:
                    console.print(f"    ... ({len(diff_lines) - 60} more diff lines)")
                console.print()

            # Show plugin notes
            if notes:
                console.print(f"    Applied notes:")
                for n in notes:
                    console.print(f"      • {n}")

    console.print(f"\n[bold]Results:[/] {passed}/{total} passed", end="")
    if failed:
        console.print(f", [red]{failed} failed[/]")
    else:
        console.print(" [green]✓[/]")

    return 0 if failed == 0 else 1
