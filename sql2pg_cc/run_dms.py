"""
run_dms — AWS DMS full-load data migration with pgloader fallback.

Called via: sql2pg-cc migrate-data --config migration.yaml

- Get-or-create idempotent pattern for replication instance, endpoints, tasks
- Tags all resources with sql2pg-cc:database and sql2pg-cc:run_id
- Polls every 30s until completion
- Falls back to pgloader if DMS is not configured
- Writes .sql2pg/state/data_migration_result.json
"""
from __future__ import annotations

import json
import subprocess
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, TimeElapsedColumn

console = Console()


def _load_config(config_path: str) -> dict[str, Any]:
    with open(config_path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _make_tags(database: str, run_id: str) -> list[dict[str, str]]:
    return [
        {"Key": "sql2pg-cc:database", "Value": database},
        {"Key": "sql2pg-cc:run_id", "Value": run_id},
        {"Key": "ManagedBy", "Value": "sql2pg-cc"},
    ]


def _get_or_create_replication_instance(dms, config: dict[str, Any], run_id: str) -> str:
    """Return ARN of replication instance, creating if necessary."""
    aws_cfg = config.get("aws", {})
    instance_id = aws_cfg.get("dms_replication_instance_id", "sql2pg-cc-replication")
    instance_class = aws_cfg.get("dms_replication_instance_class", "dms.r5.large")
    database = config.get("source", {}).get("database_name", "unknown")

    try:
        resp = dms.describe_replication_instances(
            Filters=[{"Name": "replication-instance-id", "Values": [instance_id]}]
        )
        instances = resp.get("ReplicationInstances", [])
        if instances:
            arn = instances[0]["ReplicationInstanceArn"]
            console.print(f"  [cyan]Using existing replication instance:[/] {instance_id}")
            return arn
    except Exception:
        pass

    console.print(f"  Creating replication instance [cyan]{instance_id}[/] ({instance_class})…")
    resp = dms.create_replication_instance(
        ReplicationInstanceIdentifier=instance_id,
        ReplicationInstanceClass=instance_class,
        AllocatedStorage=50,
        MultiAZ=False,
        Tags=_make_tags(database, run_id),
        PubliclyAccessible=False,
    )
    arn = resp["ReplicationInstance"]["ReplicationInstanceArn"]

    # Wait for available
    waiter = dms.get_waiter("replication_instance_available")
    waiter.wait(
        Filters=[{"Name": "replication-instance-arn", "Values": [arn]}],
        WaiterConfig={"Delay": 30, "MaxAttempts": 60},
    )
    console.print(f"  [green]✓[/] Replication instance ready: {arn}")
    return arn


def _get_or_create_endpoint(
    dms, endpoint_id: str, endpoint_type: str, engine: str,
    settings: dict[str, Any], run_id: str, database: str
) -> str:
    """Return ARN of endpoint, creating if necessary."""
    try:
        resp = dms.describe_endpoints(
            Filters=[{"Name": "endpoint-id", "Values": [endpoint_id]}]
        )
        endpoints = resp.get("Endpoints", [])
        if endpoints:
            arn = endpoints[0]["EndpointArn"]
            console.print(f"  [cyan]Using existing endpoint:[/] {endpoint_id}")
            return arn
    except Exception:
        pass

    console.print(f"  Creating endpoint [cyan]{endpoint_id}[/] ({endpoint_type}, {engine})…")
    create_kwargs: dict[str, Any] = {
        "EndpointIdentifier": endpoint_id,
        "EndpointType": endpoint_type,
        "EngineName": engine,
        "Tags": _make_tags(database, run_id),
    }
    create_kwargs.update(settings)
    resp = dms.create_endpoint(**create_kwargs)
    arn = resp["Endpoint"]["EndpointArn"]
    console.print(f"  [green]✓[/] Endpoint created: {arn}")
    return arn


def _run_dms(config: dict[str, Any]) -> dict[str, Any]:
    """Execute DMS full-load migration."""
    import boto3
    from sql2pg_cc.secrets import get_secret

    aws_cfg = config.get("aws", {})
    region = aws_cfg.get("region", "us-east-1")
    source_cfg = config.get("source", {})
    target_cfg = config.get("target", {})
    database = source_cfg.get("database_name", "unknown")

    run_id = str(uuid.uuid4())[:8]
    dms = boto3.client("databasemigrationservice", region_name=region)

    # Replication instance
    ri_arn = _get_or_create_replication_instance(dms, config, run_id)

    # Source endpoint (SQL Server)
    src_secret = get_secret(source_cfg["secret_arn"], region=region)
    src_endpoint_id = f"sql2pg-cc-src-{database[:20].lower()}"
    src_arn = _get_or_create_endpoint(
        dms,
        endpoint_id=src_endpoint_id,
        endpoint_type="source",
        engine="sqlserver",
        settings={
            "ServerName": source_cfg.get("host") or src_secret.get("host"),
            "Port": source_cfg.get("port", 1433),
            "DatabaseName": database,
            "Username": src_secret.get("username") or src_secret.get("user"),
            "Password": src_secret.get("password"),
        },
        run_id=run_id,
        database=database,
    )

    # Target endpoint (PostgreSQL)
    tgt_secret = get_secret(target_cfg["secret_arn"], region=region)
    tgt_endpoint_id = f"sql2pg-cc-tgt-{database[:20].lower()}"
    tgt_arn = _get_or_create_endpoint(
        dms,
        endpoint_id=tgt_endpoint_id,
        endpoint_type="target",
        engine="postgres",
        settings={
            "ServerName": target_cfg.get("host") or tgt_secret.get("host"),
            "Port": target_cfg.get("port", 5432),
            "DatabaseName": target_cfg.get("database") or tgt_secret.get("dbname"),
            "Username": tgt_secret.get("username") or tgt_secret.get("user"),
            "Password": tgt_secret.get("password"),
        },
        run_id=run_id,
        database=database,
    )

    # Replication task
    task_id = f"sql2pg-cc-{database[:20].lower()}-{run_id}"
    console.print(f"\nCreating DMS task [cyan]{task_id}[/]…")
    task_settings = json.dumps({
        "TargetMetadata": {"TargetSchema": "public", "SupportLobs": True, "FullLobMode": False, "LobChunkSize": 64},
        "FullLoadSettings": {"TargetTablePrepMode": "DO_NOTHING", "MaxFullLoadSubTasks": 8, "TransactionConsistencyTimeout": 600},
        "Logging": {"EnableLogging": True},
    })
    table_mappings = json.dumps({
        "rules": [{"rule-type": "selection", "rule-id": "1", "rule-name": "1",
                   "object-locator": {"schema-name": "%", "table-name": "%"},
                   "rule-action": "include"}]
    })
    try:
        resp = dms.create_replication_task(
            ReplicationTaskIdentifier=task_id,
            SourceEndpointArn=src_arn,
            TargetEndpointArn=tgt_arn,
            ReplicationInstanceArn=ri_arn,
            MigrationType="full-load",
            TableMappings=table_mappings,
            ReplicationTaskSettings=task_settings,
            Tags=_make_tags(database, run_id),
        )
        task_arn = resp["ReplicationTask"]["ReplicationTaskArn"]
    except dms.exceptions.ResourceAlreadyExistsFault:
        resp = dms.describe_replication_tasks(
            Filters=[{"Name": "replication-task-id", "Values": [task_id]}]
        )
        task_arn = resp["ReplicationTasks"][0]["ReplicationTaskArn"]

    # Start task
    dms.start_replication_task(
        ReplicationTaskArn=task_arn,
        StartReplicationTaskType="start-replication",
    )
    console.print(f"  [green]✓[/] Task started: {task_arn}")

    # Poll
    console.print("\nPolling task status every 30s…")
    with Progress(SpinnerColumn(), TextColumn("{task.description}"), TimeElapsedColumn()) as progress:
        poll_task = progress.add_task("Running DMS full load…")
        while True:
            resp = dms.describe_replication_tasks(
                Filters=[{"Name": "replication-task-arn", "Values": [task_arn]}]
            )
            tasks = resp.get("ReplicationTasks", [])
            if not tasks:
                break
            t = tasks[0]
            status = t.get("Status", "unknown")
            stats = t.get("ReplicationTaskStats", {})
            pct = stats.get("FullLoadProgressPercent", 0)
            progress.update(poll_task, description=f"DMS: {status} ({pct}% complete)")
            if status in ("stopped", "failed", "load complete"):
                break
            time.sleep(30)

    resp = dms.describe_replication_tasks(
        Filters=[{"Name": "replication-task-arn", "Values": [task_arn]}]
    )
    final = resp["ReplicationTasks"][0]
    return {
        "method": "dms",
        "task_arn": task_arn,
        "status": final.get("Status"),
        "stats": final.get("ReplicationTaskStats", {}),
        "run_id": run_id,
    }


def _run_pgloader_fallback(config: dict[str, Any]) -> dict[str, Any]:
    """Fallback: run pgloader if DMS is not configured."""
    console.print("[yellow]DMS not configured — attempting pgloader fallback[/]")
    source_cfg = config.get("source", {})
    target_cfg = config.get("target", {})

    src_host = source_cfg.get("host", "localhost")
    src_port = source_cfg.get("port", 1433)
    database = source_cfg.get("database_name", "mydb")
    tgt_host = target_cfg.get("host", "localhost")
    tgt_port = target_cfg.get("port", 5432)
    tgt_db = target_cfg.get("database", "mydb_pg")

    # Build a minimal pgloader command file
    cmd_file = Path(".sql2pg/state/pgloader.load")
    cmd_file.write_text(
        f"LOAD DATABASE\n"
        f"  FROM mssql://localhost:{src_port}/{database}\n"
        f"  INTO postgresql://{tgt_host}:{tgt_port}/{tgt_db}\n\n"
        f"WITH include drop, create tables, create indexes, reset sequences\n\n"
        f"SET work_mem to '128MB', maintenance_work_mem to '512 MB';\n",
        encoding="utf-8",
    )

    result = subprocess.run(
        ["pgloader", str(cmd_file)],
        capture_output=True,
        text=True,
    )
    return {
        "method": "pgloader",
        "returncode": result.returncode,
        "stdout": result.stdout[-2000:],
        "stderr": result.stderr[-2000:],
        "status": "success" if result.returncode == 0 else "failed",
    }


def run_dms(config_path: str = "migration.yaml") -> None:
    """Main entry point for data migration phase."""
    with open(config_path, encoding="utf-8") as f:
        config: dict[str, Any] = yaml.safe_load(f)

    # Check approval
    approval_file = Path(".sql2pg/state/approval.json")
    if not approval_file.exists():
        console.print("[red]Approval not found![/] Run [cyan]sql2pg-cc approve[/] first.")
        return

    console.print("[bold]Data Migration — AWS DMS Full Load[/]\n")

    source_cfg = config.get("source", {})
    has_dms_config = bool(source_cfg.get("secret_arn")) and bool(config.get("target", {}).get("secret_arn"))

    try:
        if has_dms_config:
            result = _run_dms(config)
        else:
            result = _run_pgloader_fallback(config)
    except Exception as exc:
        console.print(f"[red]Migration failed:[/] {exc}")
        result = {"status": "failed", "error": str(exc)}

    result["generated_at"] = datetime.utcnow().isoformat() + "Z"
    result["database"] = source_cfg.get("database_name", "unknown")

    state_dir = Path(".sql2pg/state")
    state_dir.mkdir(parents=True, exist_ok=True)
    out = state_dir / "data_migration_result.json"
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")

    status_color = "green" if result.get("status") not in ("failed", "load failed") else "red"
    console.print(f"\n[{status_color}]{result.get('status', 'unknown').upper()}[/]")
    console.print(f"[green]✓[/] Result written → {out}")
    console.print("\n[bold]Next:[/] run [cyan]sql2pg-cc validate[/]")
