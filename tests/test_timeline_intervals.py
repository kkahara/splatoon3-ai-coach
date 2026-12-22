"""Unit and semantic tests (Cases A-F) for Continuity Intervals and coverage."""

from __future__ import annotations

from splatoon3_ai_coach.analysis.scenario_evidence import SpecialReading
from splatoon3_ai_coach.analysis.timeline.build import (
    TimelineSources,
    compile_match_timeline,
)
from splatoon3_ai_coach.analysis.timeline.coverage import (
    CoveragePolicy,
    DimensionGapPolicy,
)
from splatoon3_ai_coach.analysis.timeline.models import TimelineClock
from splatoon3_ai_coach.vision.models import (
    GameEvent,
    GameEventReason,
    GameEventSource,
    GameEventType,
    GameStateSnapshot,
    SourceFrameReference,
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


def _snap(
    t: float,
    *,
    zone: str = "neutral",
    zone_q: str = "observed",
    lifecycle: str = "alive",
    ally: int | None = 4,
    opp: int | None = 4,
) -> GameStateSnapshot:
    return GameStateSnapshot(
        timestamp=t,
        match_phase="in_match",
        player_lifecycle=lifecycle,  # type: ignore[arg-type]
        ally_alive_count=ally,
        opponent_alive_count=opp,
        zone_control_state=zone,  # type: ignore[arg-type]
        zone_control_quality=zone_q,  # type: ignore[arg-type]
        quality="observed",
        evidence_ids=[
            f"{'a' * 64}:result:{int(t * 60)}:zone_control:zone_control@0.2.0:111111",
            f"{'a' * 64}:result:{int(t * 60)}:player_count:player_count@0.2.0:222222",
        ],
    )


def _zone_ev(etype: GameEventType, t: float, before: str, after: str) -> GameEvent:
    return GameEvent(
        event_type=etype,
        start_time=t,
        confidence=1.0,
        source=GameEventSource.STATE,
        reason=GameEventReason.ZONE_CONTROL_TRANSITION,
        from_zone_control=before,
        to_zone_control=after,
        evidence_ids=[
            f"{'a' * 64}:result:{int(t * 60)}:zone_control:zone_control@0.2.0:999999"
        ],
    )


def test_case_a_sustained_objective_control() -> None:
    """Case A: Allied team captures zone and maintains control for 30 seconds."""
    snaps = [_snap(t * 0.5, zone="ally_control") for t in range(40, 101)]  # 20.0..50.0
    events = [_zone_ev(GameEventType.ALLY_GAIN_CONTROL, 20.0, "neutral", "ally_control")]
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="case-a",
            battle_mode_id="splat_zones",
            enabled_detectors=ALL_DETECTORS,
            snapshots=snaps,
            events=events,
        )
    )
    captures = [e for e in tl.events if e.event_type == "zone_control_changed"]
    assert len(captures) == 1
    zone_ivs = [
        iv
        for iv in tl.intervals
        if iv.dimension == "zone_control" and iv.state == "ally_control"
    ]
    assert len(zone_ivs) == 1
    assert zone_ivs[0].start_video_time == 20.0
    assert zone_ivs[0].end_video_time == 50.0
    assert zone_ivs[0].duration == 30.0
    assert zone_ivs[0].evidence_basis == "directly_observed"
    assert zone_ivs[0].coverage["zone_control"].status == "continuous"
    assert zone_ivs[0].observations.deaths == 0
    assert zone_ivs[0].observations.special_activations is None


def test_case_b_stable_state_with_player_death() -> None:
    """Case B: Allied zone control persists while a player dies."""
    snaps = []
    for i in range(0, 41):  # 0.0..20.0
        t = i * 0.5
        lc = "dead" if 8.0 <= t <= 12.0 else "alive"
        snaps.append(_snap(t, zone="ally_control", lifecycle=lc))
    events = [
        GameEvent(
            event_type=GameEventType.DEATH,
            start_time=8.0,
            confidence=1.0,
            source=GameEventSource.LIFECYCLE,
            from_lifecycle="alive",
            to_lifecycle="dead",
        )
    ]
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="case-b",
            battle_mode_id="splat_zones",
            enabled_detectors=ALL_DETECTORS,
            snapshots=snaps,
            events=events,
        )
    )
    assert any(
        e.event_type == "player_eliminated" and e.video_time == 8.0 for e in tl.events
    )
    zone_ivs = [iv for iv in tl.intervals if iv.dimension == "zone_control"]
    assert len(zone_ivs) == 1
    assert zone_ivs[0].start_video_time == 0.0
    assert zone_ivs[0].end_video_time == 20.0
    assert zone_ivs[0].observations.deaths == 1
    # Player lifecycle split independently without resetting zone_control.
    lc_states = [iv.state for iv in tl.intervals if iv.dimension == "player_lifecycle"]
    assert lc_states == ["alive", "dead", "alive"]


def test_case_c_missing_detector_coverage() -> None:
    """Case C: Death detector unavailable -> no assertion that deaths == 0."""
    without_death = ALL_DETECTORS - {"death"}
    snaps = [_snap(t * 0.5, zone="ally_control") for t in range(0, 21)]
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="case-c",
            battle_mode_id="splat_zones",
            enabled_detectors=without_death,
            snapshots=snaps,
        )
    )
    zone_iv = next(iv for iv in tl.intervals if iv.dimension == "zone_control")
    assert zone_iv.coverage["death_detection"].status == "not_run"
    assert zone_iv.coverage["death_detection"].detector_enabled is False
    assert zone_iv.observations.deaths is None


def test_case_d_special_gauge_thresholds() -> None:
    """Case D: Gauge crosses 80%, 90%, 100% with no repeated events."""
    readings = [
        SpecialReading(video_time=0.0, visible=True, fill_fraction=0.60, ready=False),
        SpecialReading(video_time=1.0, visible=True, fill_fraction=0.81, ready=False),
        SpecialReading(video_time=1.5, visible=True, fill_fraction=0.85, ready=False),
        SpecialReading(video_time=2.0, visible=True, fill_fraction=0.92, ready=False),
        SpecialReading(video_time=2.5, visible=True, fill_fraction=0.96, ready=False),
        SpecialReading(video_time=3.0, visible=True, fill_fraction=1.00, ready=True),
        SpecialReading(video_time=3.5, visible=True, fill_fraction=1.00, ready=True),
    ]
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="case-d",
            enabled_detectors=ALL_DETECTORS,
            snapshots=[_snap(t * 0.5) for t in range(0, 8)],
            special_readings=readings,
        )
    )
    sg = [e.event_type for e in tl.events if e.category == "special"]
    assert sg == [
        "special_gauge_crossed_80",
        "special_gauge_crossed_90",
        "special_gauge_reached_100",
    ]


def test_case_e_objective_ownership_change() -> None:
    """Case E: Allies capture, opponents capture, allies recapture."""
    snaps = (
        [_snap(t * 0.5, zone="ally_control") for t in range(0, 20)]
        + [_snap(t * 0.5, zone="opponent_control") for t in range(20, 40)]
        + [_snap(t * 0.5, zone="ally_control") for t in range(40, 60)]
    )
    events = [
        _zone_ev(GameEventType.ALLY_GAIN_CONTROL, 0.0, "neutral", "ally_control"),
        _zone_ev(
            GameEventType.OPPONENT_GAIN_CONTROL, 10.0, "ally_control", "opponent_control"
        ),
        _zone_ev(
            GameEventType.ALLY_GAIN_CONTROL, 20.0, "opponent_control", "ally_control"
        ),
    ]
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="case-e",
            battle_mode_id="splat_zones",
            enabled_detectors=ALL_DETECTORS,
            snapshots=snaps,
            events=events,
        )
    )
    flips = [
        (e.video_time, e.state_before, e.state_after)
        for e in tl.events
        if e.event_type == "zone_control_changed"
    ]
    assert flips == [
        (0.0, "neutral", "ally_control"),
        (10.0, "ally_control", "opponent_control"),
        (20.0, "opponent_control", "ally_control"),
    ]
    zone_ivs = [
        (iv.state, iv.start_video_time, iv.end_video_time)
        for iv in tl.intervals
        if iv.dimension == "zone_control"
    ]
    assert zone_ivs == [
        ("ally_control", 0.0, 9.5),
        ("opponent_control", 10.0, 19.5),
        ("ally_control", 20.0, 29.5),
    ]


def test_case_f_long_uninterrupted_situation_compressed() -> None:
    """Case F: 60-second uninterrupted state produces one compressed interval."""
    snaps = [_snap(t * 0.5, zone="opponent_control") for t in range(0, 121)]  # 0..60s
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="case-f",
            battle_mode_id="splat_zones",
            enabled_detectors=ALL_DETECTORS,
            snapshots=snaps,
        )
    )
    zone_ivs = [iv for iv in tl.intervals if iv.dimension == "zone_control"]
    assert len(zone_ivs) == 1
    assert zone_ivs[0].duration == 60.0
    assert zone_ivs[0].sample_count == 121
    assert zone_ivs[0].coverage["zone_control"].status == "continuous"


def test_soft_gap_records_coverage_gap_and_downgrades_to_partial() -> None:
    """Gap between continuous_max_gap_s and internal_gap_max_s -> partial."""
    policy = CoveragePolicy(
        dimensions={
            "zone_control": DimensionGapPolicy(1.5, 4.0, allow_internal_gaps=True),
        }
    )
    snaps = [
        _snap(0.0, zone="ally_control"),
        _snap(0.5, zone="ally_control"),
        # 3.0s gap (between 1.5 and 4.0)
        _snap(3.5, zone="ally_control"),
        _snap(4.0, zone="ally_control"),
    ]
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="soft-gap",
            battle_mode_id="splat_zones",
            enabled_detectors=ALL_DETECTORS,
            snapshots=snaps,
        ),
        policy=policy,
    )
    zone_ivs = [iv for iv in tl.intervals if iv.dimension == "zone_control"]
    assert len(zone_ivs) == 1
    assert zone_ivs[0].coverage["zone_control"].status == "partial"
    assert len(zone_ivs[0].coverage_gaps) == 1
    assert zone_ivs[0].coverage_gaps[0].duration == 3.0
    assert zone_ivs[0].observations.ownership_changes is None


def test_hard_gap_splits_interval_with_uncertain_boundaries() -> None:
    """Gap > internal_gap_max_s terminates the interval instead of bridging."""
    snaps = [
        _snap(0.0, zone="ally_control"),
        _snap(5.0, zone="ally_control"),  # 5.0s > 4.0s
    ]
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="hard-gap",
            battle_mode_id="splat_zones",
            enabled_detectors=ALL_DETECTORS,
            snapshots=snaps,
        )
    )
    zone_ivs = [iv for iv in tl.intervals if iv.dimension == "zone_control"]
    assert len(zone_ivs) == 2
    assert zone_ivs[0].end_reason == "coverage_gap"
    assert zone_ivs[0].end_boundary_certainty == "uncertain"
    assert zone_ivs[1].start_boundary_certainty == "uncertain"


def test_held_state_never_extends_directly_observed_interval() -> None:
    """Observed then held splits cleanly into two separate intervals."""
    snaps = [
        _snap(0.0, zone="ally_control", zone_q="observed"),
        _snap(0.5, zone="ally_control", zone_q="observed"),
        _snap(1.0, zone="ally_control", zone_q="held"),
        _snap(1.5, zone="ally_control", zone_q="held"),
    ]
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="held-split",
            battle_mode_id="splat_zones",
            enabled_detectors=ALL_DETECTORS,
            snapshots=snaps,
        )
    )
    zone_ivs = [iv for iv in tl.intervals if iv.dimension == "zone_control"]
    assert len(zone_ivs) == 2
    assert zone_ivs[0].evidence_basis == "directly_observed"
    assert zone_ivs[0].end_reason == "quality_change"
    assert zone_ivs[0].end_video_time == 0.5
    assert zone_ivs[1].evidence_basis == "held"
    assert zone_ivs[1].coverage["zone_control"].status == "held"


def test_bounded_transition_certainty_across_soft_gap() -> None:
    """State change across dt in (continuous_max_gap_s, internal_gap_max_s] -> bounded."""
    snaps = [
        _snap(0.0, zone="ally_control"),
        _snap(3.0, zone="neutral"),  # 1.5 < 3.0 <= 4.0
    ]
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="bounded-tr",
            battle_mode_id="splat_zones",
            enabled_detectors=ALL_DETECTORS,
            snapshots=snaps,
        )
    )
    zone_ivs = [iv for iv in tl.intervals if iv.dimension == "zone_control"]
    assert len(zone_ivs) == 2
    assert zone_ivs[0].end_boundary_certainty == "bounded"
    assert zone_ivs[0].end_time_observed is False
    assert zone_ivs[1].start_boundary_certainty == "bounded"


def _snap_with_frame(
    t: float,
    *,
    zone: str = "ally_control",
    zone_q: str = "observed",
) -> GameStateSnapshot:
    return GameStateSnapshot(
        timestamp=t,
        match_phase="in_match",
        player_lifecycle="alive",
        ally_alive_count=4,
        opponent_alive_count=4,
        zone_control_state=zone,  # type: ignore[arg-type]
        zone_control_quality=zone_q,  # type: ignore[arg-type]
        quality="observed",
        source_frame=SourceFrameReference(
            frame_id=f"{'a' * 64}:frame:{int(t * 60)}",
            timestamp=t,
        ),
        evidence_ids=[
            f"{'a' * 64}:result:{int(t * 60)}:zone_control:zone_control@0.2.0:111111"
        ],
    )


def _match_end_ev(t: float) -> GameEvent:
    return GameEvent(
        event_type=GameEventType.MATCH_END,
        start_time=t,
        confidence=1.0,
        source=GameEventSource.STATE,
        reason=GameEventReason.CLOCK_ZERO,
    )


def test_match_end_clips_open_interval_shortly_before_end() -> None:
    """1. Last observation shortly before MATCH_END clips endpoint & duration."""

    def clock_fn(t: float) -> TimelineClock:
        return TimelineClock(
            seconds_remaining=max(0, int(round(10.0 - t))),
            display=f"0:{max(0, int(round(10.0 - t))):02d}",
            observation_video_time=t,
            gap_seconds=0.0,
        )

    snaps = [
        _snap_with_frame(8.0),
        _snap_with_frame(8.5),
        _snap_with_frame(9.0),
        _snap_with_frame(9.5),
    ]
    low_ink = GameEvent(
        event_type=GameEventType.LOW_INK,
        start_time=9.0,
        end_time=10.5,
        confidence=1.0,
        source=GameEventSource.STATE,
        source_frames=[
            SourceFrameReference(frame_id=f"{'a' * 64}:frame:540", timestamp=9.0)
        ],
    )
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="me-short",
            battle_mode_id="splat_zones",
            enabled_detectors=ALL_DETECTORS,
            snapshots=snaps,
            events=[low_ink, _match_end_ev(10.0)],
        ),
        clock_lookup=clock_fn,
    )
    zone_iv = next(iv for iv in tl.intervals if iv.dimension == "zone_control")
    assert zone_iv.start_video_time == 8.0
    assert zone_iv.end_video_time == 10.0
    assert zone_iv.duration == 2.0
    assert zone_iv.end_reason == "match_end"
    assert zone_iv.end_time_observed is False
    assert zone_iv.end_boundary_certainty == "uncertain"
    assert zone_iv.sample_count == 4
    assert zone_iv.end_clock is None
    assert zone_iv.start_clock is not None
    assert zone_iv.coverage["zone_control"].status == "continuous"

    # Provenance must stay strictly within actual observed timestamps (<= 9.5).
    link = tl.evidence_map[zone_iv.evidence_alias]
    assert link.snapshot_times == [8.0, 8.5, 9.0, 9.5]
    assert link.evidence_time_range.start == 8.0
    assert link.evidence_time_range.end == 9.5
    assert all(not sf.endswith(":600") for sf in link.source_frames)
    assert all(":600:" not in eid for eid in link.evidence_ids)

    # Clipped event-span interval also keeps evidence_time_range <= observed.
    ink_iv = next(iv for iv in tl.intervals if iv.dimension == "low_ink")
    assert ink_iv.end_video_time == 10.0
    assert ink_iv.duration == 1.0
    assert ink_iv.end_reason == "match_end"
    assert ink_iv.end_time_observed is False
    ink_link = tl.evidence_map[ink_iv.evidence_alias]
    assert ink_link.snapshot_times == [9.0]
    assert ink_link.evidence_time_range.end == 9.0


def test_match_end_excludes_observation_exactly_at_match_end() -> None:
    """2. Observation exactly at MATCH_END is excluded from samples & provenance."""
    snaps = [
        _snap_with_frame(9.0, zone="ally_control"),
        _snap_with_frame(9.5, zone="ally_control"),
        _snap_with_frame(10.0, zone="opponent_control"),
    ]
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="me-exact",
            battle_mode_id="splat_zones",
            enabled_detectors=ALL_DETECTORS,
            snapshots=snaps,
            events=[_match_end_ev(10.0)],
        )
    )
    zone_ivs = [iv for iv in tl.intervals if iv.dimension == "zone_control"]
    assert len(zone_ivs) == 1
    zone_iv = zone_ivs[0]
    assert zone_iv.state == "ally_control"
    assert zone_iv.end_video_time == 10.0
    assert zone_iv.duration == 1.0
    assert zone_iv.end_reason == "match_end"
    assert zone_iv.end_time_observed is False
    assert zone_iv.sample_count == 2
    link = tl.evidence_map[zone_iv.evidence_alias]
    assert link.snapshot_times == [9.0, 9.5]
    assert link.evidence_time_range.end == 9.5
    assert f"{'a' * 64}:frame:600" not in link.source_frames
    assert not any(
        ":600:" in eid for lnk in tl.evidence_map.values() for eid in lnk.evidence_ids
    )

    # Sole observation exactly at MATCH_END produces no interval at all.
    tl_sole = compile_match_timeline(
        TimelineSources(
            analysis_id="me-sole",
            battle_mode_id="splat_zones",
            enabled_detectors=ALL_DETECTORS,
            snapshots=[_snap_with_frame(10.0, zone="ally_control")],
            events=[_match_end_ev(10.0)],
        )
    )
    assert not [iv for iv in tl_sole.intervals if iv.dimension == "zone_control"]


def test_match_end_does_not_alter_earlier_state_transition() -> None:
    """3. Earlier state transition terminates normally; only final run clips."""
    snaps = [
        _snap_with_frame(8.0, zone="ally_control"),
        _snap_with_frame(8.5, zone="ally_control"),
        _snap_with_frame(9.0, zone="opponent_control"),
        _snap_with_frame(9.5, zone="opponent_control"),
    ]
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="me-trans",
            battle_mode_id="splat_zones",
            enabled_detectors=ALL_DETECTORS,
            snapshots=snaps,
            events=[_match_end_ev(10.0)],
        )
    )
    zone_ivs = [iv for iv in tl.intervals if iv.dimension == "zone_control"]
    assert len(zone_ivs) == 2
    assert zone_ivs[0].state == "ally_control"
    assert zone_ivs[0].end_video_time == 8.5
    assert zone_ivs[0].duration == 0.5
    assert zone_ivs[0].end_reason == "state_change"
    assert zone_ivs[0].end_time_observed is True
    assert zone_ivs[1].state == "opponent_control"
    assert zone_ivs[1].start_video_time == 9.0
    assert zone_ivs[1].end_video_time == 10.0
    assert zone_ivs[1].duration == 1.0
    assert zone_ivs[1].end_reason == "match_end"
    assert zone_ivs[1].end_time_observed is False


def test_match_end_does_not_extend_through_unknown_state() -> None:
    """4. Unknown state before MATCH_END terminates run; never extended to end."""
    snaps = [
        _snap_with_frame(8.0, zone="ally_control"),
        _snap_with_frame(8.5, zone="ally_control"),
        _snap_with_frame(9.0, zone="unknown", zone_q="unknown"),
        _snap_with_frame(9.5, zone="unknown", zone_q="unknown"),
    ]
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="me-unk",
            battle_mode_id="splat_zones",
            enabled_detectors=ALL_DETECTORS,
            snapshots=snaps,
            events=[_match_end_ev(10.0)],
        )
    )
    zone_ivs = [iv for iv in tl.intervals if iv.dimension == "zone_control"]
    assert len(zone_ivs) == 1
    assert zone_ivs[0].end_video_time == 8.5
    assert zone_ivs[0].duration == 0.5
    assert zone_ivs[0].end_reason == "unknown_state"
    assert zone_ivs[0].end_time_observed is False
    assert zone_ivs[0].end_boundary_certainty == "uncertain"


def test_match_end_does_not_extend_through_hard_coverage_gap() -> None:
    """5. Hard coverage gap before MATCH_END stops the run; held stays held."""
    snaps = [
        _snap_with_frame(1.0, zone="ally_control"),
        _snap_with_frame(1.5, zone="ally_control"),
        # 8.5s gap to MATCH_END (10.0) > internal_gap_max_s (4.0)
    ]
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="me-gap",
            battle_mode_id="splat_zones",
            enabled_detectors=ALL_DETECTORS,
            snapshots=snaps,
            events=[_match_end_ev(10.0)],
        )
    )
    zone_ivs = [iv for iv in tl.intervals if iv.dimension == "zone_control"]
    assert len(zone_ivs) == 1
    assert zone_ivs[0].end_video_time == 1.5
    assert zone_ivs[0].duration == 0.5
    assert zone_ivs[0].end_reason == "end_of_stream"

    # Held interval open at MATCH_END clips endpoint but stays held (not continuous).
    held_tl = compile_match_timeline(
        TimelineSources(
            analysis_id="me-held",
            battle_mode_id="splat_zones",
            enabled_detectors=ALL_DETECTORS,
            snapshots=[
                _snap_with_frame(9.0, zone="ally_control", zone_q="held"),
                _snap_with_frame(9.5, zone="ally_control", zone_q="held"),
            ],
            events=[_match_end_ev(10.0)],
        )
    )
    held_iv = next(iv for iv in held_tl.intervals if iv.dimension == "zone_control")
    assert held_iv.end_video_time == 10.0
    assert held_iv.duration == 1.0
    assert held_iv.end_reason == "match_end"
    assert held_iv.end_time_observed is False
    assert held_iv.evidence_basis == "held"
    assert held_iv.coverage["zone_control"].status == "held"
    assert held_iv.observations.ownership_changes is None


def test_special_gauge_interval_prefers_fill_fraction_over_ready_flag() -> None:
    """ready=True with fill_fraction < 1.0 stays not_ready in interval state."""
    readings = [
        SpecialReading(video_time=1.0, visible=True, fill_fraction=0.0, ready=True),
        SpecialReading(video_time=1.5, visible=True, fill_fraction=0.4, ready=True),
        SpecialReading(video_time=2.0, visible=True, fill_fraction=None, ready=True),
        SpecialReading(video_time=2.5, visible=True, fill_fraction=None, ready=True),
    ]
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="sg-iv",
            enabled_detectors=ALL_DETECTORS,
            snapshots=[_snap_with_frame(t) for t in [1.0, 1.5, 2.0, 2.5]],
            special_readings=readings,
        )
    )
    sg_ivs = [
        (iv.start_video_time, iv.end_video_time, iv.state)
        for iv in tl.intervals
        if iv.dimension == "special_gauge"
    ]
    assert sg_ivs == [
        (1.0, 1.5, "not_ready"),
        (2.0, 2.5, "ready"),
    ]
