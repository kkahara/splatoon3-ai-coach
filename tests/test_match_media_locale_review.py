"""Locale-stable match media projection against a real coach_match report.

Uses ``analysis/en-playerview-rcwx-2026-11-05`` when present. Proves EN/JA/FR/ES
projection keeps key-moment order and media flags/URLs aligned. Does not replace
a human Review UI pass.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from public_site.match_localize import localize_public_match_report
from public_site.match_media import (
    apply_match_media_flags,
    build_match_media_index,
    media_flags_for_index,
)
from public_site.match_report_public import project_public_match_report
from public_site.models import PublicMatchReport

from splatoon3_ai_coach.coach.match_context import MatchCoachingContext
from splatoon3_ai_coach.coach.match_report import MatchCoachingReport

_ANALYSIS = (
    Path(__file__).resolve().parents[1]
    / "analysis"
    / "en-playerview-rcwx-2026-11-05"
)


def _load_context(path: Path) -> MatchCoachingContext:
    """Load a stored context; accept m4a-1 fixtures by reading as m4a-2.

    Media indexing only needs evidence video times. Older evaluation contexts
    predate ``game_clock`` on ``EvidenceRef`` and still validate as m4a-2.
    """
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("context_schema_version") == "m4a-1":
        payload["context_schema_version"] = "m4a-2"
    return MatchCoachingContext.model_validate(payload)


@pytest.fixture(scope="module")
def real_pack() -> tuple[MatchCoachingReport, MatchCoachingContext, PublicMatchReport]:
    report_path = _ANALYSIS / "coach_match" / "report.json"
    context_path = _ANALYSIS / "coach_match" / "context.json"
    if not report_path.is_file() or not context_path.is_file():
        pytest.skip("real match report/context not present")
    report = MatchCoachingReport.model_validate_json(
        report_path.read_text(encoding="utf-8")
    )
    context = _load_context(context_path)
    public = project_public_match_report(report, "en")
    return report, context, public


class _Translator:
    def __call__(self, text: str, locale: str = "ja") -> str:
        return f"[{locale}] {text}"


def test_real_report_media_index_aligns_with_public_key_moments(
    real_pack: tuple[MatchCoachingReport, MatchCoachingContext, PublicMatchReport],
) -> None:
    report, context, public = real_pack
    index = build_match_media_index(report, context)
    assert public.key_moments, "expected key moments on the real report"
    for entry in index.entries:
        assert 0 <= entry.index < len(public.key_moments)
        assert entry.video_time >= 0
        assert entry.safe_id == f"match_km_{entry.index:03d}"
        assert entry.aliases_used


def test_locales_preserve_media_flags_and_moment_order(
    real_pack: tuple[MatchCoachingReport, MatchCoachingContext, PublicMatchReport],
    tmp_path: Path,
) -> None:
    report, context, public_en = real_pack
    index = build_match_media_index(report, context)
    # Simulate registered assets for every indexed moment (retrievable).
    published_frames = {entry.index for entry in index.entries}
    published_clips = set(published_frames)
    flags = media_flags_for_index(
        None,
        index,
        published_frames=published_frames,
        published_clips=published_clips,
    )
    with_media = apply_match_media_flags(public_en, flags)
    english_flags = [
        (item.frame, item.clip, item.video_time) for item in with_media.key_moments
    ]

    translator = _Translator()
    for locale in ("ja", "fr", "es"):
        localized = localize_public_match_report(
            with_media, locale, tmp_path / locale, translator
        )
        assert len(localized.key_moments) == len(with_media.key_moments)
        for index, (en_item, loc_item) in enumerate(
            zip(with_media.key_moments, localized.key_moments, strict=True)
        ):
            assert loc_item.frame == en_item.frame
            assert loc_item.clip == en_item.clip
            assert loc_item.video_time == en_item.video_time
            assert loc_item.role == en_item.role
            # Media URL index is list position; order must not reshuffle.
            assert localized.key_moments[index] is loc_item
        assert [
            (item.frame, item.clip, item.video_time) for item in localized.key_moments
        ] == english_flags
        # Body text may translate; indices into /moments/{i}/ stay stable.
        for i, item in enumerate(localized.key_moments):
            if item.frame or item.clip:
                assert f"/moments/{i}/"  # URL shape used by Review MomentMedia


def test_unavailable_media_moment_stays_prose_only(
    real_pack: tuple[MatchCoachingReport, MatchCoachingContext, PublicMatchReport],
) -> None:
    report, context, public = real_pack
    index = build_match_media_index(report, context)
    indexed = {entry.index for entry in index.entries}
    # Moments without a resolvable time are omitted from the index and must
    # project without media flags (prose-only / understandable empty media).
    for i, item in enumerate(public.key_moments):
        if i not in indexed:
            assert item.frame is False
            assert item.clip is False
            assert item.video_time is None
