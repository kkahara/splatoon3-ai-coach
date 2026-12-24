"""PostgreSQL-only durable storage for validated match-v2 reports.

This path never uploads ``coach_match`` artifacts or moment media to R2. When
``ReportStore`` is not configured, the caller keeps using the on-disk
``coach_match/report.json`` (local/dev only).
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from public_site.history import match_identity
from public_site.models import Submission
from public_site.report_store import PublishedReport, ReportStore, StaleAttemptError
from splatoon3_ai_coach.coach.match_report import MatchCoachingReport
from splatoon3_ai_coach.coach.match_shadow import (
    COACH_MATCH_DIRNAME,
    EXECUTION_FILENAME,
    REPORT_FILENAME,
    MatchExecutionRecord,
)

MATCH_PROJECTION = "match_v2"
_LEASE_SECONDS = 600


class MatchPersistError(RuntimeError):
    """The match report could not be written or verified in PostgreSQL."""


def match_report_envelope(
    report: MatchCoachingReport | Mapping[str, Any],
    *,
    validation: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the closed match-v2 ``result_json`` envelope."""
    if isinstance(report, MatchCoachingReport):
        payload = report.model_dump(mode="json")
    else:
        payload = dict(report)
    envelope: dict[str, Any] = {"projection": MATCH_PROJECTION, "report": payload}
    if validation is not None:
        envelope["validation"] = dict(validation)
    return envelope


def is_match_envelope(value: object) -> bool:
    """True when ``value`` is a match-v2 projection envelope with a report object."""
    if not isinstance(value, dict):
        return False
    if value.get("projection") != MATCH_PROJECTION:
        return False
    return isinstance(value.get("report"), dict)


def load_validated_match_report(analysis_dir: Path) -> MatchCoachingReport:
    """Parse ``coach_match/report.json`` as an ``m4d-1`` report (schema only)."""
    path = Path(analysis_dir) / COACH_MATCH_DIRNAME / REPORT_FILENAME
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise MatchPersistError("match report file is missing") from exc
    try:
        return MatchCoachingReport.model_validate_json(raw)
    except Exception as exc:  # noqa: BLE001 — surface as persist failure
        raise MatchPersistError("match report is not a valid m4d-1 object") from exc


def load_match_report_from_envelope(
    value: object,
) -> MatchCoachingReport | None:
    """Parse a durable match-v2 ``result_json`` envelope for API serving.

    Returns ``None`` when the value is not a match envelope or the inner report
    fails ``MatchCoachingReport`` validation. Never invents an empty report.
    """
    if not is_match_envelope(value):
        return None
    assert isinstance(value, dict)
    try:
        return MatchCoachingReport.model_validate(value["report"])
    except Exception:  # noqa: BLE001 — invalid payloads stay unserved
        return None


def load_match_report_from_disk(analysis_dir: Path | None) -> MatchCoachingReport | None:
    """Load a local ``coach_match/report.json`` for the no-ReportStore path."""
    if analysis_dir is None:
        return None
    try:
        return load_validated_match_report(Path(analysis_dir))
    except MatchPersistError:
        return None


def match_report_quality_from_envelope(value: object) -> str:
    """Return the persisted report-quality marker, defaulting legacy data to full."""
    if not isinstance(value, dict):
        return "full"
    validation = value.get("validation")
    if not isinstance(validation, dict):
        return "full"
    return "partial" if validation.get("status") == "partial" else "full"


def match_report_quality_from_disk(analysis_dir: Path | None) -> str:
    """Read partial/full quality from the matching execution record when present."""
    if analysis_dir is None:
        return "full"
    path = Path(analysis_dir) / COACH_MATCH_DIRNAME / EXECUTION_FILENAME
    try:
        record = MatchExecutionRecord.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "full"
    return "partial" if record.outcome == "report_partial" else "full"


def persist_match_report(
    report_store: ReportStore,
    *,
    submission: Submission,
    analysis_dir: Path,
    source_object_key: str | None,
    source_upload_expires_at: datetime | None,
    now: datetime | None = None,
) -> PublishedReport:
    """Lease a fenced attempt and commit the match envelope to PostgreSQL.

    Returns only after ``publication_state == 'verified'`` and the stored
    ``result_json`` is a match-v2 envelope. Raises ``MatchPersistError`` or
    ``StaleAttemptError`` on failure. Never uploads to R2.
    """
    clock = now or datetime.now(UTC)
    report = load_validated_match_report(analysis_dir)
    envelope = match_report_envelope(
        report,
        validation=_match_report_validation_metadata(analysis_dir, report),
    )
    expires_at = _parse_utc(submission.expires_at)
    report_store.ensure_match_pending(
        submission.id,
        source_object_key=source_object_key,
        source_upload_expires_at=source_upload_expires_at,
        expires_at=expires_at,
        now=clock,
    )
    run_id = str(uuid.uuid4())
    lease = report_store.lease_attempt(
        submission.id,
        run_id,
        clock + timedelta(seconds=_LEASE_SECONDS),
        clock,
    )
    if lease is None:
        raise MatchPersistError("could not lease a match publication attempt")
    battle_mode_id, stage_id = match_identity(str(analysis_dir))
    try:
        committed = report_store.commit_match_verified(
            submission.id,
            run_id=lease.attempt_run_id,
            generation=lease.generation,
            outcome="coached",
            battle_mode_id=battle_mode_id,
            stage_id=stage_id,
            moment_count=0,
            result_json=envelope,
            published_at=clock,
            expires_at=expires_at,
            now=clock,
        )
    except StaleAttemptError:
        raise
    except Exception as exc:  # noqa: BLE001 — wrap driver errors for the worker
        raise MatchPersistError("match report commit failed") from exc
    verified = _require_verified_match(report_store, submission.id, envelope)
    if verified.active_run_id != committed.active_run_id:
        raise MatchPersistError("match report verification mismatched active run")
    return verified


def _match_report_validation_metadata(
    analysis_dir: Path,
    report: MatchCoachingReport,
) -> dict[str, Any]:
    """Store report quality only; rejected prose stays in protected diagnostics."""
    path = Path(analysis_dir) / COACH_MATCH_DIRNAME / EXECUTION_FILENAME
    try:
        record = MatchExecutionRecord.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"status": "full"}
    if record.outcome == "success":
        return {"status": "full"}
    if record.outcome != "report_partial":
        raise MatchPersistError("match report execution outcome is not publishable")
    if (
        record.accepted_claim_count is None
        or record.accepted_claim_count <= 0
        or record.rejected_claim_count is None
        or record.rejected_claim_count <= 0
        or not record.report_sha256
    ):
        raise MatchPersistError("partial match report metadata is incomplete")
    report_path = Path(analysis_dir) / COACH_MATCH_DIRNAME / REPORT_FILENAME
    try:
        actual_sha256 = hashlib.sha256(report_path.read_bytes()).hexdigest()
    except OSError as exc:
        raise MatchPersistError("partial match report file is missing") from exc
    if actual_sha256 != record.report_sha256:
        raise MatchPersistError("partial match report hash does not match execution")
    return {
        "status": "partial",
        "accepted_claim_count": record.accepted_claim_count,
        "rejected_claim_count": record.rejected_claim_count,
        "report_sha256": record.report_sha256,
    }


def _require_verified_match(
    report_store: ReportStore,
    submission_id: str,
    expected: Mapping[str, Any],
) -> PublishedReport:
    row = report_store.get(submission_id)
    if row is None:
        raise MatchPersistError("match report row missing after commit")
    if row.publication_state != "verified":
        raise MatchPersistError("match report is not verified after commit")
    if row.storage_provider != "postgres":
        raise MatchPersistError("match report storage_provider is not postgres")
    if row.bucket is not None or row.bundle_key is not None or row.bundle_sha256 is not None:
        raise MatchPersistError("match report has unexpected R2 metadata")
    if not is_match_envelope(row.result_json):
        raise MatchPersistError("match report envelope missing after commit")
    assert row.result_json is not None
    if row.result_json.get("projection") != expected.get("projection"):
        raise MatchPersistError("match report projection mismatch after commit")
    return row


def _parse_utc(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)
