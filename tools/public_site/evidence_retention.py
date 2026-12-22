"""Copy the match evidence pack before publication and keep a hash record.

The record lives beside the copies and stays after those copies expire, so a
published report can still be shown to have been auditable. Logical artifact
names, sizes, and SHA-256 digests are stored. Paths and object keys are not.

A later coaching run writes a new execution directory. It does not replace an
earlier one.
"""

from __future__ import annotations

import re
import shutil
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from loguru import logger
from pydantic import BaseModel, Field

from public_site.retention_policy import RetentionPolicy
from public_site.storage import file_sha256

_ID = re.compile(r"^[0-9a-fA-F]{32}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_PACK = (
    "coach_match/context.json",
    "coach_match/report.json",
    "coach_match/execution.json",
    "game_flow.json",
)
_MANIFEST = "vision_manifest.json"
_SOURCE = "source_video"
_RECORD = "record.json"
CleanupArtifact = Literal["evidence_pack", "source_video", "vision_manifest"]
CleanupOutcome = Literal["removed", "already_absent"]


class EvidencePreservationError(RuntimeError):
    """The evidence pack or its retention record could not be sealed."""


class PreservedFile(BaseModel):
    """One retained artifact, identified by its logical name."""

    name: str
    size_bytes: int = Field(default=0, ge=0)
    sha256: str = ""
    preserved: bool


class CleanupLogEntry(BaseModel):
    """One expiration of a retained artifact. No paths and no error text."""

    at: str
    artifact: CleanupArtifact
    outcome: CleanupOutcome


class RetentionRecord(BaseModel):
    """Audit of what was sealed for one publication execution."""

    submission_id: str
    execution_id: str
    preserved_at: str
    verified_at: str | None = None
    evidence_pack_expires_at: str
    source_video_expires_at: str
    vision_manifest_expires_at: str
    files: list[PreservedFile]
    cleanup_log: list[CleanupLogEntry] = Field(default_factory=list)

    @property
    def evidence_complete(self) -> bool:
        """True when every evidence-pack file was copied and re-hashed."""
        preserved = {item.name for item in self.files if item.preserved}
        return all(name in preserved for name in _PACK)


@dataclass(frozen=True)
class SourceVideoSeal:
    """Intake identity of the source object while it is still stored."""

    size_bytes: int
    sha256: str | None
    present: bool


def preserve_match_evidence(
    root: Path,
    *,
    submission_id: str,
    analysis_dir: Path,
    policy: RetentionPolicy,
    now: datetime,
    source_video: SourceVideoSeal,
) -> RetentionRecord:
    """Copy the pack, verify the copies, and write the retention record.

    Raises ``EvidencePreservationError`` when preservation is required and a
    pack file is missing or its copy does not match, and when the record
    itself cannot be written.
    """
    try:
        record = _preserve_once(
            root,
            submission_id=submission_id,
            analysis_dir=analysis_dir,
            policy=policy,
            now=now,
            source_video=source_video,
        )
    except OSError as exc:
        raise EvidencePreservationError("evidence pack was not preserved") from exc
    if policy.evidence_preservation_required and not record.evidence_complete:
        raise EvidencePreservationError("evidence pack was not preserved")
    return record


def mark_publication_verified(
    root: Path,
    submission_id: str,
    execution_id: str,
    verified_at: datetime,
) -> RetentionRecord | None:
    """Stamp publication time once. File hashes and expirations stay as sealed."""
    record = _read_record(_execution_dir(root, submission_id, execution_id))
    if record is None or record.verified_at is not None:
        return record
    stamped = record.model_copy(update={"verified_at": _stamp(verified_at)})
    _write_record(_execution_dir(root, submission_id, execution_id), stamped)
    return stamped


def expire_retained_files(root: Path, now: datetime) -> None:
    """Delete evidence-pack and vision-manifest copies whose clocks have passed."""
    for record in _iter_records(root):
        directory = _execution_dir(root, record.submission_id, record.execution_id)
        updated = record
        if _due(record.evidence_pack_expires_at, now):
            updated = _expire_names(directory, updated, _PACK, "evidence_pack", now)
        if _due(record.vision_manifest_expires_at, now):
            updated = _expire_names(
                directory, updated, (_MANIFEST,), "vision_manifest", now
            )
        if updated is not record:
            _write_record(directory, updated)


def source_video_retain_until(root: Path, submission_id: str) -> datetime | None:
    """Source-video deadline for the newest verified publication."""
    record = _latest_verified(root, submission_id)
    if record is None:
        return None
    return _parse(record.source_video_expires_at)


def evidence_blocks_local_cleanup(root: Path, submission_id: str) -> str | None:
    """Hold the analysis directory when the verified pack was not fully sealed."""
    record = _latest_verified(root, submission_id)
    if record is None or record.evidence_complete:
        return None
    return "evidence_pack_incomplete"


def submissions_due_for_source_cleanup(root: Path, now: datetime) -> list[str]:
    """Verified publications whose source-video deadline has passed."""
    due: list[str] = []
    for submission_id in {record.submission_id for record in _iter_records(root)}:
        record = _latest_verified(root, submission_id)
        if record is None or _settled(record, "source_video"):
            continue
        if _due(record.source_video_expires_at, now):
            due.append(submission_id)
    return due


def note_source_video_cleanup(
    root: Path,
    submission_id: str,
    now: datetime,
    outcome: CleanupOutcome,
) -> None:
    """Append the source-video cleanup result to every unsettled execution."""
    for record in _iter_records(root):
        if record.submission_id != submission_id or _settled(record, "source_video"):
            continue
        directory = _execution_dir(root, record.submission_id, record.execution_id)
        _write_record(directory, _append_cleanup(record, "source_video", outcome, now))


def latest_record(root: Path, submission_id: str) -> RetentionRecord | None:
    """The newest sealed execution for one submission."""
    return _latest_by_submission(root).get(submission_id)


def _preserve_once(
    root: Path,
    *,
    submission_id: str,
    analysis_dir: Path,
    policy: RetentionPolicy,
    now: datetime,
    source_video: SourceVideoSeal,
) -> RetentionRecord:
    execution_id = uuid.uuid4().hex
    directory = _execution_dir(root, submission_id, execution_id)
    directory.mkdir(parents=True, exist_ok=False)
    names = (*_PACK, _MANIFEST)
    files = [_copy_named(analysis_dir, directory, name) for name in names]
    files.append(_seal_source(source_video))
    record = _new_record(
        submission_id, execution_id, policy, now, files
    )
    try:
        _write_record(directory, record)
    except OSError:
        shutil.rmtree(directory, ignore_errors=True)
        raise
    return record


def _new_record(
    submission_id: str,
    execution_id: str,
    policy: RetentionPolicy,
    now: datetime,
    files: list[PreservedFile],
) -> RetentionRecord:
    stamp = _stamp(now)
    return RetentionRecord(
        submission_id=submission_id,
        execution_id=execution_id,
        preserved_at=stamp,
        evidence_pack_expires_at=_stamp(policy.expires_at(now, policy.evidence_pack_days)),
        source_video_expires_at=_stamp(policy.expires_at(now, policy.source_video_days)),
        vision_manifest_expires_at=_stamp(
            policy.expires_at(now, policy.vision_manifest_days)
        ),
        files=files,
    )


def _copy_named(analysis_dir: Path, directory: Path, name: str) -> PreservedFile:
    source = analysis_dir / name
    dest = _contained(directory, name)
    if dest is None or not source.is_file():
        logger.warning("evidence file preserve failed role={}", name)
        return PreservedFile(name=name, preserved=False)
    try:
        sealed = _copy_verified(source, dest)
    except OSError:
        logger.warning("evidence file preserve failed role={}", name)
        return PreservedFile(name=name, preserved=False)
    if sealed is None:
        logger.warning("evidence file preserve failed role={}", name)
        return PreservedFile(name=name, preserved=False)
    size, digest = sealed
    return PreservedFile(name=name, size_bytes=size, sha256=digest, preserved=True)


def _copy_verified(source: Path, dest: Path) -> tuple[int, str] | None:
    if dest.exists():
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dest)
    size = dest.stat().st_size
    digest = file_sha256(dest)
    if size != source.stat().st_size or digest != file_sha256(source):
        dest.unlink(missing_ok=True)
        return None
    return size, digest


def _seal_source(source_video: SourceVideoSeal) -> PreservedFile:
    digest = source_video.sha256 or ""
    preserved = (
        source_video.present
        and source_video.size_bytes >= 0
        and _SHA.fullmatch(digest) is not None
    )
    if not preserved:
        return PreservedFile(name=_SOURCE, preserved=False)
    return PreservedFile(
        name=_SOURCE,
        size_bytes=source_video.size_bytes,
        sha256=digest,
        preserved=True,
    )


def _expire_names(
    directory: Path,
    record: RetentionRecord,
    names: tuple[str, ...],
    artifact: CleanupArtifact,
    now: datetime,
) -> RetentionRecord:
    if _settled(record, artifact):
        return record
    try:
        removed = _unlink_names(directory, names)
    except OSError as exc:
        logger.warning(
            "retention cleanup failed submission={} execution={} artifact={} ({})",
            record.submission_id,
            record.execution_id,
            artifact,
            type(exc).__name__,
        )
        return record
    outcome: CleanupOutcome = "removed" if removed else "already_absent"
    return _append_cleanup(record, artifact, outcome, now)


def _unlink_names(directory: Path, names: tuple[str, ...]) -> bool:
    removed = False
    for name in names:
        path = _contained(directory, name)
        if path is None or not path.is_file():
            continue
        path.unlink()
        removed = True
    coach = directory / "coach_match"
    if coach.is_dir() and not any(coach.iterdir()):
        coach.rmdir()
    return removed


def _append_cleanup(
    record: RetentionRecord,
    artifact: CleanupArtifact,
    outcome: CleanupOutcome,
    now: datetime,
) -> RetentionRecord:
    entry = CleanupLogEntry(at=_stamp(now), artifact=artifact, outcome=outcome)
    logger.info(
        "retention cleanup submission={} execution={} artifact={} outcome={}",
        record.submission_id,
        record.execution_id,
        artifact,
        outcome,
    )
    return record.model_copy(update={"cleanup_log": [*record.cleanup_log, entry]})


def _execution_dir(root: Path, submission_id: str, execution_id: str) -> Path:
    if _ID.fullmatch(submission_id) is None or _ID.fullmatch(execution_id) is None:
        raise ValueError("invalid retention id")
    return root / "retention" / submission_id / execution_id


def _contained(directory: Path, name: str) -> Path | None:
    parts = Path(name).parts
    if not parts or any(part in {"", ".", ".."} for part in parts):
        return None
    path = directory.joinpath(*parts)
    try:
        path.resolve().relative_to(directory.resolve())
    except ValueError:
        return None
    return path


def _write_record(directory: Path, record: RetentionRecord) -> None:
    path = directory / _RECORD
    temporary = path.with_name(f".{_RECORD}.tmp")
    temporary.write_text(record.model_dump_json(indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def _read_record(directory: Path) -> RetentionRecord | None:
    path = directory / _RECORD
    if not path.is_file():
        return None
    try:
        return RetentionRecord.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("retention record unreadable execution={}", directory.name)
        return None


def _iter_records(root: Path) -> list[RetentionRecord]:
    base = root / "retention"
    if not base.is_dir():
        return []
    records: list[RetentionRecord] = []
    for path in sorted(base.glob("*/*/record.json")):
        record = _read_record(path.parent)
        if record is not None:
            records.append(record)
    return records


def _latest_by_submission(root: Path) -> dict[str, RetentionRecord]:
    latest: dict[str, RetentionRecord] = {}
    for record in _iter_records(root):
        current = latest.get(record.submission_id)
        if current is None or record.preserved_at > current.preserved_at:
            latest[record.submission_id] = record
    return latest


def _latest_verified(root: Path, submission_id: str) -> RetentionRecord | None:
    verified = [
        record
        for record in _iter_records(root)
        if record.submission_id == submission_id and record.verified_at is not None
    ]
    if not verified:
        return None
    return max(verified, key=lambda record: record.preserved_at)


def _settled(record: RetentionRecord, artifact: CleanupArtifact) -> bool:
    return any(
        entry.artifact == artifact and entry.outcome in {"removed", "already_absent"}
        for entry in record.cleanup_log
    )


def _due(stamp: str, now: datetime) -> bool:
    return _parse(stamp) <= now.astimezone(UTC)


def _parse(stamp: str) -> datetime:
    return datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
