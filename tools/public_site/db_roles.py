"""Least-privilege helpers for migrator vs runtime PostgreSQL roles.

Does not print or return role passwords. Callers pass connection URLs that
already embed credentials.
"""

from __future__ import annotations

from dataclasses import dataclass

import psycopg
from psycopg import sql

# Application relations created by ensure_schema / SQL migrations.
APP_TABLES: tuple[str, ...] = (
    "users",
    "sessions",
    "email_tokens",
    "coaching_history",
    "feedback",
    "guest_notice_browsers",
    "guest_verified_emails",
    "guest_notice_requests",
    "guest_email_challenges",
    "analysis_price",
    "submission_gates",
    "price_events",
    "account_upload_limit",
    "vouchers",
    "voucher_redemptions",
    "analysis_worker_capacity",
    "job_runs",
    "job_events",
    "llm_call_metrics",
    "admin_audit_log",
    "review_code_acquisitions",
    "review_code_acquisition_events",
    "published_reports",
    "published_assets",
)

APP_FUNCTIONS: tuple[str, ...] = ("s3_new_public_reference",)


@dataclass(frozen=True)
class RoleFlags:
    """Login role attributes relevant to privilege separation."""

    rolname: str
    rolsuper: bool
    rolcreaterole: bool
    rolcreatedb: bool
    rolcanlogin: bool


def fetch_role_flags(conn: psycopg.Connection, role: str) -> RoleFlags | None:
    """Return role flags, or ``None`` when the role is missing."""
    row = conn.execute(
        """
        SELECT rolname, rolsuper, rolcreaterole, rolcreatedb, rolcanlogin
        FROM pg_roles WHERE rolname = %s
        """,
        (role,),
    ).fetchone()
    if row is None:
        return None
    return RoleFlags(
        rolname=str(row[0]),
        rolsuper=bool(row[1]),
        rolcreaterole=bool(row[2]),
        rolcreatedb=bool(row[3]),
        rolcanlogin=bool(row[4]),
    )


def create_login_role(
    admin: psycopg.Connection,
    role: str,
    password: str,
    *,
    allow_createdb: bool = False,
    allow_superuser: bool = False,
) -> None:
    """Create or update a login role.

    Production cutover uses non-superuser migrator/runtime roles. Disposable
    rehearsals may set ``allow_superuser`` only to emulate today's ``coach``.
    ``password`` is embedded via ``Literal`` (PostgreSQL rejects bind params for
    ``PASSWORD``). Callers must not log it.
    """
    exists = admin.execute(
        "SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)
    ).fetchone()
    ident = sql.Identifier(role)
    secret = sql.Literal(password)
    super_kw = "SUPERUSER" if allow_superuser else "NOSUPERUSER"
    if exists is None:
        admin.execute(
            sql.SQL(
                "CREATE ROLE {} LOGIN {} NOCREATEROLE NOINHERIT PASSWORD {}"
            ).format(ident, sql.SQL(super_kw), secret)
        )
    else:
        admin.execute(
            sql.SQL(
                "ALTER ROLE {} WITH LOGIN {} NOCREATEROLE NOINHERIT PASSWORD {}"
            ).format(ident, sql.SQL(super_kw), secret)
        )
    if allow_createdb:
        admin.execute(sql.SQL("ALTER ROLE {} CREATEDB").format(ident))
    else:
        admin.execute(sql.SQL("ALTER ROLE {} NOCREATEDB").format(ident))


def grant_schema_migrate(admin: psycopg.Connection, migrator: str) -> None:
    """Allow ``migrator`` to create objects in ``public``."""
    admin.execute(
        sql.SQL("GRANT USAGE, CREATE ON SCHEMA public TO {}").format(
            sql.Identifier(migrator)
        )
    )


def grant_schema_usage(admin: psycopg.Connection, runtime: str) -> None:
    """Allow ``runtime`` to resolve objects in ``public`` (no CREATE)."""
    admin.execute(
        sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(runtime))
    )
    admin.execute(
        sql.SQL("REVOKE CREATE ON SCHEMA public FROM {}").format(
            sql.Identifier(runtime)
        )
    )


def reassign_owned_by(
    admin: psycopg.Connection, from_role: str, to_role: str
) -> None:
    """Transfer every object owned by ``from_role`` to ``to_role`` in this DB.

    Prefer this for production-like cutover so existing tables, sequences, and
    functions move together (not only relations created after the split).
    """
    admin.execute(
        sql.SQL("REASSIGN OWNED BY {} TO {}").format(
            sql.Identifier(from_role), sql.Identifier(to_role)
        )
    )


def reassign_app_ownership(admin: psycopg.Connection, migrator: str) -> None:
    """Make ``migrator`` owner of known app tables and functions when present.

    Prefer :func:`reassign_owned_by` when cutting over a legacy role that already
    owns the full object set (including sequences).
    """
    mig = sql.Identifier(migrator)
    for table in APP_TABLES:
        exists = admin.execute(
            """
            SELECT 1 FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relname = %s AND c.relkind IN ('r', 'p')
            """,
            (table,),
        ).fetchone()
        if exists is None:
            continue
        admin.execute(
            sql.SQL("ALTER TABLE {} OWNER TO {}").format(sql.Identifier(table), mig)
        )
    for fn in APP_FUNCTIONS:
        rows = admin.execute(
            """
            SELECT p.oid::regprocedure::text
            FROM pg_proc p
            JOIN pg_namespace n ON n.oid = p.pronamespace
            WHERE n.nspname = 'public' AND p.proname = %s
            """,
            (fn,),
        ).fetchall()
        for (regprocedure,) in rows:
            admin.execute(
                sql.SQL("ALTER FUNCTION {} OWNER TO {}").format(
                    sql.SQL(str(regprocedure)), mig
                )
            )


def grant_runtime_dml(admin: psycopg.Connection, migrator: str, runtime: str) -> None:
    """Grant table/sequence/function DML to ``runtime`` for migrator-owned objects."""
    run = sql.Identifier(runtime)
    mig = sql.Identifier(migrator)
    for table in APP_TABLES:
        exists = admin.execute(
            """
            SELECT 1 FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relname = %s AND c.relkind IN ('r', 'p')
            """,
            (table,),
        ).fetchone()
        if exists is None:
            continue
        admin.execute(
            sql.SQL(
                "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {} TO {}"
            ).format(sql.Identifier(table), run)
        )
    admin.execute(
        sql.SQL("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}").format(
            run
        )
    )
    for fn in APP_FUNCTIONS:
        rows = admin.execute(
            """
            SELECT p.oid::regprocedure::text
            FROM pg_proc p
            JOIN pg_namespace n ON n.oid = p.pronamespace
            WHERE n.nspname = 'public' AND p.proname = %s
            """,
            (fn,),
        ).fetchall()
        for (regprocedure,) in rows:
            admin.execute(
                sql.SQL("GRANT EXECUTE ON FUNCTION {} TO {}").format(
                    sql.SQL(str(regprocedure)), run
                )
            )
    admin.execute(
        sql.SQL(
            "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public "
            "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {}"
        ).format(mig, run)
    )
    admin.execute(
        sql.SQL(
            "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public "
            "GRANT USAGE, SELECT ON SEQUENCES TO {}"
        ).format(mig, run)
    )
    admin.execute(
        sql.SQL(
            "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public "
            "GRANT EXECUTE ON FUNCTIONS TO {}"
        ).format(mig, run)
    )


def revoke_runtime_dml(
    admin: psycopg.Connection, migrator: str, runtime: str
) -> None:
    """Remove runtime grants and migrator→runtime default privileges (rollback)."""
    run = sql.Identifier(runtime)
    mig = sql.Identifier(migrator)
    admin.execute(
        sql.SQL(
            "REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM {}"
        ).format(run)
    )
    admin.execute(
        sql.SQL(
            "REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM {}"
        ).format(run)
    )
    admin.execute(
        sql.SQL(
            "REVOKE ALL PRIVILEGES ON ALL FUNCTIONS IN SCHEMA public FROM {}"
        ).format(run)
    )
    admin.execute(
        sql.SQL("REVOKE CREATE ON SCHEMA public FROM {}").format(run)
    )
    admin.execute(
        sql.SQL(
            "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public "
            "REVOKE ALL ON TABLES FROM {}"
        ).format(mig, run)
    )
    admin.execute(
        sql.SQL(
            "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public "
            "REVOKE ALL ON SEQUENCES FROM {}"
        ).format(mig, run)
    )
    admin.execute(
        sql.SQL(
            "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public "
            "REVOKE ALL ON FUNCTIONS FROM {}"
        ).format(mig, run)
    )


def app_table_owners(conn: psycopg.Connection) -> dict[str, str]:
    """Map present app table names to their owner role."""
    rows = conn.execute(
        """
        SELECT c.relname, pg_get_userbyid(c.relowner)
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public'
          AND c.relkind IN ('r', 'p')
          AND c.relname = ANY(%s)
        ORDER BY 1
        """,
        (list(APP_TABLES),),
    ).fetchall()
    return {str(name): str(owner) for name, owner in rows}


def app_sequence_owners(conn: psycopg.Connection) -> dict[str, str]:
    """Map sequences in ``public`` to owner (includes identity/bigserial)."""
    rows = conn.execute(
        """
        SELECT c.relname, pg_get_userbyid(c.relowner)
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind = 'S'
        ORDER BY 1
        """
    ).fetchall()
    return {str(name): str(owner) for name, owner in rows}


def runtime_has_sequence_usage(
    conn: psycopg.Connection, runtime: str
) -> dict[str, bool]:
    """Whether ``runtime`` has USAGE on each public sequence."""
    rows = conn.execute(
        """
        SELECT c.relname,
               has_sequence_privilege(%s, c.oid, 'USAGE') AS can_use
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind = 'S'
        ORDER BY 1
        """,
        (runtime,),
    ).fetchall()
    return {str(name): bool(can_use) for name, can_use in rows}


def assert_runtime_cannot_escalate(runtime_url: str) -> list[str]:
    """Return names of privileged statements that unexpectedly succeeded.

    An empty list means CREATE ROLE / DATABASE / EXTENSION / TABLE all failed
    as required for the runtime role.
    """
    probes = (
        ("create_role", "CREATE ROLE coach_probe_escalation NOLOGIN"),
        ("create_database", "CREATE DATABASE coach_probe_escalation_db"),
        ("create_extension", "CREATE EXTENSION IF NOT EXISTS pg_trgm"),
        ("create_table", "CREATE TABLE public.coach_probe_escalation (id int)"),
    )
    unexpected: list[str] = []
    with psycopg.connect(runtime_url, autocommit=True) as conn:
        for name, statement in probes:
            try:
                conn.execute(statement)
            except psycopg.Error:
                continue
            unexpected.append(name)
            if name == "create_role":
                conn.execute("DROP ROLE IF EXISTS coach_probe_escalation")
            elif name == "create_database":
                conn.execute("DROP DATABASE IF EXISTS coach_probe_escalation_db")
            elif name == "create_table":
                conn.execute("DROP TABLE IF EXISTS public.coach_probe_escalation")
    return unexpected
