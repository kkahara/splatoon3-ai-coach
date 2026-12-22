"""H15/H17 catalog review: distinct control-interval durations."""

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
ZONE_DURATION_TYPES = {
    "neutral": "zone_neutral_duration",
    "ally_control": "zone_ally_control_duration",
    "opponent_control": "zone_opponent_control_duration",
}
H15_14_ID = "int_38e9c6ddc0c45e5b"
H15_11_ID = "int_753f4bdc82486ccc"
H17_9_DEATHS_ID = "int_8e7c400a7237bd60"
H17_7_ID = "int_bb92e731c48555b5"
H17_9_CLEAN_ID = "int_72bd3961028fb799"
H17_ALLY_103_125 = (
    "int_8e7c400a7237bd60",
    "int_93cd553aa120d96e",
    "int_4767fee66a2eb61e",
    "int_a8faeaf79647b2ec",
    "int_f98d9580c032536c",
    "int_2187c646e6a102f2",
    "int_68f4a607cf05961e",
    "int_113c2a3ca7bf8d2a",
    "int_bb92e731c48555b5",
)


def _require(case_id: str) -> Path:
    analysis_dir = H_CASES[case_id]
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


def _timeline_intervals(analysis_dir: Path) -> list[dict]:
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


def test_h15_fourteen_second_control_stays_separate() -> None:
    _require("H15")
    catalog = build_h_catalog("H15")
    fourteen = _duration_item(
        catalog, H15_14_ID, "zone_ally_control_duration"
    )
    eleven = _duration_item(catalog, H15_11_ID, "zone_ally_control_duration")
    assert fourteen.catalog_id != eleven.catalog_id
    assert fourteen.start_video_time == 138.5
    assert fourteen.end_video_time == 152.5
    assert fourteen.duration == 14.0
    assert eleven.duration == 11.0
    ally_fourteens = [
        item
        for item in items_of(catalog, "zone_ally_control_duration")
        if item.duration == 14.0
    ]
    assert [item.provenance.timeline_interval_id for item in ally_fourteens] == [
        H15_14_ID
    ]
    death = [
        item
        for item in items_of(catalog, "zone_control_at_death")
        if item.video_time == 153.0
    ]
    assert len(death) == 1
    assert death[0].duration is None
    assert death[0].catalog_id != fourteen.catalog_id


def test_h17_nine_and_seven_second_control_stay_separate() -> None:
    _require("H17")
    catalog = build_h_catalog("H17")
    nine_deaths = _duration_item(
        catalog, H17_9_DEATHS_ID, "zone_ally_control_duration"
    )
    seven = _duration_item(catalog, H17_7_ID, "zone_ally_control_duration")
    nine_clean = _duration_item(
        catalog, H17_9_CLEAN_ID, "zone_ally_control_duration"
    )
    ids = {nine_deaths.catalog_id, seven.catalog_id, nine_clean.catalog_id}
    assert len(ids) == 3
    assert nine_deaths.duration == 9.0
    assert nine_deaths.counts.get("deaths") == 1
    assert seven.duration == 7.0
    assert seven.counts.get("deaths") == 0
    assert nine_clean.duration == 9.0
    assert nine_clean.counts.get("deaths") == 0
    ally_nines = [
        item
        for item in items_of(catalog, "zone_ally_control_duration")
        if item.duration == 9.0
    ]
    assert {item.provenance.timeline_interval_id for item in ally_nines} == {
        H17_9_DEATHS_ID,
        H17_9_CLEAN_ID,
    }
    assert seven.duration != 9.0


@pytest.mark.parametrize("case_id", ["H15", "H17"])
def test_control_duration_belongs_to_source_interval(case_id: str) -> None:
    analysis_dir = _require(case_id)
    catalog = build_h_catalog(case_id)
    sources = _timeline_intervals(analysis_dir)
    catalog_items = [
        item
        for item in catalog.items
        if item.catalog_type in ZONE_DURATION_TYPES.values()
    ]
    by_id = {
        item.provenance.timeline_interval_id: item for item in catalog_items
    }
    assert len(catalog_items) == len(sources)
    assert set(by_id) == {interval["id"] for interval in sources}
    for interval in sources:
        item = by_id[interval["id"]]
        assert item.catalog_type == ZONE_DURATION_TYPES[interval["state"]]
        assert item.start_video_time == interval["start_video_time"]
        assert item.end_video_time == interval["end_video_time"]
        assert item.duration == interval["duration"]
        assert item.duration == item.end_video_time - item.start_video_time


@pytest.mark.parametrize("case_id", ["H15", "H17"])
def test_held_and_observed_control_are_preserved(case_id: str) -> None:
    analysis_dir = _require(case_id)
    catalog = build_h_catalog(case_id)
    sources = _timeline_intervals(analysis_dir)
    by_id = {
        item.provenance.timeline_interval_id: item
        for item in catalog.items
        if item.catalog_type in ZONE_DURATION_TYPES.values()
    }
    held = [interval for interval in sources if interval["evidence_basis"] == "held"]
    observed = [
        interval
        for interval in sources
        if interval["evidence_basis"] == "directly_observed"
    ]
    assert held
    assert observed
    for interval in sources:
        item = by_id[interval["id"]]
        assert item.evidence_basis == interval["evidence_basis"]
        assert item.quality == interval["quality"]
    fourteen_or_nine = [
        by_id[interval_id]
        for interval_id in (
            (H15_14_ID,) if case_id == "H15" else (H17_9_DEATHS_ID, H17_9_CLEAN_ID)
        )
    ]
    for item in fourteen_or_nine:
        assert item.evidence_basis == "directly_observed"
        assert item.quality == "observed"


@pytest.mark.parametrize(
    ("case_id", "interval_id", "start_display", "end_display", "start_s", "end_s"),
    [
        ("H15", H15_14_ID, "3:02", "2:48", 182, 168),
        ("H17", H17_9_DEATHS_ID, "3:37", "3:28", 217, 208),
        ("H17", H17_7_ID, "3:22", "3:15", 202, 195),
        ("H17", H17_9_CLEAN_ID, "2:17", "2:08", 137, 128),
    ],
)
def test_control_boundary_clocks_match_observed_timer_samples(
    case_id: str,
    interval_id: str,
    start_display: str,
    end_display: str,
    start_s: int,
    end_s: int,
) -> None:
    analysis_dir = _require(case_id)
    catalog = build_h_catalog(case_id)
    item = _duration_item(catalog, interval_id, "zone_ally_control_duration")
    samples = _timer_samples(analysis_dir)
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
    assert samples[item.start_video_time] == (start_display, start_s)
    assert samples[item.end_video_time] == (end_display, end_s)


@pytest.mark.parametrize("case_id", ["H15", "H17"])
def test_present_control_clocks_come_from_timer_samples(case_id: str) -> None:
    analysis_dir = _require(case_id)
    catalog = build_h_catalog(case_id)
    samples = _timer_samples(analysis_dir)
    for item in catalog.items:
        if item.catalog_type not in ZONE_DURATION_TYPES.values():
            continue
        for clock in (item.start_clock, item.end_clock):
            if clock is None:
                continue
            _assert_clock_supported(clock, samples)


def test_h17_repeated_ally_control_is_not_merged() -> None:
    _require("H17")
    catalog = build_h_catalog("H17")
    items = [
        _duration_item(catalog, interval_id, "zone_ally_control_duration")
        for interval_id in H17_ALLY_103_125
    ]
    assert [item.duration for item in items] == [
        9.0,
        0.0,
        0.5,
        0.0,
        0.0,
        0.0,
        0.0,
        1.5,
        7.0,
    ]
    spanned = [
        item
        for item in items_of(catalog, "zone_ally_control_duration")
        if item.start_video_time == 103.0 and item.end_video_time == 125.0
    ]
    assert spanned == []
    nine_to_later_nine = [
        item
        for item in items_of(catalog, "zone_ally_control_duration")
        if item.start_video_time == 103.0 and item.end_video_time == 192.0
    ]
    assert nine_to_later_nine == []


@pytest.mark.parametrize("case_id", ["H15", "H17"])
def test_repeated_control_intervals_are_not_merged(case_id: str) -> None:
    analysis_dir = _require(case_id)
    catalog = build_h_catalog(case_id)
    sources = sorted(
        _timeline_intervals(analysis_dir),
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


@pytest.mark.parametrize("case_id", ["H15", "H17"])
def test_h15_h17_catalog_output_files_are_byte_identical(
    case_id: str, tmp_path: Path
) -> None:
    analysis_dir = _require(case_id)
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
