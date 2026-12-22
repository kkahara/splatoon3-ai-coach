"""Public coaching API. Submissions are not operator jobs."""

from __future__ import annotations

import ipaddress
from collections.abc import Callable
from datetime import UTC, datetime

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from loguru import logger
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from public_site.accounts import Account, AccountStore, account_email
from public_site.contact import ContactDraft, accept_contact
from public_site.errors import (
    ACCOUNTS_UNAVAILABLE,
    AUTH_RATE_LIMIT,
    BAD_LINK,
    LOGIN_REQUIRED,
    PAYMENT_UNAVAILABLE,
    WORKER_CAPACITY_UNAVAILABLE,
    RequestRejected,
)
from public_site.history import match_identity, moment_count
from public_site.limits import RateLimiter
from public_site.localize import Translator, build_translator
from public_site.match_localize import (
    MatchBatchTranslator,
    build_match_batch_translator,
)
from public_site.models import DisplayLocale, HistoryItem, PublicConfig, Submission
from public_site.notices import NoticeSender
from public_site.payments import PaymentStore
from public_site.public_reference import normalize_reference
from public_site.recording_routes import register_recording_routes
from public_site.recording_service import RecordingService
from public_site.recording_store import RecordingStore
from public_site.report_publisher import build_report_publisher, open_report_storage
from public_site.report_store import ReportStore
from public_site.request_limits import BodyTooLarge, read_limited_body
from public_site.service import (
    LocalMedia,
    MediaAssetKind,
    PresignedMedia,
    SubmissionService,
)
from public_site.settings import PublicSettings
from public_site.share_page import review_html, review_token
from public_site.storage import LocalStorage, ObjectExists, R2Storage
from public_site.store import PublicStore
from public_site.stripe_checkout import (
    CheckoutGateway,
    CheckoutSignatureError,
    StripeCheckout,
)
from public_site.telemetry import TelemetryStore
from public_site.tokens import hash_ip, hash_token
from public_site.turnstile import build_verifier
from public_site.vouchers import VoucherStore, preview_payload
from public_site.worker import Command, PublicWorker, subprocess_run
from public_site.worker_capacity import MAX_CAPACITY, MIN_CAPACITY, WorkerCapacityStore

SESSION_COOKIE = "s3_session"
NOTICE_COOKIE = "notice_browser"
_SESSION_MAX_AGE = 30 * 24 * 60 * 60
_NOTICE_MAX_AGE = 365 * 24 * 60 * 60


class CreateBody(BaseModel):
    """Fields the submit page may send. Review Code is not one of them."""

    model_config = ConfigDict(extra="ignore")

    turnstile_token: str = Field(min_length=1)
    filename: str = Field(min_length=1, max_length=200)
    size_bytes: int = Field(ge=1)
    content_type: str
    email: str | None = None
    notify: bool = False
    display_name: str | None = None
    voucher_code: str | None = None


class VoucherBody(BaseModel):
    """A voucher code. It is not accepted in a query string.

    There is no scope field: this route always checks the video-upload path.
    """

    model_config = ConfigDict(extra="ignore")

    code: str = ""


class RegisterBody(BaseModel):
    """Name, email, and password for a new account."""

    model_config = ConfigDict(extra="ignore")

    name: str = ""
    email: str = ""
    password: str = ""


class LoginBody(BaseModel):
    """Email and password for an existing account."""

    model_config = ConfigDict(extra="ignore")

    email: str = ""
    password: str = ""


class ForgotBody(BaseModel):
    """Address that may receive a reset link."""

    model_config = ConfigDict(extra="ignore")

    email: str = ""


class FeedbackBody(BaseModel):
    """A note about one finished review."""

    model_config = ConfigDict(extra="ignore")

    body: str = ""


class PriceBody(BaseModel):
    """A new per-analysis price in US cents."""

    model_config = ConfigDict(extra="ignore")

    price_cents: int = Field(ge=0, le=100_000)


class UploadLimitBody(BaseModel):
    """Per-hour submission limits. Only the fields sent are changed.

    An omitted field is left as it is. ``null`` restores the environment
    default for the guest or network limit. The account limit cannot be null.
    """

    model_config = ConfigDict(extra="ignore")

    account_uploads_per_hour: int | None = Field(default=None, ge=1, le=100)
    guest_uploads_per_hour: int | None = Field(default=None, ge=1, le=100)
    network_uploads_per_hour: int | None = Field(default=None, ge=1, le=100)

    @field_validator(
        "account_uploads_per_hour",
        "guest_uploads_per_hour",
        "network_uploads_per_hour",
        mode="before",
    )
    @classmethod
    def require_whole_number(cls, value: object) -> object:
        """Reject decimals, booleans, and strings. Only a JSON integer or null is valid."""
        if value is not None and type(value) is not int:
            raise ValueError("uploads per hour must be a whole number")
        return value

    @model_validator(mode="after")
    def require_one_limit(self) -> UploadLimitBody:
        """At least one limit, and never a null account limit."""
        if not self.model_fields_set:
            raise ValueError("give at least one upload limit")
        if (
            "account_uploads_per_hour" in self.model_fields_set
            and self.account_uploads_per_hour is None
        ):
            raise ValueError("account uploads per hour cannot be reset")
        return self

    def changes(self) -> dict[str, int | None]:
        """Store keyword arguments for the fields that were sent."""
        names = {
            "account_uploads_per_hour": "account",
            "guest_uploads_per_hour": "guest",
            "network_uploads_per_hour": "network",
        }
        return {names[field]: getattr(self, field) for field in self.model_fields_set}


class WorkerCapacityBody(BaseModel):
    """How many analyses this worker may run at once. Per worker, not site-wide."""

    model_config = ConfigDict(extra="ignore")

    max_concurrent_jobs: int = Field(ge=MIN_CAPACITY, le=MAX_CAPACITY)

    @field_validator("max_concurrent_jobs", mode="before")
    @classmethod
    def require_whole_number(cls, value: object) -> object:
        """Reject decimals, booleans, and strings. Only a JSON integer is valid."""
        if type(value) is not int:
            raise ValueError("worker capacity must be a whole number")
        return value


class TokenBody(BaseModel):
    """A verify or reset token from an email link."""

    model_config = ConfigDict(extra="ignore")

    token: str = ""
    password: str = ""


class ContactBody(BaseModel):
    """A public contact message. Login is not required."""

    model_config = ConfigDict(extra="ignore")

    turnstile_token: str = ""
    reason: str = ""
    name: str = ""
    email: str = ""
    message: str = ""
    reference: str = ""
    leave_blank: str = ""


class NoticePreferenceBody(BaseModel):
    """Saved default for account email notices. One submission can still differ."""

    model_config = ConfigDict(extra="ignore")

    enabled: bool


def create_app(
    settings: PublicSettings | None = None,
    *,
    store: PublicStore | None = None,
    storage: LocalStorage | R2Storage | None = None,
    notices: NoticeSender | None = None,
    verifier=None,
    probe=None,
    run_command: Command | None = None,
    start_worker: bool = True,
    accounts: AccountStore | None = None,
    translator: Translator | None = None,
    batch_translator: MatchBatchTranslator | None = None,
    telemetry: TelemetryStore | None = None,
    payments: PaymentStore | None = None,
    checkout: CheckoutGateway | None = None,
    capacities: WorkerCapacityStore | None = None,
    report_storage: LocalStorage | R2Storage | None = None,
    report_store: ReportStore | None = None,
) -> FastAPI:
    """Build the public API and, when a build exists, the React app."""
    settings = settings or PublicSettings.from_env()
    report_problem = settings.report_problem()
    if report_problem is not None:
        raise ValueError(report_problem)
    store = store or PublicStore(settings.root)
    storage = storage or open_storage(settings)
    notices = notices or NoticeSender(settings)
    wiring_defaults = (
        accounts is None
        or telemetry is None
        or payments is None
        or capacities is None
        or report_store is None
    )
    if wiring_defaults and settings.schema_database_url:
        from public_site.schema_bootstrap import ensure_public_schemas

        ensure_public_schemas(settings.schema_database_url, settings)
    if accounts is None and settings.database_url:
        accounts = AccountStore(settings.database_url)
    if telemetry is None and settings.database_url:
        telemetry = TelemetryStore(settings.database_url)
    if payments is None and settings.database_url:
        payments = PaymentStore(settings.database_url)
    vouchers = None
    if payments is not None:
        vouchers = VoucherStore(payments.database_url, settings.voucher_hmac_secret)
    if capacities is None and settings.database_url:
        capacities = WorkerCapacityStore(settings.database_url)
    if report_store is None and settings.database_url:
        report_store = ReportStore(settings.database_url)
    if checkout is None and settings.stripe_secret_key:
        checkout = StripeCheckout(settings.stripe_secret_key)
    if translator is None:
        translator = build_translator(settings.config_path, settings.llm_provider)
    if batch_translator is None and settings.match_translation_batch:
        batch_translator = build_match_batch_translator(
            settings.config_path, settings.llm_provider
        )
    service = SubmissionService(
        settings,
        store,
        storage,
        notices,
        probe=probe,
        accounts=accounts,
        translator=translator,
        batch_translator=batch_translator,
        telemetry=telemetry,
        payments=payments,
        checkout=checkout,
        vouchers=vouchers,
    )
    if verifier is None:
        verifier = build_verifier(settings)
    if settings.review_codes_enabled and payments is not None and accounts is not None:
        recording_store = RecordingStore(payments, storage.url_seconds)
        # Bootstrap migrates on a separate PaymentStore. The live store must
        # observe submission_gates.source before any review-code gate is opened.
        payments.refresh_source_schema(required=True)
        service.recordings = RecordingService(service, recording_store)
        _prepare_canary(service.recordings)
    service.report_store = report_store
    if report_storage is not None:
        service.media_storage = report_storage
    elif isinstance(storage, R2Storage):
        service.media_storage = storage
    elif report_store is not None and settings.r2_ready:
        service.media_storage = open_report_storage(settings)
    else:
        service.media_storage = storage
    service.reports = build_report_publisher(
        settings, store, service, report_storage, report_store=report_store
    )
    if service.reports is not None and start_worker:
        service.reports.start()
    worker = PublicWorker(
        settings,
        store,
        service,
        run_command=run_command or subprocess_run,
        start_thread=start_worker,
        capacity=_capacity_reader(settings, capacities),
    )
    if service.recordings is not None:
        service.recordings.bind_worker(is_running=worker.is_running, wake=worker.wake)
    app = FastAPI(title="Splatoon 3 AI Coach")
    app.state.settings = settings
    app.state.store = store
    app.state.service = service
    app.state.worker = worker
    app.state.reports = service.reports
    app.state.report_store = report_store
    app.state.accounts = accounts
    app.state.telemetry = telemetry
    app.state.payments = payments
    app.state.capacities = capacities
    _routes(
        app,
        settings,
        service,
        storage,
        verifier,
        worker,
        accounts,
        notices,
        payments,
        checkout,
    )
    if service.recordings is not None:
        register_recording_routes(
            app,
            service.recordings,
            current_user=lambda request: _current_user(request, accounts),
            required_admin=lambda request: _required_admin(request, accounts),
            client_ip=lambda request: _client_ip(request, settings),
            notice_cookie=lambda response, token: _notice_cookie(
                response, token, settings
            ),
            verifier=verifier,
        )
    _worker_capacity_routes(app, settings, worker, accounts, capacities)
    from public_site.admin import register_admin_routes

    register_admin_routes(
        app,
        settings=settings,
        accounts=accounts,
        telemetry=telemetry,
        store=store,
        require_admin=_required_admin,
    )
    _mount_ui(app, settings, service)
    return app


def _prepare_canary(recordings: RecordingService) -> None:
    """Load (or, on a fresh install, create) the canary key before any review-code
    submission, so the epoch precedes them; then repair pending corrections.
    An unusable key is logged and makes every capture fail; the app still serves.
    """
    try:
        recordings.canary.ensure_key()
    except OSError as exc:
        logger.error("Review-code canary key unavailable ({})", type(exc).__name__)
        return
    recordings.repair_canaries()


def _capacity_reader(
    settings: PublicSettings, capacities: WorkerCapacityStore | None
) -> Callable[[], int] | None:
    """This worker's capacity: its saved row, else the environment value."""
    if capacities is None:
        return None
    return lambda: capacities.capacity(settings.worker_key, settings.max_concurrent_jobs)


def _worker_capacity_routes(app, settings, worker, accounts, capacities) -> None:
    """Admin control for this worker's capacity. Not part of pricing."""

    def payload() -> dict:
        return {
            "worker_key": settings.worker_key,
            "max_concurrent_jobs": worker.capacity(),
            "active_jobs": worker.active_jobs,
            "min": MIN_CAPACITY,
            "max": MAX_CAPACITY,
        }

    @app.get("/api/admin/worker-capacity")
    def get_worker_capacity(request: Request) -> dict:
        _required_admin(request, accounts)
        return payload()

    @app.put("/api/admin/worker-capacity")
    def put_worker_capacity(body: WorkerCapacityBody, request: Request) -> dict:
        _required_admin(request, accounts)
        if capacities is None:
            raise HTTPException(status_code=503, detail=WORKER_CAPACITY_UNAVAILABLE)
        capacities.set_capacity(settings.worker_key, body.max_concurrent_jobs)
        worker.wake()
        return payload()


def open_storage(settings: PublicSettings) -> LocalStorage | R2Storage:
    """Local disk, or R2 when configured. The dev upload route follows this choice.

    Raises:
        ValueError: The storage settings are unusable (see ``storage_problem``).
    """
    problem = settings.storage_problem()
    if problem is not None:
        raise ValueError(problem)
    media_ttl = settings.media_url_seconds or settings.upload_url_seconds
    if settings.storage == "r2":
        return R2Storage(
            account_id=settings.r2_account_id,
            access_key_id=settings.r2_access_key_id,
            secret_access_key=settings.r2_secret_access_key,
            bucket=settings.r2_bucket,
            url_seconds=settings.upload_url_seconds,
            media_url_seconds=media_ttl,
            cache_dir=settings.root / "cache",
        )
    return LocalStorage(
        settings.root,
        url_seconds=settings.upload_url_seconds,
        media_url_seconds=media_ttl,
    )


def _routes(
    app,
    settings,
    service,
    storage,
    verifier,
    worker,
    accounts,
    notices,
    payments,
    checkout,
) -> None:
    @app.get("/api/healthz")
    def get_healthz() -> dict:
        """Liveness always; readiness fails closed on settings invariants."""
        problem = settings.readiness_problem()
        if problem is not None:
            raise HTTPException(status_code=503, detail=problem)
        return {"status": "ok"}

    @app.get("/api/config")
    def get_config(request: Request) -> dict:
        return _public_config(request, settings, accounts, payments).model_dump()

    @app.post("/api/contact")
    def post_contact(body: ContactBody, request: Request) -> dict:
        try:
            accept_contact(
                settings,
                service.store,
                verifier,
                ContactDraft(
                    turnstile_token=body.turnstile_token,
                    reason=body.reason,
                    name=body.name,
                    email=body.email,
                    message=body.message,
                    reference=body.reference,
                    leave_blank=body.leave_blank,
                ),
                ip=_client_ip(request, settings),
                now=datetime.now(UTC),
            )
        except RequestRejected as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
        return {"ok": True}

    @app.post("/api/funnel/page-view")
    def page_view() -> dict:
        if payments is not None:
            payments.record_page_view()
        return {"recorded": payments is not None}

    @app.post("/api/submissions")
    def post_submission(body: CreateBody, request: Request) -> JSONResponse:
        user = _current_user(request, accounts)
        email = body.email
        notify = body.notify
        display_name = body.display_name
        user_id = None
        retention = None
        guest_email = None
        try:
            if user is not None:
                email = user.email
                notify = body.notify
                display_name = _chosen_name(body.display_name, user.name)
                user_id = user.id
                retention = settings.account_retention_days
            elif accounts is not None and body.notify:
                guest_email = account_email(body.email or "")
                email = None
                notify = False
            created = service.create(
                turnstile_token=body.turnstile_token,
                filename=body.filename,
                size_bytes=body.size_bytes,
                content_type=body.content_type,
                email=email,
                notify=notify,
                display_name=display_name,
                ip=_client_ip(request, settings),
                verifier=verifier,
                user_id=user_id,
                retention_days=retention,
                voucher_code=body.voucher_code,
            )
            browser_token = None
            if guest_email is not None:
                arranged = service.arrange_guest_notice(
                    created,
                    guest_email,
                    request.cookies.get(NOTICE_COOKIE, ""),
                )
                created.notice_pending = arranged.pending
                created.confirm_mail_outcome = arranged.mail_outcome
                created.confirm_mail_retry_after_seconds = arranged.retry_after_seconds
                browser_token = arranged.cookie
        except RequestRejected as exc:
            return _rejected(exc)
        response = JSONResponse(created.model_dump())
        if browser_token:
            _notice_cookie(response, browser_token, settings)
        return response

    @app.post("/api/notices/confirm")
    def post_notice_confirm(body: TokenBody) -> JSONResponse:
        result = service.confirm_guest_notice(body.token)
        if not result.get("confirmed"):
            raise HTTPException(status_code=400, detail=BAD_LINK)
        payload = {"confirmed": True}
        review_path = result.get("review_path")
        if isinstance(review_path, str) and review_path.startswith("/review/"):
            payload["review_path"] = review_path
        response = JSONResponse(payload)
        response.headers["Cache-Control"] = "private, no-store"
        return response

    _auth_routes(app, settings, service, accounts, notices)

    @app.post("/api/vouchers/validate")
    def post_voucher(body: VoucherBody, request: Request) -> dict:
        try:
            preview = service.preview_voucher(
                body.code, _client_ip(request, settings), "video_upload"
            )
        except RequestRejected as exc:
            return _rejected(exc)
        return preview_payload(preview)

    @app.post("/api/submissions/{token}/uploaded")
    def post_uploaded(token: str) -> dict:
        try:
            view = service.confirm(token)
        except RequestRejected as exc:
            return _rejected(exc)
        worker.wake()
        return view.model_dump()

    @app.post("/api/submissions/{token}/checkout")
    def post_checkout(token: str) -> dict:
        try:
            started = service.start_checkout(token)
        except RequestRejected as exc:
            return _rejected(exc)
        if started["paid"]:
            worker.wake()
        return started

    @app.post("/api/submissions/{token}/reconcile-payment")
    def post_reconcile_payment(token: str) -> dict:
        try:
            view = service.reconcile_checkout_for_token(token)
        except RequestRejected as exc:
            return _rejected(exc)
        if view.payment_state == "paid":
            worker.wake()
        return view.model_dump()

    @app.post("/api/stripe/webhook")
    async def stripe_webhook(request: Request) -> dict:
        return await _stripe_webhook(request, settings, service, worker, checkout)

    @app.get("/api/admin/price")
    def get_price(request: Request) -> dict:
        _required_admin(request, accounts)
        return _price_payload(payments, service)

    @app.put("/api/admin/price")
    def put_price(body: PriceBody, request: Request) -> dict:
        _required_admin(request, accounts)
        if payments is None:
            raise HTTPException(status_code=503, detail=PAYMENT_UNAVAILABLE)
        price = payments.set_price(body.price_cents)
        return {
            "price_cents": price.price_cents,
            "currency": price.currency,
            "pricing_version": price.pricing_version,
            **_limit_payload(service),
            "events": _event_rows(payments),
        }

    @app.get("/api/admin/reference/{reference}")
    def get_reference(reference: str, request: Request) -> dict:
        _required_admin(request, accounts)
        if payments is None:
            raise HTTPException(status_code=503, detail=PAYMENT_UNAVAILABLE)
        payload = _reference_payload(payments, service, reference[:64])
        if payload is None:
            raise HTTPException(
                status_code=404, detail="No submission has that reference."
            )
        return payload

    @app.put("/api/admin/upload-limit")
    def put_upload_limit(body: UploadLimitBody, request: Request) -> dict:
        _required_admin(request, accounts)
        if payments is None:
            raise HTTPException(status_code=503, detail=PAYMENT_UNAVAILABLE)
        payments.set_upload_limits(**body.changes())
        return _limit_payload(service)

    @app.get("/api/submissions/{token}")
    def get_submission(
        token: str, request: Request, locale: DisplayLocale = "en"
    ) -> dict:
        try:
            view = service.view(token, locale, request.cookies.get(NOTICE_COOKIE, ""))
        except RequestRejected as exc:
            return _rejected(exc)
        return view.model_dump()

    @app.post("/api/submissions/{token}/share")
    def post_guest_share(token: str) -> dict:
        """Mint a read-only share URL from the primary write token (F5)."""
        try:
            return service.mint_share_for_token(token)
        except RequestRejected as exc:
            return _rejected(exc)

    @app.post("/api/submissions/{token}/feedback")
    def post_guest_feedback(token: str, body: FeedbackBody) -> dict:
        try:
            submission = service._require(token, allow_share=False)
        except RequestRejected as exc:
            return _rejected(exc)
        return _save_feedback(accounts, submission.id, None, body.body)

    @app.get("/api/submissions/{token}/moments/{index}/frame")
    def get_moment_frame(token: str, index: int, request: Request):
        return _media_response(service, request, token=token, index=index, kind="frame")

    @app.get("/api/submissions/{token}/moments/{index}/clip")
    def get_moment_clip(token: str, index: int, request: Request):
        return _media_response(service, request, token=token, index=index, kind="clip")

    @app.get("/api/submissions/{token}/moments/{index}/thumbnail")
    def get_moment_thumbnail(token: str, index: int, request: Request):
        return _media_response(
            service, request, token=token, index=index, kind="thumbnail"
        )

    _register_dev_upload(app, storage)


def _public_config(request: Request, settings, accounts, payments) -> PublicConfig:
    """Submit-page config. Administrators are not asked to pay."""
    user = _current_user(request, accounts)
    admin = user is not None and user.role == "admin"
    price = payments.current_price() if payments is not None else None
    required = (
        payments is not None and not admin and (price is None or price.price_cents > 0)
    )
    return PublicConfig(
        review_codes_enabled=settings.review_codes_enabled
        and accounts is not None
        and payments is not None,
        turnstile_site_key=settings.turnstile_site_key,
        dev_mode=settings.dev_mode,
        max_video_bytes=None if admin else settings.max_video_bytes,
        max_duration_seconds=int(settings.max_duration_seconds),
        retention_days=(
            settings.retention_days if user is None else settings.account_retention_days
        ),
        feedback=accounts is not None,
        price_cents=None if price is None else price.price_cents,
        currency=None if price is None else price.currency,
        pricing_version=None if price is None else price.pricing_version,
        payment_required=required,
    )


def _price_payload(payments: PaymentStore | None, service: SubmissionService) -> dict:
    if payments is None:
        raise HTTPException(status_code=503, detail=PAYMENT_UNAVAILABLE)
    price = payments.current_price()
    return {
        "price_cents": None if price is None else price.price_cents,
        "currency": None if price is None else price.currency,
        "pricing_version": None if price is None else price.pricing_version,
        **_limit_payload(service),
        "events": _event_rows(payments),
    }


def _reference_payload(
    payments: PaymentStore, service: SubmissionService, text: str
) -> dict | None:
    """Which submission a support reference names, for operators only.

    The reference identifies a submission; it grants no customer access.
    """
    reference = normalize_reference(text)
    gate = None if reference is None else payments.get_by_reference(reference)
    if gate is None:
        return None
    submission = service.store.get(gate.submission_id)
    acquisition = (
        service.recordings.database.get(gate.submission_id)
        if service.recordings is not None and gate.source == "nintendo_review_code"
        else None
    )
    return {
        "public_reference": gate.public_reference,
        "submission_id": gate.submission_id,
        "source": gate.source,
        "created_at": None if submission is None else submission.created_at,
        "status": None if submission is None else submission.status,
        "payment_state": gate.payment_state,
        "voucher_state": gate.voucher_state,
        "acquisition_state": None if acquisition is None else acquisition["state"],
    }


def _limit_payload(service: SubmissionService) -> dict:
    """Each enforced limit and whether it is a saved setting or the environment default."""
    limits = service.effective_upload_limits()
    payload: dict = {}
    for name, value, saved in (
        ("account", limits.account, limits.account_saved),
        ("guest", limits.guest, limits.guest_saved),
        ("network", limits.network, limits.network_saved),
    ):
        payload[f"{name}_uploads_per_hour"] = value
        payload[f"{name}_uploads_per_hour_source"] = "saved" if saved else "environment"
    return payload


def _event_rows(payments: PaymentStore) -> list[dict]:
    return [
        {
            "pricing_version": row.pricing_version,
            "price_cents": row.price_cents,
            "kind": row.kind,
            "count": row.count,
        }
        for row in payments.event_counts()
    ]


async def _stripe_webhook(request: Request, settings, service, worker, checkout) -> dict:
    if checkout is None or not settings.stripe_webhook_secret:
        raise HTTPException(status_code=503, detail=PAYMENT_UNAVAILABLE)
    try:
        payload = await read_limited_body(
            request, settings.stripe_webhook_max_bytes
        )
    except BodyTooLarge as exc:
        raise HTTPException(status_code=413, detail="payload too large") from exc
    signature = request.headers.get("stripe-signature", "")
    try:
        event = checkout.construct_event(
            payload, signature, settings.stripe_webhook_secret
        )
    except CheckoutSignatureError as exc:
        raise HTTPException(status_code=400, detail="invalid signature") from exc
    result = service.apply_webhook(event)
    if result in {"amount", "association"}:
        raise HTTPException(status_code=400, detail=result)
    if result == "paid":
        worker.wake()
    return {"received": True, "result": result}


def _register_dev_upload(app: FastAPI, storage) -> None:
    """Local PUT/GET grant routes. Not registered when storage is R2."""
    if not storage.allows_dev_upload:
        return

    @app.put("/api/dev-upload/{grant_id}")
    async def put_dev_upload(grant_id: str, request: Request) -> dict:
        # Bound the body to the grant's declared size (set at create). That keeps
        # reads finite for S10 without applying the non-admin settings cap to
        # admin grants that already skipped the size check. Production R2 does
        # not register this route (allows_dev_upload=False).
        grant = storage.upload_grant(grant_id)
        if grant is None:
            raise HTTPException(status_code=404, detail="not found")
        try:
            limit = int(grant["size_bytes"])
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=404, detail="not found") from exc
        if limit <= 0:
            raise HTTPException(
                status_code=413, detail="That video is too large."
            )
        try:
            body = await read_limited_body(request, limit)
        except BodyTooLarge as exc:
            raise HTTPException(
                status_code=413, detail="That video is too large."
            ) from exc
        try:
            storage.write_grant(grant_id, body)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="not found") from exc
        except ObjectExists as exc:
            raise HTTPException(
                status_code=412, detail="An object already exists."
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=413, detail="That video is too large."
            ) from exc
        return {"stored": True}

    @app.get("/api/dev-media/{grant_id}")
    def get_dev_media(grant_id: str, request: Request):
        """Serve a local media grant with HTTP Range support for seeking."""
        grant = storage.media_grant(grant_id)
        if grant is None:
            raise HTTPException(status_code=404, detail="not found")
        key = str(grant["object_key"])
        if storage.head(key) is None:
            raise HTTPException(status_code=404, detail="not found")
        try:
            path, _temporary = storage.local_file(key, storage.objects / ".media-read")
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="not found") from exc
        content_type = str(grant.get("content_type") or "application/octet-stream")
        total = path.stat().st_size
        range_header = request.headers.get("range")
        if not range_header:
            response = FileResponse(path, media_type=content_type)
            response.headers["Accept-Ranges"] = "bytes"
            response.headers["Cache-Control"] = "private, no-store"
            return response
        start, end, status = _parse_byte_range(range_header, total)
        if status == 416:
            raise HTTPException(
                status_code=416,
                detail="requested range not satisfiable",
                headers={"Content-Range": f"bytes */{total}"},
            )
        length = end - start + 1
        with path.open("rb") as handle:
            handle.seek(start)
            body = handle.read(length)
        return Response(
            content=body,
            status_code=206,
            media_type=content_type,
            headers={
                "Accept-Ranges": "bytes",
                "Content-Range": f"bytes {start}-{end}/{total}",
                "Content-Length": str(length),
                "Cache-Control": "private, no-store",
            },
        )


def _parse_byte_range(header: str, total: int) -> tuple[int, int, int]:
    """Parse ``Range: bytes=start-end`` into ``(start, end, status)``."""
    if total <= 0 or not header.startswith("bytes="):
        return 0, max(total - 1, 0), 200
    spec = header.removeprefix("bytes=").strip()
    if "," in spec or "-" not in spec:
        return 0, total - 1, 416
    left, _, right = spec.partition("-")
    try:
        if left == "" and right:
            length = int(right)
            if length <= 0:
                return 0, total - 1, 416
            start = max(total - length, 0)
            return start, total - 1, 206
        start = int(left) if left else 0
        end = int(right) if right else total - 1
    except ValueError:
        return 0, total - 1, 416
    if start < 0 or start >= total or end < start:
        return 0, total - 1, 416
    return start, min(end, total - 1), 206


def _auth_routes(app, settings, service, accounts, notices) -> None:
    auth_limiter = RateLimiter(
        service.store,
        limit=1,
        window_seconds=settings.auth_window_seconds,
    )

    def _throttle(checks: list[tuple[str, int]], now: datetime) -> None:
        """Refuse before password hashing or mail when any auth bucket is full."""
        if auth_limiter.allow_all(checks, now) is not None:
            raise RequestRejected(429, AUTH_RATE_LIMIT)

    @app.post("/api/auth/register")
    def post_register(body: RegisterBody, request: Request) -> dict:
        store = _require_accounts(accounts)
        now = datetime.now(UTC)
        try:
            email = account_email(body.email)
            ip_key = "auth-register-ip:" + hash_ip(_client_ip(request, settings))
            email_key = "auth-register-email:" + hash_token(email)
            _throttle(
                [
                    (ip_key, settings.auth_register_per_ip),
                    (email_key, settings.auth_register_per_email),
                ],
                now,
            )
            token = store.register(
                name=body.name,
                email=email,
                password=body.password,
                now=now,
                ip_hash=hash_ip(_client_ip(request, settings)),
                max_per_ip=settings.accounts_per_ip,
            )
            notices.send_account(
                email, "verify", f"{settings.public_base_url}/verify/{token}"
            )
        except RequestRejected as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
        return {"sent": True}

    @app.post("/api/auth/verify")
    def post_verify(body: TokenBody) -> JSONResponse:
        store = _require_accounts(accounts)
        try:
            account, token = store.verify(body.token, datetime.now(UTC))
        except RequestRejected as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
        return _session_response(account, token, settings)

    @app.post("/api/auth/login")
    def post_login(body: LoginBody, request: Request) -> JSONResponse:
        store = _require_accounts(accounts)
        now = datetime.now(UTC)
        try:
            email = account_email(body.email)
            ip_key = "auth-login-ip:" + hash_ip(_client_ip(request, settings))
            email_key = "auth-login-email:" + hash_token(email)
            _throttle(
                [
                    (ip_key, settings.auth_login_per_ip),
                    (email_key, settings.auth_login_per_email),
                ],
                now,
            )
            account, token = store.login(email=email, password=body.password, now=now)
        except RequestRejected as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
        return _session_response(account, token, settings)

    @app.post("/api/auth/forgot")
    def post_forgot(body: ForgotBody, request: Request) -> dict:
        store = _require_accounts(accounts)
        now = datetime.now(UTC)
        try:
            email = account_email(body.email)
            ip_key = "auth-forgot-ip:" + hash_ip(_client_ip(request, settings))
            email_key = "auth-forgot-email:" + hash_token(email)
            _throttle(
                [
                    (ip_key, settings.auth_forgot_per_ip),
                    (email_key, settings.auth_forgot_per_email),
                ],
                now,
            )
            token = store.request_reset(email, now)
            if token:
                notices.send_account(
                    email, "reset", f"{settings.public_base_url}/reset/{token}"
                )
        except RequestRejected as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
        return {"sent": True}

    @app.post("/api/auth/reset")
    def post_reset(body: TokenBody, request: Request) -> JSONResponse:
        store = _require_accounts(accounts)
        now = datetime.now(UTC)
        try:
            ip_key = "auth-reset-ip:" + hash_ip(_client_ip(request, settings))
            _throttle([(ip_key, settings.auth_reset_per_ip)], now)
            account, token = store.reset_password(body.token, body.password, now)
        except RequestRejected as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
        return _session_response(account, token, settings)

    @app.post("/api/auth/logout")
    def post_logout(request: Request) -> JSONResponse:
        store = _require_accounts(accounts)
        store.logout(request.cookies.get(SESSION_COOKIE, ""))
        response = JSONResponse({"ok": True})
        response.delete_cookie(SESSION_COOKIE, path="/")
        return response

    @app.get("/api/me")
    def get_me(request: Request) -> dict:
        user = _required_user(request, accounts)
        return {
            "name": user.name,
            "email": user.email,
            "role": user.role,
            "notify_by_email": user.notify_by_email,
        }

    @app.put("/api/me/notice-preference")
    def put_notice_preference(body: NoticePreferenceBody, request: Request) -> dict:
        store = _require_accounts(accounts)
        user = _required_user(request, store)
        store.set_notice_preference(user.id, body.enabled)
        return {"notify_by_email": body.enabled}

    @app.get("/api/me/submissions")
    def get_mine(request: Request) -> list[dict]:
        user = _required_user(request, accounts)
        return _history_items(accounts, service, user.id)

    @app.post("/api/me/submissions/{submission_id}/share")
    def post_share(submission_id: str, request: Request) -> dict:
        user = _required_user(request, accounts)
        submission = _owned(accounts, service.store, user, submission_id)
        try:
            return service.mint_share_link(submission)
        except RequestRejected as exc:
            return _rejected(exc)

    @app.get("/api/me/submissions/{submission_id}")
    def get_owned(
        submission_id: str, request: Request, locale: DisplayLocale = "en"
    ) -> dict:
        user = _required_user(request, accounts)
        submission = _owned(accounts, service.store, user, submission_id)
        return service.project(submission, locale).model_dump()

    @app.post("/api/me/submissions/{submission_id}/checkout")
    def post_owned_checkout(submission_id: str, request: Request) -> dict:
        user = _required_user(request, accounts)
        submission = _owned(accounts, service.store, user, submission_id)
        try:
            started = service.start_owned_checkout(submission)
        except RequestRejected as exc:
            return _rejected(exc)
        if started["paid"]:
            request.app.state.worker.wake()
        return started

    @app.post("/api/me/submissions/{submission_id}/reconcile-payment")
    def post_owned_reconcile_payment(submission_id: str, request: Request) -> dict:
        user = _required_user(request, accounts)
        try:
            view = service.reconcile_checkout_owned(user.id, submission_id)
        except RequestRejected as exc:
            return _rejected(exc)
        if view.payment_state == "paid":
            request.app.state.worker.wake()
        return view.model_dump()

    @app.post("/api/me/submissions/{submission_id}/feedback")
    def post_owned_feedback(
        submission_id: str, body: FeedbackBody, request: Request
    ) -> dict:
        user = _required_user(request, accounts)
        submission = _owned(accounts, service.store, user, submission_id)
        return _save_feedback(accounts, submission.id, user.id, body.body)

    @app.get("/api/me/submissions/{submission_id}/moments/{index}/frame")
    def get_owned_frame(submission_id: str, index: int, request: Request):
        user = _required_user(request, accounts)
        submission = _owned(accounts, service.store, user, submission_id)
        return _media_response(
            service, request, submission=submission, index=index, kind="frame"
        )

    @app.get("/api/me/submissions/{submission_id}/moments/{index}/clip")
    def get_owned_clip(submission_id: str, index: int, request: Request):
        user = _required_user(request, accounts)
        submission = _owned(accounts, service.store, user, submission_id)
        return _media_response(
            service, request, submission=submission, index=index, kind="clip"
        )

    @app.get("/api/me/submissions/{submission_id}/moments/{index}/thumbnail")
    def get_owned_thumbnail(submission_id: str, index: int, request: Request):
        user = _required_user(request, accounts)
        submission = _owned(accounts, service.store, user, submission_id)
        return _media_response(
            service, request, submission=submission, index=index, kind="thumbnail"
        )


def _media_response(
    service: SubmissionService,
    request: Request,
    *,
    kind: MediaAssetKind,
    index: int,
    token: str | None = None,
    submission: Submission | None = None,
):
    """Authorize (caller), resolve media, then redirect or stream locally."""
    try:
        if token is not None:
            target = service.resolve_guest_media(token, index, kind)
        else:
            assert submission is not None
            target = service.resolve_media(submission, index, kind)
    except RequestRejected as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    if isinstance(target, PresignedMedia):
        # Explicit JSON clients only; browsers and crawlers follow 302.
        wants_json = _accepts_json_only(request.headers.get("accept"))
        if wants_json:
            response: JSONResponse | RedirectResponse = JSONResponse(
                {
                    "url": target.download.url,
                    "expires_at": target.download.expires_at,
                    "content_type": target.download.content_type,
                }
            )
        else:
            response = RedirectResponse(url=target.download.url, status_code=302)
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Vary"] = "Cookie, Accept"
        return response
    assert isinstance(target, LocalMedia)
    return FileResponse(target.path, media_type=target.content_type)


def _accepts_json_only(accept: str | None) -> bool:
    """True when Accept prefers application/json without text/html."""
    if not accept:
        return False
    parts = [part.strip().lower() for part in accept.split(",") if part.strip()]
    if not parts:
        return False
    has_json = any(part.startswith("application/json") for part in parts)
    has_html = any(part.startswith("text/html") for part in parts)
    return has_json and not has_html


def _save_feedback(
    accounts: AccountStore | None,
    submission_id: str,
    user_id: str | None,
    text: str,
) -> dict:
    store = _require_accounts(accounts)
    try:
        store.add_feedback(submission_id, user_id, text, datetime.now(UTC))
    except RequestRejected as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return {"sent": True}


def _require_accounts(accounts: AccountStore | None) -> AccountStore:
    if accounts is None:
        raise HTTPException(status_code=503, detail=ACCOUNTS_UNAVAILABLE)
    return accounts


def _required_user(request: Request, accounts: AccountStore | None) -> Account:
    user = _current_user(request, accounts)
    if user is None:
        raise HTTPException(status_code=401, detail=LOGIN_REQUIRED)
    return user


def _required_admin(request: Request, accounts: AccountStore | None) -> Account:
    """Require an authenticated administrator on the server."""
    user = _required_user(request, accounts)
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="not authorized")
    return user


def _current_user(request: Request, accounts: AccountStore | None) -> Account | None:
    if accounts is None:
        return None
    token = request.cookies.get(SESSION_COOKIE, "")
    return accounts.user_from_session(token, datetime.now(UTC))


def _session_response(
    account: Account, token: str, settings: PublicSettings
) -> JSONResponse:
    response = JSONResponse({"name": account.name, "email": account.email})
    response.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        samesite="lax",
        secure=settings.public_base_url.startswith("https://"),
        max_age=_SESSION_MAX_AGE,
        path="/",
    )
    return response


def _notice_cookie(response: JSONResponse, token: str, settings: PublicSettings) -> None:
    """Bind later notice requests to this browser. Only the hash is stored."""
    response.set_cookie(
        NOTICE_COOKIE,
        token,
        httponly=True,
        samesite="lax",
        secure=settings.public_base_url.startswith("https://"),
        max_age=_NOTICE_MAX_AGE,
        path="/",
    )


def _chosen_name(given: str | None, account_name: str) -> str:
    text = " ".join((given or "").split())
    return text or account_name


def _owned(
    accounts: AccountStore, store: PublicStore, user: Account, submission_id: str
) -> Submission:
    if not accounts.owns(user.id, submission_id):
        raise HTTPException(status_code=404, detail="not found")
    submission = store.get(submission_id)
    if submission is None or submission.user_id != user.id:
        raise HTTPException(status_code=404, detail="not found")
    return submission


def _history_items(
    accounts: AccountStore, service: SubmissionService, user_id: str
) -> list[dict]:
    owned = []
    for row in accounts.list_history(user_id):
        submission = service.store.get(row.submission_id)
        if submission is not None and submission.user_id == user_id:
            owned.append(submission)
    statuses = service.display_statuses(owned)
    items = []
    history = {}
    if service.report_store is not None:
        history = service.report_store.history_fields([s.id for s in owned])
    for submission in owned:
        fields = history.get(submission.id)
        if fields is not None:
            mode_id, stage_id = fields.battle_mode_id, fields.stage_id
            moments = fields.moment_count
        else:
            mode_id, stage_id = match_identity(submission.analysis_dir)
            moments = moment_count(submission)
        items.append(
            HistoryItem(
                id=submission.id,
                created_at=submission.created_at,
                expires_at=submission.expires_at,
                status=submission.status,
                step=submission.step,
                display_status=statuses[submission.id],
                display_name=submission.display_name,
                outcome=submission.outcome,
                coaching_pipeline=(
                    "match_v2"
                    if submission.coaching_pipeline == "match_v2"
                    else "unit_v1"
                ),
                battle_mode_id=mode_id,
                stage_id=stage_id,
                moment_count=moments,
            ).model_dump()
        )
    return items


def _rejected(exc: RequestRejected) -> JSONResponse:
    """Public error. ``reason`` is a stable code; the detail never includes the voucher."""
    body = {"detail": exc.detail}
    if exc.reason:
        body["reason"] = exc.reason
    return JSONResponse(status_code=exc.status_code, content=body)


def _client_ip(request: Request, settings: PublicSettings) -> str:
    """Client identity for abuse controls.

    Forwarded headers are honored only when ``trust_proxy`` is on and the
    immediate peer is listed in ``trusted_proxy_cidrs``. Direct callers cannot
    choose their own client IP through ``cf-connecting-ip`` or ``x-real-ip``.
    """
    peer = request.client.host if request.client is not None else None
    if (
        settings.trust_proxy
        and peer is not None
        and _trusted_proxy_peer(peer, settings.trusted_proxy_cidrs)
    ):
        for header in ("cf-connecting-ip", "x-real-ip"):
            forwarded = request.headers.get(header)
            if forwarded:
                return forwarded.split(",")[0].strip()
    if peer is None:
        return "unknown"
    return peer


def _trusted_proxy_peer(
    peer: str,
    trusted: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...],
) -> bool:
    """True when the connecting peer is one of the configured proxy networks."""
    if not trusted:
        return False
    try:
        address = ipaddress.ip_address(peer)
    except ValueError:
        return False
    return any(address in network for network in trusted)


def _mount_ui(app: FastAPI, settings: PublicSettings, service: SubmissionService) -> None:
    static_dir = settings.static_dir
    index = static_dir / "index.html"
    if not index.is_file():
        return
    assets = static_dir / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.api_route("/", methods=["GET", "HEAD"])
    def ui_index() -> FileResponse:
        return FileResponse(index)

    @app.api_route("/{full_path:path}", methods=["GET", "HEAD"], response_model=None)
    def spa(full_path: str) -> FileResponse | HTMLResponse:
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="not found")
        root = static_dir.resolve()
        candidate = (static_dir / full_path).resolve()
        inside = candidate == root or root in candidate.parents
        if candidate.is_file() and inside:
            return FileResponse(candidate)
        token = review_token(full_path)
        if token:
            page = review_html(
                service, settings, index.read_text(encoding="utf-8"), token
            )
            if page is not None:
                return HTMLResponse(page)
        return FileResponse(index)
