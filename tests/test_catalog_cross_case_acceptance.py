"""Cross-case catalog acceptance against stored H12–H18 analyses."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from catalog_fixtures import H_CASES, build_h_catalog, items_of
from typer.testing import CliRunner

from splatoon3_ai_coach.analysis.catalog.vocabulary import (
    UNRESOLVED_CATALOG_TYPES,
    V0_CATALOG_TYPES,
)
from splatoon3_ai_coach.cli.app import app
from splatoon3_ai_coach.media.vision_manifest import load_vision_manifest
from splatoon3_ai_coach.vision.models import TimerReading

runner = CliRunner()
CASE_IDS = ("H12", "H13", "H14", "H15", "H16", "H17", "H18")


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
    sample = samples.get(clock.observation_video_time)
    assert sample is not None
    assert clock.source == "timer_detection"
    assert clock.display == sample[0]
    assert clock.seconds_remaining == sample[1]


@pytest.mark.parametrize("case_id", CASE_IDS)
def test_h_case_catalog_ids_and_types_are_closed(case_id: str) -> None:
    _require(case_id)
    catalog = build_h_catalog(case_id)
    ids = [item.catalog_id for item in catalog.items]
    assert ids
    assert len(ids) == len(set(ids))
    emitted = {item.catalog_type for item in catalog.items}
    assert emitted <= V0_CATALOG_TYPES
    assert emitted.isdisjoint(UNRESOLVED_CATALOG_TYPES)


@pytest.mark.parametrize("case_id", CASE_IDS)
def test_h_case_present_clocks_match_timer_samples(case_id: str) -> None:
    analysis_dir = _require(case_id)
    catalog = build_h_catalog(case_id)
    samples = _timer_samples(analysis_dir)
    for item in catalog.items:
        for clock in (item.clock, item.start_clock, item.end_clock):
            if clock is None:
                continue
            _assert_clock_supported(clock, samples)


@pytest.mark.parametrize("case_id", CASE_IDS)
def test_h_case_cli_rebuild_is_byte_identical_and_source_stays_frozen(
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


def test_h16_and_h17_catalogs_are_the_same_match() -> None:
    _require("H16")
    _require("H17")
    first = build_h_catalog("H16")
    second = build_h_catalog("H17")
    assert first.analysis_id == second.analysis_id
    assert [item.catalog_id for item in first.items] == [
        item.catalog_id for item in second.items
    ]


def test_h15_diagnostic_clocks_are_unaffected_by_held_111_issue() -> None:
    analysis_dir = _require("H15")
    catalog = build_h_catalog("H15")
    item = next(
        candidate
        for candidate in items_of(catalog, "zone_ally_control_duration")
        if candidate.provenance.timeline_interval_id == "int_38e9c6ddc0c45e5b"
    )
    samples = _timer_samples(analysis_dir)
    _assert_clock_supported(item.start_clock, samples)
    _assert_clock_supported(item.end_clock, samples)
    assert item.start_clock is not None
    assert item.end_clock is not None
    assert item.start_clock.display == "3:02"
    assert item.end_clock.display == "2:48"
    held_111 = [
        candidate
        for candidate in catalog.items
        if candidate.evidence_basis == "held"
        and candidate.start_clock is not None
        and candidate.start_clock.display == "1:11"
    ]
    assert held_111
    for candidate in held_111:
        assert candidate.quality == "held"
