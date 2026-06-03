"""approve_design — Validate and promote design_decisions_draft.yaml → design_decisions.json."""
from __future__ import annotations

import json
from pathlib import Path

import yaml
from rich.console import Console

console = Console()

_REQUIRED_KEYS = ["architecture", "naming_convention"]


def approve_design() -> None:
    """Validate design_decisions_draft.yaml and promote it to design_decisions.json."""
    state_dir = Path(".sql2pg/state")
    draft_path = state_dir / "design_decisions_draft.yaml"

    if not draft_path.exists():
        console.print("[red]design_decisions_draft.yaml not found.[/]")
        console.print("Run [cyan]/sql2pg-assess[/] first to generate the design draft.")
        return

    with open(draft_path, encoding="utf-8") as f:
        draft = yaml.safe_load(f)

    if not isinstance(draft, dict):
        console.print("[red]design_decisions_draft.yaml is not a valid YAML mapping.[/]")
        return

    # Check required keys
    missing = [k for k in _REQUIRED_KEYS if k not in draft]
    if missing:
        console.print(f"[red]Missing required keys in design draft:[/] {', '.join(missing)}")
        console.print(f"Required keys: {', '.join(_REQUIRED_KEYS)}")
        return

    # Promote to JSON
    out_path = state_dir / "design_decisions.json"
    out_path.write_text(json.dumps(draft, indent=2, ensure_ascii=False), encoding="utf-8")

    console.print("[green]✓[/] Design decisions promoted:")
    for key, value in draft.items():
        if isinstance(value, dict):
            console.print(f"  [cyan]{key}:[/]")
            for k2, v2 in value.items():
                console.print(f"    {k2}: {v2}")
        else:
            console.print(f"  [cyan]{key}:[/] {value}")

    console.print(f"\n[green]✓[/] Written → {out_path}")
    console.print("\n[bold]Next:[/] run [cyan]sql2pg-cc approve[/] to record human approval, then [cyan]/sql2pg-convert[/]")
