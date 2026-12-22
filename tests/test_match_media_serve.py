"""Match media flags and local resolve after extraction."""

from __future__ import annotations

from pathlib import Path

from public_site.match_media import (
    MatchMediaEntry,
    MatchMediaIndex,
    apply_match_media_flags,
    write_match_media_index,
)
from public_site.models import PublicMatchReport, PublicMatchReportItem, Submission
from public_site.notices import NoticeSender
from public_site.service import SubmissionService
from public_site.settings import PublicSettings
from public_site.storage import LocalStorage
from public_site.store import PublicStore, add_days, utc_now

from splatoon3_ai_coach.config.paths import default_config_path


def _public_report() -> PublicMatchReport:
    return PublicMatchReport(
        match_summary="Summary.",
        key_moments=[
            PublicMatchReportItem(text="Hold mid.", role="observation"),
            PublicMatchReportItem(text="Rotate.", role="interpretation"),
        ],
    )


def test_apply_match_media_flags_by_public_index() -> None:
    report = apply_match_media_flags(
        _public_report(),
        {
            0: {"frame": True, "clip": True, "video_time": 12.5},
            # gap at 1 — prose only
        },
    )
    assert report.key_moments[0].frame is True
    assert report.key_moments[0].clip is True
    assert report.key_moments[0].video_time == 12.5
    assert report.key_moments[1].frame is False
    assert report.key_moments[1].clip is False
    assert report.key_moments[1].video_time is None


def test_resolve_media_local_match_clip_and_frame(tmp_path: Path) -> None:
    root = tmp_path / "public"
    root.mkdir()
    analysis = root / "analysis" / "job"
    analysis.mkdir(parents=True)
    (analysis / "coach_match").mkdir()
    write_match_media_index(
        analysis,
        MatchMediaIndex(
            entries=[
                MatchMediaEntry(
                    index=0,
                    safe_id="match_km_000",
                    video_time=10.0,
                    aliases_used=["E1"],
                )
            ]
        ),
    )
    (analysis / "public_frames").mkdir()
    (analysis / "public_clips").mkdir()
    frame = analysis / "public_frames" / "match_km_000.jpg"
    clip = analysis / "public_clips" / "match_km_000.mp4"
    frame.write_bytes(b"jpeg")
    clip.write_bytes(b"mp4data")

    stamp = utc_now()
    submission = Submission(
        id="a" * 32,
        access_token_hash="b" * 64,
        created_at=stamp,
        updated_at=stamp,
        expires_at=add_days(stamp, 7),
        status="complete",
        step="ready",
        outcome="coached",
        coaching_pipeline="match_v2",
        analysis_dir=str(analysis),
    )
    store = PublicStore(root)
    store.save_submission(submission)
    settings = PublicSettings(
        root=root,
        config_path=default_config_path(),
        static_dir=tmp_path / "no-dist",
        dev_mode=True,
        worker_id="worker-test",
        public_base_url="http://coach.example",
        max_video_bytes=1000,
    )
    service = SubmissionService(
        settings, store, LocalStorage(root / "objects"), NoticeSender(settings)
    )
    assert service.frame_file(submission, 0) == frame
    assert service.clip_file(submission, 0) == clip
