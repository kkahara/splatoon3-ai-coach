"""Unit tests for the Significant Event registry and extractors."""

from __future__ import annotations

import pytest

from splatoon3_ai_coach.analysis.scenario_evidence import (
    PlayerCountPoint,
    SpecialReading,
)
from splatoon3_ai_coach.analysis.timeline.build import (
    TimelineSources,
    compile_match_timeline,
)
from splatoon3_ai_coach.analysis.timeline.registry import (
    EventDefinition,
    EventRegistry,
    build_default_registry,
    parse_detector_name,
)
from splatoon3_ai_coach.vision.models import (
    GameEvent,
    GameEventReason,
    GameEventSource,
    GameEventType,
    GameStateSnapshot,
)

ALL_DETECTORS = frozenset(
    {
        "active_gameplay",
        "death",
        "low_ink",
        "map_overlay",
        "player_count",
        "respawn",
        "score",
        "special_gauge",
        "splat",
        "timer",
        "zone_control",
    }
)


def _snap(t: float, **kwargs) -> GameStateSnapshot:
    defaults = {
        "timestamp": t,
        "match_phase": "in_match",
        "player_lifecycle": "alive",
        "ally_alive_count": 4,
        "opponent_alive_count": 4,
        "zone_control_state": "neutral",
        "zone_control_quality": "observed",
        "quality": "observed",
        "evidence_ids": [
            f"{'a' * 64}:result:{int(t * 60)}:zone_control:zone_control@0.2.0:abc123"
        ],
    }
    defaults.update(kwargs)
    return GameStateSnapshot(**defaults)


def _ev(
    event_type: GameEventType,
    t: float,
    *,
    end_time: float | None = None,
    reason: GameEventReason | None = None,
    from_lifecycle: str | None = None,
    to_lifecycle: str | None = None,
    from_zone_control: str | None = None,
    to_zone_control: str | None = None,
    source: GameEventSource = GameEventSource.LIFECYCLE,
) -> GameEvent:
    return GameEvent(
        event_type=event_type,
        start_time=t,
        end_time=end_time,
        confidence=1.0,
        source=source,
        reason=reason,
        from_lifecycle=from_lifecycle,
        to_lifecycle=to_lifecycle,
        from_zone_control=from_zone_control,
        to_zone_control=to_zone_control,
        evidence_ids=[f"{'b' * 64}:result:{int(t * 60)}:death:death@0.2.0:def456"],
    )


def test_parse_detector_name() -> None:
    eid = f"{'a' * 64}:result:4710:zone_control:zone_control@0.2.0:306f27883370"
    assert parse_detector_name(eid) == "zone_control"
    assert parse_detector_name("not-canonical") is None


def test_registry_extensibility() -> None:
    reg = EventRegistry()
    reg.register_definition(
        EventDefinition(
            "custom_checkpoint", "objective", "authorized", modes=("rainmaker",)
        )
    )
    assert reg.is_authorized("custom_checkpoint", "rainmaker")
    assert not reg.is_authorized("custom_checkpoint", "splat_zones")
    assert len(reg.list_definitions()) == 1


def test_default_registry_marks_unobservable_and_unauthorized() -> None:
    reg = build_default_registry()
    assert reg.get("special_activated").support_status == "unobservable"  # type: ignore[union-attr]
    assert reg.get("overtime_started").support_status == "unobservable"  # type: ignore[union-attr]
    assert reg.get("tower_control_changed").support_status == "unauthorized"  # type: ignore[union-attr]
    assert reg.is_authorized("zone_control_changed", "splat_zones")
    assert not reg.is_authorized("zone_control_changed", "rainmaker")


def test_lifecycle_and_span_events_extracted() -> None:
    sources = TimelineSources(
        analysis_id="a1",
        battle_mode_id="splat_zones",
        enabled_detectors=ALL_DETECTORS,
        snapshots=[_snap(10.0), _snap(10.5)],
        events=[
            _ev(GameEventType.DEATH, 10.0, from_lifecycle="alive", to_lifecycle="dead"),
            _ev(
                GameEventType.RESPAWN,
                17.5,
                from_lifecycle="dead",
                to_lifecycle="respawned",
            ),
            _ev(
                GameEventType.ACTIVE_AGAIN,
                20.0,
                from_lifecycle="awaiting_control",
                to_lifecycle="alive",
            ),
            _ev(GameEventType.SPLAT, 12.0, source=GameEventSource.SPLAT_EPISODE),
            _ev(GameEventType.LOW_INK, 11.0, end_time=12.5, source=GameEventSource.STATE),
            _ev(
                GameEventType.MAP_OVERLAY,
                13.0,
                end_time=14.0,
                source=GameEventSource.STATE,
            ),
        ],
    )
    tl = compile_match_timeline(sources)
    types = [e.event_type for e in tl.events]
    assert "player_eliminated" in types
    assert "player_respawned" in types
    assert "player_active_again" in types
    assert "player_splat" in types
    assert "ink_depleted" in types
    assert "ink_recovered" in types
    assert "map_overlay_opened" in types
    assert "map_overlay_closed" in types


def test_zone_control_deduplicates_duplicate_events_at_same_timestamp() -> None:
    sources = TimelineSources(
        analysis_id="a1",
        battle_mode_id="splat_zones",
        enabled_detectors=ALL_DETECTORS,
        snapshots=[_snap(10.0)],
        events=[
            _ev(
                GameEventType.ALLY_LOSE_CONTROL,
                10.0,
                from_zone_control="ally_control",
                to_zone_control="opponent_control",
                source=GameEventSource.STATE,
            ),
            _ev(
                GameEventType.OPPONENT_GAIN_CONTROL,
                10.0,
                from_zone_control="ally_control",
                to_zone_control="opponent_control",
                source=GameEventSource.STATE,
            ),
            _ev(
                GameEventType.ZONE_CONTROL_CHANGED,
                10.0,
                from_zone_control="ally_control",
                to_zone_control="opponent_control",
                source=GameEventSource.STATE,
            ),
        ],
    )
    tl = compile_match_timeline(sources)
    zone_events = [e for e in tl.events if e.event_type == "zone_control_changed"]
    assert len(zone_events) == 1
    assert zone_events[0].state_before == "ally_control"
    assert zone_events[0].state_after == "opponent_control"
    link = tl.evidence_map[zone_events[0].evidence_alias]
    assert len(link.event_keys) == 3


def test_special_gauge_threshold_crossings_and_no_duplicates() -> None:
    readings = [
        SpecialReading(video_time=1.0, visible=True, fill_fraction=0.50, ready=False),
        SpecialReading(video_time=2.0, visible=True, fill_fraction=0.80, ready=False),
        SpecialReading(video_time=2.5, visible=True, fill_fraction=0.82, ready=False),
        SpecialReading(video_time=3.0, visible=True, fill_fraction=0.90, ready=False),
        SpecialReading(video_time=3.5, visible=True, fill_fraction=0.95, ready=False),
        SpecialReading(video_time=4.0, visible=True, fill_fraction=1.00, ready=True),
        SpecialReading(video_time=4.5, visible=True, fill_fraction=1.00, ready=True),
        # Hidden frame must NOT re-arm thresholds
        SpecialReading(video_time=5.0, visible=False, fill_fraction=None, ready=False),
        SpecialReading(video_time=5.5, visible=True, fill_fraction=1.00, ready=True),
        # Drop below 80% must NOT emit special_activated; re-arms thresholds
        SpecialReading(video_time=6.0, visible=True, fill_fraction=0.00, ready=False),
    ]
    sources = TimelineSources(
        analysis_id="a1",
        battle_mode_id="turf_war",
        enabled_detectors=ALL_DETECTORS,
        snapshots=[_snap(t) for t in [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]],
        special_readings=readings,
    )
    tl = compile_match_timeline(sources)
    sg_events = [e for e in tl.events if e.category == "special"]
    assert [(e.event_type, e.video_time) for e in sg_events] == [
        ("special_gauge_crossed_80", 2.0),
        ("special_gauge_crossed_90", 3.0),
        ("special_gauge_reached_100", 4.0),
    ]


def test_roster_count_changed_ignores_repeated_equal_counts() -> None:
    pts = [
        PlayerCountPoint(video_time=1.0, ally_alive_count=4, opponent_alive_count=4),
        PlayerCountPoint(video_time=1.5, ally_alive_count=4, opponent_alive_count=4),
        PlayerCountPoint(video_time=2.0, ally_alive_count=3, opponent_alive_count=4),
        PlayerCountPoint(video_time=2.5, ally_alive_count=3, opponent_alive_count=4),
        PlayerCountPoint(video_time=3.0, ally_alive_count=3, opponent_alive_count=3),
    ]
    sources = TimelineSources(
        analysis_id="a1",
        enabled_detectors=ALL_DETECTORS,
        snapshots=[_snap(t) for t in [1.0, 1.5, 2.0, 2.5, 3.0]],
        roster_points=pts,
    )
    tl = compile_match_timeline(sources)
    rc = [e for e in tl.events if e.event_type == "player_count_changed"]
    assert [(e.video_time, e.state_before, e.state_after) for e in rc] == [
        (2.0, "4v4", "3v4"),
        (3.0, "3v4", "3v3"),
    ]


def test_event_ordering_and_ids_independent_of_input_order() -> None:
    events = [
        _ev(GameEventType.SPLAT, 15.0, source=GameEventSource.SPLAT_EPISODE),
        _ev(GameEventType.DEATH, 10.0),
        _ev(GameEventType.RESPAWN, 18.0),
        _ev(GameEventType.DEATH, 25.0),
    ]
    snaps = [_snap(t) for t in [10.0, 15.0, 18.0, 25.0]]
    tl_a = compile_match_timeline(
        TimelineSources(analysis_id="det", snapshots=snaps, events=events)
    )
    tl_b = compile_match_timeline(
        TimelineSources(
            analysis_id="det",
            snapshots=list(reversed(snaps)),
            events=list(reversed(events)),
        )
    )
    assert tl_a.model_dump() == tl_b.model_dump()


@pytest.mark.parametrize("mode", ["tower_control", "rainmaker", "clam_blitz", None])
def test_zone_control_event_unauthorized_outside_splat_zones(mode: str | None) -> None:
    sources = TimelineSources(
        analysis_id="m1",
        battle_mode_id=mode,
        enabled_detectors=ALL_DETECTORS,
        snapshots=[_snap(10.0)],
        events=[
            _ev(
                GameEventType.ALLY_GAIN_CONTROL,
                10.0,
                from_zone_control="neutral",
                to_zone_control="ally_control",
                source=GameEventSource.STATE,
            )
        ],
    )
    tl = compile_match_timeline(sources)
    ze = [e for e in tl.events if e.event_type == "zone_control_changed"]
    assert len(ze) == 1
    assert ze[0].authorized is False


def test_special_gauge_100_prefers_fill_fraction_over_ready_flag() -> None:
    """ready=True only triggers 100% when fill_fraction is None (contract §2.2)."""
    readings = [
        SpecialReading(video_time=1.0, visible=True, fill_fraction=0.0, ready=False),
        # 1-frame detector spike: ready=True on empty gauge must NOT emit 100%.
        SpecialReading(video_time=1.5, visible=True, fill_fraction=0.0, ready=True),
        SpecialReading(video_time=2.0, visible=True, fill_fraction=0.5, ready=True),
        # Unavailable fill_fraction falls back to ready=True.
        SpecialReading(video_time=2.5, visible=True, fill_fraction=None, ready=True),
        # Drop below 0.80 re-arms thresholds.
        SpecialReading(video_time=3.0, visible=True, fill_fraction=0.2, ready=False),
        # fill_fraction=1.0 reaches 100% even when ready=False.
        SpecialReading(video_time=3.5, visible=True, fill_fraction=1.0, ready=False),
    ]
    sources = TimelineSources(
        analysis_id="sg-contract",
        battle_mode_id="turf_war",
        enabled_detectors=ALL_DETECTORS,
        snapshots=[_snap(t) for t in [1.0, 1.5, 2.0, 2.5, 3.0, 3.5]],
        special_readings=readings,
    )
    tl = compile_match_timeline(sources)
    reached = [
        e.video_time
        for e in tl.events
        if e.event_type == "special_gauge_reached_100"
    ]
    assert reached == [2.5, 3.5]


def test_compile_excludes_pre_domain_start_events_and_readings() -> None:
    """Intro/opening_countdown events and readings before domain_start are dropped."""
    snaps = [
        _snap(1.0, match_phase="intro"),
        _snap(5.0, match_phase="opening_countdown"),
        _snap(10.0, match_phase="in_match"),
        _snap(12.0, match_phase="in_match"),
    ]
    events = [
        _ev(
            GameEventType.LOW_INK,
            4.0,
            end_time=4.5,
            source=GameEventSource.STATE,
        ),
        _ev(GameEventType.DEATH, 11.0),
    ]
    roster_pts = [
        PlayerCountPoint(video_time=4.0, ally_alive_count=4, opponent_alive_count=3),
        PlayerCountPoint(video_time=10.0, ally_alive_count=4, opponent_alive_count=4),
        PlayerCountPoint(video_time=12.0, ally_alive_count=3, opponent_alive_count=4),
    ]
    special = [
        SpecialReading(video_time=4.0, visible=True, fill_fraction=None, ready=True),
        SpecialReading(video_time=10.0, visible=True, fill_fraction=0.0, ready=False),
        SpecialReading(video_time=12.0, visible=True, fill_fraction=0.85, ready=False),
    ]
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="pre-domain",
            battle_mode_id="turf_war",
            enabled_detectors=ALL_DETECTORS,
            snapshots=snaps,
            events=events,
            roster_points=roster_pts,
            special_readings=special,
        )
    )
    assert tl.domain_start == 10.0
    assert all(e.video_time >= 10.0 for e in tl.events)
    assert all(iv.start_video_time >= 10.0 for iv in tl.intervals)
