"""Internal submission records and the narrow public API projections.

Routes return the public models only. They do not serialize ``Submission``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from public_site.display_status import DisplayStatus
from public_site.recording_models import AcquisitionView

PublicStatus = Literal[
    "received",
    "validating",
    "queued",
    "processing",
    "complete",
    "failed",
    "expired",
]
PublicStep = Literal[
    "received",
    "checked",
    "queued",
    "analyzing",
    "coaching",
    "ready",
]
InputType = Literal["video", "review_code"]
SourceKind = Literal["upload", "nintendo_review_code"]
UploadState = Literal["pending", "stored", "rejected"]
DisplayLocale = Literal["en", "ja", "fr", "es"]
# Result classification of a ``complete`` submission; never a failure state.
# ``no_deaths``: analyze found no death episodes to coach.
# ``no_moments``: coaching units existed (e.g. deaths) but none were selected
# for the LLM. ``coached``: at least one selected unit produced coaching.
CoachingOutcome = Literal["coached", "no_deaths", "no_moments"]
EMPTY_COACHING_OUTCOMES: frozenset[str] = frozenset({"no_deaths", "no_moments"})
SUCCESSFUL_COACHING_OUTCOMES: frozenset[str] = frozenset(
    {"coached", "no_deaths", "no_moments"}
)
AssessmentStatus = Literal[
    "validated",
    "contains_unverified_wording",
    "blocked_unsupported_claim",
    "not_validated",
]
# Sent with recommendation / sent, none supported / sent but blocked by the
# claim validator / never sent to the LLM. Staleness is result-level.
CoachingState = Literal["recommendation", "no_recommendation", "blocked", "not_reviewed"]
CoachingPipeline = Literal["unit_v1", "match_v2"]


class Submission(BaseModel):
    """One private coaching request. The raw access token is not a field."""

    id: str
    access_token_hash: str
    input_type: InputType = "video"
    source: SourceKind = "upload"
    email: str | None = None
    display_name: str | None = None
    notify: bool = False
    user_id: str | None = None
    status: PublicStatus = "received"
    step: PublicStep = "received"
    created_at: str
    updated_at: str
    expires_at: str
    analysis_dir: str | None = None
    worker_id: str | None = None
    processing_started_at: str | None = None
    error: str | None = None
    outcome: CoachingOutcome | None = None
    # Pinned for one execution from deployment settings; cleared on requeue.
    coaching_pipeline: CoachingPipeline | None = None
    notices_sent: list[str] = Field(default_factory=list)
    # kind -> claimed-at stamp. A claim is not delivery; a stale claim can retry.
    notice_claims: dict[str, str] = Field(default_factory=dict)


class VideoInput(BaseModel):
    """Video object bound to one submission. The key is chosen by the server."""

    submission_id: str
    object_key: str
    original_filename: str
    size_bytes: int = Field(ge=0)
    content_type: str
    duration_seconds: float | None = None
    width: int | None = None
    height: int | None = None
    upload_state: UploadState = "pending"
    sha256: str | None = None
    # Create-only PUT id. When set, the stored object must carry the same id.
    upload_attempt: str | None = None
    # When the outstanding browser PUT URL expires (UTC). Used for source
    # cleanup settle; never a publication readiness gate.
    upload_expires_at: str | None = None


class ReviewCodeInput(BaseModel):
    """Reserved shape. No route, worker, or downloader writes this record."""

    submission_id: str
    review_code: str
    fetch_status: Literal["not_implemented"] = "not_implemented"
    fetched_video_object_key: str | None = None


class PresignedUpload(BaseModel):
    """Browser PUT target. Credentials for storage are not included."""

    url: str
    method: str = "PUT"
    headers: dict[str, str] = Field(default_factory=dict)
    expires_at: str


class PresignedDownload(BaseModel):
    """Browser GET target for a private object. Credentials are not included."""

    url: str
    method: str = "GET"
    expires_at: str
    content_type: str | None = None


class CreateSubmissionResponse(BaseModel):
    """Issued once. This is the only response that contains the raw token."""

    token: str
    review_path: str
    upload: PresignedUpload
    price_cents: int | None = None
    payment_required: bool = False
    # Pending means a code is attached and unpaid. It is not payment authorization.
    voucher_state: Literal["pending", "redeemed", "failed"] | None = None
    notice_pending: bool = False
    # Whether a confirmation message was accepted, suppressed, or failed to send.
    confirm_mail_outcome: Literal["sent", "cooldown", "failed", "not_required"] | None = (
        None
    )
    confirm_mail_retry_after_seconds: int | None = None


class LifecycleMark(BaseModel):
    """One observed event on a death card's context strip."""

    label: str
    title: str
    video_time: float = Field(ge=0)
    seconds_remaining: int | None = None
    clock: str | None = None
    anchor: bool = False
    offset_seconds: float | None = Field(
        default=None, description="Distance from the death; None on the anchor."
    )
    offset_clock: Literal["video", "game"] | None = None
    offset_label: str | None = None


class EvidenceLine(BaseModel):
    """One player-facing evidence line as a localization key plus its values."""

    key: str
    params: dict[str, str | int | float | None] = Field(default_factory=dict)
    provenance: dict[str, object] = Field(default_factory=dict)


class MomentEvidence(BaseModel):
    """Structured source of a moment's evidence lines, rendered per locale."""

    statements: list[EvidenceLine] = Field(default_factory=list)
    context: list[EvidenceLine] = Field(default_factory=list)
    until_active_again: EvidenceLine | None = None
    recovery_context: EvidenceLine | None = None


class CoachingMoment(BaseModel):
    """One ranked coaching unit safe to show on the public review page."""

    scenario_type: str
    video_time: float = Field(ge=0)
    statements: list[str] = Field(default_factory=list)
    assessment: str | None = None
    assessment_locale: DisplayLocale = "en"
    # Original status stored with the output when it was generated; never
    # recomputed. None without prose or when none was stored (legacy flags).
    assessment_status: AssessmentStatus | None = None
    # Revalidation under today's validator, separate from the original; None
    # without prose.
    current_assessment_status: AssessmentStatus | None = None
    # "blocked" when either status blocks; the prose is then withheld.
    coaching_state: CoachingState | None = None
    recommendations: list[str] = Field(default_factory=list)
    recommendations_locale: DisplayLocale = "en"
    frame: bool = False
    clip: bool = False
    heading: str | None = None
    marks: list[LifecycleMark] = Field(default_factory=list)
    gaps: list[str | None] = Field(default_factory=list)
    until_active_again: str | None = None
    recovery_context: str | None = None
    context: list[str] = Field(default_factory=list)
    recording_times: list[str] = Field(default_factory=list)
    # Internal: the English fields above rendered from these; never serialized.
    evidence: MomentEvidence | None = Field(default=None, exclude=True)


class PublicSubmissionResult(BaseModel):
    """Coaching material for a finished submission."""

    moments: list[CoachingMoment] = Field(default_factory=list)
    stale: bool = Field(
        default=False,
        description="Coaching artifacts predate the current evidence or analysis.",
    )
    stale_reason: str | None = None


class PublicMatchReportItem(BaseModel):
    """Player-facing match report item. Evidence aliases are never included."""

    text: str
    role: Literal["observation", "interpretation"]
    # Presentation media for key_moments only (recording seconds, never game clock).
    frame: bool = False
    clip: bool = False
    video_time: float | None = None


class PublicMatchReport(BaseModel):
    """Player-facing match_v2 report.

    Built from the internal English ``MatchCoachingReport`` after alias-in-prose
    withholding, limitation-code mapping, and optional presentation-time body
    localization. Structured evidence aliases and supporting_evidence stay off
    this model. The durable envelope remains English.
    """

    report_schema_version: Literal["m4d-1"] = "m4d-1"
    match_summary: str
    key_moments: list[PublicMatchReportItem] = Field(default_factory=list)
    strengths: list[PublicMatchReportItem] = Field(default_factory=list)
    improvement_opportunity: PublicMatchReportItem | None = None
    next_match_advice: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    lens: Literal["holistic"] = "holistic"
    # True when narrative prose fell back to English under a non-English locale.
    # Presentation only; the durable English MatchCoachingReport is unchanged.
    prose_shows_english_original: bool = False
    # ``partial`` means unsupported claims were withheld before publication.
    report_quality: Literal["full", "partial"] = "full"
    # Deterministic chrome, never LLM-generated or persisted in the report body.
    partial_notice: str | None = None


class PublicSubmissionResponse(BaseModel):
    """Status projection. Paths, keys, tokens, and worker fields are absent."""

    acquisition: AcquisitionView | None = None
    status: PublicStatus
    step: PublicStep
    created_at: str
    expires_at: str
    display_name: str | None = None
    error: str | None = None
    # Closed key for a localized failure message; ``error`` stays the English text.
    error_key: Literal["game_language_undetermined"] | None = None
    outcome: CoachingOutcome | None = None
    # Pinned coaching path for this submission. Legacy null pins expose as unit_v1.
    coaching_pipeline: CoachingPipeline = "unit_v1"
    match_seconds: int | None = None
    locale: DisplayLocale = "en"
    # unit_v1 moments only. Always null for match_v2.
    result: PublicSubmissionResult | None = None
    # match_v2 player projection only. Always null for unit_v1.
    match_report: PublicMatchReport | None = None
    payment_state: (
        Literal["not_required", "unpaid", "checkout_created", "paid"] | None
    ) = None
    voucher_state: Literal["pending", "redeemed", "failed"] | None = None
    voucher_failure_reason: (
        Literal["expired", "revoked", "exhausted", "inactive", "wrong_service"] | None
    ) = None
    notice_pending: bool = False
    # True only when an unused confirmation challenge was mailed for this request.
    confirm_mail_dispatched: bool = False
    # Support reference for contacting us; identifies, never authorizes.
    public_reference: str | None = None


class HistoryItem(BaseModel):
    """One owned submission on the past-coaching list."""

    id: str
    created_at: str
    expires_at: str
    status: PublicStatus
    step: PublicStep
    display_status: DisplayStatus
    display_name: str | None = None
    outcome: CoachingOutcome | None = None
    # Pinned coaching path. Legacy null pins expose as unit_v1.
    coaching_pipeline: CoachingPipeline = "unit_v1"
    battle_mode_id: str | None = None
    stage_id: str | None = None
    # Moments the completed review lists; None until complete.
    moment_count: int | None = None


class PublicConfig(BaseModel):
    """Values the submit page needs. Secrets are not included.

    ``max_video_bytes`` is null for an administrator, who has no size cap.
    ``retention_days`` is the expiry a new submission from this session gets:
    the guest value, or the account value when logged in.
    """

    turnstile_site_key: str | None = None
    dev_mode: bool = False
    review_codes_enabled: bool = False
    max_video_bytes: int | None = None
    max_duration_seconds: int
    retention_days: int
    feedback: bool = False
    price_cents: int | None = None
    currency: str | None = None
    pricing_version: int | None = None
    payment_required: bool = False
