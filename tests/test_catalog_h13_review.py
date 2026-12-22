"""H13 catalog review: distinct 4:06 and 4:03 roster transitions."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from catalog_fixtures import H_CASES, build_h_catalog, items_of
from typer.testing import CliRunner

from splatoon3_ai_coach.analysis.catalog.vocabulary import V0_CATALOG_TYPES
from splatoon3_ai_coach.cli.app import app
from splatoon3_ai_coach.coach.game_clock import build_game_clock
from splatoon3_ai_coach.coach.match_context_build import _resolve_clock_settings
from splatoon3_ai_coach.media.vision_manifest import load_vision_manifest
from splatoon3_ai_coach.vision.models import TimerReading

runner = CliRunner()
H13_406_EVENT = "evt_cc1a94bf5c445609"
H13_403_EVENT = "evt_527bcaf39a920cf4"


def _require_h13() -> Path:
    analysis_dir = H_CASES["H13"]
    if not analysis_dir.is_dir():
        pytest.skip(f"stored analysis missing: {analysis_dir}")
    return analysis_dir


def _dir_fingerprint(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            out[str(path.relative_to(root))] = digest
    return out


def _transition_at(catalog, video_time: float):
    hits = [
        item
        for item in items_of(catalog, "roster_transition")
        if item.video_time == video_time
    ]
    assert len(hits) == 1
    return hits[0]


def test_h13_roster_transitions_stay_separate() -> None:
    _require_h13()
    catalog = build_h_catalog("H13")
    first = _transition_at(catalog, 90.5)
    second = _transition_at(catalog, 94.0)
    assert first.catalog_id != second.catalog_id
    assert first.provenance.timeline_event_id == H13_406_EVENT
    assert second.provenance.timeline_event_id == H13_403_EVENT
    assert first.state_before == "3v4"
    assert first.state_after == "3v3"
    assert second.state_before == "3v3"
    assert second.state_after == "2v2"
    merged = [
        item
        for item in items_of(catalog, "roster_transition")
        if item.state_before == "3v4" and item.state_after == "2v2"
    ]
    assert merged == []
    spanned = [
        item
        for item in catalog.items
        if item.kind == "interval"
        and item.start_video_time == 90.5
        and item.end_video_time == 94.0
        and item.catalog_type.startswith("roster")
    ]
    assert spanned == []


def test_h13_transition_clocks_match_observed_timer_samples() -> None:
    analysis_dir = _require_h13()
    catalog = build_h_catalog("H13")
    first = _transition_at(catalog, 90.5)
    second = _transition_at(catalog, 94.0)
    assert first.clock is not None
    assert second.clock is not None
    assert first.clock.display == "4:06"
    assert second.clock.display == "4:03"
    assert first.clock.observation_video_time == 90.5
    assert second.clock.observation_video_time == 94.0
    assert first.clock.gap_seconds == 0.0
    assert second.clock.gap_seconds == 0.0
    assert first.clock.source == "timer_detection"
    assert second.clock.source == "timer_detection"
    manifest = load_vision_manifest(analysis_dir)
    observed = _timer_samples(manifest.frame_results)
    assert observed[90.5] == ("4:06", 246)
    assert observed[94.0] == ("4:03", 243)
    assert first.clock.seconds_remaining == 246
    assert second.clock.seconds_remaining == 243
    confidence, max_gap = _resolve_clock_settings(
        min_usable_confidence=None,
        game_clock_max_lookup_gap_seconds=None,
    )
    clock = build_game_clock(
        list(manifest.frame_results), min_usable_confidence=confidence
    )
    for item, display in ((first, "4:06"), (second, "4:03")):
        found = clock.at(item.video_time or 0.0, max_gap_seconds=max_gap)
        assert found is not None
        assert found.display == display
        assert found.video_time == item.clock.observation_video_time


def test_h13_transition_types_are_v0_and_have_no_duration() -> None:
    _require_h13()
    catalog = build_h_catalog("H13")
    first = _transition_at(catalog, 90.5)
    second = _transition_at(catalog, 94.0)
    assert first.catalog_type in V0_CATALOG_TYPES
    assert second.catalog_type in V0_CATALOG_TYPES
    assert first.catalog_type == "roster_transition"
    assert second.catalog_type == "roster_transition"
    for item in (first, second):
        assert item.kind == "transition"
        assert item.duration is None
        assert item.start_video_time is None
        assert item.end_video_time is None
    emitted = {item.catalog_type for item in catalog.items}
    assert emitted <= V0_CATALOG_TYPES


def test_h13_catalog_output_files_are_byte_identical(tmp_path: Path) -> None:
    analysis_dir = _require_h13()
    before = _dir_fingerprint(analysis_dir)
    first_dir = tmp_path / "first"
    second_dir = tmp_path / "second"
    first = runner.invoke(
        app, ["catalog", str(analysis_dir), "--out", str(first_dir)]
    )
    second = runner.invoke(
        app, ["catalog", str(analysis_dir), "--out", str(second_dir)]
    )
    assert first.exit_code == 0, first.output
    assert second.exit_code == 0, second.output
    assert (first_dir / "match_catalog.json").read_bytes() == (
        second_dir / "match_catalog.json"
    ).read_bytes()
    assert _dir_fingerprint(analysis_dir) == before
    assert not (analysis_dir / "match_catalog.json").exists()


def _timer_samples(frame_results) -> dict[float, tuple[str, int]]:
    samples: dict[float, tuple[str, int]] = {}
    for frame in frame_results:
        for detection in frame.detections:
            reading = detection.reading
            if isinstance(reading, TimerReading):
                samples[frame.timestamp] = (
                    reading.display,
                    int(reading.seconds_remaining),
                )
    return samples
