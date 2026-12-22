"""Negative catalog tests for coverage, clocks, identity, and MATCH_END."""

from __future__ import annotations

from catalog_fixtures import (
    death_event,
    items_of,
    make_event,
    make_interval,
    make_timeline,
    match_end_event,
    timeline_clock,
)

from splatoon3_ai_coach.analysis.catalog.adapters import CatalogSources
from splatoon3_ai_coach.analysis.catalog.build import build_catalog_from_sources
from splatoon3_ai_coach.analysis.catalog.clocks import CatalogClock


def _sources(**kwargs) -> CatalogSources:
    timeline = kwargs.pop("timeline")
    return CatalogSources(
        analysis_id=timeline.analysis_id,
        events=tuple(kwargs.get("events", ())),
        snapshots=tuple(kwargs.get("snapshots", ())),
        scenarios=tuple(kwargs.get("scenarios", ())),
        scenario_contexts=tuple(kwargs.get("scenario_contexts", ())),
        game_flow=None,
        timeline=timeline,
        battle_mode_id=timeline.battle_mode_id,
    )


def test_roster_unknown_gap_is_not_bridged() -> None:
    timeline = make_timeline(
        intervals=[
            make_interval("int_a", "roster", "3v3", 10.0, 12.0),
            make_interval(
                "int_gap",
                "roster",
                "unknown",
                12.5,
                14.0,
                evidence_basis="unavailable",
                coverage_status="unavailable",
            ),
            make_interval("int_b", "roster", "3v3", 14.5, 16.0),
        ]
    )
    catalog = build_catalog_from_sources(_sources(timeline=timeline))
    durations = items_of(catalog, "roster_state_duration")
    spans = {(item.start_video_time, item.end_video_time) for item in durations}
    assert (10.0, 16.0) not in spans
    assert (10.0, 12.0) in spans
    assert (14.5, 16.0) in spans


def test_held_control_interval_keeps_held_status() -> None:
    timeline = make_timeline(
        intervals=[
            make_interval(
                "int_held",
                "zone_control",
                "ally_control",
                20.0,
                24.0,
                evidence_basis="held",
                quality="held",
                coverage_status="held",
            )
        ]
    )
    catalog = build_catalog_from_sources(_sources(timeline=timeline))
    items = items_of(catalog, "zone_ally_control_duration")
    assert len(items) == 1
    assert items[0].evidence_basis == "held"
    assert items[0].quality == "held"


def test_two_same_state_intervals_stay_distinct() -> None:
    timeline = make_timeline(
        intervals=[
            make_interval("int_one", "zone_control", "ally_control", 10.0, 14.0),
            make_interval("int_two", "zone_control", "ally_control", 20.0, 24.0),
        ]
    )
    catalog = build_catalog_from_sources(_sources(timeline=timeline))
    items = items_of(catalog, "zone_ally_control_duration")
    assert len(items) == 2
    assert items[0].catalog_id != items[1].catalog_id
    assert items[0].duration == items[1].duration == 4.0


def test_missing_timer_does_not_invent_clock() -> None:
    timeline = make_timeline(
        events=[
            make_event(
                "evt_roster",
                "player_count_changed",
                30.0,
                state_before="4v4",
                state_after="3v4",
            )
        ]
    )

    def lookup(_video_time: float) -> CatalogClock | None:
        return None

    catalog = build_catalog_from_sources(
        _sources(timeline=timeline), clock_lookup=lookup
    )
    items = items_of(catalog, "roster_transition")
    assert len(items) == 1
    assert items[0].clock is None


def test_ready_observation_end_is_not_match_long_ready() -> None:
    timeline = make_timeline(
        intervals=[
            make_interval(
                "int_ready",
                "special_gauge",
                "ready",
                40.0,
                50.0,
                end_reason="end_of_stream",
            )
        ]
    )
    catalog = build_catalog_from_sources(_sources(timeline=timeline))
    assert items_of(catalog, "special_ready_interval")
    assert items_of(catalog, "special_ready_observation_ended")
    assert items_of(catalog, "special_ready_through_match_end") == []


def test_incomplete_splat_coverage_does_not_emit_zero() -> None:
    timeline = make_timeline(
        intervals=[
            make_interval(
                "int_alive",
                "player_lifecycle",
                "alive",
                10.0,
                20.0,
                splats=None,
                coverage_status="partial",
            )
        ]
    )
    catalog = build_catalog_from_sources(_sources(timeline=timeline))
    alive = items_of(catalog, "alive_stretch")
    assert len(alive) == 1
    assert alive[0].counts.get("splats") is None
    assert items_of(catalog, "no_splat_interval") == []


def test_events_after_match_end_are_excluded() -> None:
    timeline = make_timeline(
        events=[
            make_event(
                "evt_after",
                "player_count_changed",
                50.0,
                state_before="4v4",
                state_after="3v4",
            )
        ],
        intervals=[
            make_interval("int_after", "roster", "3v4", 50.0, 55.0),
        ],
        domain_end=50.0,
    )
    catalog = build_catalog_from_sources(
        _sources(
            timeline=timeline,
            events=(death_event(10.0), death_event(60.0), match_end_event(50.0)),
        )
    )
    assert items_of(catalog, "roster_transition") == []
    assert items_of(catalog, "roster_state_duration") == []
    deaths = items_of(catalog, "consecutive_deaths_2")
    assert deaths == []
    for item in catalog.items:
        time = item.video_time if item.video_time is not None else item.start_video_time
        assert time is not None and time < 50.0


def test_family_consecutive_ignores_unrelated_events() -> None:
    timeline = make_timeline(
        events=[
            make_event(
                "evt_r1",
                "player_count_changed",
                10.0,
                state_before="4v4",
                state_after="3v4",
            ),
            make_event("evt_death", "player_eliminated", 11.0),
            make_event(
                "evt_r2",
                "player_count_changed",
                12.0,
                state_before="3v4",
                state_after="3v3",
            ),
        ]
    )
    catalog = build_catalog_from_sources(_sources(timeline=timeline))
    patterns = items_of(catalog, "consecutive_roster_transitions")
    assert len(patterns) == 1
    assert patterns[0].provenance.member_timeline_ids == ["evt_r1", "evt_r2"]


def test_duration_is_not_transferred_across_intervals() -> None:
    clock = timeline_clock(240, 10.0, "4:00")
    timeline = make_timeline(
        intervals=[
            make_interval(
                "int_alive",
                "player_lifecycle",
                "alive",
                10.0,
                37.0,
                start_clock=clock,
            ),
            make_interval("int_roster", "roster", "3v2", 40.0, 48.5),
        ]
    )
    catalog = build_catalog_from_sources(_sources(timeline=timeline))
    alive = items_of(catalog, "alive_stretch")[0]
    roster = items_of(catalog, "roster_state_duration")[0]
    assert alive.duration == 27.0
    assert roster.duration == 8.5
    assert alive.catalog_id != roster.catalog_id
