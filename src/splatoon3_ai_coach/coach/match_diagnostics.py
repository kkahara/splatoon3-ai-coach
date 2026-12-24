"""Local diagnostic retention for invalid match-coaching reports.

Persistence is best-effort. A store or cleanup failure never changes the
coaching outcome. Raw completions stay in the protected diagnostic root;
ordinary logs and sanitized summaries omit coaching prose.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from loguru import logger
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from splatoon3_ai_coach.coach.match_payload import PayloadFormat
from splatoon3_ai_coach.coach.match_report import MatchReportValidationError
from splatoon3_ai_coach.coach.match_report_time import PlayerTimeValidationError

RAW_RETENTION = timedelta(days=7)
SUMMARY_RETENTION = timedelta(days=90)
DIR_MODE = 0o700
FILE_MODE = 0o600
_CAPTURE_ID = re.compile(r"^[0-9a-f]{32}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_RAW_NAME = re.compile(r"^([0-9a-f]{32})\.raw\.txt$")
_SIDECAR_NAME = re.compile(r"^([0-9a-f]{32})\.sidecar\.json$")
_SUMMARY_NAME = re.compile(r"^([0-9a-f]{32})\.summary\.json$")

ValidationReasonCode = Literal[
    "not_json",
    "not_object",
    "response_not_string",
    "schema_invalid",
    "unknown_alias",
    "unknown_knowledge_id",
    "knowledge_grounding_mismatch",
    "unlabeled_time",
    "match_time_not_on_cited_hud_clock",
    "video_time_not_on_cited_evidence",
    "video_time_when_hud_clock_exists",
    "duration_not_on_cited_evidence",
    "death_not_on_cited_evidence",
    "ambiguous_death_clock_ownership",
    "no_supported_claims",
]
RootCauseClassification = Literal[
    "citation_omission",
    "validator_false_positive",
    "unsupported_claim",
    "insufficient_evidence",
    "output_not_json",
]
TIME_REASON_CODES = frozenset(
    {
        "unlabeled_time",
        "match_time_not_on_cited_hud_clock",
        "video_time_not_on_cited_evidence",
        "video_time_when_hud_clock_exists",
        "duration_not_on_cited_evidence",
        "death_not_on_cited_evidence",
        "ambiguous_death_clock_ownership",
    }
)


class DiagnosticStoreError(RuntimeError):
    """A diagnostic write, schema, permission, or path check failed."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class DiagnosticRejection(BaseModel):
    """Closed validation facts extracted from one invalid completion."""

    model_config = ConfigDict(extra="forbid")

    validation_reason_code: ValidationReasonCode
    statement_site: str | None = None
    sentence_index: int | None = Field(default=None, ge=0)
    temporal_expression: str | None = None
    cited_aliases: list[str] = Field(default_factory=list)


class DiagnosticRawSidecar(BaseModel):
    """Closed sidecar stored beside one protected raw completion."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["diagnostic-raw-sidecar-v1"]
    capture_id: str
    captured_at: str
    analysis_id: str
    payload_format: PayloadFormat
    prompt_version: str
    system_prompt_sha256: str
    user_prompt_sha256: str
    provider: str | None
    model: str | None
    outcome: Literal["report_invalid"]
    validation_reason_code: ValidationReasonCode
    statement_site: str | None
    temporal_expression: str | None
    cited_aliases: list[str]
    raw_bytes: int = Field(ge=0)
    raw_sha256: str

    @field_validator("capture_id")
    @classmethod
    def _capture_id_is_hex(cls, value: str) -> str:
        if not _CAPTURE_ID.fullmatch(value):
            raise ValueError("capture_id must be 32 lowercase hex characters")
        return value

    @field_validator("captured_at")
    @classmethod
    def _captured_at_is_utc(cls, value: str) -> str:
        return _require_utc_stamp(value)

    @field_validator("system_prompt_sha256", "user_prompt_sha256", "raw_sha256")
    @classmethod
    def _sha256_hex(cls, value: str) -> str:
        if not _SHA256.fullmatch(value):
            raise ValueError("sha256 must be 64 lowercase hex characters")
        return value


class DiagnosticSummary(BaseModel):
    """Closed sanitized summary. It stores no coaching prose."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["diagnostic-summary-v1"]
    capture_id: str
    captured_at: str
    analysis_id: str
    payload_format: PayloadFormat
    prompt_version: str
    system_prompt_sha256: str
    user_prompt_sha256: str
    provider: str | None
    model: str | None
    outcome: Literal["report_invalid"]
    validation_reason_code: ValidationReasonCode
    statement_site: str | None
    temporal_expression: str | None
    cited_aliases: list[str]
    raw_retained: bool
    raw_sha256: str | None
    root_cause_classification: RootCauseClassification | None

    @field_validator("capture_id")
    @classmethod
    def _capture_id_is_hex(cls, value: str) -> str:
        if not _CAPTURE_ID.fullmatch(value):
            raise ValueError("capture_id must be 32 lowercase hex characters")
        return value

    @field_validator("captured_at")
    @classmethod
    def _captured_at_is_utc(cls, value: str) -> str:
        return _require_utc_stamp(value)

    @field_validator("system_prompt_sha256", "user_prompt_sha256")
    @classmethod
    def _sha256_hex(cls, value: str) -> str:
        if not _SHA256.fullmatch(value):
            raise ValueError("sha256 must be 64 lowercase hex characters")
        return value

    @model_validator(mode="after")
    def _raw_hash_matches_retention(self) -> DiagnosticSummary:
        if self.raw_retained and not self.raw_sha256:
            raise ValueError("raw_retained requires raw_sha256")
        if not self.raw_retained and self.raw_sha256 is not None:
            raise ValueError("raw_sha256 must be null when raw is not retained")
        if self.raw_sha256 is not None and not _SHA256.fullmatch(self.raw_sha256):
            raise ValueError("sha256 must be 64 lowercase hex characters")
        return self


class PartialDiagnosticRawSidecar(BaseModel):
    """Protected raw-completion metadata for a partially published report."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["diagnostic-raw-sidecar-v2"]
    capture_id: str
    captured_at: str
    analysis_id: str
    payload_format: PayloadFormat
    prompt_version: str
    system_prompt_sha256: str
    user_prompt_sha256: str
    provider: str | None
    model: str | None
    outcome: Literal["report_partial"]
    rejections: list[DiagnosticRejection] = Field(min_length=1)
    accepted_claim_count: int = Field(ge=0)
    rejected_claim_count: int = Field(ge=1)
    normalized_report_sha256: str
    raw_bytes: int = Field(ge=0)
    raw_sha256: str

    @field_validator("capture_id")
    @classmethod
    def _capture_id_is_hex(cls, value: str) -> str:
        if not _CAPTURE_ID.fullmatch(value):
            raise ValueError("capture_id must be 32 lowercase hex characters")
        return value

    @field_validator("captured_at")
    @classmethod
    def _captured_at_is_utc(cls, value: str) -> str:
        return _require_utc_stamp(value)

    @field_validator(
        "system_prompt_sha256",
        "user_prompt_sha256",
        "normalized_report_sha256",
        "raw_sha256",
    )
    @classmethod
    def _sha256_hex(cls, value: str) -> str:
        if not _SHA256.fullmatch(value):
            raise ValueError("sha256 must be 64 lowercase hex characters")
        return value


class PartialDiagnosticSummary(BaseModel):
    """Sanitized summary for a partially published report."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["diagnostic-summary-v2"]
    capture_id: str
    captured_at: str
    analysis_id: str
    payload_format: PayloadFormat
    prompt_version: str
    system_prompt_sha256: str
    user_prompt_sha256: str
    provider: str | None
    model: str | None
    outcome: Literal["report_partial"]
    primary_validation_reason_code: ValidationReasonCode
    rejections: list[DiagnosticRejection] = Field(min_length=1)
    accepted_claim_count: int = Field(ge=0)
    rejected_claim_count: int = Field(ge=1)
    normalized_report_sha256: str
    raw_retained: bool
    raw_sha256: str | None
    root_cause_classification: RootCauseClassification | None

    @field_validator("capture_id")
    @classmethod
    def _capture_id_is_hex(cls, value: str) -> str:
        if not _CAPTURE_ID.fullmatch(value):
            raise ValueError("capture_id must be 32 lowercase hex characters")
        return value

    @field_validator("captured_at")
    @classmethod
    def _captured_at_is_utc(cls, value: str) -> str:
        return _require_utc_stamp(value)

    @field_validator(
        "system_prompt_sha256",
        "user_prompt_sha256",
        "normalized_report_sha256",
    )
    @classmethod
    def _sha256_hex(cls, value: str) -> str:
        if not _SHA256.fullmatch(value):
            raise ValueError("sha256 must be 64 lowercase hex characters")
        return value

    @model_validator(mode="after")
    def _raw_hash_matches_retention(self) -> PartialDiagnosticSummary:
        if self.raw_retained and not self.raw_sha256:
            raise ValueError("raw_retained requires raw_sha256")
        if not self.raw_retained and self.raw_sha256 is not None:
            raise ValueError("raw_sha256 must be null when raw is not retained")
        if self.raw_sha256 is not None and not _SHA256.fullmatch(self.raw_sha256):
            raise ValueError("raw_sha256 must be 64 lowercase hex characters")
        return self


def classify_validation_error(exc: MatchReportValidationError) -> DiagnosticRejection:
    """Map one validator error onto the closed diagnostic reason codes."""
    cause = exc.__cause__
    if isinstance(cause, PlayerTimeValidationError):
        return _time_rejection(cause)
    message = str(exc)
    mapped = _STATIC_REASON_CODES.get(message)
    if mapped is not None:
        return DiagnosticRejection(validation_reason_code=mapped)
    if message.startswith("match report schema is invalid"):
        return DiagnosticRejection(validation_reason_code="schema_invalid")
    if message.startswith("unknown alias in "):
        site, aliases = _parse_unknown_alias(message)
        return DiagnosticRejection(
            validation_reason_code="unknown_alias",
            statement_site=site,
            cited_aliases=aliases,
        )
    if message.startswith("knowledge id is not in the context:"):
        return DiagnosticRejection(validation_reason_code="unknown_knowledge_id")
    if message.startswith("knowledge_grounding must be "):
        return DiagnosticRejection(
            validation_reason_code="knowledge_grounding_mismatch"
        )
    raise DiagnosticStoreError("unmapped_validation_reason")


_STATIC_REASON_CODES: dict[str, ValidationReasonCode] = {
    "match report is not JSON": "not_json",
    "match report JSON must be an object": "not_object",
    "match report response must be a string": "response_not_string",
    "match report has no supported player-facing claims": "no_supported_claims",
}


def sanitized_validation_log(rejection: DiagnosticRejection) -> str:
    """Return a log line with reason, site, expression, and aliases only."""
    aliases = ",".join(rejection.cited_aliases) if rejection.cited_aliases else "(none)"
    site = rejection.statement_site or "(none)"
    expression = rejection.temporal_expression or "(none)"
    return (
        f"match report invalid: reason={rejection.validation_reason_code}; "
        f"statement={site}; temporal_expression={expression}; "
        f"cited_aliases={aliases}"
    )


def complete_prompt_hashes(
    prompt_hashes: dict[str, str],
    *,
    system_prompt: str | None = None,
    user_prompt: str | None = None,
) -> dict[str, str]:
    """Fill missing diagnostic prompt hashes from the strings actually sent.

    Provider hash maps that omit ``system_prompt_sha256`` or
    ``user_prompt_sha256`` must not block raw-completion capture when the
    caller still has those prompt strings.
    """
    completed = dict(prompt_hashes)
    if system_prompt is not None and not _is_sha256(
        completed.get("system_prompt_sha256")
    ):
        completed["system_prompt_sha256"] = hashlib.sha256(
            system_prompt.encode("utf-8")
        ).hexdigest()
    if user_prompt is not None and not _is_sha256(completed.get("user_prompt_sha256")):
        completed["user_prompt_sha256"] = hashlib.sha256(
            user_prompt.encode("utf-8")
        ).hexdigest()
    return completed


def persist_invalid_report(
    root: Path,
    *,
    analysis_dir: Path,
    raw: str,
    analysis_id: str,
    payload_format: PayloadFormat,
    prompt_version: str,
    prompt_hashes: dict[str, str],
    provider: str | None,
    model: str | None,
    rejection: DiagnosticRejection,
    captured_at: datetime | None = None,
    system_prompt: str | None = None,
    user_prompt: str | None = None,
) -> str:
    """Write the protected raw completion, sidecar, and sanitized summary.

    Returns the capture id. Raises ``DiagnosticStoreError`` on any failure.
    A failed write leaves no partial record for that capture.
    """
    _reject_analysis_overlap(root, analysis_dir)
    ensure_private_root(root)
    capture_id, raw_bytes, sidecar, summary = _build_capture_models(
        raw=raw,
        analysis_id=analysis_id,
        payload_format=payload_format,
        prompt_version=prompt_version,
        prompt_hashes=complete_prompt_hashes(
            prompt_hashes,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
        ),
        provider=provider,
        model=model,
        rejection=rejection,
        captured_at=captured_at,
    )
    _write_capture_files(root, capture_id, raw_bytes, sidecar, summary)
    return capture_id


def persist_invalid_report_best_effort(
    root: Path | None,
    *,
    analysis_dir: Path,
    raw: str,
    analysis_id: str,
    payload_format: PayloadFormat,
    prompt_version: str,
    prompt_hashes: dict[str, str],
    provider: str | None,
    model: str | None,
    rejection: DiagnosticRejection,
    system_prompt: str | None = None,
    user_prompt: str | None = None,
) -> str | None:
    """Persist diagnostics if a root is configured. Never raises to the caller."""
    if root is None:
        return None
    try:
        return persist_invalid_report(
            root,
            analysis_dir=analysis_dir,
            raw=raw,
            analysis_id=analysis_id,
            payload_format=payload_format,
            prompt_version=prompt_version,
            prompt_hashes=prompt_hashes,
            provider=provider,
            model=model,
            rejection=rejection,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
        )
    except DiagnosticStoreError as exc:
        logger.warning("diagnostic persistence failed: {}", exc.code)
    except Exception:
        logger.warning("diagnostic persistence failed: {}", "write_failed")
    return None


def persist_partial_report(
    root: Path,
    *,
    analysis_dir: Path,
    raw: str,
    analysis_id: str,
    payload_format: PayloadFormat,
    prompt_version: str,
    prompt_hashes: dict[str, str],
    provider: str | None,
    model: str | None,
    rejections: list[DiagnosticRejection],
    accepted_claim_count: int,
    report_sha256: str,
    captured_at: datetime | None = None,
    system_prompt: str | None = None,
    user_prompt: str | None = None,
) -> str:
    """Persist one raw completion and every rejected claim for a partial report."""
    _reject_analysis_overlap(root, analysis_dir)
    ensure_private_root(root)
    capture_id, raw_bytes, sidecar, summary = _build_partial_capture_models(
        raw=raw,
        analysis_id=analysis_id,
        payload_format=payload_format,
        prompt_version=prompt_version,
        prompt_hashes=complete_prompt_hashes(
            prompt_hashes,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
        ),
        provider=provider,
        model=model,
        rejections=rejections,
        accepted_claim_count=accepted_claim_count,
        report_sha256=report_sha256,
        captured_at=captured_at,
    )
    _write_capture_files(root, capture_id, raw_bytes, sidecar, summary)
    return capture_id


def persist_partial_report_best_effort(
    root: Path | None,
    *,
    analysis_dir: Path,
    raw: str,
    analysis_id: str,
    payload_format: PayloadFormat,
    prompt_version: str,
    prompt_hashes: dict[str, str],
    provider: str | None,
    model: str | None,
    rejections: list[DiagnosticRejection],
    accepted_claim_count: int,
    report_sha256: str,
    system_prompt: str | None = None,
    user_prompt: str | None = None,
) -> str | None:
    """Persist partial-report diagnostics without changing the report outcome."""
    if root is None or not rejections:
        return None
    try:
        return persist_partial_report(
            root,
            analysis_dir=analysis_dir,
            raw=raw,
            analysis_id=analysis_id,
            payload_format=payload_format,
            prompt_version=prompt_version,
            prompt_hashes=prompt_hashes,
            provider=provider,
            model=model,
            rejections=rejections,
            accepted_claim_count=accepted_claim_count,
            report_sha256=report_sha256,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
        )
    except DiagnosticStoreError as exc:
        logger.warning("diagnostic persistence failed: {}", exc.code)
    except Exception:
        logger.warning("diagnostic persistence failed: {}", "write_failed")
    return None


def cleanup_diagnostics(root: Path, *, now: datetime | None = None) -> None:
    """Delete expired raw files, sidecars, and summaries under ``root``."""
    if not root.exists():
        return
    ensure_private_root(root, create=False)
    current = (now or datetime.now(UTC)).astimezone(UTC)
    failed = False
    for capture_id, files in _group_capture_files(_list_root_names(root)).items():
        try:
            _cleanup_one_capture(root, capture_id, files, current)
        except DiagnosticStoreError:
            failed = True
        except (OSError, ValueError, json.JSONDecodeError, UnicodeError):
            logger.warning(
                "diagnostic cleanup failed: {} class={} age_days={}",
                "cleanup_failed",
                "raw",
                "unknown",
            )
            failed = True
    if failed:
        raise DiagnosticStoreError("cleanup_failed")


def cleanup_diagnostics_best_effort(
    root: Path | None, *, now: datetime | None = None
) -> None:
    """Run cleanup if a root is configured. Never raises to the caller."""
    if root is None:
        return
    try:
        cleanup_diagnostics(root, now=now)
    except DiagnosticStoreError as exc:
        logger.warning("diagnostic cleanup failed: {}", exc.code)
    except Exception:
        logger.warning("diagnostic cleanup failed: {}", "cleanup_failed")


def ensure_private_root(root: Path, *, create: bool = True) -> Path:
    """Create or check the diagnostic root with ``0700`` and no symlinks."""
    absolute = root if root.is_absolute() else root.absolute()
    _reject_symlink_components(absolute)
    if not absolute.exists():
        if not create:
            raise DiagnosticStoreError("missing_root")
        _mkdir_private_parents(absolute)
    _reject_symlink_components(absolute)
    if not absolute.is_dir() or absolute.is_symlink():
        raise DiagnosticStoreError("symlink_rejected")
    _require_mode(absolute, DIR_MODE, "permission_denied")
    return absolute


def _time_rejection(cause: PlayerTimeValidationError) -> DiagnosticRejection:
    reason = cause.reason
    if reason not in TIME_REASON_CODES:
        raise DiagnosticStoreError("unmapped_validation_reason")
    return DiagnosticRejection(
        validation_reason_code=reason,  # type: ignore[arg-type]
        statement_site=cause.statement,
        temporal_expression=cause.temporal_expression,
        cited_aliases=list(cause.cited_aliases),
    )


def _parse_unknown_alias(message: str) -> tuple[str | None, list[str]]:
    prefix = "unknown alias in "
    rest = message[len(prefix) :]
    site, _, joined = rest.partition(": ")
    aliases = [item.strip() for item in joined.split(",") if item.strip()]
    return (site or None), aliases


def _require_analysis_id(analysis_id: str) -> str:
    if not analysis_id or "/" in analysis_id or "\\" in analysis_id:
        raise DiagnosticStoreError("schema_invalid")
    return analysis_id


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and bool(_SHA256.fullmatch(value))


def _require_hash(hashes: dict[str, str], key: str) -> str:
    value = hashes.get(key)
    if not _is_sha256(value):
        raise DiagnosticStoreError("schema_invalid")
    return value


def _require_utc_stamp(value: str) -> str:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("captured_at must be an ISO-8601 UTC timestamp") from exc
    if parsed.tzinfo is None:
        raise ValueError("captured_at must include a UTC offset")
    return value


def _canonical_model_bytes(model: BaseModel) -> bytes:
    payload = model.model_dump(mode="json")
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return encoded.encode("utf-8")


def _build_capture_models(
    *,
    raw: str,
    analysis_id: str,
    payload_format: PayloadFormat,
    prompt_version: str,
    prompt_hashes: dict[str, str],
    provider: str | None,
    model: str | None,
    rejection: DiagnosticRejection,
    captured_at: datetime | None,
) -> tuple[str, bytes, DiagnosticRawSidecar, DiagnosticSummary]:
    capture_id = secrets.token_hex(16)
    stamp = (captured_at or datetime.now(UTC)).astimezone(UTC).isoformat()
    raw_bytes = raw.encode("utf-8")
    raw_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    shared = {
        "capture_id": capture_id,
        "captured_at": stamp,
        "analysis_id": _require_analysis_id(analysis_id),
        "payload_format": payload_format,
        "prompt_version": prompt_version,
        "system_prompt_sha256": _require_hash(prompt_hashes, "system_prompt_sha256"),
        "user_prompt_sha256": _require_hash(prompt_hashes, "user_prompt_sha256"),
        "provider": provider,
        "model": model,
        "outcome": "report_invalid",
        "validation_reason_code": rejection.validation_reason_code,
        "statement_site": rejection.statement_site,
        "temporal_expression": rejection.temporal_expression,
        "cited_aliases": list(rejection.cited_aliases),
    }
    try:
        sidecar = DiagnosticRawSidecar(
            schema_version="diagnostic-raw-sidecar-v1",
            raw_bytes=len(raw_bytes),
            raw_sha256=raw_sha256,
            **shared,
        )
        summary = DiagnosticSummary(
            schema_version="diagnostic-summary-v1",
            raw_retained=True,
            raw_sha256=raw_sha256,
            root_cause_classification=None,
            **shared,
        )
    except ValidationError as exc:
        raise DiagnosticStoreError("schema_invalid") from exc
    return capture_id, raw_bytes, sidecar, summary


def _build_partial_capture_models(
    *,
    raw: str,
    analysis_id: str,
    payload_format: PayloadFormat,
    prompt_version: str,
    prompt_hashes: dict[str, str],
    provider: str | None,
    model: str | None,
    rejections: list[DiagnosticRejection],
    accepted_claim_count: int,
    report_sha256: str,
    captured_at: datetime | None,
) -> tuple[str, bytes, PartialDiagnosticRawSidecar, PartialDiagnosticSummary]:
    capture_id = secrets.token_hex(16)
    stamp = (captured_at or datetime.now(UTC)).astimezone(UTC).isoformat()
    raw_bytes = raw.encode("utf-8")
    raw_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    shared = {
        "capture_id": capture_id,
        "captured_at": stamp,
        "analysis_id": _require_analysis_id(analysis_id),
        "payload_format": payload_format,
        "prompt_version": prompt_version,
        "system_prompt_sha256": _require_hash(prompt_hashes, "system_prompt_sha256"),
        "user_prompt_sha256": _require_hash(prompt_hashes, "user_prompt_sha256"),
        "provider": provider,
        "model": model,
        "outcome": "report_partial",
        "rejections": list(rejections),
        "accepted_claim_count": accepted_claim_count,
        "rejected_claim_count": len(rejections),
        "normalized_report_sha256": _require_hash(
            {"normalized_report_sha256": report_sha256},
            "normalized_report_sha256",
        ),
    }
    try:
        sidecar = PartialDiagnosticRawSidecar(
            schema_version="diagnostic-raw-sidecar-v2",
            raw_bytes=len(raw_bytes),
            raw_sha256=raw_sha256,
            **shared,
        )
        summary = PartialDiagnosticSummary(
            schema_version="diagnostic-summary-v2",
            primary_validation_reason_code=rejections[0].validation_reason_code,
            raw_retained=True,
            raw_sha256=raw_sha256,
            root_cause_classification=None,
            **shared,
        )
    except (IndexError, ValidationError) as exc:
        raise DiagnosticStoreError("schema_invalid") from exc
    return capture_id, raw_bytes, sidecar, summary


def _write_capture_files(
    root: Path,
    capture_id: str,
    raw_bytes: bytes,
    sidecar: DiagnosticRawSidecar | PartialDiagnosticRawSidecar,
    summary: DiagnosticSummary | PartialDiagnosticSummary,
) -> None:
    written: list[Path] = []
    try:
        written.append(_write_private_bytes(root, f"{capture_id}.raw.txt", raw_bytes))
        written.append(
            _write_private_bytes(
                root, f"{capture_id}.sidecar.json", _canonical_model_bytes(sidecar)
            )
        )
        written.append(
            _write_private_bytes(
                root, f"{capture_id}.summary.json", _canonical_model_bytes(summary)
            )
        )
    except Exception as exc:
        _discard_partial(written)
        if isinstance(exc, DiagnosticStoreError):
            raise
        raise DiagnosticStoreError("write_failed") from exc


def _reject_analysis_overlap(root: Path, analysis_dir: Path) -> None:
    root_resolved = root.absolute()
    analysis_resolved = Path(analysis_dir).absolute()
    try:
        root_resolved.relative_to(analysis_resolved)
    except ValueError:
        return
    raise DiagnosticStoreError("path_escape")


def _reject_symlink_components(path: Path) -> None:
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current = current / part
        if current.exists() and current.is_symlink():
            raise DiagnosticStoreError("symlink_rejected")


def _mkdir_private_parents(path: Path) -> None:
    missing: list[Path] = []
    current = path
    while not current.exists():
        missing.append(current)
        if current.parent == current:
            break
        current = current.parent
    for directory in reversed(missing):
        _reject_symlink_components(directory.parent)
        try:
            os.mkdir(directory, DIR_MODE)
        except FileExistsError:
            pass
        if directory.is_symlink() or not directory.is_dir():
            raise DiagnosticStoreError("symlink_rejected")
        _require_mode(directory, DIR_MODE, "permission_denied")


def _require_mode(path: Path, expected: int, code: str) -> None:
    mode = stat.S_IMODE(path.lstat().st_mode)
    if mode != expected:
        raise DiagnosticStoreError(code)


def _confined_path(root: Path, name: str) -> Path:
    if "/" in name or name in {".", ".."} or name.startswith("."):
        raise DiagnosticStoreError("path_escape")
    candidate = (root / name).absolute()
    try:
        candidate.relative_to(root.absolute())
    except ValueError as exc:
        raise DiagnosticStoreError("path_escape") from exc
    if candidate.exists() and candidate.is_symlink():
        raise DiagnosticStoreError("symlink_rejected")
    return candidate


def _write_private_bytes(root: Path, name: str, payload: bytes) -> Path:
    destination = _confined_path(root, name)
    temporary = _confined_path(root, f"{secrets.token_hex(8)}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(temporary, flags, FILE_MODE)
    try:
        _write_all(fd, payload)
        os.fsync(fd)
        if stat.S_IMODE(os.fstat(fd).st_mode) != FILE_MODE:
            raise DiagnosticStoreError("permission_denied")
    except Exception:
        os.close(fd)
        _unlink_quietly(temporary)
        raise
    os.close(fd)
    try:
        os.replace(temporary, destination)
    except Exception:
        _unlink_quietly(temporary)
        raise
    if destination.is_symlink():
        raise DiagnosticStoreError("symlink_rejected")
    _require_mode(destination, FILE_MODE, "permission_denied")
    return destination


def _write_all(fd: int, payload: bytes) -> None:
    view = memoryview(payload)
    while view:
        written = os.write(fd, view)
        if written <= 0:
            raise DiagnosticStoreError("write_failed")
        view = view[written:]


def _discard_partial(paths: list[Path]) -> None:
    for path in paths:
        _unlink_quietly(path)


def _unlink_quietly(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        return


def _list_root_names(root: Path) -> list[str]:
    names: list[str] = []
    with os.scandir(root) as entries:
        for entry in entries:
            if entry.is_symlink():
                raise DiagnosticStoreError("symlink_rejected")
            names.append(entry.name)
    return names


def _group_capture_files(names: list[str]) -> dict[str, dict[str, str]]:
    grouped: dict[str, dict[str, str]] = {}
    for name in names:
        for kind, pattern in (
            ("raw", _RAW_NAME),
            ("sidecar", _SIDECAR_NAME),
            ("summary", _SUMMARY_NAME),
        ):
            match = pattern.fullmatch(name)
            if match is None:
                continue
            grouped.setdefault(match.group(1), {})[kind] = name
    return grouped


def _cleanup_one_capture(
    root: Path,
    capture_id: str,
    files: dict[str, str],
    now: datetime,
) -> None:
    if not _CAPTURE_ID.fullmatch(capture_id):
        return
    captured_at = _capture_time(root, files)
    age = now - captured_at
    if age > RAW_RETENTION:
        _delete_if_present(root, files.get("raw"), "raw", age)
        _delete_if_present(root, files.get("sidecar"), "raw", age)
    if age > SUMMARY_RETENTION:
        _delete_if_present(root, files.get("summary"), "summary", age)


def _capture_time(root: Path, files: dict[str, str]) -> datetime:
    for kind in ("sidecar", "summary"):
        name = files.get(kind)
        if name is None:
            continue
        raw = _read_private_text(root, name)
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise DiagnosticStoreError("schema_invalid") from exc
        schema_version = (
            payload.get("schema_version") if isinstance(payload, dict) else None
        )
        model = {
            "diagnostic-raw-sidecar-v1": DiagnosticRawSidecar,
            "diagnostic-summary-v1": DiagnosticSummary,
            "diagnostic-raw-sidecar-v2": PartialDiagnosticRawSidecar,
            "diagnostic-summary-v2": PartialDiagnosticSummary,
        }.get(schema_version)
        if model is None:
            raise DiagnosticStoreError("schema_invalid")
        try:
            validated = model.model_validate(payload)
        except ValidationError as exc:
            raise DiagnosticStoreError("schema_invalid") from exc
        return datetime.fromisoformat(validated.captured_at).astimezone(UTC)
    raw_name = files.get("raw")
    if raw_name is None:
        raise DiagnosticStoreError("schema_invalid")
    return datetime.fromtimestamp(_confined_path(root, raw_name).stat().st_mtime, UTC)


def _read_private_text(root: Path, name: str) -> str:
    path = _confined_path(root, name)
    _require_mode(path, FILE_MODE, "permission_denied")
    return path.read_text(encoding="utf-8")


def _delete_if_present(
    root: Path, name: str | None, file_class: str, age: timedelta
) -> None:
    if name is None:
        return
    path = _confined_path(root, name)
    try:
        path.unlink()
    except FileNotFoundError:
        return
    except OSError as exc:
        age_days = max(0, int(age.total_seconds() // 86400))
        logger.warning(
            "diagnostic cleanup failed: {} class={} age_days={}",
            "cleanup_failed",
            file_class,
            age_days,
        )
        raise DiagnosticStoreError("cleanup_failed") from exc
