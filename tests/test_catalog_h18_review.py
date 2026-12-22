"""H18 catalog review: repeated ally control across a neutral gap."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from catalog_fixtures import H_CASES, build_h_catalog, items_of
from typer.testing import CliRunner

from splatoon3_ai_coach.cli.app import app
from splatoon3_ai_coach.media.vision_manifest import load_vision_manifest
from splatoon3_ai_coach.vision.models import TimerReading

runner = CliRunner()
H18_FIRST_ID = "int_a04ff1d984673b14"
H18_NEUTRAL_ID = "int_7f4f47e966c9e55a"
H18_SECOND_ID = "int_160db1d023c57829"
H18_LATER_ID = "int_3c865d29c00c63ee"
ZONE_DURATION_TYPES = {
    "neutral": "zone_neutral_duration",
    "ally_control": "zone_ally_control_duration",
    "opponent_control": "zone_opponent_control_duration",
}


def _require_h18() -> Path:
    analysis_dir = H_CASES["H18"]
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


def _timeline_zone_intervals(analysis_dir: Path) -> list[dict]:
    path = analysis_dir / "coach_match" / "timeline.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    return [
        interval
        for interval in payload["intervals"]
        if interval.get("dimension") == "zone_control"
        and interval.get("state") in ZONE_DURATION_TYPES
    ]


def _duration_item(catalog, interval_id: str, catalog_type: str):
    hits = [
        item
        for item in items_of(catalog, catalog_type)
        if item.provenance.timeline_interval_id == interval_id
    ]
    assert len(hits) == 1
    return hits[0]


def _timer_samples(analysis_dir: Path) -> dict[float, tuple[str, int]]:
    samples: dict[float, tuple[str, int]] = {}
    manifest = load_vision_manifest(analysis_dir)
    for frame in manifest.frame_results:
        for detection in frame.detections:
            reading = detection.reading
            if isinstance(reading, TimerReading):
                samples[frame.timestamp] = (
                    reading.display,
                    int(reading.seconds_remaining),
                )
    return samples


def _assert_clock_supported(clock, samples: dict[float, tuple[str, int]]) -> None:
    assert clock is not None
    assert clock.source == "timer_detection"
    sample = samples.get(clock.observation_video_time)
    assert sample is not None
    assert clock.display == sample[0]
    assert clock.seconds_remaining == sample[1]


def test_h18_repeated_ally_control_stays_separate() -> None:
    _require_h18()
    catalog = build_h_catalog("H18")
    first = _duration_item(catalog, H18_FIRST_ID, "zone_ally_control_duration")
    second = _duration_item(catalog, H18_SECOND_ID, "zone_ally_control_duration")
    neutral = _duration_item(catalog, H18_NEUTRAL_ID, "zone_neutral_duration")
    assert first.catalog_id != second.catalog_id
    assert first.catalog_id != neutral.catalog_id
    assert second.catalog_id != neutral.catalog_id
    assert first.start_video_time == 66.5
    assert first.end_video_time == 84.5
    assert first.duration == 18.0
    assert second.start_video_time == 87.0
    assert second.end_video_time == 96.5
    assert second.duration == 9.5
    assert neutral.start_video_time == 85.0
    assert neutral.end_video_time == 86.5
    assert first.end_clock is not None
    assert first.end_clock.display == "3:20"
    assert second.start_clock is not None
    assert second.start_clock.display == "3:16"


def test_h18_does_not_merge_across_the_neutral_gap() -> None:
    _require_h18()
    catalog = build_h_catalog("H18")
    merged_ally = [
        item
        for item in items_of(catalog, "zone_ally_control_duration")
        if item.start_video_time == 66.5 and item.end_video_time == 96.5
    ]
    merged_any = [
        item
        for item in catalog.items
        if item.kind == "interval"
        and item.start_video_time == 66.5
        and item.end_video_time == 96.5
    ]
    spanned_to_return = [
        item
        for item in items_of(catalog, "zone_ally_control_duration")
        if item.start_video_time == 66.5 and item.end_video_time == 87.0
    ]
    assert merged_ally == []
    assert merged_any == []
    assert spanned_to_return == []
    ally_ending_at_316 = [
        item
        for item in items_of(catalog, "zone_ally_control_duration")
        if item.end_clock is not None and item.end_clock.display == "3:16"
    ]
    assert ally_ending_at_316 == []


def test_h18_control_durations_belong_to_source_intervals() -> None:
    analysis_dir = _require_h18()
    catalog = build_h_catalog("H18")
    sources = _timeline_zone_intervals(analysis_dir)
    catalog_items = [
        item
        for item in catalog.items
        if item.catalog_type in ZONE_DURATION_TYPES.values()
    ]
    by_id = {
        item.provenance.timeline_interval_id: item for item in catalog_items
    }
    assert len(catalog_items) == len(sources) == 32
    assert set(by_id) == {interval["id"] for interval in sources}
    for interval in sources:
        item = by_id[interval["id"]]
        assert item.catalog_type == ZONE_DURATION_TYPES[interval["state"]]
        assert item.start_video_time == interval["start_video_time"]
        assert item.end_video_time == interval["end_video_time"]
        assert item.duration == interval["duration"]
        assert item.evidence_basis == interval["evidence_basis"]
        assert item.quality == interval["quality"]


def test_h18_boundary_clocks_match_observed_timer_samples() -> None:
    analysis_dir = _require_h18()
    catalog = build_h_catalog("H18")
    samples = _timer_samples(analysis_dir)
    first = _duration_item(catalog, H18_FIRST_ID, "zone_ally_control_duration")
    second = _duration_item(catalog, H18_SECOND_ID, "zone_ally_control_duration")
    for item, start_display, end_display, start_s, end_s in (
        (first, "3:50", "3:20", 230, 200),
        (second, "3:16", "3:00", 196, 180),
    ):
        _assert_clock_supported(item.start_clock, samples)
        _assert_clock_supported(item.end_clock, samples)
        assert item.start_clock is not None
        assert item.end_clock is not None
        assert item.start_clock.display == start_display
        assert item.end_clock.display == end_display
        assert item.start_clock.seconds_remaining == start_s
        assert item.end_clock.seconds_remaining == end_s
        assert item.start_clock.observation_video_time == item.start_video_time
        assert item.end_clock.observation_video_time == item.end_video_time
        assert item.start_clock.gap_seconds == 0.0
        assert item.end_clock.gap_seconds == 0.0
    assert samples[66.5] == ("3:50", 230)
    assert samples[84.5] == ("3:20", 200)
    assert samples[87.0] == ("3:16", 196)
    assert samples[96.5] == ("3:00", 180)


def test_h18_later_ally_window_keeps_its_own_clocks() -> None:
    analysis_dir = _require_h18()
    catalog = build_h_catalog("H18")
    later = _duration_item(catalog, H18_LATER_ID, "zone_ally_control_duration")
    samples = _timer_samples(analysis_dir)
    assert later.start_video_time == 135.5
    assert later.end_video_time == 145.5
    assert later.duration == 10.0
    _assert_clock_supported(later.start_clock, samples)
    _assert_clock_supported(later.end_clock, samples)
    assert later.start_clock is not None
    assert later.end_clock is not None
    assert later.start_clock.display == "1:55"
    assert later.end_clock.display == "1:39"
    ending_at_147 = [
        item
        for item in items_of(catalog, "zone_ally_control_duration")
        if item.end_clock is not None and item.end_clock.display == "1:47"
    ]
    assert ending_at_147 == []
    assert samples[140.5] == ("1:47", 107)


def test_h18_repeated_control_intervals_are_not_merged() -> None:
    analysis_dir = _require_h18()
    catalog = build_h_catalog("H18")
    sources = sorted(
        _timeline_zone_intervals(analysis_dir),
        key=lambda interval: (
            interval["start_video_time"],
            interval["end_video_time"],
            interval["id"],
        ),
    )
    catalog_items = [
        item
        for item in catalog.items
        if item.catalog_type in ZONE_DURATION_TYPES.values()
    ]
    ally_ids = {
        item.provenance.timeline_interval_id
        for item in items_of(catalog, "zone_ally_control_duration")
    }
    assert len(ally_ids) == 8
    for item in catalog_items:
        covered = [
            interval
            for interval in sources
            if interval["state"] == item.state
            and interval["start_video_time"] >= item.start_video_time
            and interval["end_video_time"] <= item.end_video_time
        ]
        assert len(covered) == 1
    for first, second in zip(sources, sources[1:], strict=False):
        if first["state"] != second["state"]:
            continue
        merged = [
            item
            for item in catalog_items
            if item.state == first["state"]
            and item.start_video_time == first["start_video_time"]
            and item.end_video_time == second["end_video_time"]
        ]
        assert merged == []


def test_h18_catalog_output_files_are_byte_identical(tmp_path: Path) -> None:
    analysis_dir = _require_h18()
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
