"""Retry a failed uploaded-video submission when vision output is already on disk."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from public_site.accounts import Account
from public_site.errors import RequestRejected
from public_site.models import Submission
from public_site.settings import PublicSettings
from public_site.service import SubmissionService
from public_site.store import PublicStore, utc_now
from public_site.worker import detected_game_language

RETRY_RUNNING = (
    "Analysis is still stopping for this submission. Try again in a moment."
)
RETRY_NOTE_REQUIRED = "A note is required to retry this submission."
RETRY_NOT_FAILED = (
    "Only a failed submission with a completed vision manifest can be retried here."
)
RETRY_NOT_UPLOAD = "Review-code retries belong on the Recordings page."
RETRY_SOURCE_MISSING = (
    "Storage no longer holds the uploaded video for this submission."
)


def expected_analysis_dir(settings: PublicSettings, submission_id: str) -> Path:
    """Canonical on-disk analysis directory for one public submission."""
    return settings.root / "analysis" / submission_id


def vision_resume_eligible(settings: PublicSettings, submission: Submission | None) -> bool:
    """True when analyze finished and left a readable game language in the manifest."""
    if submission is None:
        return False
    if submission.input_type != "video" or submission.status != "failed":
        return False
    analysis = expected_analysis_dir(settings, submission.id)
    bound = submission.analysis_dir
    if bound:
        try:
            if Path(bound).resolve() != analysis.resolve():
                return False
        except OSError:
            return False
    return detected_game_language(analysis) is not None


def submission_retry_snapshot(
    settings: PublicSettings, submission: Submission | None
) -> dict[str, object] | None:
    """Operator-facing retry facts without filesystem paths."""
    if submission is None:
        return None
    return {
        "status": submission.status,
        "input_type": submission.input_type,
        "step": submission.step,
        "resume_vision": vision_resume_eligible(settings, submission),
    }


def retry_failed_upload(
    *,
    settings: PublicSettings,
    service: SubmissionService,
    submission_id: str,
    actor: Account,
    note: str,
    is_running: Callable[[str], bool],
    wake: Callable[[], None],
) -> Submission:
    """Requeue a failed upload without clearing an existing vision manifest."""
    del actor  # reserved for a future audit row; the note is the operator record today.
    text = note.strip()
    if not text:
        raise RequestRejected(400, RETRY_NOTE_REQUIRED)
    store = service.store
    with store.claim_guard():
        if is_running(submission_id):
            raise RequestRejected(409, RETRY_RUNNING)
        current = store.get(submission_id)
        if current is None:
            raise RequestRejected(404, "Submission not found.")
        if current.input_type != "video":
            raise RequestRejected(409, RETRY_NOT_UPLOAD)
        if not vision_resume_eligible(settings, current):
            raise RequestRejected(409, RETRY_NOT_FAILED)
        video = store.get_video(submission_id)
        if video is None or not video.object_key:
            raise RequestRejected(409, RETRY_SOURCE_MISSING)
        try:
            stat = service.storage.head(video.object_key)
        except OSError as exc:
            raise RequestRejected(
                503, "Storage could not be checked. Try again."
            ) from exc
        if stat is None or stat.size_bytes != video.size_bytes:
            raise RequestRejected(409, RETRY_SOURCE_MISSING)
        analysis_dir = str(expected_analysis_dir(settings, submission_id))
        queued = store.requeue_failed_preserve_analysis(submission_id, analysis_dir, utc_now())
        if queued is None:
            raise RequestRejected(409, RETRY_NOT_FAILED)
    wake()
    return queued