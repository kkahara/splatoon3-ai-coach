"""Evidence-pack retention: clocks, hashes, and expiration."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from public_site.evidence_retention import (
    EvidencePreservationError,
    SourceVideoSeal,
    evidence_blocks_local_cleanup,
    expire_retained_files,
    mark_publication_verified,
    preserve_match_evidence,
    source_video_retain_until,
    submissions_due_for_source_cleanup,
)
from public_site.retention_policy import RetentionPolicy, retention_policy
from public_site.settings import PublicSettings
from public_site.storage import file_sha256

SUBMISSION = "a" * 32
NOW = datetime(2026, 12, 17, 16, 0, tzinfo=UTC)
_PACK = (
    "coach_match/context.json",
    "coach_match/report.json",
    "coach_match/execution.json",
    "game_flow.json",
)


def _policy(
    *,
    evidence_pack_days: int = 30,
    source_video_days: int = 2,
    vision_manifest_days: int = 7,
    evidence_preservation_required: bool = True,
) -> RetentionPolicy:
    return RetentionPolicy(
        published_report_days=30,
        evidence_pack_days=evidence_pack_days,
        source_video_days=source_video_days,
        vision_manifest_days=vision_manifest_days,
        evidence_preservation_required=evidence_preservation_required,
    )


def _analysis(root: Path) -> Path:
    analysis = root / "analysis"
    (analysis / "coach_match").mkdir(parents=True)
    payloads = {
        "coach_match/context.json": b"context-v1",
        "coach_match/report.json": b"report-v1",
        "coach_match/execution.json": b"execution-v1",
        "game_flow.json": b"flow-v1",
        "vision_manifest.json": b"manifest-v1",
    }
    for name, body in payloads.items():
        path = analysis / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    return analysis


def _preserve(
    root: Path,
    analysis: Path,
    policy: RetentionPolicy,
    source_video: SourceVideoSeal | None = None,
):
    return preserve_match_evidence(
        root,
        submission_id=SUBMISSION,
        analysis_dir=analysis,
        policy=policy,
        now=NOW,
        source_video=source_video or SourceVideoSeal(0, None, False),
    )


def test_production_clocks_are_the_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "PUBLIC_RETENTION_DAYS",
        "PUBLIC_EVIDENCE_PACK_DAYS",
        "PUBLIC_SOURCE_VIDEO_DAYS",
        "PUBLIC_VISION_MANIFEST_DAYS",
        "PUBLIC_EVIDENCE_PRESERVATION_REQUIRED",
    ):
        monkeypatch.delenv(name, raising=False)
    policy = retention_policy(PublicSettings.from_env())
    assert policy.published_report_days == 30
    assert policy.evidence_pack_days == 30
    assert policy.source_video_days == 2
    assert policy.vision_manifest_days == 7
    assert policy.evidence_preservation_required is True


def test_qa_clocks_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PUBLIC_RETENTION_DAYS", "30")
    monkeypatch.setenv("PUBLIC_EVIDENCE_PACK_DAYS", "14")
    monkeypatch.setenv("PUBLIC_SOURCE_VIDEO_DAYS", "2")
    monkeypatch.setenv("PUBLIC_VISION_MANIFEST_DAYS", "2")
    monkeypatch.setenv("PUBLIC_EVIDENCE_PRESERVATION_REQUIRED", "0")
    policy = retention_policy(PublicSettings.from_env())
    assert policy.published_report_days == 30
    assert policy.evidence_pack_days == 14
    assert policy.source_video_days == 2
    assert policy.vision_manifest_days == 2
    assert policy.evidence_preservation_required is False


def test_preserved_pack_matches_source_bytes(tmp_path: Path) -> None:
    analysis = _analysis(tmp_path)
    record = _preserve(tmp_path, analysis, _policy())
    stored = tmp_path / "retention" / SUBMISSION / record.execution_id
    for name in (*_PACK, "vision_manifest.json"):
        assert (stored / name).read_bytes() == (analysis / name).read_bytes()
        item = next(entry for entry in record.files if entry.name == name)
        assert item.preserved is True
        assert item.size_bytes == (analysis / name).stat().st_size
        assert item.sha256 == file_sha256(analysis / name)
    text = (stored / "record.json").read_text(encoding="utf-8")
    assert str(analysis) not in text
    assert record.verified_at is None
    assert record.evidence_pack_expires_at == "2027-01-16T16:00:00Z"
    assert record.source_video_expires_at == "2026-12-19T16:00:00Z"
    assert record.vision_manifest_expires_at == "2026-12-24T16:00:00Z"


def test_later_execution_does_not_overwrite_the_first(tmp_path: Path) -> None:
    analysis = _analysis(tmp_path)
    first = _preserve(tmp_path, analysis, _policy())
    first_copy = (
        tmp_path
        / "retention"
        / SUBMISSION
        / first.execution_id
        / "coach_match/context.json"
    )
    original = first_copy.read_bytes()
    (analysis / "coach_match/context.json").write_bytes(b"context-v2")
    second = _preserve(tmp_path, analysis, _policy())
    assert first.execution_id != second.execution_id
    assert first_copy.read_bytes() == original
    second_copy = (
        tmp_path
        / "retention"
        / SUBMISSION
        / second.execution_id
        / "coach_match/context.json"
    )
    assert second_copy.read_bytes() == b"context-v2"


def test_required_pack_blocks_when_a_file_is_missing(tmp_path: Path) -> None:
    analysis = _analysis(tmp_path)
    (analysis / "game_flow.json").unlink()
    with pytest.raises(EvidencePreservationError):
        _preserve(tmp_path, analysis, _policy())
    records = list((tmp_path / "retention" / SUBMISSION).glob("*/record.json"))
    assert len(records) == 1
    payload = json.loads(records[0].read_text(encoding="utf-8"))
    assert payload["verified_at"] is None
    assert (analysis / "coach_match/context.json").is_file()


def test_optional_pack_records_a_missing_file(tmp_path: Path) -> None:
    analysis = _analysis(tmp_path)
    (analysis / "game_flow.json").unlink()
    record = _preserve(
        tmp_path,
        analysis,
        _policy(evidence_preservation_required=False, evidence_pack_days=14),
    )
    assert record.evidence_complete is False
    flow = next(item for item in record.files if item.name == "game_flow.json")
    assert flow.preserved is False
    assert record.evidence_pack_expires_at == "2026-12-31T16:00:00Z"


def test_publication_stamp_does_not_change_hashes(tmp_path: Path) -> None:
    analysis = _analysis(tmp_path)
    record = _preserve(tmp_path, analysis, _policy())
    stamped = mark_publication_verified(
        tmp_path, SUBMISSION, record.execution_id, NOW + timedelta(minutes=1)
    )
    assert stamped is not None
    assert stamped.verified_at == "2026-12-17T16:01:00Z"
    assert [item.sha256 for item in stamped.files] == [
        item.sha256 for item in record.files
    ]
    again = mark_publication_verified(
        tmp_path, SUBMISSION, record.execution_id, NOW + timedelta(hours=1)
    )
    assert again is not None
    assert again.verified_at == stamped.verified_at


def test_expiration_removes_copies_and_keeps_the_record(tmp_path: Path) -> None:
    analysis = _analysis(tmp_path)
    policy = _policy(evidence_pack_days=14, vision_manifest_days=2, source_video_days=2)
    record = _preserve(tmp_path, analysis, policy)
    stored = tmp_path / "retention" / SUBMISSION / record.execution_id
    expire_retained_files(tmp_path, NOW + timedelta(days=3))
    assert (stored / "vision_manifest.json").is_file() is False
    assert (stored / "coach_match/context.json").is_file()
    expire_retained_files(tmp_path, NOW + timedelta(days=15))
    assert (stored / "game_flow.json").is_file() is False
    saved = json.loads((stored / "record.json").read_text(encoding="utf-8"))
    artifacts = {entry["artifact"] for entry in saved["cleanup_log"]}
    assert artifacts == {"vision_manifest", "evidence_pack"}
    assert all(entry["outcome"] == "removed" for entry in saved["cleanup_log"])


def test_source_video_hash_is_recorded_when_the_object_is_present(tmp_path: Path) -> None:
    analysis = _analysis(tmp_path)
    digest = "c" * 64
    record = _preserve(
        tmp_path,
        analysis,
        _policy(),
        source_video=SourceVideoSeal(400, digest, True),
    )
    video = next(item for item in record.files if item.name == "source_video")
    assert video.preserved is True
    assert video.size_bytes == 400
    assert video.sha256 == digest


def test_unverified_record_does_not_release_the_source_video(tmp_path: Path) -> None:
    analysis = _analysis(tmp_path)
    _preserve(tmp_path, analysis, _policy())
    assert source_video_retain_until(tmp_path, SUBMISSION) is None
    assert submissions_due_for_source_cleanup(tmp_path, NOW + timedelta(days=3)) == []


def test_verified_source_video_is_due_after_48_hours(tmp_path: Path) -> None:
    analysis = _analysis(tmp_path)
    record = _preserve(tmp_path, analysis, _policy(source_video_days=2))
    mark_publication_verified(tmp_path, SUBMISSION, record.execution_id, NOW)
    assert source_video_retain_until(tmp_path, SUBMISSION) == NOW + timedelta(days=2)
    assert submissions_due_for_source_cleanup(tmp_path, NOW + timedelta(days=1)) == []
    due = submissions_due_for_source_cleanup(tmp_path, NOW + timedelta(days=2))
    assert due == [SUBMISSION]


def test_incomplete_verified_pack_holds_the_analysis_directory(tmp_path: Path) -> None:
    analysis = _analysis(tmp_path)
    (analysis / "game_flow.json").unlink()
    record = _preserve(
        tmp_path, analysis, _policy(evidence_preservation_required=False)
    )
    assert evidence_blocks_local_cleanup(tmp_path, SUBMISSION) is None
    mark_publication_verified(tmp_path, SUBMISSION, record.execution_id, NOW)
    hold = evidence_blocks_local_cleanup(tmp_path, SUBMISSION)
    assert hold == "evidence_pack_incomplete"
