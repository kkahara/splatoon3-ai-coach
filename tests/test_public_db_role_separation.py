"""Disposable-Postgres proof for migrator vs runtime DB roles (Order 2)."""

from __future__ import annotations

import os
import secrets
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

import psycopg
import pytest
from psycopg import sql
from public_site.accounts import AccountStore
from public_site.db_roles import (
    assert_runtime_cannot_escalate,
    create_login_role,
    fetch_role_flags,
    grant_runtime_dml,
    grant_schema_migrate,
    grant_schema_usage,
    reassign_app_ownership,
)
from public_site.payments import PaymentStore
from public_site.schema_bootstrap import ensure_public_schemas
from public_site.settings import PublicSettings
from public_site.worker_capacity import WorkerCapacityStore


def _admin_url() -> str | None:
    url = os.environ.get("PUBLIC_DATABASE_URL", "").strip()
    if not url or "coach_test" not in url:
        return None
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, "/postgres", parts.query, ""))


def _url_with(user: str, password: str, dbname: str, template: str) -> str:
    parts = urlsplit(template)
    host = parts.hostname or "127.0.0.1"
    port = parts.port or 5432
    auth = f"{quote(user, safe='')}:{quote(password, safe='')}"
    return urlunsplit(
        (parts.scheme or "postgresql", f"{auth}@{host}:{port}", f"/{dbname}", "", "")
    )


@pytest.fixture
def role_sep_db():
    """Unique database plus migrator/runtime roles; passwords stay in-process only."""
    admin_url = _admin_url()
    if admin_url is None:
        pytest.skip("An isolated coach_test database URL is required")
    suffix = uuid.uuid4().hex[:12]
    dbname = f"coach_test_roles_{suffix}"
    migrator = f"coach_mig_{suffix}"
    runtime = f"coach_app_{suffix}"
    mig_password = secrets.token_urlsafe(24)
    app_password = secrets.token_urlsafe(24)
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname)))
    db_admin = _url_with(
        urlsplit(admin_url).username or "postgres",
        urlsplit(admin_url).password or "",
        dbname,
        admin_url,
    )
    # Prefer peer/password already in admin_url netloc
    parts = urlsplit(admin_url)
    if parts.username:
        db_admin = urlunsplit(
            (parts.scheme, parts.netloc, f"/{dbname}", parts.query, "")
        )
    try:
        with psycopg.connect(db_admin, autocommit=True) as conn:
            create_login_role(conn, migrator, mig_password)
            create_login_role(conn, runtime, app_password)
            conn.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO {}, {}").format(
                    sql.Identifier(dbname),
                    sql.Identifier(migrator),
                    sql.Identifier(runtime),
                )
            )
            grant_schema_migrate(conn, migrator)
            grant_schema_usage(conn, runtime)
            # New roles should not inherit PUBLIC create if we harden:
            conn.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
            grant_schema_migrate(conn, migrator)
        migrate_url = _url_with(migrator, mig_password, dbname, admin_url)
        runtime_url = _url_with(runtime, app_password, dbname, admin_url)
        yield {
            "db_admin": db_admin,
            "admin_url": admin_url,
            "dbname": dbname,
            "migrator": migrator,
            "runtime": runtime,
            "migrate_url": migrate_url,
            "runtime_url": runtime_url,
        }
    finally:
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(
                """
                SELECT pg_terminate_backend(pid)
                FROM pg_stat_activity
                WHERE datname = %s AND pid <> pg_backend_pid()
                """,
                (dbname,),
            )
            admin.execute(
                sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(dbname))
            )
            admin.execute(
                sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(migrator))
            )
            admin.execute(
                sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(runtime))
            )


def test_runtime_role_cannot_escalate_after_migrator_schema(
    role_sep_db, tmp_path: Path
) -> None:
    ctx = role_sep_db
    settings = PublicSettings(
        root=tmp_path / "public",
        config_path=tmp_path / "missing.yaml",
        static_dir=tmp_path / "no-dist",
        database_url=ctx["runtime_url"],
        migrate_database_url=ctx["migrate_url"],
        voucher_hmac_secret="test-voucher-hmac-not-for-prod",
        review_codes_enabled=True,
        retention_days=30,
        account_retention_days=365,
        upload_url_seconds=900,
        dev_mode=True,
    )
    (tmp_path / "public").mkdir(parents=True)

    ensure_public_schemas(ctx["migrate_url"], settings)
    with psycopg.connect(ctx["db_admin"], autocommit=True) as admin:
        reassign_app_ownership(admin, ctx["migrator"])
        grant_runtime_dml(admin, ctx["migrator"], ctx["runtime"])
        mig_flags = fetch_role_flags(admin, ctx["migrator"])
        app_flags = fetch_role_flags(admin, ctx["runtime"])
    assert mig_flags is not None and not mig_flags.rolsuper
    assert app_flags is not None and not app_flags.rolsuper
    assert not app_flags.rolcreaterole and not app_flags.rolcreatedb

    # Runtime CRUD: accounts + payments + capacity.
    now = datetime.now(timezone.utc)
    accounts = AccountStore(ctx["runtime_url"])
    token = accounts.register(
        name="Role Sep",
        email=f"rolesep-{uuid.uuid4().hex[:8]}@example.com",
        password="CorrectHorseBattery1!",
        now=now,
    )
    assert token
    payments = PaymentStore(ctx["runtime_url"])
    payments.set_price(500)
    WorkerCapacityStore(ctx["runtime_url"]).set_capacity("default", 1)

    # Runtime must not DDL / escalate.
    unexpected = assert_runtime_cannot_escalate(ctx["runtime_url"])
    assert unexpected == []

    with pytest.raises(psycopg.Error):
        AccountStore(ctx["runtime_url"]).ensure_schema()
