"""
secrets — AWS Secrets Manager helpers.

Never writes credentials to disk. Uses @lru_cache so each ARN is fetched
at most once per process. Secrets are expected to be JSON with keys:
  - For PostgreSQL: host, port, dbname, username, password
  - For SQL Server: host, port, database, username, password
"""
from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

import boto3


@lru_cache(maxsize=32)
def get_secret(secret_arn: str, region: str = "us-east-1") -> dict[str, Any]:
    """Fetch a secret from AWS Secrets Manager. Returns parsed JSON dict.

    Results are cached per ARN — only one API call per process per ARN.
    Raises RuntimeError on any failure so callers can surface a clean message.
    """
    if not secret_arn:
        raise ValueError("secret_arn is empty — set it in migration.yaml")
    client = boto3.client("secretsmanager", region_name=region)
    try:
        response = client.get_secret_value(SecretId=secret_arn)
    except Exception as exc:
        raise RuntimeError(f"Failed to fetch secret {secret_arn!r}: {exc}") from exc
    raw = response.get("SecretString") or response.get("SecretBinary", b"{}").decode()
    return json.loads(raw)


def get_pg_dsn(config: dict[str, Any]) -> str:
    """Build a psycopg2 DSN string from migration.yaml target config."""
    target = config.get("target", {})
    aws_region = config.get("aws", {}).get("region", "us-east-1")
    secret = get_secret(target["secret_arn"], region=aws_region)
    host = target.get("host") or secret.get("host", "localhost")
    port = target.get("port") or secret.get("port", 5432)
    dbname = target.get("database") or secret.get("dbname", "postgres")
    user = secret.get("username") or secret.get("user", "postgres")
    password = secret.get("password", "")
    return f"host={host} port={port} dbname={dbname} user={user} password={password}"


def get_pg_connection(config: dict[str, Any]):  # type: ignore[return]
    """Return a live psycopg2 connection to the target PostgreSQL database."""
    import psycopg2  # local import — optional dependency
    dsn = get_pg_dsn(config)
    return psycopg2.connect(dsn)


def get_mssql_connection(config: dict[str, Any]):  # type: ignore[return]
    """Return a live pymssql connection to the source SQL Server database."""
    import pymssql  # local import — optional dependency
    source = config.get("source", {})
    aws_region = config.get("aws", {}).get("region", "us-east-1")
    secret = get_secret(source["secret_arn"], region=aws_region)
    host = source.get("host") or secret.get("host", "localhost")
    port = source.get("port", 1433)
    database = source.get("database_name") or secret.get("database", "master")
    user = secret.get("username") or secret.get("user", "sa")
    password = secret.get("password", "")
    return pymssql.connect(
        server=host,
        port=port,
        database=database,
        user=user,
        password=password,
        tds_version="7.4",
    )
