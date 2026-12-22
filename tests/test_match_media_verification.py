"""Production-readiness checks for match_v2 presentation media.

Covers durable R2 retrieval after analysis cleanup, partial extraction,
source retention, and guest-token authorization. Owner session auth shares
``resolve_media`` after ``_owned``; guest path is the token boundary tested
here. Real multi-locale browser review is out of scope for this module.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from public_site.errors import RequestRejected
from public_site.match_localize import localize_public_match_report
from public_site.match_media import (
    MatchMediaEntry,
    MatchMediaIndex,
    apply_match_media_flags,
    extract_match_media,
    missing_match_clips,
    write_match_media_index,
)
from public_site.models import (
    PresignedDownload,
    PublicMatchReport,
    PublicMatchReportItem,
    Submission,
)
from public_site.notices import NoticeSender
from public_site.report_store import PublishedAsset
from public_site.service import LocalMedia, PresignedMedia, SubmissionService
from public_site.settings import PublicSettings
from public_site.storage import LocalStorage
from public_site.store import PublicStore, add_days, utc_now
from public_site.tokens import hash_token

from splatoon3_ai_coach.config.paths import default_config_path


def _settings(tmp_path: Path, **overrides) -> PublicSettings:
    root = tmp_path / "public"
    root.mkdir(parents=True, exist_ok=True)
    values = {
        "root": root,
        "config_path": default_config_path(),
        "static_dir": tmp_path / "no-dist",
        "dev_mode": False,
        "worker_id": "worker-test",
        "public_base_url": "http://coach.example",
        "max_video_bytes": 1000,
        "media_url_seconds": 60,
    }
    values.update(overrides)
    return PublicSettings(**values)


def _submission(
    store: PublicStore,
    *,
    analysis_dir: str | None,
    token: str = "guest-token-match-media",
) -> Submission:
    stamp = utc_now()
    submission = Submission(
        id="c" * 32,
        access_token_hash=hash_token(token),
        created_at=stamp,
        updated_at=stamp,
        expires_at=add_days(stamp, 7),
        status="complete",
        step="ready",
        outcome="coached",
        coaching_pipeline="match_v2",
        analysis_dir=analysis_dir,
    )
    store.save_submission(submission)
    store.remember_token(submission.id, hash_token(token))
    return submission


def _asset(*, moment_index: int, asset_type: str, object_key: str) -> PublishedAsset:
    now = datetime.now(UTC)
    return PublishedAsset(
        asset_id="asset-" + asset_type,
        submission_id="c" * 32,
        run_id="run-1",
        attempt_generation=1,
        asset_type=asset_type,  # type: ignore[arg-type]
        moment_index=moment_index,
        safe_id="match_km_000",
        storage_provider="r2",
        bucket="reports",
        object_key=object_key,
        content_type="video/mp4" if asset_type == "clip" else "image/jpeg",
        size_bytes=12,
        sha256="a" * 64,
        publication_state="verified",
        deletion_state="retained",
        created_at=now,
        expires_at=None,
        deleted_at=None,
    )


class _VerifiedMediaStore:
    """Verified match envelope + retained media assets (no real Postgres)."""

    def __init__(self, assets: list[PublishedAsset]) -> None:
        self.assets = assets

    def get(self, submission_id: str):
        return SimpleNamespace(
            submission_id=submission_id,
            publication_state="verified",
            result_json={
                "projection": "match_v2",
                "report": {
                    "report_schema_version": "m4d-1",
                    "match_summary": "Summary.",
                    "key_moments": [
                        {
                            "text": "Hold mid.",
                            "role": "observation",
                            "evidence_aliases": ["E1"],
                        }
                    ],
                    "strengths": [],
                    "improvement_opportunity": None,
                    "supporting_evidence": [],
                    "next_match_advice": [],
                    "knowledge_ids": [],
                    "knowledge_grounding": "none",
                    "limitations": [],
                    "lens": "holistic",
                },
            },
            localized_cache={},
            active_run_id="run-1",
            attempt_generation=1,
        )

    def media_asset(self, submission_id: str, asset_type: str, moment_index: int):
        return next(
            (
                asset
                for asset in self.assets
                if asset.asset_type == asset_type and asset.moment_index == moment_index
            ),
            None,
        )

    def list_active_media_assets(self, submission_id: str):
        return list(self.assets)

    def merge_localized_cache(self, *args, **kwargs) -> None:
        return None


def test_presigned_retrieval_after_analysis_dir_cleared(tmp_path: Path) -> None:
    """Verified assets serve via presign when local analysis is gone."""
    settings = _settings(tmp_path)
    store = PublicStore(settings.root)
    submission = _submission(store, analysis_dir=None)
    clip = _asset(
        moment_index=0,
        asset_type="clip",
        object_key="reports/c/run-1/attempt-1/public_clips/match_km_000.mp4",
    )
    frame = _asset(
        moment_index=0,
        asset_type="frame",
        object_key="reports/c/run-1/attempt-1/public_frames/match_km_000.jpg",
    )
    service = SubmissionService(
        settings, store, LocalStorage(settings.root / "objects"), NoticeSender(settings)
    )
    service.report_store = _VerifiedMediaStore([clip, frame])
    service.media_storage = MagicMock()
    service.media_storage.presign_get.side_effect = (
        lambda key, **kwargs: PresignedDownload(
            url=f"https://r2.example/{key}",
            expires_at="2099-01-01T00:00:00Z",
            content_type=kwargs.get("response_content_type")
            or "application/octet-stream",
        )
    )

    clip_target = service.resolve_media(submission, 0, "clip")
    frame_target = service.resolve_media(submission, 0, "frame")
    assert isinstance(clip_target, PresignedMedia)
    assert isinstance(frame_target, PresignedMedia)
    assert "public_clips/match_km_000.mp4" in clip_target.download.url
    assert "public_frames/match_km_000.jpg" in frame_target.download.url

    view = service.project(submission, "en")
    assert view.match_report is not None
    moment = view.match_report.key_moments[0]
    assert moment.frame is True
    assert moment.clip is True


def test_missing_verified_asset_after_cleanup_is_404(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    store = PublicStore(settings.root)
    submission = _submission(store, analysis_dir=None)
    service = SubmissionService(
        settings, store, LocalStorage(settings.root / "objects"), NoticeSender(settings)
    )
    service.report_store = _VerifiedMediaStore([])
    with pytest.raises(RequestRejected) as exc:
        service.resolve_media(submission, 0, "clip")
    assert exc.value.status_code == 404


def test_partial_extraction_keeps_missing_clips_true(tmp_path: Path) -> None:
    analysis = tmp_path / "analysis"
    analysis.mkdir()
    write_match_media_index(
        analysis,
        MatchMediaIndex(
            entries=[
                MatchMediaEntry(
                    index=0, safe_id="match_km_000", video_time=5.0, aliases_used=["E1"]
                ),
                MatchMediaEntry(
                    index=1, safe_id="match_km_001", video_time=20.0, aliases_used=["E2"]
                ),
            ]
        ),
    )
    (analysis / "public_clips").mkdir()
    (analysis / "public_frames").mkdir()
    (analysis / "public_clips" / "match_km_000.mp4").write_bytes(b"clip0")
    (analysis / "public_frames" / "match_km_000.jpg").write_bytes(b"jpg0")
    # moment 1 still missing
    assert missing_match_clips(analysis) is True

    def fail_second(argv: list[str]) -> int:
        dest = Path(argv[-1])
        if "match_km_001" in dest.name:
            return 1
        dest.write_bytes(b"ok")
        return 0

    video = tmp_path / "video.mp4"
    video.write_bytes(b"fake")
    extract_match_media(analysis, video, run=fail_second)
    assert (analysis / "public_clips" / "match_km_000.mp4").is_file()
    assert missing_match_clips(analysis) is True


def test_source_retained_when_match_clips_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path, dev_mode=False)
    store = PublicStore(settings.root)
    analysis = settings.root / "analysis" / "job"
    analysis.mkdir(parents=True)
    write_match_media_index(
        analysis,
        MatchMediaIndex(
            entries=[
                MatchMediaEntry(
                    index=0, safe_id="match_km_000", video_time=5.0, aliases_used=["E1"]
                )
            ]
        ),
    )
    submission = _submission(store, analysis_dir=str(analysis))
    from public_site.models import VideoInput

    video = VideoInput(
        submission_id=submission.id,
        object_key=f"submissions/{submission.id}/video.mp4",
        original_filename="match.mp4",
        size_bytes=10,
        content_type="video/mp4",
        sha256="b" * 64,
        upload_state="stored",
    )
    store.save_video(video)
    service = SubmissionService(
        settings, store, LocalStorage(settings.root / "objects"), NoticeSender(settings)
    )
    deleted: list[str] = []
    monkeypatch.setattr(
        service, "_delete_source", lambda row: deleted.append(row.object_key) or True
    )
    service.release_source_video(submission)
    assert deleted == []
    assert store.get_video(submission.id).object_key == video.object_key

    (analysis / "public_clips").mkdir()
    (analysis / "public_clips" / "match_km_000.mp4").write_bytes(b"clip")
    service.release_source_video(submission)
    assert deleted == [video.object_key]
    assert store.get_video(submission.id).object_key == ""


def test_guest_token_authorizes_match_media_invalid_token_404(tmp_path: Path) -> None:
    settings = _settings(tmp_path, dev_mode=True)
    store = PublicStore(settings.root)
    analysis = settings.root / "analysis" / "job"
    analysis.mkdir(parents=True)
    write_match_media_index(
        analysis,
        MatchMediaIndex(
            entries=[
                MatchMediaEntry(
                    index=0, safe_id="match_km_000", video_time=5.0, aliases_used=["E1"]
                )
            ]
        ),
    )
    (analysis / "public_frames").mkdir()
    (analysis / "public_clips").mkdir()
    frame = analysis / "public_frames" / "match_km_000.jpg"
    clip = analysis / "public_clips" / "match_km_000.mp4"
    frame.write_bytes(b"jpg")
    clip.write_bytes(b"mp4")
    token = "guest-token-match-media"
    _submission(store, analysis_dir=str(analysis), token=token)
    service = SubmissionService(
        settings, store, LocalStorage(settings.root / "objects"), NoticeSender(settings)
    )

    resolved = service.resolve_guest_media(token, 0, "frame")
    assert isinstance(resolved, LocalMedia)
    assert resolved.path == frame
    with pytest.raises(RequestRejected) as bad:
        service.resolve_guest_media("wrong-token", 0, "frame")
    assert bad.value.status_code == 404


def test_locale_projection_keeps_media_flags(tmp_path: Path) -> None:
    english = PublicMatchReport(
        match_summary="Hold mid.",
        key_moments=[
            PublicMatchReportItem(
                text="You contested the zone.",
                role="observation",
                frame=True,
                clip=True,
                video_time=33.0,
            )
        ],
    )
    flagged = apply_match_media_flags(
        english,
        {0: {"frame": True, "clip": True, "video_time": 33.0}},
    )

    class _Translator:
        def __call__(self, text: str, locale: str = "ja") -> str:
            return f"[{locale}] {text}"

    for locale in ("ja", "fr", "es"):
        localized = localize_public_match_report(
            flagged, locale, tmp_path / locale, _Translator()
        )
        moment = localized.key_moments[0]
        assert moment.frame is True
        assert moment.clip is True
        assert moment.video_time == 33.0
        assert moment.text.startswith(f"[{locale}]")
