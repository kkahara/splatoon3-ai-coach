"""Settings for the public coaching site. Analysis YAML stays in configs/."""

from __future__ import annotations

import ipaddress
import os
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from loguru import logger

from splatoon3_ai_coach.config.paths import PROJECT_ROOT, default_config_path

_MIB = 1024 * 1024
STORAGE_BACKENDS = ("local", "r2")
PROD_R2_BUCKET = "s3-coaching"
DEV_R2_BUCKET = "s3-coaching-dev"
MEDIA_URL_SECONDS_MIN = 60
MEDIA_URL_SECONDS_MAX = 86400
DEFAULT_MEDIA_URL_SECONDS = 3600
COACH_PIPELINES = ("unit_v1", "match_v2")
DEFAULT_COACH_PIPELINE = "unit_v1"


REPORT_SETTINGS = (
    "PUBLIC_REPORT_PUBLISH",
    "PUBLIC_REPORT_EXPIRY_DELETE",
    "PUBLIC_REPORT_SWEEP",
)


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip() == "1"


def _coach_pipeline() -> str:
    """Deployment coaching path. Unknown values stay on the v1 default."""
    value = os.environ.get("PUBLIC_COACH_PIPELINE", "").strip()
    if value in COACH_PIPELINES:
        return value
    if value:
        logger.warning(
            "PUBLIC_COACH_PIPELINE {!r} is not unit_v1 or match_v2; using {}",
            value,
            DEFAULT_COACH_PIPELINE,
        )
    return DEFAULT_COACH_PIPELINE


def _addresses(name: str) -> tuple[str, ...]:
    """Comma-separated email addresses; blanks are dropped."""
    return tuple(
        part.strip() for part in os.environ.get(name, "").split(",") if part.strip()
    )


def _proxy_networks(
    name: str,
) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    """Comma-separated proxy IPs or CIDRs that may set forwarded client identity."""
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for part in os.environ.get(name, "").split(","):
        text = part.strip()
        if not text:
            continue
        try:
            networks.append(ipaddress.ip_network(text, strict=False))
        except ValueError:
            logger.warning("{} entry {!r} is not an IP or CIDR; ignoring", name, text)
    return tuple(networks)


def _uses_local_default_db_password(database_url: str) -> bool:
    """True when the URL password is the Compose/local fallback ``coach``."""
    from urllib.parse import unquote, urlsplit

    netloc = urlsplit(database_url).netloc
    if "@" not in netloc:
        return False
    userinfo = netloc.rsplit("@", 1)[0]
    if ":" not in userinfo:
        return False
    _user, password = userinfo.split(":", 1)
    return unquote(password) == "coach"


def _strict_flag(name: str) -> bool | None:
    """``0``/unset is off, ``1`` is on, anything else is ``None`` (invalid)."""
    value = os.environ.get(name, "").strip()
    if value in {"", "0"}:
        return False
    if value == "1":
        return True
    return None


def _positive_float(name: str, default: float) -> float:
    """Positive float from the environment, or ``default`` when unset/invalid."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        logger.warning("{} is not a number; using {}", name, default)
        return default
    if value <= 0:
        logger.warning("{} must be positive; using {}", name, default)
        return default
    return value


def _nonnegative_int(name: str, default: int) -> int:
    """Whole days from the environment, or ``default`` when unset/invalid."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        logger.warning("{} is not a whole number; using {}", name, default)
        return default
    if value < 0:
        logger.warning("{} must be zero or greater; using {}", name, default)
        return default
    return value


def _default_on_flag(name: str) -> bool:
    """Unset or ``1`` is on. ``0`` is off. Anything else stays on."""
    value = os.environ.get(name, "").strip()
    if value == "0":
        return False
    if value in {"", "1"}:
        return True
    logger.warning("{} must be 0 or 1; using 1", name)
    return True


def _media_url_seconds() -> int | None:
    """Presigned GET TTL. Unset → default; out of range or non-int → ``None``."""
    raw = os.environ.get("PUBLIC_MEDIA_URL_SECONDS", "").strip()
    if not raw:
        return DEFAULT_MEDIA_URL_SECONDS
    try:
        value = int(raw)
    except ValueError:
        return None
    if not (MEDIA_URL_SECONDS_MIN <= value <= MEDIA_URL_SECONDS_MAX):
        return None
    return value


_legacy_capacity_warned = False


def _worker_capacity() -> int:
    """``PUBLIC_WORKER_CAPACITY``, else the deprecated ``PUBLIC_MAX_CONCURRENT``, else 1."""
    global _legacy_capacity_warned
    value = os.environ.get("PUBLIC_WORKER_CAPACITY", "").strip()
    if value:
        return int(value)
    legacy = os.environ.get("PUBLIC_MAX_CONCURRENT", "").strip()
    if not legacy:
        return 1
    if not _legacy_capacity_warned:
        _legacy_capacity_warned = True
        logger.warning(
            "PUBLIC_MAX_CONCURRENT is deprecated; set PUBLIC_WORKER_CAPACITY instead"
        )
    return int(legacy)


def _load_env() -> None:
    """Load the repo ``.env`` without overriding variables already set.

    ``PUBLIC_LOAD_DOTENV=0`` skips it, so the test suite never inherits the
    developer's database URL or production credentials.
    """
    if os.environ.get("PUBLIC_LOAD_DOTENV", "").strip() == "0":
        return
    path = PROJECT_ROOT / ".env"
    if not path.is_file():
        return
    from dotenv import load_dotenv

    load_dotenv(path, override=False)


@dataclass(frozen=True)
class PublicSettings:
    """Locations, limits, and optional Cloudflare credentials."""

    root: Path
    config_path: Path
    static_dir: Path
    host: str = "127.0.0.1"
    port: int = 8770
    storage: str = "local"
    max_video_bytes: int = 750 * _MIB
    max_duration_seconds: float = 1800
    min_dimension: int = 320
    max_dimension: int = 3840
    submissions_per_hour: int = 6
    guest_submissions_per_hour: int = 2
    account_submissions_per_hour: int = 5
    submission_window_seconds: int = 3600
    accounts_per_ip: int = 3
    # Interactive auth throttles (separate from lifetime signup quotas).
    auth_window_seconds: int = 3600
    auth_login_per_ip: int = 30
    auth_login_per_email: int = 10
    auth_forgot_per_ip: int = 20
    auth_forgot_per_email: int = 3
    auth_register_per_ip: int = 20
    auth_register_per_email: int = 5
    auth_reset_per_ip: int = 20
    max_queued: int = 20
    # This worker's capacity, not a site-wide limit. Postgres overrides it per worker_key.
    max_concurrent_jobs: int = 1
    # Configuration identity a capacity is stored under. Not a process id; see worker_id.
    worker_key: str = "default"
    # Hard deadlines for each CLI stage (process-group kill on expiry).
    analyze_timeout_seconds: float = 7200
    coach_inputs_timeout_seconds: float = 1800
    coach_prototype_timeout_seconds: float = 3600
    review_codes_enabled: bool = False
    retention_days: int = 30
    account_retention_days: int = 365
    # Artifact clocks. Production defaults. QA sets the shorter evidence and
    # manifest windows in its own environment. Not read by the coaching pipeline.
    evidence_pack_days: int = 30
    source_video_days: int = 2
    vision_manifest_days: int = 7
    evidence_preservation_required: bool = True
    database_url: str = field(default="", repr=False)
    # Optional migrator URL for ensure_schema. Empty → use database_url (legacy).
    migrate_database_url: str = field(default="", repr=False)
    upload_url_seconds: int = 900
    # None means PUBLIC_MEDIA_URL_SECONDS was set but invalid (see media_url_problem).
    media_url_seconds: int | None = DEFAULT_MEDIA_URL_SECONDS
    turnstile_secret: str | None = field(default=None, repr=False)
    turnstile_site_key: str | None = None
    dev_mode: bool = False
    public_base_url: str = "http://127.0.0.1:8770"
    # Forwarded client IP is used only when trust_proxy is on AND the peer matches.
    trust_proxy: bool = False
    trusted_proxy_cidrs: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = ()
    r2_account_id: str = ""
    r2_access_key_id: str = field(default="", repr=False)
    r2_secret_access_key: str = field(default="", repr=False)
    r2_bucket: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = field(default="", repr=False)
    smtp_from: str = ""
    worker_id: str = ""
    llm_provider: str = ""
    # unit_v1 is the production default. match_v2 is opt-in per deployment.
    coach_pipeline: str = DEFAULT_COACH_PIPELINE
    # Opt-in single-request Japanese batch localization for match_v2.
    match_translation_batch: bool = False
    admin_slow_seconds: int = 600
    stripe_secret_key: str = field(default="", repr=False)
    stripe_webhook_secret: str = field(default="", repr=False)
    # Raw Stripe webhook body ceiling (bytes). Chunked bodies still stop here.
    stripe_webhook_max_bytes: int = 256 * 1024
    # Control-plane JSON body ceiling for routes that buffer the request.
    json_body_max_bytes: int = 64 * 1024
    voucher_hmac_secret: str = field(default="", repr=False)
    payment_hold_seconds: int = 24 * 60 * 60
    contact_to: str = ""
    contact_messages_per_hour: int = 5
    admin_alert_to: tuple[str, ...] = ()
    # Report publishing opt-ins. None means the variable held an invalid value.
    report_publish: bool | None = False
    report_expiry_delete: bool | None = False
    report_sweep: bool | None = False

    @property
    def schema_database_url(self) -> str:
        """URL used for DDL / ``ensure_schema`` (migrator when configured)."""
        return self.migrate_database_url or self.database_url

    @property
    def r2_ready(self) -> bool:
        """True when the four R2 settings needed for presigned uploads are set."""
        return bool(
            self.r2_account_id
            and self.r2_access_key_id
            and self.r2_secret_access_key
            and self.r2_bucket
        )

    def storage_problem(self) -> str | None:
        """Why the storage settings cannot start, or None. Never includes a value."""
        if self.storage not in STORAGE_BACKENDS:
            return "PUBLIC_STORAGE must be local or r2"
        if self.storage == "r2" and not self.r2_ready:
            return "R2 credentials are required when PUBLIC_STORAGE=r2"
        if self.storage == "r2" and self.dev_mode and self.r2_bucket == PROD_R2_BUCKET:
            return "PUBLIC_R2_BUCKET must not be the production bucket in PUBLIC_DEV_MODE"
        return None

    def media_url_problem(self) -> str | None:
        """Why the media URL TTL cannot start, or None. Never includes a value."""
        if self.media_url_seconds is None:
            return (
                "PUBLIC_MEDIA_URL_SECONDS must be an integer between "
                f"{MEDIA_URL_SECONDS_MIN} and {MEDIA_URL_SECONDS_MAX}"
            )
        return None

    @property
    def reports_enabled(self) -> bool:
        """True when any report setting is on. Off means no report R2 client at all."""
        return bool(self.report_publish or self.report_expiry_delete or self.report_sweep)

    def report_problem(self) -> str | None:
        """Why the report settings cannot start, or None. Never includes a value."""
        values = (self.report_publish, self.report_expiry_delete, self.report_sweep)
        for name, value in zip(REPORT_SETTINGS, values, strict=True):
            if value is None:
                return f"{name} must be 0 or 1"
        if self.reports_enabled and not self.r2_ready:
            return "R2 credentials are required when a PUBLIC_REPORT_* setting is 1"
        return None

    def production_problem(self) -> str | None:
        """Why production mode cannot start, or None when ``dev_mode`` is on.

        Never includes credential or bucket *values* beyond the fixed production
        bucket name required by the invariant.
        """
        if self.dev_mode:
            return None
        if self.storage != "r2":
            return "PUBLIC_STORAGE must be r2 when PUBLIC_DEV_MODE is off"
        if not self.r2_ready:
            return "R2 credentials are required when PUBLIC_DEV_MODE is off"
        if self.r2_bucket != PROD_R2_BUCKET:
            return (
                f"PUBLIC_R2_BUCKET must be {PROD_R2_BUCKET} when PUBLIC_DEV_MODE is off"
            )
        if not self.database_url:
            return "PUBLIC_DATABASE_URL is required when PUBLIC_DEV_MODE is off"
        if _uses_local_default_db_password(self.database_url):
            return (
                "PUBLIC_DATABASE_URL must not use the local default password "
                "when PUBLIC_DEV_MODE is off"
            )
        if self.report_publish is not True:
            return "PUBLIC_REPORT_PUBLISH must be 1 when PUBLIC_DEV_MODE is off"
        if self.report_expiry_delete is not True:
            return "PUBLIC_REPORT_EXPIRY_DELETE must be 1 when PUBLIC_DEV_MODE is off"
        return None

    def readiness_problem(self) -> str | None:
        """First startup/readiness blocker across storage, media TTL, reports, and production."""
        for problem in (
            self.storage_problem(),
            self.media_url_problem(),
            self.report_problem(),
            self.production_problem(),
        ):
            if problem is not None:
                return problem
        return None

    @classmethod
    def from_env(cls) -> PublicSettings:
        """Build settings from the repo layout and ``PUBLIC_*`` env vars."""
        _load_env()
        analysis = Path(
            os.environ.get("VMV_ANALYSIS_ROOT", PROJECT_ROOT / "analysis")
        ).expanduser()
        root = Path(os.environ.get("PUBLIC_ROOT", analysis / "_public")).expanduser()
        base = os.environ.get("PUBLIC_BASE_URL", "http://127.0.0.1:8770").rstrip("/")
        dev_mode = _flag("PUBLIC_DEV_MODE")
        per_hour = os.environ.get("PUBLIC_VIDEO_PER_HOUR")
        window = os.environ.get("PUBLIC_VIDEO_WINDOW_SECONDS")
        # Upload caps are the same on localhost and production. Dev mode only
        # relaxes how many accounts one network may register.
        relaxed = dev_mode and per_hour is None and window is None
        submissions = int(per_hour or "6")
        window_seconds = int(window or "3600")
        return cls(
            root=root.resolve(),
            config_path=default_config_path(),
            static_dir=PROJECT_ROOT / "web" / "public" / "dist",
            host=os.environ.get("PUBLIC_HOST", "127.0.0.1"),
            port=int(os.environ.get("PUBLIC_PORT", "8770")),
            storage=os.environ.get("PUBLIC_STORAGE", "local").strip() or "local",
            max_video_bytes=int(
                os.environ.get("PUBLIC_MAX_VIDEO_BYTES", str(750 * _MIB))
            ),
            max_duration_seconds=float(
                os.environ.get("PUBLIC_MAX_DURATION_SECONDS", "1800")
            ),
            submissions_per_hour=submissions,
            guest_submissions_per_hour=int(
                os.environ.get("PUBLIC_GUEST_VIDEO_PER_HOUR", "2")
            ),
            account_submissions_per_hour=int(
                os.environ.get("PUBLIC_ACCOUNT_VIDEO_PER_HOUR", "5")
            ),
            submission_window_seconds=window_seconds,
            accounts_per_ip=int(
                os.environ.get("PUBLIC_ACCOUNTS_PER_IP", "50" if relaxed else "3")
            ),
            auth_window_seconds=int(os.environ.get("PUBLIC_AUTH_WINDOW_SECONDS", "3600")),
            auth_login_per_ip=int(os.environ.get("PUBLIC_AUTH_LOGIN_PER_IP", "30")),
            auth_login_per_email=int(os.environ.get("PUBLIC_AUTH_LOGIN_PER_EMAIL", "10")),
            auth_forgot_per_ip=int(os.environ.get("PUBLIC_AUTH_FORGOT_PER_IP", "20")),
            auth_forgot_per_email=int(
                os.environ.get("PUBLIC_AUTH_FORGOT_PER_EMAIL", "3")
            ),
            auth_register_per_ip=int(os.environ.get("PUBLIC_AUTH_REGISTER_PER_IP", "20")),
            auth_register_per_email=int(
                os.environ.get("PUBLIC_AUTH_REGISTER_PER_EMAIL", "5")
            ),
            auth_reset_per_ip=int(os.environ.get("PUBLIC_AUTH_RESET_PER_IP", "20")),
            max_queued=int(os.environ.get("PUBLIC_MAX_QUEUED", "20")),
            max_concurrent_jobs=_worker_capacity(),
            worker_key=os.environ.get("PUBLIC_WORKER_KEY", "").strip() or "default",
            analyze_timeout_seconds=_positive_float(
                "PUBLIC_ANALYZE_TIMEOUT_SECONDS", 7200
            ),
            coach_inputs_timeout_seconds=_positive_float(
                "PUBLIC_COACH_INPUTS_TIMEOUT_SECONDS", 1800
            ),
            coach_prototype_timeout_seconds=_positive_float(
                "PUBLIC_COACH_PROTOTYPE_TIMEOUT_SECONDS", 3600
            ),
            review_codes_enabled=_flag("PUBLIC_REVIEW_CODES_ENABLED"),
            retention_days=int(os.environ.get("PUBLIC_RETENTION_DAYS", "30")),
            account_retention_days=int(
                os.environ.get("PUBLIC_ACCOUNT_RETENTION_DAYS", "365")
            ),
            evidence_pack_days=_nonnegative_int("PUBLIC_EVIDENCE_PACK_DAYS", 30),
            source_video_days=_nonnegative_int("PUBLIC_SOURCE_VIDEO_DAYS", 2),
            vision_manifest_days=_nonnegative_int("PUBLIC_VISION_MANIFEST_DAYS", 7),
            evidence_preservation_required=_default_on_flag(
                "PUBLIC_EVIDENCE_PRESERVATION_REQUIRED"
            ),
            database_url=os.environ.get("PUBLIC_DATABASE_URL", "").strip(),
            migrate_database_url=os.environ.get(
                "PUBLIC_MIGRATE_DATABASE_URL", ""
            ).strip(),
            media_url_seconds=_media_url_seconds(),
            turnstile_secret=os.environ.get("PUBLIC_TURNSTILE_SECRET") or None,
            turnstile_site_key=os.environ.get("PUBLIC_TURNSTILE_SITE_KEY") or None,
            dev_mode=dev_mode,
            public_base_url=base,
            trust_proxy=_flag("PUBLIC_TRUST_PROXY"),
            trusted_proxy_cidrs=_proxy_networks("PUBLIC_TRUSTED_PROXIES"),
            r2_account_id=os.environ.get("PUBLIC_R2_ACCOUNT_ID", ""),
            r2_access_key_id=os.environ.get("PUBLIC_R2_ACCESS_KEY_ID", ""),
            r2_secret_access_key=os.environ.get("PUBLIC_R2_SECRET_ACCESS_KEY", ""),
            r2_bucket=os.environ.get("PUBLIC_R2_BUCKET", "").strip(),
            smtp_host=os.environ.get("PUBLIC_SMTP_HOST", ""),
            smtp_port=int(os.environ.get("PUBLIC_SMTP_PORT", "587")),
            smtp_user=os.environ.get("PUBLIC_SMTP_USER", ""),
            smtp_password=os.environ.get("PUBLIC_SMTP_PASSWORD", ""),
            smtp_from=os.environ.get("PUBLIC_SMTP_FROM", ""),
            worker_id=os.environ.get("PUBLIC_WORKER_ID") or uuid.uuid4().hex,
            llm_provider=os.environ.get("PUBLIC_LLM_PROVIDER", "").strip(),
            coach_pipeline=_coach_pipeline(),
            match_translation_batch=_flag("PUBLIC_MATCH_TRANSLATION_BATCH"),
            admin_slow_seconds=int(os.environ.get("PUBLIC_ADMIN_SLOW_SECONDS", "600")),
            stripe_secret_key=os.environ.get("PUBLIC_STRIPE_SECRET_KEY", "").strip(),
            stripe_webhook_secret=os.environ.get(
                "PUBLIC_STRIPE_WEBHOOK_SECRET", ""
            ).strip(),
            stripe_webhook_max_bytes=int(
                os.environ.get("PUBLIC_STRIPE_WEBHOOK_MAX_BYTES", str(256 * 1024))
            ),
            json_body_max_bytes=int(
                os.environ.get("PUBLIC_JSON_BODY_MAX_BYTES", str(64 * 1024))
            ),
            voucher_hmac_secret=os.environ.get("PUBLIC_VOUCHER_HMAC_SECRET", "").strip(),
            payment_hold_seconds=int(
                os.environ.get("PUBLIC_PAYMENT_HOLD_SECONDS", str(24 * 60 * 60))
            ),
            contact_to=os.environ.get("PUBLIC_CONTACT_TO", "").strip(),
            contact_messages_per_hour=int(os.environ.get("PUBLIC_CONTACT_PER_HOUR", "5")),
            admin_alert_to=_addresses("PUBLIC_ADMIN_ALERT_TO"),
            report_publish=_strict_flag("PUBLIC_REPORT_PUBLISH"),
            report_expiry_delete=_strict_flag("PUBLIC_REPORT_EXPIRY_DELETE"),
            report_sweep=_strict_flag("PUBLIC_REPORT_SWEEP"),
        )
