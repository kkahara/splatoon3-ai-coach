"""H14 catalog review checks: markers, allowlist, MATCH_END, relationships."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from catalog_fixtures import (
    H_CASES,
    build_h_catalog,
    items_of,
    make_interval,
    make_timeline,
)
from typer.testing import CliRunner

from splatoon3_ai_coach.analysis.catalog.adapters import (
    CatalogSources,
    load_catalog_sources,
)
from splatoon3_ai_coach.analysis.catalog.build import build_catalog_from_sources
from splatoon3_ai_coach.analysis.catalog.relationships import (
    payload_behavior_for,
    relation_for,
    select_catalog_type,
)
from splatoon3_ai_coach.analysis.catalog.vocabulary import (
    UNRESOLVED_CATALOG_TYPES,
    V0_CATALOG_TYPES,
)
from splatoon3_ai_coach.cli.app import app
from splatoon3_ai_coach.vision.models import GameEventType

runner = CliRunner()
H14_ZERO_ALIVE_IDS = {
    "int_54f296405db32f50",
    "int_13df24dee677d254",
    "int_a9c33e88c924e601",
    "int_ee5eae911eaef221",
    "int_4744095d7be0256f",
    "int_ae5d66cd1adc658c",
    "int_89851234b95ce646",
    "int_90453e31a296e16b",
}


def _require_h14() -> Path:
    analysis_dir = H_CASES["H14"]
    if not analysis_dir.is_dir():
        pytest.skip(f"stored analysis missing: {analysis_dir}")
    return analysis_dir


def test_h14_zero_duration_alive_stretches_are_point_observations() -> None:
    _require_h14()
    catalog = build_h_catalog("H14")
    zeros = [
        item
        for item in items_of(catalog, "alive_stretch")
        if item.duration == 0.0
    ]
    assert len(zeros) == 8
    assert {item.provenance.timeline_interval_id for item in zeros} == (
        H14_ZERO_ALIVE_IDS
    )
    for item in zeros:
        assert item.values.get("point_observation") is True
        assert item.start_video_time == item.end_video_time


def test_h14_positive_alive_stretches_are_unmarked() -> None:
    _require_h14()
    catalog = build_h_catalog("H14")
    positive = [
        item
        for item in items_of(catalog, "alive_stretch")
        if item.duration is not None and item.duration > 0.0
    ]
    assert positive
    for item in positive:
        assert "point_observation" not in item.values
    stretch = next(
        item
        for item in items_of(catalog, "alive_stretch")
        if item.provenance.timeline_interval_id == "int_b7ae1b4e25470c71"
    )
    assert stretch.duration == 27.0
    assert "point_observation" not in stretch.values


def test_final_observed_zero_duration_alive_is_marked() -> None:
    timeline = make_timeline(
        intervals=[
            make_interval("int_alive", "player_lifecycle", "alive", 10.0, 10.0),
        ]
    )
    sources = CatalogSources(
        analysis_id=timeline.analysis_id,
        events=(),
        snapshots=(),
        scenarios=(),
        scenario_contexts=(),
        game_flow=None,
        timeline=timeline,
        battle_mode_id=timeline.battle_mode_id,
    )
    catalog = build_catalog_from_sources(sources)
    stretch = items_of(catalog, "alive_stretch")
    final = items_of(catalog, "final_observed_alive_stretch")
    assert len(stretch) == 1
    assert len(final) == 1
    assert stretch[0].values.get("point_observation") is True
    assert final[0].values.get("point_observation") is True
    assert final[0].provenance.timeline_interval_id == "int_alive"


def test_h14_point_marker_preserves_source_interval_certainty() -> None:
    analysis_dir = _require_h14()
    timeline_path = analysis_dir / "coach_match" / "timeline.json"
    before = timeline_path.read_bytes()
    sources = load_catalog_sources(analysis_dir)
    catalog = build_catalog_from_sources(sources)
    after = timeline_path.read_bytes()
    assert after == before
    intervals = {
        interval.id: interval
        for interval in sources.timeline.intervals
        if interval.dimension == "player_lifecycle" and interval.state == "alive"
    }
    for item in items_of(catalog, "alive_stretch"):
        source = intervals[item.provenance.timeline_interval_id or ""]
        assert item.start_video_time == source.start_video_time
        assert item.end_video_time == source.end_video_time
        assert item.start_boundary_certainty == source.start_boundary_certainty
        assert item.end_boundary_certainty == source.end_boundary_certainty
        if source.duration == 0.0:
            assert item.values.get("point_observation") is True
        else:
            assert "point_observation" not in item.values


def test_h14_has_no_match_end_and_uses_observation_end() -> None:
    analysis_dir = _require_h14()
    sources = load_catalog_sources(analysis_dir)
    assert all(
        event.event_type is not GameEventType.MATCH_END
        for event in sources.events
    )
    catalog = build_catalog_from_sources(sources)
    assert catalog.domain_end is None
    assert items_of(catalog, "alive_at_match_end") == []
    final = items_of(catalog, "final_observed_alive_stretch")
    assert len(final) == 1
    assert final[0].end_boundary_basis == "observation_end"
    assert final[0].end_boundary_certainty == "uncertain"
    assert "point_observation" not in final[0].values


def test_h14_emitted_types_stay_on_v0_allowlist() -> None:
    _require_h14()
    catalog = build_h_catalog("H14")
    emitted = {item.catalog_type for item in catalog.items}
    assert emitted <= V0_CATALOG_TYPES
    assert emitted.isdisjoint(UNRESOLVED_CATALOG_TYPES)
    assert "deaths_in_rolling_window" not in emitted


def test_relationship_map_encodes_payload_behavior() -> None:
    identical = relation_for("living_roster_counts", "roster_state_duration")
    assert identical is not None
    assert identical.relationship == "identical_alternative"
    assert identical.payload_behavior == "select_one_canonical_item"
    assert identical.canonical == "roster_state_duration"
    assert (
        select_catalog_type("living_roster_counts", "roster_state_duration")
        == "roster_state_duration"
    )
    assert (
        select_catalog_type(
            "living_roster_counts",
            "roster_state_duration",
            statement_kind="living_counts",
        )
        == "living_roster_counts"
    )
    same_class = relation_for(
        "roster_same_class_transition", "roster_transition"
    )
    assert same_class is not None
    assert same_class.canonical == "roster_transition"
    assert (
        select_catalog_type(
            "roster_same_class_transition",
            "roster_transition",
            statement_kind="same_class_change",
        )
        == "roster_same_class_transition"
    )
    assert (
        payload_behavior_for("alive_stretch", "no_splat_interval")
        == "may_both_be_cited"
    )
    assert (
        payload_behavior_for("alive_stretch", "death_to_active_again")
        == "may_both_be_cited"
    )
    assert (
        payload_behavior_for(
            "final_observed_alive_stretch", "alive_stretch"
        )
        == "prefer_appropriate_specific_or_general_item"
    )


def test_h14_catalog_output_files_are_byte_identical(tmp_path: Path) -> None:
    analysis_dir = _require_h14()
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
    first_bytes = (first_dir / "match_catalog.json").read_bytes()
    second_bytes = (second_dir / "match_catalog.json").read_bytes()
    assert first_bytes == second_bytes
    payload = json.loads(first_bytes)
    assert payload["schema_version"] == "catalog-v0"
    assert payload["items"]
