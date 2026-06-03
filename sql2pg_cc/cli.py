"""sql2pg-cc CLI entry point.

Commands:
  sql2pg-cc init             — scaffold migration.yaml, CLAUDE.md, .sql2pg/ into current dir
  sql2pg-cc install-skills   — copy skills/ → ~/.claude/skills/sql2pg/
  sql2pg-cc parse            — parse repo + apply plugins → .sql2pg/state/objects*
  sql2pg-cc approve-design   — validate + promote design_decisions_draft.yaml
  sql2pg-cc approve          — record human approval (writes .sql2pg/state/approval.json)
  sql2pg-cc apply-ddl        — apply converted_objects/ DDL to target PostgreSQL
  sql2pg-cc migrate-data     — migrate data via AWS DMS
  sql2pg-cc validate         — validate migrated data (row counts + query diff + smoke tests)
  sql2pg-cc report           — generate HTML/PDF reports
  sql2pg-cc sign-off         — record app regression sign-off from JUnit XML
  sql2pg-cc eval             — run eval suite (--plugin for fast CI eval)
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import click
from rich.console import Console

console = Console()

# ── helpers ──────────────────────────────────────────────────────────────────

_PACKAGE_ROOT = Path(__file__).parent.parent   # C:\BG\sql2pg-cc


def _resolve_config(config: str) -> Path:
    p = Path(config)
    if not p.exists():
        console.print(f"[red]Config not found:[/] {config}")
        sys.exit(1)
    return p


# ── CLI group ─────────────────────────────────────────────────────────────────

@click.group()
@click.version_option(package_name="sql2pg-cc")
def main() -> None:
    """sql2pg-cc — SQL Server → PostgreSQL migration accelerator (Claude Code native)."""


# ── init ──────────────────────────────────────────────────────────────────────

@main.command("init")
@click.option("--force", is_flag=True, default=False, help="Overwrite existing migration.yaml / CLAUDE.md")
def cmd_init(force: bool) -> None:
    """Scaffold migration.yaml, CLAUDE.md and .sql2pg/ directories into the current project."""
    cwd = Path.cwd()

    # Create state directories
    for d in [
        ".sql2pg/state",
        ".sql2pg/converted_objects/table",
        ".sql2pg/converted_objects/view",
        ".sql2pg/converted_objects/function",
        ".sql2pg/converted_objects/procedure",
        ".sql2pg/converted_objects/trigger",
        ".sql2pg/converted_objects/index",
        ".sql2pg/converted_objects/flagged",
        ".sql2pg/audit",
        ".sql2pg/reports",
    ]:
        (cwd / d).mkdir(parents=True, exist_ok=True)
    console.print("[green]✓[/] Created .sql2pg/ directory structure")

    # Copy migration.yaml template
    tmpl_dir = _PACKAGE_ROOT / "templates"
    migration_dst = cwd / "migration.yaml"
    if migration_dst.exists() and not force:
        console.print("[yellow]⚠[/]  migration.yaml already exists — skipping (use --force to overwrite)")
    else:
        shutil.copy2(tmpl_dir / "migration.yaml", migration_dst)
        console.print("[green]✓[/] Copied migration.yaml — edit this for your database")

    # Copy CLAUDE.md template
    claude_dst = cwd / "CLAUDE.md"
    if claude_dst.exists() and not force:
        console.print("[yellow]⚠[/]  CLAUDE.md already exists — skipping (use --force to overwrite)")
    else:
        shutil.copy2(tmpl_dir / "CLAUDE.md", claude_dst)
        console.print("[green]✓[/] Copied CLAUDE.md — this file guides the Claude Code agent")

    # Copy rules/
    rules_dst = cwd / "rules"
    rules_dst.mkdir(exist_ok=True)
    rules_src = _PACKAGE_ROOT / "rules"
    for rule_file in rules_src.glob("*.yaml"):
        dst = rules_dst / rule_file.name
        if dst.exists() and not force:
            console.print(f"[yellow]⚠[/]  rules/{rule_file.name} already exists — skipping")
        else:
            shutil.copy2(rule_file, dst)
            console.print(f"[green]✓[/] Copied rules/{rule_file.name}")

    # .gitignore
    gitignore = cwd / ".gitignore"
    if gitignore.exists():
        content = gitignore.read_text(encoding="utf-8")
        if ".sql2pg/" not in content:
            with gitignore.open("a", encoding="utf-8") as f:
                f.write("\n# sql2pg-cc state (not committed)\n.sql2pg/\n")
            console.print("[green]✓[/] Appended .sql2pg/ to .gitignore")
    else:
        gitignore.write_text("# sql2pg-cc state (not committed)\n.sql2pg/\n", encoding="utf-8")
        console.print("[green]✓[/] Created .gitignore with .sql2pg/ entry")

    console.print()
    console.print("[bold]Next steps:[/]")
    console.print("  1. Edit [cyan]migration.yaml[/] — set source.git_repo_path and database_name")
    console.print("  2. Open this folder in VS Code with Claude Code extension")
    console.print("  3. Run [cyan]/sql2pg-assess[/] to start the assessment")


# ── install-skills ────────────────────────────────────────────────────────────

@main.command("install-skills")
def cmd_install_skills() -> None:
    """Copy skills/*.md → ~/.claude/skills/sql2pg/ for use as Claude Code slash commands."""
    skills_src = _PACKAGE_ROOT / "skills"
    skills_dst = Path.home() / ".claude" / "skills" / "sql2pg"
    skills_dst.mkdir(parents=True, exist_ok=True)
    count = 0
    for skill in sorted(skills_src.glob("*.md")):
        shutil.copy2(skill, skills_dst / skill.name)
        console.print(f"  [green]✓[/] {skill.name} → {skills_dst / skill.name}")
        count += 1
    console.print(f"\nInstalled [bold]{count}[/] skills to [cyan]{skills_dst}[/]")
    console.print("[yellow]Note:[/] these replace any existing sql2pg skills of the same name.")
    console.print("Restart Claude Code to pick up the updated skills.\n")
    console.print("[bold]Slash commands available:[/]")
    for skill in sorted(skills_src.glob("*.md")):
        console.print(f"  [cyan]/sql2pg-{skill.stem}[/]")


# ── parse ─────────────────────────────────────────────────────────────────────

@main.command("parse")
@click.option("--config", default="migration.yaml", help="Path to migration.yaml")
def cmd_parse(config: str) -> None:
    """Parse repo SQL files, apply deterministic plugin rewrites, write .sql2pg/state/objects*."""
    from sql2pg_cc.parse_repo import parse_repo
    cfg_path = _resolve_config(config)
    parse_repo(str(cfg_path))


# ── approve-design ────────────────────────────────────────────────────────────

@main.command("approve-design")
def cmd_approve_design() -> None:
    """Validate + promote design_decisions_draft.yaml → design_decisions.json."""
    from sql2pg_cc.approve_design import approve_design
    approve_design()


# ── approve ───────────────────────────────────────────────────────────────────

@main.command("approve")
@click.option("--config", default="migration.yaml", help="Path to migration.yaml")
@click.option("--signed-by", default="", help="Name of approver")
def cmd_approve(config: str, signed_by: str) -> None:
    """Record human approval for live migration phases (writes .sql2pg/state/approval.json)."""
    from sql2pg_cc.approve import approve
    approve(config_path=config, signed_by=signed_by)


# ── apply-ddl ─────────────────────────────────────────────────────────────────

@main.command("apply-ddl")
@click.option("--config", default="migration.yaml", help="Path to migration.yaml")
@click.option("--dry-run", is_flag=True, default=False, help="Roll back all changes after applying")
def cmd_apply_ddl(config: str, dry_run: bool) -> None:
    """Apply converted DDL files from .sql2pg/converted_objects/ to target PostgreSQL."""
    from sql2pg_cc.apply_ddl import apply_ddl
    cfg_path = _resolve_config(config)
    apply_ddl(str(cfg_path), dry_run=dry_run)


# ── migrate-data ──────────────────────────────────────────────────────────────

@main.command("migrate-data")
@click.option("--config", default="migration.yaml", help="Path to migration.yaml")
def cmd_migrate_data(config: str) -> None:
    """Migrate data from SQL Server to PostgreSQL via AWS DMS (with pgloader fallback)."""
    from sql2pg_cc.run_dms import run_dms
    cfg_path = _resolve_config(config)
    run_dms(str(cfg_path))


# ── validate ──────────────────────────────────────────────────────────────────

@main.command("validate")
@click.option("--config", default="migration.yaml", help="Path to migration.yaml")
def cmd_validate(config: str) -> None:
    """Validate migrated data — row counts, query diff, smoke tests."""
    from sql2pg_cc.validate import validate
    cfg_path = _resolve_config(config)
    validate(str(cfg_path))


# ── report ────────────────────────────────────────────────────────────────────

@main.command("report")
@click.option("--config", default="migration.yaml", help="Path to migration.yaml")
@click.option("--phase", default="migration", type=click.Choice(["assess", "migration"]),
              help="Which report to generate")
def cmd_report(config: str, phase: str) -> None:
    """Generate HTML (and optional PDF) migration or assessment reports."""
    from sql2pg_cc.render_report import render_report
    cfg_path = _resolve_config(config)
    render_report(str(cfg_path), phase=phase)


# ── sign-off ──────────────────────────────────────────────────────────────────

@main.command("sign-off")
@click.option("--results-file", required=True, help="Path to JUnit XML results file")
@click.option("--signed-by", default="", help="Name of signer")
@click.option("--config", default="migration.yaml", help="Path to migration.yaml")
def cmd_sign_off(results_file: str, signed_by: str, config: str) -> None:
    """Record application regression sign-off from a JUnit XML results file."""
    import datetime
    import json
    import xml.etree.ElementTree as ET

    results_path = Path(results_file)
    if not results_path.exists():
        console.print(f"[red]Results file not found:[/] {results_file}")
        sys.exit(1)

    tree = ET.parse(results_path)
    root = tree.getroot()
    # Handle both <testsuite> root and <testsuites> wrapper
    if root.tag == "testsuites":
        suites = list(root)
    else:
        suites = [root]

    total = sum(int(s.get("tests", 0)) for s in suites)
    failures = sum(int(s.get("failures", 0)) for s in suites)
    errors = sum(int(s.get("errors", 0)) for s in suites)
    skipped = sum(int(s.get("skipped", 0)) for s in suites)
    passed = total - failures - errors - skipped

    sign_off = {
        "signed_off_at": datetime.datetime.utcnow().isoformat() + "Z",
        "signed_by": signed_by or "unknown",
        "results_file": str(results_path.resolve()),
        "summary": {
            "total": total,
            "passed": passed,
            "failed": failures,
            "errors": errors,
            "skipped": skipped,
        },
        "status": "PASS" if (failures + errors) == 0 else "FAIL",
    }

    state_dir = Path(".sql2pg/state")
    state_dir.mkdir(parents=True, exist_ok=True)
    out = state_dir / "sign_off.json"
    out.write_text(json.dumps(sign_off, indent=2), encoding="utf-8")

    status_color = "green" if sign_off["status"] == "PASS" else "red"
    console.print(f"[{status_color}]{sign_off['status']}[/] — {passed}/{total} tests passed")
    console.print(f"[green]✓[/] Sign-off written → {out}")


# ── eval ──────────────────────────────────────────────────────────────────────

@main.command("eval")
@click.option("--plugin", is_flag=True, default=False, help="Run plugin (fast CI) eval only")
@click.option("--fixtures-dir", default="evals/plugin/fixtures", help="Plugin fixtures directory")
@click.option("--expected-dir", default="evals/plugin/expected", help="Plugin expected directory")
def cmd_eval(plugin: bool, fixtures_dir: str, expected_dir: str) -> None:
    """Run conversion quality evals. Use --plugin for fast CI plugin-only eval."""
    from sql2pg_cc.eval_plugins import run_plugin_eval
    rc = run_plugin_eval(fixtures_dir=fixtures_dir, expected_dir=expected_dir)
    sys.exit(rc)
