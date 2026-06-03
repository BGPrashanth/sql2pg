"""approve — Record human approval for live migration phases."""
from __future__ import annotations

import datetime
import json
from pathlib import Path


def approve(config_path: str = "migration.yaml", signed_by: str = "") -> None:
    """Write .sql2pg/state/approval.json with timestamp and approver name.

    This file is checked by migrate-data and validate phases.
    It must exist before any live database operations are performed.
    """
    state_dir = Path(".sql2pg/state")
    state_dir.mkdir(parents=True, exist_ok=True)

    approval = {
        "approved_at": datetime.datetime.utcnow().isoformat() + "Z",
        "approved_by": signed_by or "unknown",
        "config": config_path,
        "note": "Human approval recorded — migration to live database authorised",
    }

    out = state_dir / "approval.json"
    out.write_text(json.dumps(approval, indent=2), encoding="utf-8")
    print(f"✓ Approval recorded → {out}")
    print(f"  Approved by: {approval['approved_by']}")
    print(f"  At:          {approval['approved_at']}")
    print()
    print("You may now run:")
    print("  sql2pg-cc apply-ddl   — apply converted schema to target PostgreSQL")
    print("  sql2pg-cc migrate-data — run AWS DMS full-load migration")
