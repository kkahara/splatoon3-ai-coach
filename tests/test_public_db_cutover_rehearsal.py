"""Production-like disposable cutover rehearsal for DB role separation.

Sequence:
1. Bootstrap schema + seed data as a legacy superuser ``coach`` stand-in
   (objects and sequences already exist and are owned by that role).
2. Create ``coach_migrator`` / ``coach_app``, ``REASSIGN OWNED``, apply grants.
3. Dual URLs: migrator bootstrap, runtime-only app traffic.
4. Exercise CRUD, telemetry job events (sequences), and ``s3_new_public_reference``.
5. Roll ownership and grants back to the legacy credential; confirm data and
   that runtime no longer has table access (no half-applied grant state).
"""

from __future__ import annotations

import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

import psycopg
import pytest
from psycopg import sql
from public_site.accounts import AccountStore
from public_site.db_roles import (
    app_sequence_owners,
    app_table_owners,
    assert_runtime_cannot_escalate,
    create_login_role,
    fetch_role_flags,
    grant_runtime_dml,
    grant_schema_migrate,
    grant_schema_usage,
    reassign_owned_by,
    revoke_runtime_dml,
    runtime_has_sequence_usage,
)
from public_site.payments import PaymentStore
from public_site.schema_bootstrap import ensure_public_schemas
from public_site.settings import PublicSettings
from public_site.telemetry import TelemetryStore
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


def _db_admin_url(admin_url: str, dbname: str) -> str:
    parts = urlsplit(admin_url)
    return urlunsplit((parts.scheme, parts.netloc, f"/{dbname}", parts.query, ""))


def _settings(tmp_path: Path, database_url: str, migrate_url: str = "") -> PublicSettings:
    root = tmp_path / "public"
    root.mkdir(parents=True, exist_ok=True)
    return PublicSettings(
        root=root,
        config_path=tmp_path / "missing.yaml",
        static_dir=tmp_path / "no-dist",
        database_url=database_url,
        migrate_database_url=migrate_url,
        voucher_hmac_secret="rehearsal-voucher-hmac-not-for-prod",
        review_codes_enabled=True,
        retention_days=30,
        account_retention_days=365,
        upload_url_seconds=900,
        dev_mode=True,
    )


@pytest.fixture
def cutover_db():
    """Disposable DB with legacy superuser + migrator/runtime roles."""
    admin_url = _admin_url()
    if admin_url is None:
        pytest.skip("An isolated coach_test database URL is required")
    suffix = uuid.uuid4().hex[:12]
    dbname = f"coach_test_cutover_{suffix}"
    legacy = f"coach_legacy_{suffix}"
    migrator = f"coach_migrator_{suffix}"
    runtime = f"coach_app_{suffix}"
    legacy_password = secrets.token_urlsafe(24)
    mig_password = secrets.token_urlsafe(24)
    app_password = secrets.token_urlsafe(24)

    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname)))

    db_admin = _db_admin_url(admin_url, dbname)
    try:
        with psycopg.connect(db_admin, autocommit=True) as conn:
            create_login_role(
                conn, legacy, legacy_password, allow_superuser=True
            )
            create_login_role(conn, migrator, mig_password)
            create_login_role(conn, runtime, app_password)
            conn.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO {}, {}, {}").format(
                    sql.Identifier(dbname),
                    sql.Identifier(legacy),
                    sql.Identifier(migrator),
                    sql.Identifier(runtime),
                )
            )
            conn.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
            # Legacy stand-in behaves like today's production coach for DDL.
            conn.execute(
                sql.SQL("GRANT ALL ON SCHEMA public TO {}").format(
                    sql.Identifier(legacy)
                )
            )
            grant_schema_migrate(conn, migrator)
            grant_schema_usage(conn, runtime)

        yield {
            "admin_url": admin_url,
            "db_admin": db_admin,
            "dbname": dbname,
            "legacy": legacy,
            "migrator": migrator,
            "runtime": runtime,
            "legacy_url": _url_with(legacy, legacy_password, dbname, admin_url),
            "migrate_url": _url_with(migrator, mig_password, dbname, admin_url),
            "runtime_url": _url_with(runtime, app_password, dbname, admin_url),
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
            for role in (runtime, migrator, legacy):
                admin.execute(
                    sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role))
                )


def test_cutover_rehearsal_existing_ownership_sequences_and_rollback(
    cutover_db, tmp_path: Path
) -> None:
    ctx = cutover_db
    now = datetime.now(timezone.utc)
    seed_email = f"cutover-seed-{uuid.uuid4().hex[:8]}@example.com"
    seed_submission = f"sub-seed-{uuid.uuid4().hex}"

    # --- 1) Legacy world: schema + seed owned by coach stand-in ---
    legacy_settings = _settings(tmp_path, ctx["legacy_url"])
    ensure_public_schemas(ctx["legacy_url"], legacy_settings)

    with psycopg.connect(ctx["db_admin"]) as probe:
        owners_before = app_table_owners(probe)
        seq_before = app_sequence_owners(probe)
    assert owners_before
    assert all(owner == ctx["legacy"] for owner in owners_before.values())
    assert seq_before, "expected identity/bigserial sequences from schema"
    assert all(owner == ctx["legacy"] for owner in seq_before.values())

    accounts = AccountStore(ctx["legacy_url"])
    seed_token = accounts.register(
        name="Cutover Seed",
        email=seed_email,
        password="CorrectHorseBattery1!",
        now=now,
    )
    assert seed_token
    payments = PaymentStore(ctx["legacy_url"])
    payments.set_price(700)
    quote = payments.quote(admin=False)
    payments.open_gate(
        seed_submission, quote, expires_at=now + timedelta(hours=2)
    )
    gate = payments.get(seed_submission)
    assert gate is not None
    assert gate.public_reference  # default used s3_new_public_reference()
    seed_reference = gate.public_reference

    telemetry = TelemetryStore(ctx["legacy_url"])
    run_id = telemetry.open_initial_run(seed_submission, user_id=None)
    assert run_id
    assert telemetry.upload_confirmed(seed_submission)
    assert telemetry.validation_started(seed_submission)
    WorkerCapacityStore(ctx["legacy_url"]).set_capacity("default", 2)

    with psycopg.connect(ctx["legacy_url"]) as conn:
        event_count_before = conn.execute(
            "SELECT count(*) FROM job_events WHERE run_id = %s", (run_id,)
        ).fetchone()[0]
        assert event_count_before >= 1

    # --- 2–3) Cutover: REASSIGN OWNED + exact grants + dual URLs ---
    with psycopg.connect(ctx["db_admin"], autocommit=True) as admin:
        reassign_owned_by(admin, ctx["legacy"], ctx["migrator"])
        grant_runtime_dml(admin, ctx["migrator"], ctx["runtime"])
        owners_after = app_table_owners(admin)
        seq_after = app_sequence_owners(admin)
        seq_usage = runtime_has_sequence_usage(admin, ctx["runtime"])
        mig = fetch_role_flags(admin, ctx["migrator"])
        app = fetch_role_flags(admin, ctx["runtime"])
        leg = fetch_role_flags(admin, ctx["legacy"])

    assert mig is not None and not mig.rolsuper
    assert app is not None and not app.rolsuper and not app.rolcreatedb
    assert leg is not None and leg.rolsuper  # still present for rollback
    assert all(owner == ctx["migrator"] for owner in owners_after.values())
    assert all(owner == ctx["migrator"] for owner in seq_after.values()), seq_after
    assert seq_usage and all(seq_usage.values()), seq_usage

    split_settings = _settings(
        tmp_path, ctx["runtime_url"], migrate_url=ctx["migrate_url"]
    )
    # 4) Schema bootstrap as migrator (idempotent on existing objects).
    ensure_public_schemas(ctx["migrate_url"], split_settings)

    # 5–6) Application uses only runtime credential.
    runtime_accounts = AccountStore(ctx["runtime_url"])
    runtime_payments = PaymentStore(ctx["runtime_url"])
    runtime_telemetry = TelemetryStore(ctx["runtime_url"])
    runtime_capacity = WorkerCapacityStore(ctx["runtime_url"])

    # Existing seed visible
    assert runtime_payments.get(seed_submission) is not None
    assert runtime_payments.get_by_reference(seed_reference) is not None

    # New CRUD + function default + sequence use under runtime
    new_email = f"cutover-runtime-{uuid.uuid4().hex[:8]}@example.com"
    new_sub = f"sub-runtime-{uuid.uuid4().hex}"
    assert runtime_accounts.register(
        name="Cutover Runtime",
        email=new_email,
        password="CorrectHorseBattery1!",
        now=now,
    )
    runtime_payments.set_price(800)
    runtime_payments.open_gate(
        new_sub,
        runtime_payments.quote(admin=False),
        expires_at=now + timedelta(hours=1),
    )
    new_gate = runtime_payments.get(new_sub)
    assert new_gate is not None and new_gate.public_reference
    new_run = runtime_telemetry.open_initial_run(new_sub, user_id=None)
    assert new_run
    assert runtime_telemetry.upload_confirmed(new_sub)
    assert runtime_telemetry.validation_started(new_sub)
    assert runtime_telemetry.queued(
        new_sub,
        video_seconds=12.0,
        size_bytes=1024,
        width=1280,
        height=720,
    )
    runtime_capacity.set_capacity("default", 3)

    assert assert_runtime_cannot_escalate(ctx["runtime_url"]) == []
    with pytest.raises(psycopg.Error):
        AccountStore(ctx["runtime_url"]).ensure_schema()

    with psycopg.connect(ctx["runtime_url"]) as conn:
        users = conn.execute(
            "SELECT count(*) FROM users WHERE email IN (%s, %s)",
            (seed_email, new_email),
        ).fetchone()[0]
        assert users == 2
        events = conn.execute("SELECT count(*) FROM job_events").fetchone()[0]
        assert events > event_count_before

    # --- 7–8) Rollback to legacy credential: ownership + grants ---
    with psycopg.connect(ctx["db_admin"], autocommit=True) as admin:
        revoke_runtime_dml(admin, ctx["migrator"], ctx["runtime"])
        reassign_owned_by(admin, ctx["migrator"], ctx["legacy"])
        owners_rolled = app_table_owners(admin)
        seq_rolled = app_sequence_owners(admin)
        seq_usage_rolled = runtime_has_sequence_usage(admin, ctx["runtime"])

    assert all(owner == ctx["legacy"] for owner in owners_rolled.values())
    assert all(owner == ctx["legacy"] for owner in seq_rolled.values())
    assert seq_usage_rolled and not any(seq_usage_rolled.values())

    # Runtime must not retain table access after grant rollback.
    with pytest.raises(psycopg.Error):
        with psycopg.connect(ctx["runtime_url"]) as conn:
            conn.execute("SELECT count(*) FROM users").fetchone()

    # Legacy credential recovers all data (seed + post-cutover rows).
    legacy_payments = PaymentStore(ctx["legacy_url"])
    assert legacy_payments.get(seed_submission) is not None
    assert legacy_payments.get_by_reference(seed_reference) is not None
    assert legacy_payments.get(new_sub) is not None
    with psycopg.connect(ctx["legacy_url"]) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM users WHERE email IN (%s, %s)",
                (seed_email, new_email),
            ).fetchone()[0]
            == 2
        )
        assert conn.execute("SELECT count(*) FROM job_events").fetchone()[0] == events
        assert (
            conn.execute(
                "SELECT max_concurrent_jobs FROM analysis_worker_capacity "
                "WHERE worker_key = %s",
                ("default",),
            ).fetchone()[0]
            == 3
        )

    # Legacy can still migrate after rollback.
    ensure_public_schemas(ctx["legacy_url"], _settings(tmp_path, ctx["legacy_url"]))
