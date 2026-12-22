"""Golden catalog mappings against stored H12–H18 analyses."""

from __future__ import annotations

import pytest
from catalog_fixtures import H_CASES, build_h_catalog, items_of

from splatoon3_ai_coach.analysis.catalog.serialize import serialize_catalog


def _require(case_id: str) -> None:
    if not H_CASES[case_id].is_dir():
        pytest.skip(f"stored analysis missing: {H_CASES[case_id]}")


def test_h12_death_to_active_again_durations() -> None:
    _require("H12")
    catalog = build_h_catalog("H12")
    recoveries = items_of(catalog, "death_to_active_again")
    durations = sorted(item.duration for item in recoveries if item.duration is not None)
    assert durations == [8.5, 9.0, 9.0, 9.5]
    roster_85 = [
        item
        for item in items_of(catalog, "roster_state_duration")
        if item.duration == 8.5
    ]
    recovery_85 = [item for item in recoveries if item.duration == 8.5]
    assert recovery_85
    if roster_85:
        assert roster_85[0].catalog_id != recovery_85[0].catalog_id
        assert roster_85[0].provenance.timeline_interval_id != (
            recovery_85[0].provenance.scenario_id
        )


def test_h13_distinct_roster_occurrences() -> None:
    _require("H13")
    catalog = build_h_catalog("H13")
    at_406 = [
        item
        for item in items_of(catalog, "roster_transition")
        if item.video_time == 90.5
    ]
    at_403 = [
        item
        for item in items_of(catalog, "roster_transition")
        if item.video_time == 94.0
    ]
    interval = [
        item
        for item in items_of(catalog, "roster_state_duration")
        if item.start_video_time == 90.5 and item.end_video_time == 93.5
    ]
    assert len(at_406) == 1
    assert at_406[0].state_before == "3v4"
    assert at_406[0].state_after == "3v3"
    assert at_406[0].clock is not None
    assert at_406[0].clock.display == "4:06"
    assert len(at_403) == 1
    assert at_403[0].state_before == "3v3"
    assert at_403[0].state_after == "2v2"
    assert at_403[0].clock is not None
    assert at_403[0].clock.display == "4:03"
    assert len(interval) == 1
    assert interval[0].state == "3v3"
    assert interval[0].duration == 3.0
    assert interval[0].start_clock is not None
    assert interval[0].start_clock.display == "4:06"
    assert interval[0].end_clock is not None
    assert interval[0].end_clock.display == "4:03"
    assert at_406[0].catalog_id != at_403[0].catalog_id
    assert at_406[0].catalog_id != interval[0].catalog_id
    assert at_406[0].provenance.timeline_event_id == "evt_cc1a94bf5c445609"
    assert at_403[0].provenance.timeline_event_id == "evt_527bcaf39a920cf4"
    assert at_406[0].duration is None
    assert at_403[0].duration is None


def test_h14_alive_stretch_duration_27() -> None:
    _require("H14")
    catalog = build_h_catalog("H14")
    stretches = [
        item
        for item in items_of(catalog, "alive_stretch")
        if item.provenance.timeline_interval_id == "int_b7ae1b4e25470c71"
    ]
    assert len(stretches) == 1
    item = stretches[0]
    assert item.start_video_time == 74.0
    assert item.end_video_time == 101.0
    assert item.duration == 27.0
    assert "point_observation" not in item.values
    assert item.start_clock is not None
    assert item.start_clock.display == "4:02"
    assert item.end_clock is not None
    assert item.end_clock.display == "3:35"
    roster_27 = [
        other
        for other in items_of(catalog, "roster_state_duration")
        if other.duration == 27.0
    ]
    for other in roster_27:
        assert other.catalog_id != item.catalog_id


def test_h15_ally_control_duration_14() -> None:
    _require("H15")
    catalog = build_h_catalog("H15")
    items = [
        item
        for item in items_of(catalog, "zone_ally_control_duration")
        if item.provenance.timeline_interval_id == "int_38e9c6ddc0c45e5b"
    ]
    eleven = [
        item
        for item in items_of(catalog, "zone_ally_control_duration")
        if item.provenance.timeline_interval_id == "int_753f4bdc82486ccc"
    ]
    assert len(items) == 1
    assert items[0].duration == 14.0
    assert items[0].start_video_time == 138.5
    assert items[0].end_video_time == 152.5
    assert items[0].evidence_basis == "directly_observed"
    assert items[0].start_clock is not None
    assert items[0].start_clock.display == "3:02"
    assert items[0].end_clock is not None
    assert items[0].end_clock.display == "2:48"
    assert len(eleven) == 1
    assert eleven[0].duration == 11.0
    assert eleven[0].catalog_id != items[0].catalog_id


def test_h16_neutral_occurrence_at_402() -> None:
    _require("H16")
    catalog = build_h_catalog("H16")
    neutrals = [
        item
        for item in items_of(catalog, "zone_neutral_duration")
        if item.start_video_time == 78.0
    ]
    changes = [
        item
        for item in items_of(catalog, "zone_opponent_to_neutral")
        if item.video_time == 78.0
    ]
    assert neutrals
    assert changes
    assert changes[0].clock is not None
    assert changes[0].clock.display == "4:02"
    opponent = [
        item
        for item in items_of(catalog, "zone_opponent_control_duration")
        if item.start_clock is not None and item.start_clock.display == "4:04"
    ]
    for item in opponent:
        assert item.catalog_id != neutrals[0].catalog_id


def test_h17_distinct_control_durations() -> None:
    _require("H17")
    catalog = build_h_catalog("H17")
    seven = [
        item
        for item in items_of(catalog, "zone_ally_control_duration")
        if item.provenance.timeline_interval_id == "int_bb92e731c48555b5"
    ]
    nine_deaths = [
        item
        for item in items_of(catalog, "zone_ally_control_duration")
        if item.provenance.timeline_interval_id == "int_8e7c400a7237bd60"
    ]
    nine_clean = [
        item
        for item in items_of(catalog, "zone_ally_control_duration")
        if item.provenance.timeline_interval_id == "int_72bd3961028fb799"
    ]
    assert len(seven) == 1 and seven[0].duration == 7.0
    assert seven[0].counts.get("deaths") == 0
    assert seven[0].start_clock is not None
    assert seven[0].start_clock.display == "3:22"
    assert len(nine_deaths) == 1 and nine_deaths[0].duration == 9.0
    assert nine_deaths[0].counts.get("deaths") == 1
    assert nine_deaths[0].start_clock is not None
    assert nine_deaths[0].start_clock.display == "3:37"
    assert nine_deaths[0].end_clock is not None
    assert nine_deaths[0].end_clock.display == "3:28"
    assert len(nine_clean) == 1 and nine_clean[0].duration == 9.0
    assert nine_clean[0].counts.get("deaths") == 0
    assert nine_clean[0].start_clock is not None
    assert nine_clean[0].start_clock.display == "2:17"
    assert nine_clean[0].end_clock is not None
    assert nine_clean[0].end_clock.display == "2:08"
    ids = {seven[0].catalog_id, nine_deaths[0].catalog_id, nine_clean[0].catalog_id}
    assert len(ids) == 3
    assert seven[0].evidence_basis == "directly_observed"
    assert nine_deaths[0].evidence_basis == "directly_observed"
    assert nine_clean[0].evidence_basis == "directly_observed"


def test_h18_unmerged_ally_control_intervals() -> None:
    _require("H18")
    catalog = build_h_catalog("H18")
    first = [
        item
        for item in items_of(catalog, "zone_ally_control_duration")
        if item.start_video_time == 66.5 and item.end_video_time == 84.5
    ]
    second = [
        item
        for item in items_of(catalog, "zone_ally_control_duration")
        if item.start_video_time == 87.0 and item.end_video_time == 96.5
    ]
    merged = [
        item
        for item in items_of(catalog, "zone_ally_control_duration")
        if item.start_video_time == 66.5 and item.end_video_time == 96.5
    ]
    neutral = [
        item
        for item in items_of(catalog, "zone_neutral_duration")
        if item.start_video_time == 85.0 and item.end_video_time == 86.5
    ]
    assert len(first) == 1
    assert len(second) == 1
    assert merged == []
    assert first[0].catalog_id != second[0].catalog_id
    assert first[0].provenance.timeline_interval_id == "int_a04ff1d984673b14"
    assert second[0].provenance.timeline_interval_id == "int_160db1d023c57829"
    assert first[0].duration == 18.0
    assert second[0].duration == 9.5
    assert first[0].start_clock is not None
    assert first[0].start_clock.display == "3:50"
    assert first[0].end_clock is not None
    assert first[0].end_clock.display == "3:20"
    assert second[0].start_clock is not None
    assert second[0].start_clock.display == "3:16"
    assert second[0].end_clock is not None
    assert second[0].end_clock.display == "3:00"
    assert len(neutral) == 1
    assert neutral[0].provenance.timeline_interval_id == "int_7f4f47e966c9e55a"
    assert neutral[0].catalog_id != first[0].catalog_id
    assert neutral[0].catalog_id != second[0].catalog_id


def test_h_catalogs_are_byte_identical_on_rebuild() -> None:
    _require("H14")
    first = serialize_catalog(build_h_catalog("H14"))
    second = serialize_catalog(build_h_catalog("H14"))
    assert first == second
