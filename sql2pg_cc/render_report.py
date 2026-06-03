"""
render_report — Generate HTML (and optional PDF) migration and assessment reports.

Two modes:
  --phase assess      → .sql2pg/reports/assessment_plan.html
  --phase migration   → .sql2pg/reports/migration_report.html

Uses Jinja2 with inline templates. WeasyPrint for PDF generation.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from jinja2 import Environment, BaseLoader
from rich.console import Console

console = Console()

# ─── Inline Jinja2 templates ─────────────────────────────────────────────────

_ASSESS_TEMPLATE = """\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Assessment Plan — {{ database }}</title>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; margin: 40px; color: #222; }
  h1 { color: #1a3a5c; border-bottom: 3px solid #1a3a5c; padding-bottom: 8px; }
  h2 { color: #2a5298; margin-top: 2em; }
  table { border-collapse: collapse; width: 100%; margin: 1em 0; }
  th { background: #2a5298; color: white; padding: 8px 12px; text-align: left; }
  td { padding: 6px 12px; border-bottom: 1px solid #ddd; }
  tr:hover { background: #f5f7ff; }
  .badge { display: inline-block; padding: 2px 8px; border-radius: 12px; font-size: 0.8em; font-weight: bold; }
  .auto { background: #d4edda; color: #155724; }
  .flagged { background: #fff3cd; color: #856404; }
  .manual { background: #f8d7da; color: #721c24; }
  .summary-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; margin: 1em 0; }
  .summary-card { background: #f8f9ff; border: 1px solid #dee2e6; border-radius: 8px; padding: 16px; text-align: center; }
  .summary-card .number { font-size: 2em; font-weight: bold; color: #2a5298; }
  .summary-card .label { font-size: 0.9em; color: #666; }
  .meta { color: #666; font-size: 0.9em; margin-bottom: 2em; }
  .issues { font-size: 0.85em; color: #555; }
</style>
</head>
<body>
<h1>Migration Assessment Plan</h1>
<p class="meta">Database: <strong>{{ database }}</strong> &nbsp;|&nbsp; Generated: {{ generated_at }} &nbsp;|&nbsp; Tool: sql2pg-cc</p>

<h2>Summary</h2>
<div class="summary-grid">
  <div class="summary-card">
    <div class="number">{{ total }}</div>
    <div class="label">Total Objects</div>
  </div>
  <div class="summary-card">
    <div class="number" style="color:#155724">{{ auto_count }}</div>
    <div class="label">Auto-Convert ({{ auto_pct }}%)</div>
  </div>
  <div class="summary-card">
    <div class="number" style="color:#856404">{{ flagged_count }}</div>
    <div class="label">Flagged ({{ flagged_pct }}%)</div>
  </div>
</div>
<div class="summary-grid" style="grid-template-columns: 1fr;">
  <div class="summary-card">
    <div class="number" style="color:#721c24">{{ manual_count }}</div>
    <div class="label">Manual Review Required ({{ manual_pct }}%)</div>
  </div>
</div>

<h2>Objects by Type</h2>
<table>
  <thead><tr><th>Type</th><th>Total</th><th>Auto</th><th>Flagged</th><th>Manual</th></tr></thead>
  <tbody>
  {% for row in by_type %}
  <tr>
    <td>{{ row.type }}</td>
    <td>{{ row.total }}</td>
    <td>{{ row.auto }}</td>
    <td>{{ row.flagged }}</td>
    <td>{{ row.manual }}</td>
  </tr>
  {% endfor %}
  </tbody>
</table>

<h2>All Objects</h2>
<table>
  <thead><tr><th>Type</th><th>Name</th><th>Status</th><th>Score</th><th>Issues</th></tr></thead>
  <tbody>
  {% for obj in objects %}
  <tr>
    <td>{{ obj.type }}</td>
    <td><code>{{ obj.name }}</code></td>
    <td><span class="badge {{ obj.classification | lower }}">{{ obj.classification }}</span></td>
    <td>{{ "%.2f" | format(obj.confidence_score) }}</td>
    <td class="issues">{{ obj.issues | join(', ') if obj.issues else '—' }}</td>
  </tr>
  {% endfor %}
  </tbody>
</table>

{% if design_decisions %}
<h2>Design Decisions</h2>
<table>
  <thead><tr><th>Decision</th><th>Choice</th></tr></thead>
  <tbody>
  {% for k, v in design_decisions.items() %}
  <tr><td>{{ k }}</td><td>{{ v }}</td></tr>
  {% endfor %}
  </tbody>
</table>
{% endif %}

</body>
</html>
"""

_MIGRATION_TEMPLATE = """\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Migration Report — {{ database }}</title>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; margin: 40px; color: #222; }
  h1 { color: #1a3a5c; border-bottom: 3px solid #1a3a5c; padding-bottom: 8px; }
  h2 { color: #2a5298; margin-top: 2em; }
  table { border-collapse: collapse; width: 100%; margin: 1em 0; }
  th { background: #2a5298; color: white; padding: 8px 12px; text-align: left; }
  td { padding: 6px 12px; border-bottom: 1px solid #ddd; }
  tr:hover { background: #f5f7ff; }
  .pass { color: #155724; font-weight: bold; }
  .fail { color: #721c24; font-weight: bold; }
  .meta { color: #666; font-size: 0.9em; margin-bottom: 2em; }
  .status-box { display: inline-block; padding: 8px 20px; border-radius: 6px; font-size: 1.2em; font-weight: bold; margin: 1em 0; }
  .status-pass { background: #d4edda; color: #155724; border: 1px solid #c3e6cb; }
  .status-fail { background: #f8d7da; color: #721c24; border: 1px solid #f5c6cb; }
</style>
</head>
<body>
<h1>Migration Report</h1>
<p class="meta">Database: <strong>{{ database }}</strong> &nbsp;|&nbsp; Generated: {{ generated_at }} &nbsp;|&nbsp; Tool: sql2pg-cc</p>

<div class="status-box {{ 'status-pass' if overall == 'PASS' else 'status-fail' }}">
  Overall: {{ overall }}
</div>

<h2>Row Count Validation</h2>
<table>
  <thead><tr><th>Table</th><th>Source (SQL Server)</th><th>Target (PostgreSQL)</th><th>Delta</th><th>Status</th></tr></thead>
  <tbody>
  {% for r in row_counts %}
  <tr>
    <td>{{ r.table }}</td>
    <td>{{ r.source_count }}</td>
    <td>{{ r.target_count }}</td>
    <td>{{ r.delta if r.delta is not none else '?' }}</td>
    <td class="{{ 'pass' if r.status == 'PASS' else 'fail' }}">{{ r.status }}</td>
  </tr>
  {% endfor %}
  </tbody>
</table>

<h2>Sample Row Diff</h2>
<table>
  <thead><tr><th>Table</th><th>Status</th><th>Differences</th></tr></thead>
  <tbody>
  {% for r in row_diffs %}
  <tr>
    <td>{{ r.table }}</td>
    <td class="{{ 'pass' if r.status == 'PASS' else 'fail' }}">{{ r.status }}</td>
    <td><small>{{ r.diffs | join('<br>') | safe if r.diffs else '—' }}</small></td>
  </tr>
  {% endfor %}
  </tbody>
</table>

{% if smoke %}
<h2>Smoke Test</h2>
<p>Status: <span class="{{ 'pass' if smoke.status == 'PASS' else 'fail' }}">{{ smoke.status }}</span></p>
{% if smoke.output %}
<pre style="background:#f4f4f4;padding:12px;border-radius:4px;font-size:0.8em;overflow-x:auto">{{ smoke.output }}</pre>
{% endif %}
{% endif %}

{% if ddl_apply %}
<h2>DDL Application Summary</h2>
<p>Applied: {{ ddl_apply.total_applied }} &nbsp;|&nbsp; Failed: {{ ddl_apply.total_failed }}</p>
{% if ddl_apply.objects %}
<table>
  <thead><tr><th>Object</th><th>Type</th><th>Status</th><th>Error</th></tr></thead>
  <tbody>
  {% for obj in ddl_apply.objects %}
  <tr>
    <td>{{ obj.object }}</td>
    <td>{{ obj.type }}</td>
    <td class="{{ 'pass' if obj.status == 'applied' else 'fail' }}">{{ obj.status }}</td>
    <td><small>{{ obj.error or '—' }}</small></td>
  </tr>
  {% endfor %}
  </tbody>
</table>
{% endif %}
{% endif %}

</body>
</html>
"""


def _load_json_safe(path: Path) -> dict[str, Any]:
    if path.exists():
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {}


def render_report(config_path: str = "migration.yaml", phase: str = "migration") -> None:
    """Render HTML report for the given phase."""
    with open(config_path, encoding="utf-8") as f:
        config: dict[str, Any] = yaml.safe_load(f)

    database = config.get("source", {}).get("database_name", "unknown")
    generated_at = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    state_dir = Path(".sql2pg/state")
    reports_dir = Path(".sql2pg/reports")
    reports_dir.mkdir(parents=True, exist_ok=True)

    env = Environment(loader=BaseLoader())

    if phase == "assess":
        assessment = _load_json_safe(state_dir / "assessment_result.json")
        design_draft_path = state_dir / "design_decisions_draft.yaml"
        design_decisions: dict = {}
        if design_draft_path.exists():
            with open(design_draft_path, encoding="utf-8") as f:
                design_decisions = yaml.safe_load(f) or {}

        objects_data = assessment.get("objects", []) if isinstance(assessment, dict) else (assessment if isinstance(assessment, list) else [])
        total = len(objects_data)
        auto_count = sum(1 for o in objects_data if o.get("classification") == "AUTO_CONVERT")
        flagged_count = sum(1 for o in objects_data if o.get("classification") == "FLAGGED")
        manual_count = sum(1 for o in objects_data if o.get("classification") == "MANUAL")

        auto_pct = round(auto_count / total * 100) if total else 0
        flagged_pct = round(flagged_count / total * 100) if total else 0
        manual_pct = round(manual_count / total * 100) if total else 0

        # Build by_type summary
        from collections import defaultdict
        type_stats: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "auto": 0, "flagged": 0, "manual": 0})
        for o in objects_data:
            t = o.get("type", "unknown")
            c = o.get("classification", "FLAGGED")
            type_stats[t]["total"] += 1
            if c == "AUTO_CONVERT":
                type_stats[t]["auto"] += 1
            elif c == "FLAGGED":
                type_stats[t]["flagged"] += 1
            elif c == "MANUAL":
                type_stats[t]["manual"] += 1

        by_type = [{"type": t, **stats} for t, stats in sorted(type_stats.items())]

        tmpl = env.from_string(_ASSESS_TEMPLATE)
        html = tmpl.render(
            database=database,
            generated_at=generated_at,
            total=total,
            auto_count=auto_count,
            flagged_count=flagged_count,
            manual_count=manual_count,
            auto_pct=auto_pct,
            flagged_pct=flagged_pct,
            manual_pct=manual_pct,
            by_type=by_type,
            objects=objects_data,
            design_decisions=design_decisions,
        )
        out = reports_dir / "assessment_plan.html"

    else:  # migration
        validation = _load_json_safe(state_dir / "validation_result.json")
        ddl_apply = _load_json_safe(state_dir / "ddl_apply_result.json")

        overall = validation.get("overall_status", "UNKNOWN")
        row_counts = validation.get("layer1_row_counts", [])
        row_diffs = validation.get("layer2_row_diff", [])
        smoke = validation.get("layer3_smoke_test", {})

        tmpl = env.from_string(_MIGRATION_TEMPLATE)
        html = tmpl.render(
            database=database,
            generated_at=generated_at,
            overall=overall,
            row_counts=row_counts,
            row_diffs=row_diffs,
            smoke=smoke,
            ddl_apply=ddl_apply if ddl_apply else None,
        )
        out = reports_dir / "migration_report.html"

    out.write_text(html, encoding="utf-8")
    console.print(f"[green]✓[/] HTML report → {out}")

    # PDF via WeasyPrint
    try:
        from weasyprint import HTML as WP_HTML
        pdf_out = out.with_suffix(".pdf")
        WP_HTML(filename=str(out)).write_pdf(str(pdf_out))
        console.print(f"[green]✓[/] PDF report  → {pdf_out}")
    except ImportError:
        console.print("[yellow]WeasyPrint not available — skipping PDF[/]")
    except Exception as exc:
        console.print(f"[yellow]PDF generation failed:[/] {exc}")
