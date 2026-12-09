"""Run all public-site ``ensure_schema`` paths against one database URL.

Startup and CLI use this so DDL can target a migrator role while stores keep
using the runtime URL. Passwords must never be logged.
"""

from __future__ import annotations

from public_site.accounts import AccountStore
from public_site.payments import PaymentStore
from public_site.report_store import ReportStore
from public_site.settings import PublicSettings
from public_site.telemetry import TelemetryStore
from public_site.vouchers import VoucherStore
from public_site.worker_capacity import WorkerCapacityStore


def ensure_public_schemas(
    database_url: str,
    settings: PublicSettings,
    *,
    review_codes: bool | None = None,
) -> None:
    """Create or migrate application tables using ``database_url``.

    ``review_codes`` defaults to ``settings.review_codes_enabled``. Recording
    migrations require payments tables first (foreign keys).
    """
    if not database_url:
        return
    AccountStore(database_url).ensure_schema()
    TelemetryStore(database_url).ensure_schema()
    payments = PaymentStore(database_url)
    payments.ensure_schema()
    VoucherStore(database_url, settings.voucher_hmac_secret).ensure_schema()
    WorkerCapacityStore(database_url).ensure_schema()
    ReportStore(database_url).ensure_schema()
    if review_codes is None:
        review_codes = settings.review_codes_enabled
    if review_codes:
        from public_site.recording_store import RecordingStore

        RecordingStore(payments, settings.upload_url_seconds).ensure_schema(
            settings.retention_days, settings.account_retention_days
        )
