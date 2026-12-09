"""The `s3-coach public-site` command."""

from __future__ import annotations

import webbrowser
from datetime import UTC, datetime
from pathlib import Path

import typer
from loguru import logger

from splatoon3_ai_coach.cli.repo_tools import require_repo_tools

public_admin_app = typer.Typer(no_args_is_help=True, help="Manage public-site admins.")
voucher_app = typer.Typer(
    no_args_is_help=True, help="Issue, inspect, list and revoke vouchers."
)
public_admin_app.add_typer(voucher_app, name="voucher")
_LIST_HEADER = (
    "CREATED", "CAMPAIGN", "SOURCE", "SERVICE", "SCOPE", "STATE", "USED", "LIMIT",
    "EXPIRES", "ID",
)


def public_site(
    port: int = typer.Option(8770, "--port", help="Port. Host defaults to 127.0.0.1."),
    no_open: bool = typer.Option(False, "--no-open", help="Do not open a browser."),
) -> None:
    """Start the public coaching site. This is not the local analysis platform."""
    try:
        import uvicorn
    except ImportError as exc:
        raise typer.BadParameter(
            "public-site requires the web extra: pip install -e '.[web]'"
        ) from exc

    require_repo_tools("public-site")
    from public_site.app import create_app
    from public_site.settings import PublicSettings
    from public_site.turnstile import build_verifier

    settings = PublicSettings.from_env()
    if not settings.turnstile_secret and not settings.dev_mode:
        raise typer.BadParameter("PUBLIC_TURNSTILE_SECRET is required")
    readiness_problem = settings.readiness_problem()
    if readiness_problem is not None:
        raise typer.BadParameter(readiness_problem)
    try:
        build_verifier(settings)
    except RuntimeError as exc:
        raise typer.BadParameter(str(exc)) from exc
    if not (settings.static_dir / "index.html").is_file():
        logger.warning("React build is missing at {}", settings.static_dir)
    app = create_app(settings, start_worker=True)
    url = f"http://{settings.host}:{port}/"
    if not no_open:
        webbrowser.open(url)
    uvicorn.run(app, host=settings.host, port=port, access_log=False)


def _set_admin_role(email: str, role: str) -> None:
    """Set one role and write its CLI audit record."""
    require_repo_tools("public-admin")
    from public_site.accounts import AccountStore
    from public_site.settings import PublicSettings
    from public_site.telemetry import TelemetryStore

    settings = PublicSettings.from_env()
    if not settings.database_url:
        raise typer.BadParameter("PUBLIC_DATABASE_URL is required")
    from public_site.schema_bootstrap import ensure_public_schemas

    ensure_public_schemas(settings.schema_database_url, settings, review_codes=False)
    accounts = AccountStore(settings.database_url)
    telemetry = TelemetryStore(settings.database_url)
    try:
        user_id, before, after = accounts.set_role(email, role)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    telemetry.audit_role(
        target_id=user_id,
        before=before,  # type: ignore[arg-type]
        after=after,  # type: ignore[arg-type]
    )
    typer.echo(f"{user_id}: {before} -> {after}")


@public_admin_app.command("grant")
def grant_admin(email: str) -> None:
    """Grant the administrator role to a verified account."""
    _set_admin_role(email, "admin")


@public_admin_app.command("revoke")
def revoke_admin(email: str) -> None:
    """Return an administrator to the normal user role."""
    _set_admin_role(email, "user")


@public_admin_app.command("backfill")
def backfill_telemetry() -> None:
    """Rewrite safe telemetry snapshots from retained analysis directories."""
    require_repo_tools("public-admin")
    from public_site.accounts import AccountStore
    from public_site.backfill import backfill_store
    from public_site.settings import PublicSettings
    from public_site.store import PublicStore
    from public_site.telemetry import TelemetryStore

    settings = PublicSettings.from_env()
    if not settings.database_url:
        raise typer.BadParameter("PUBLIC_DATABASE_URL is required")
    from public_site.schema_bootstrap import ensure_public_schemas

    ensure_public_schemas(settings.schema_database_url, settings, review_codes=False)
    telemetry = TelemetryStore(settings.database_url)
    counts = backfill_store(PublicStore(settings.root), telemetry)
    typer.echo(
        "updated={updated} skipped_expired={skipped_expired} "
        "skipped_missing={skipped_missing}".format(**counts)
    )


@public_admin_app.command("legacy-share-tokens")
def legacy_share_tokens(
    root: Path = typer.Option(
        ...,
        "--root",
        help="Public store root containing by_token/ and submissions/.",
        exists=True,
        file_okay=False,
        dir_okay=True,
        resolve_path=True,
    ),
    apply: bool = typer.Option(
        False,
        "--apply",
        help="Perform migration. Default is dry-run inventory only.",
    ),
    json_out: bool = typer.Option(
        False,
        "--json",
        help="Print the redacted report as JSON (no token hashes).",
    ),
) -> None:
    """Classify or migrate pre-S8 share aliases from by_token to by_share_token.

    Primary access_token_hash pointers are never modified. Ambiguous and
    conflicting pointers are skipped. Reports use opaque refs only.
    """
    require_repo_tools("public-admin")
    from public_site.legacy_share_migration import migrate

    report = migrate(root, apply=apply)
    if json_out:
        import json

        typer.echo(json.dumps(report.to_public_dict(), indent=2, sort_keys=True))
        return
    mode = "apply" if apply else "dry-run"
    typer.echo(f"mode={mode} root={root}")
    typer.echo(
        "primary={primary} legacy_share={legacy_share} "
        "already_migrated={already_migrated} ambiguous={ambiguous} "
        "missing_submission={missing_submission} "
        "duplicate_conflict={duplicate_conflict} invalid={invalid}".format(
            primary=report.primary,
            legacy_share=report.legacy_share,
            already_migrated=report.already_migrated,
            ambiguous=report.ambiguous,
            missing_submission=report.missing_submission,
            duplicate_conflict=report.duplicate_conflict,
            invalid=report.invalid,
        )
    )
    if apply:
        typer.echo(
            f"migrated={report.migrated} repaired={report.repaired} "
            f"skipped={report.skipped}"
        )


@voucher_app.command("issue")
def issue_voucher(
    source: str = typer.Option(..., "--source", help="skilltown or youtube."),
    campaign: str = typer.Option(..., "--campaign", help="Reporting id, not the code."),
    expires_at: str = typer.Option(..., "--expires-at", help="Timezone-aware expiry."),
    service: str = typer.Option("match_analysis", "--service"),
    max_redemptions: int | None = typer.Option(None, "--max-redemptions"),
    code: str | None = typer.Option(None, "--code", help="Public YouTube code."),
    benefit: str | None = typer.Option(None, "--benefit"),
    starts_at: str | None = typer.Option(None, "--starts-at"),
    note: str | None = typer.Option(None, "--note"),
    scope: str = typer.Option(
        "video_upload",
        "--scope",
        help="Submission path: video_upload (default), review_code, or both.",
    ),
) -> None:
    """Create one voucher and print its plaintext code once."""
    require_repo_tools("public-admin")
    from public_site.errors import RequestRejected
    from public_site.vouchers import VoucherIssue, default_benefit

    store = _vouchers()
    try:
        chosen = benefit or default_benefit(source)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    limit = 1 if max_redemptions is None and source == "skilltown" else max_redemptions
    if limit is None:
        raise typer.BadParameter("YouTube vouchers need --max-redemptions")
    spec = VoucherIssue(
        source=source,
        campaign=campaign,
        eligible_service_id=service,
        benefit_type=chosen,
        max_redemptions=limit,
        expires_at=_aware(expires_at, "expiration"),
        code=code,
        starts_at=None if starts_at is None else _aware(starts_at, "start"),
        note=note,
        redemption_scope=scope,
    )
    try:
        issued = store.issue(spec, datetime.now(UTC))
    except (ValueError, RequestRejected) as exc:
        detail = exc.detail if isinstance(exc, RequestRejected) else str(exc)
        raise typer.BadParameter(detail) from exc
    typer.echo(f"voucher_id={issued.voucher_id}")
    typer.echo(f"source={spec.source} campaign={spec.campaign}")
    typer.echo(f"service={spec.eligible_service_id} benefit={spec.benefit_type}")
    typer.echo(f"scope={spec.redemption_scope}")
    typer.echo(f"max_redemptions={spec.max_redemptions}")
    typer.echo(f"expires_at={spec.expires_at.isoformat()}")
    typer.echo("The next line is the only copy of this code. It is not stored.")
    typer.echo(f"code={issued.code}")


@voucher_app.command("revoke")
def revoke_voucher(voucher_id: str = typer.Argument(...)) -> None:
    """Revoke one voucher by id. Queued jobs are left as they are."""
    if not _vouchers().revoke(voucher_id):
        raise typer.BadParameter("voucher was not active")
    typer.echo(f"revoked {voucher_id}")


@voucher_app.command("status")
def voucher_status(
    code: str | None = typer.Argument(
        None,
        help="Plaintext code. It may land in shell history; omit it to be prompted.",
    ),
    voucher_id: str | None = typer.Option(
        None, "--id", help="Look up by voucher id. Needs no HMAC secret."
    ),
) -> None:
    """Show one voucher's state and redemption times. Read-only.

    With no CODE and no --id, the code is read from a hidden prompt.
    """
    if code is not None and voucher_id is not None:
        raise typer.BadParameter("give a code or --id, not both")
    if voucher_id is not None:
        store = _vouchers(need_secret=False, ensure=False)
        found = _read(lambda: store.status(voucher_id)) if _is_uuid(voucher_id) else None
    else:
        store = _vouchers(ensure=False)
        if code is None:
            code = typer.prompt("Voucher code", hide_input=True)
        found = _read(lambda: store.status_for_code(code))
    if found is None:
        raise typer.BadParameter("voucher was not found")
    _echo_status(found)


@voucher_app.command("list")
def list_vouchers() -> None:
    """List every voucher, newest first. Codes are never shown. Read-only."""
    store = _vouchers(need_secret=False, ensure=False)
    from public_site.vouchers import voucher_state

    found = _read(store.overview)
    if not found:
        typer.echo("no vouchers")
        return
    now = datetime.now(UTC)
    rows = [_LIST_HEADER] + [
        (
            _minute(item.created_at),
            item.campaign,
            item.source,
            item.eligible_service_id,
            item.redemption_scope,
            voucher_state(item, now),
            str(item.redemption_count),
            str(item.max_redemptions),
            _minute(item.expires_at),
            item.voucher_id,
        )
        for item in found
    ]
    widths = [max(len(row[index]) for row in rows) for index in range(len(_LIST_HEADER))]
    for row in rows:
        cells = (cell.ljust(width) for cell, width in zip(row, widths, strict=True))
        typer.echo("  ".join(cells).rstrip())


def _echo_status(found) -> None:
    """Print one voucher. No code, hash, submission id, or customer data."""
    from public_site.vouchers import voucher_state

    state = voucher_state(found, datetime.now(UTC))
    typer.echo(f"voucher_id={found.voucher_id} state={state}")
    typer.echo(f"source={found.source} campaign={found.campaign}")
    typer.echo(f"service={found.eligible_service_id} benefit={found.benefit_type}")
    typer.echo(f"scope={found.redemption_scope}")
    typer.echo(
        f"uses={found.redemption_count}/{found.max_redemptions} "
        f"expires_at={_utc(found.expires_at)}"
    )
    if found.starts_at is not None:
        typer.echo(f"starts_at={_utc(found.starts_at)}")
    if found.note:
        typer.echo(f"note={found.note}")
    for item in found.redemptions:
        typer.echo(f"redeemed_at={_utc(item.redeemed_at)}")


def _vouchers(*, need_secret: bool = True, ensure: bool = True):
    """Open the voucher store.

    Args:
        need_secret: Fail here when ``PUBLIC_VOUCHER_HMAC_SECRET`` is missing.
        ensure: Run the additive schema setup. Read-only commands pass False.
    """
    require_repo_tools("public-admin")
    from public_site.settings import PublicSettings
    from public_site.vouchers import VoucherStore

    settings = PublicSettings.from_env()
    if not settings.database_url:
        raise typer.BadParameter("PUBLIC_DATABASE_URL is required")
    if need_secret and not settings.voucher_hmac_secret:
        raise typer.BadParameter("PUBLIC_VOUCHER_HMAC_SECRET is required")
    if ensure:
        VoucherStore(
            settings.schema_database_url, settings.voucher_hmac_secret
        ).ensure_schema()
    return VoucherStore(settings.database_url, settings.voucher_hmac_secret)


def _read(load):
    """Run one read-only voucher query; a database without voucher tables is clear."""
    from psycopg.errors import UndefinedTable

    try:
        return load()
    except UndefinedTable as exc:
        raise typer.BadParameter("voucher tables do not exist in this database") from exc


def _is_uuid(value: str) -> bool:
    """True for a value Postgres can compare with a uuid column."""
    import uuid

    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def _utc(value: datetime) -> str:
    """ISO-8601 in UTC."""
    return value.astimezone(UTC).isoformat()


def _minute(value: datetime) -> str:
    """Compact UTC timestamp for the list table."""
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%MZ")


def _aware(value: str, label: str) -> datetime:
    """Parse one timezone-aware timestamp. Naive values are rejected."""
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise typer.BadParameter(f"{label} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        raise typer.BadParameter(f"{label} must include a time zone")
    return parsed
