"""Synthetic Game Flow builder tests. No video decoding."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from splatoon3_ai_coach.analysis.game_flow.build import (
    AVAILABILITY_KINDS,
    GameFlowSources,
    build_game_flow,
    serialize_game_flow,
)
from splatoon3_ai_coach.analysis.game_flow.models import (
    AvailabilityRow,
    FacetVector,
    GameFlow,
    GameFlowProvenance,
    GameFlowSegment,
    IntervalEdge,
    MatchDomain,
)
from splatoon3_ai_coach.analysis.objective_progress import ObjectiveProgressObservation
from splatoon3_ai_coach.analysis.scenario_evidence import (
    PlayerCountPoint,
    SpecialGaugeState,
    SpecialReading,
)
from splatoon3_ai_coach.analysis.scenario_models import (
    Scenario,
    ScenarioOutcome,
    ScenarioType,
)
from splatoon3_ai_coach.analysis.scenarios import event_id
from splatoon3_ai_coach.vision.models import (
    GameEvent,
    GameEventReason,
    GameEventType,
    GameStateSnapshot,
    MatchIntroReading,
    SourceFrameReference,
)

SUPPORT_LABELS = ("confirmed", "strongly_supported", "possible", "mixed")


def _frame(frame_id: str, timestamp: float) -> SourceFrameReference:
    return SourceFrameReference(frame_id=frame_id, timestamp=timestamp)


def _snapshot(timestamp: float, **overrides: object) -> GameStateSnapshot:
    payload: dict[str, object] = {
        "timestamp": timestamp,
        "match_phase": "in_match",
        "player_lifecycle": "alive",
        "evidence_ids": [f"ev-{timestamp}"],
        "source_frame": _frame(f"frame-{timestamp}", timestamp),
    }
    payload.update(overrides)
    return GameStateSnapshot.model_validate(payload)


def _event(
    event_type: GameEventType,
    start: float,
    *,
    end: float | None = None,
    reason: GameEventReason | None = None,
    evidence: list[str] | None = None,
) -> GameEvent:
    return GameEvent(
        start_time=start,
        end_time=end,
        event_type=event_type,
        reason=reason,
        confidence=1.0,
        evidence_ids=list(evidence or [f"{event_type.value}-{start}"]),
        source_frames=[_frame(f"{event_type.value}-frame-{start}", start)],
    )


def _scenario(
    scenario_type: ScenarioType,
    start: float,
    event_ids: list[str],
    scenario_id: str | None = None,
) -> Scenario:
    return Scenario(
        scenario_id=scenario_id or f"{scenario_type.value}:{start:.3f}",
        scenario_type=scenario_type,
        start_time=start,
        end_time=start + 1.0,
        event_ids=event_ids,
        confidence=1.0,
        outcome=ScenarioOutcome.OBSERVED,
    )


def _sources(**overrides: object) -> GameFlowSources:
    payload: dict[str, object] = {
        "analysis_id": "analysis-1",
        "intro": MatchIntroReading(stage_id="stage-a", battle_mode_id="splat_zones"),
        "snapshots": [_snapshot(10.0), _snapshot(12.0, player_lifecycle="dead")],
        "events": [
            _event(GameEventType.MATCH_END, 30.0, reason=GameEventReason.CLOCK_ZERO)
        ],
    }
    payload.update(overrides)
    return GameFlowSources(**payload)  # type: ignore[arg-type]


def _flow(**overrides: object) -> GameFlow:
    return build_game_flow(_sources(**overrides))


def _segment(flow: GameFlow, track: str, state: str) -> GameFlowSegment:
    found = [
        item for item in flow.segments if item.track == track and item.state == state
    ]
    assert len(found) == 1
    return found[0]


def test_match_end_is_strict_and_clock_zero_is_not_a_clock_observation() -> None:
    late = _snapshot(30.0, player_lifecycle="dead")
    early = _snapshot(10.0)
    flow = _flow(snapshots=[late, early])
    assert flow.match.domain_end == 30.0
    assert flow.match.domain_end_reason == "clock_zero"
    assert flow.match.domain_start == 10.0
    assert all(item.end.latest < 30.0 for item in flow.segments)
    text = serialize_game_flow(flow)
    assert '"clock":null' in text
    assert "timer_detection" not in text


def test_hud_loss_is_distinct_and_not_a_clock_value() -> None:
    flow = _flow(
        events=[_event(GameEventType.MATCH_END, 18.0, reason=GameEventReason.HUD_LOSS)],
        snapshots=[_snapshot(10.0)],
    )
    assert flow.match.domain_end_reason == "hud_loss"
    assert flow.match.domain_end == 18.0
    assert all(
        item.start.clock is None and item.end.clock is None for item in flow.segments
    )


def test_missing_match_end_and_intro_stay_null_and_end_is_not_the_last_snapshot() -> None:
    flow = _flow(events=[], intro=None, snapshots=[_snapshot(4.0), _snapshot(9.0)])
    text = serialize_game_flow(flow)
    body = json.loads(text)
    assert body["match"]["domain_end"] is None
    assert body["match"]["domain_end_reason"] is None
    assert body["match"]["battle_mode_id"] is None
    assert body["match"]["stage_id"] is None
    assert body["match"]["domain_end"] != 9.0
    assert "phase" not in body["match"]


def test_domain_start_ignores_video_zero_intro_and_opening_countdown() -> None:
    flow = _flow(
        snapshots=[
            _snapshot(0.0, match_phase="out_of_match"),
            _snapshot(3.0, match_phase="intro"),
            _snapshot(5.0, match_phase="opening_countdown"),
            _snapshot(8.0, match_phase="in_match"),
        ]
    )
    assert flow.match.domain_start == 8.0


def test_unclosed_low_ink_stays_an_instant() -> None:
    ink = _event(GameEventType.LOW_INK, 11.0)
    flow = _flow(
        events=[
            ink,
            _event(GameEventType.MATCH_END, 30.0, reason=GameEventReason.CLOCK_ZERO),
        ]
    )
    segment = _segment(flow, "low_ink", "present")
    assert segment.end_time_observed is False
    assert segment.start.earliest == segment.end.latest == 11.0
    assert segment.provenance.event_keys == [event_id(ink)]


def test_closed_low_ink_that_reaches_match_end_is_excluded() -> None:
    ink = _event(GameEventType.LOW_INK, 11.0, end=30.0)
    flow = _flow(
        events=[
            ink,
            _event(GameEventType.MATCH_END, 30.0, reason=GameEventReason.CLOCK_ZERO),
        ]
    )
    assert [item for item in flow.segments if item.track == "low_ink"] == []


def test_zone_transition_is_not_a_zone_sample_and_has_no_quality_field() -> None:
    transition = _event(GameEventType.ZONE_CONTROL_CHANGED, 12.0)
    transition.to_zone_control = "opponent_control"
    snapshots = [
        _snapshot(
            10.0,
            zone_control_state="unknown",
            zone_control_quality="unknown",
        )
    ]
    flow = _flow(
        snapshots=snapshots,
        events=[
            transition,
            _event(GameEventType.MATCH_END, 30.0, reason=GameEventReason.CLOCK_ZERO),
        ],
    )
    zone = _segment(flow, "zone_control", "unknown")
    assert zone.quality == "unknown"
    assert zone.state != "opponent_control"
    dumped = zone.model_dump(mode="json")
    assert "from_state" not in dumped
    assert "to_state" not in dumped


def test_zone_sample_keeps_held_quality() -> None:
    flow = _flow(
        snapshots=[
            _snapshot(
                10.0, zone_control_state="ally_control", zone_control_quality="held"
            ),
            _snapshot(
                12.0, zone_control_state="ally_control", zone_control_quality="held"
            ),
        ]
    )
    zone = _segment(flow, "zone_control", "ally_control")
    assert zone.quality == "held"
    assert zone.start.earliest == 10.0
    assert zone.end.latest == 12.0


def test_non_splat_zones_mode_has_no_zone_segments() -> None:
    flow = _flow(
        intro=MatchIntroReading(stage_id="stage-a", battle_mode_id="tower_control"),
        snapshots=[
            _snapshot(
                10.0, zone_control_state="ally_control", zone_control_quality="observed"
            )
        ],
    )
    assert [item for item in flow.segments if item.track == "zone_control"] == []


def test_remaining_count_differential_is_arithmetic_only() -> None:
    observed = _snapshot(
        10.0,
        ally_remaining=80,
        opponent_remaining=79,
        ally_score_quality="observed",
        opponent_score_quality="observed",
    )
    held = _snapshot(
        12.0,
        player_lifecycle="dead",
        ally_remaining=80,
        opponent_remaining=70,
        ally_score_quality="held",
        opponent_score_quality="observed",
    )
    flow = _flow(snapshots=[observed, held])
    at_observed = next(item for item in flow.situations if item.anchor_time == 10.0)
    at_held = next(item for item in flow.situations if item.anchor_time == 12.0)
    assert at_observed.facets.remaining_count_differential == 1
    assert at_held.facets.remaining_count_differential is None
    text = serialize_game_flow(flow)
    assert '"remaining_count_differential":1' in text
    assert "count_lead" not in text
    assert "lead_owner" not in text


def test_unreliable_roster_is_not_an_observed_count() -> None:
    points = [
        PlayerCountPoint(
            video_time=10.0, ally_alive_count=3, opponent_alive_count=2, reliable=False
        )
    ]
    flow = _flow(
        roster_points=points,
        snapshots=[_snapshot(10.0, ally_alive_count=3, opponent_alive_count=2)],
    )
    assert [item for item in flow.segments if item.track == "roster"] == []
    situation = next(item for item in flow.situations if item.anchor_time == 10.0)
    assert situation.facets.numbers_state is None
    assert situation.facets.ally_alive_count is None
    row = next(item for item in flow.availability if item.kind == "roster")
    assert row.coverage_note is None


def test_reliable_roster_uses_numbers_state_helper() -> None:
    flow = _flow(snapshots=[_snapshot(10.0, ally_alive_count=2, opponent_alive_count=3)])
    roster = _segment(flow, "roster", "2v3")
    assert roster.start.earliest == roster.end.latest == 10.0
    situation = next(item for item in flow.situations if item.anchor_time == 10.0)
    assert situation.facets.numbers_state == "disadvantage"
    assert situation.provenance.snapshot_times == [10.0]


def test_situation_does_not_carry_state_from_a_different_time() -> None:
    flow = _flow(
        snapshots=[
            _snapshot(
                10.0, player_lifecycle="alive", ally_alive_count=4, opponent_alive_count=4
            ),
            _snapshot(
                12.0, player_lifecycle="dead", ally_alive_count=1, opponent_alive_count=4
            ),
        ]
    )
    at_ten = next(
        item
        for item in flow.situations
        if item.anchor_time == 10.0 and item.provenance.scenario_id is None
    )
    assert at_ten.facets.lifecycle == "alive"
    assert at_ten.facets.numbers_state == "even"
    assert at_ten.facets.low_ink is None
    assert at_ten.provenance.snapshot_times == [10.0]


def test_low_ink_overlap_is_true_only_inside_the_stored_interval() -> None:
    ink = _event(GameEventType.LOW_INK, 10.0, end=11.0)
    flow = _flow(
        snapshots=[_snapshot(10.0), _snapshot(12.0, player_lifecycle="dead")],
        events=[
            ink,
            _event(GameEventType.MATCH_END, 30.0, reason=GameEventReason.CLOCK_ZERO),
        ],
    )
    inside = next(
        item
        for item in flow.situations
        if item.anchor_time == 10.0 and item.provenance.scenario_id is None
    )
    outside = next(
        item
        for item in flow.situations
        if item.anchor_time == 12.0 and item.provenance.scenario_id is None
    )
    assert inside.facets.low_ink is True
    assert event_id(ink) in inside.provenance.event_keys
    assert outside.facets.low_ink is None


def test_phases_support_labels_and_authorization_stay_closed() -> None:
    flow = _flow()
    text = serialize_game_flow(flow)
    body = json.loads(text)
    assert body["phases"] == []
    assert "game_flow_version" not in body
    assert "segment_id" not in text
    for label in SUPPORT_LABELS:
        assert label not in text
    assert all(row.coaching_allowed is None for row in flow.availability)
    assert '"coaching_allowed":null' in text
    assert '"coaching_allowed":true' not in text
    assert [row.kind for row in flow.availability] == sorted(AVAILABILITY_KINDS)


def test_zero_observations_do_not_claim_a_detector_was_absent() -> None:
    flow = _flow(special_readings=[], progress_observations=[])
    for kind in ("special_gauge", "objective_progress"):
        row = next(item for item in flow.availability if item.kind == kind)
        assert row.coverage_note is None
        assert row.coaching_allowed is None


def test_no_objective_exchange_without_a_grouping_rule() -> None:
    transitions = [
        _event(GameEventType.ZONE_CONTROL_CHANGED, 11.0),
        _event(GameEventType.ZONE_CONTROL_CHANGED, 14.0),
        _event(GameEventType.TOWER_DETECTED, 15.0),
    ]
    flow = _flow(
        intro=MatchIntroReading(stage_id="stage-a", battle_mode_id="splat_zones"),
        snapshots=[
            _snapshot(
                10.0,
                tower_control_state="ally_control",
                zone_control_state="ally_control",
                zone_control_quality="observed",
            ),
            _snapshot(
                16.0,
                tower_control_state="opponent_control",
                zone_control_state="opponent_control",
                zone_control_quality="observed",
            ),
        ],
        events=[
            *transitions,
            _event(GameEventType.MATCH_END, 30.0, reason=GameEventReason.CLOCK_ZERO),
        ],
    )
    assert [item.kind for item in flow.sequences] == []
    assert "objective_exchange" not in serialize_game_flow(flow)


def test_sequences_copy_existing_references_and_omit_incomplete_ones() -> None:
    death = _event(GameEventType.DEATH, 12.0, reason=GameEventReason.ALIVE_TO_DEAD)
    splat = _event(GameEventType.SPLAT, 10.5)
    death_scenario = _scenario(ScenarioType.DEATH_EPISODE, 12.0, [event_id(death)])
    engagement = _scenario(ScenarioType.ENGAGEMENT, 10.5, [event_id(splat)])
    nameless = Scenario(
        scenario_id="",
        scenario_type=ScenarioType.DEATH_EPISODE,
        start_time=13.0,
        end_time=14.0,
        event_ids=[event_id(death)],
        confidence=1.0,
        outcome=ScenarioOutcome.OBSERVED,
    )
    map_check = _scenario(ScenarioType.MAP_CHECK, 11.0, [])
    owned = death_scenario.event_ids
    flow = _flow(
        events=[
            splat,
            death,
            _event(GameEventType.MATCH_END, 30.0, reason=GameEventReason.CLOCK_ZERO),
        ],
        scenarios=[nameless, map_check, engagement, death_scenario],
        death_end_reasons={death_scenario.scenario_id: "match_end"},
    )
    kinds = {item.kind: item for item in flow.sequences}
    assert set(kinds) == {"death_recovery", "splat_cluster"}
    assert kinds["death_recovery"].scenario_id == death_scenario.scenario_id
    assert kinds["death_recovery"].event_keys == [event_id(death)]
    assert kinds["death_recovery"].end_reason == "match_end"
    assert kinds["splat_cluster"].event_keys == [event_id(splat)]
    assert death_scenario.event_ids is owned
    assert death_scenario.event_ids == owned


def test_sequence_at_or_after_match_end_is_omitted() -> None:
    death = _event(GameEventType.DEATH, 30.0, reason=GameEventReason.ALIVE_TO_DEAD)
    scenario = _scenario(ScenarioType.DEATH_EPISODE, 30.0, [event_id(death)])
    flow = _flow(
        events=[
            death,
            _event(GameEventType.MATCH_END, 30.0, reason=GameEventReason.CLOCK_ZERO),
        ],
        scenarios=[scenario],
    )
    assert flow.sequences == []


def test_source_objects_are_not_mutated() -> None:
    snapshots = [_snapshot(12.0), _snapshot(10.0)]
    events = [
        _event(GameEventType.LOW_INK, 11.0),
        _event(GameEventType.MATCH_END, 30.0, reason=GameEventReason.CLOCK_ZERO),
    ]
    scenario = _scenario(ScenarioType.ENGAGEMENT, 10.0, ["splat:10.000:-:-"])
    before_snaps = [item.model_dump() for item in snapshots]
    before_events = [item.model_dump() for item in events]
    before_ids = list(scenario.event_ids)
    build_game_flow(_sources(snapshots=snapshots, events=events, scenarios=[scenario]))
    assert [item.model_dump() for item in snapshots] == before_snaps
    assert [item.model_dump() for item in events] == before_events
    assert scenario.event_ids == before_ids


def _reversed_sources() -> tuple[GameFlowSources, GameFlowSources]:
    progress = [
        _progress("ally", "80", "progress"),
        _progress("opponent", "79", "no_progress"),
    ]
    specials = [
        SpecialReading(
            video_time=10.0, visible=True, ready=True, observation_id="gauge-a"
        ),
        SpecialReading(
            video_time=12.0, visible=True, ready=False, observation_id="gauge-b"
        ),
    ]
    snapshots = [
        _snapshot(10.0, ally_alive_count=3, opponent_alive_count=3),
        _snapshot(
            12.0, player_lifecycle="dead", ally_alive_count=2, opponent_alive_count=3
        ),
    ]
    death = _event(GameEventType.DEATH, 12.0, reason=GameEventReason.ALIVE_TO_DEAD)
    events = [
        _event(GameEventType.LOW_INK, 11.0),
        _event(GameEventType.MAP_OVERLAY, 10.0, end=10.5),
        _event(GameEventType.MATCH_END, 30.0, reason=GameEventReason.CLOCK_ZERO),
        death,
    ]
    scenarios = [
        _scenario(ScenarioType.DEATH_EPISODE, 12.0, [event_id(death)]),
        _scenario(ScenarioType.ENGAGEMENT, 10.0, ["splat:10.000:-:-"]),
    ]
    intro = MatchIntroReading(stage_id="stage-a", battle_mode_id="splat_zones")
    forward = GameFlowSources(
        analysis_id="analysis-1",
        intro=intro,
        snapshots=snapshots,
        events=events,
        scenarios=scenarios,
        special_readings=specials,
        progress_observations=progress,
    )
    backward = GameFlowSources(
        analysis_id="analysis-1",
        intro=intro,
        snapshots=list(reversed(snapshots)),
        events=list(reversed(events)),
        scenarios=list(reversed(scenarios)),
        special_readings=list(reversed(specials)),
        progress_observations=list(reversed(progress)),
    )
    return forward, backward


def _progress(team: str, label: str, state: str) -> ObjectiveProgressObservation:
    return ObjectiveProgressObservation(
        game_mode_id="splat_zones",
        team=team,
        video_time=10.0,
        value_kind="count",
        value_label=label,
        progress_state_from_previous=state,
        objective_evidence_ids=["same-evidence"],
    )


def test_reversed_inputs_serialize_to_the_same_utf8_bytes() -> None:
    forward, backward = _reversed_sources()
    first = serialize_game_flow(build_game_flow(forward)).encode("utf-8")
    second = serialize_game_flow(build_game_flow(backward)).encode("utf-8")
    assert first == second
    body = json.loads(first)
    progress_states = [
        item["state"]
        for item in body["segments"]
        if item["track"] == "objective_progress"
    ]
    assert progress_states == ["ally:progress", "opponent:no_progress"]
    assert body["phases"] == []
    assert body["segments"][0]["start"]["clock"] is None


def test_provenance_rejects_source_frames_alone_and_phases_reject_entries() -> None:
    with pytest.raises(ValidationError):
        GameFlowProvenance(source_frames=["frame-1"])
    with pytest.raises(ValidationError, match="phases is empty"):
        GameFlow(
            analysis_id="analysis-1",
            match=MatchDomain(),
            phases=["opening"],
        )


def test_segment_quality_uses_zone_control_vocabulary() -> None:
    provenance = GameFlowProvenance(snapshot_times=[1.0])
    edge = IntervalEdge(earliest=1.0, latest=1.0)
    with pytest.raises(ValidationError):
        GameFlowSegment(
            track="zone_control",
            state="ally_control",
            quality="confirmed",  # type: ignore[arg-type]
            start=edge,
            end=edge,
            provenance=provenance,
        )


def test_availability_rows_are_exactly_the_considered_kinds() -> None:
    flow = _flow()
    assert {row.kind for row in flow.availability} == set(AVAILABILITY_KINDS)
    assert all(isinstance(row, AvailabilityRow) for row in flow.availability)


def _conflict_snapshots() -> list[GameStateSnapshot]:
    return [
        _snapshot(
            10.0,
            player_lifecycle="alive",
            ally_alive_count=4,
            opponent_alive_count=4,
            zone_control_state="ally_control",
            zone_control_quality="observed",
            ally_remaining=80,
            opponent_remaining=79,
            ally_score_quality="observed",
            opponent_score_quality="observed",
            evidence_ids=["ev-alive"],
        ),
        _snapshot(
            10.0,
            player_lifecycle="dead",
            ally_alive_count=1,
            opponent_alive_count=4,
            zone_control_state="opponent_control",
            zone_control_quality="observed",
            ally_remaining=70,
            opponent_remaining=80,
            ally_score_quality="observed",
            opponent_score_quality="observed",
            evidence_ids=["ev-dead"],
        ),
    ]


def _conflict_sources() -> tuple[GameFlowSources, GameFlowSources]:
    snapshots = _conflict_snapshots()
    specials = [
        SpecialReading(
            video_time=10.0, visible=True, ready=True, observation_id="gauge-ready"
        ),
        SpecialReading(
            video_time=10.0, visible=True, ready=False, observation_id="gauge-idle"
        ),
    ]
    progress = [
        _progress("ally", "80", "progress"),
        _progress("opponent", "79", "no_progress"),
    ]
    intro = MatchIntroReading(stage_id="stage-a", battle_mode_id="splat_zones")
    ending = [_event(GameEventType.MATCH_END, 30.0, reason=GameEventReason.CLOCK_ZERO)]
    forward = GameFlowSources(
        analysis_id="analysis-1",
        intro=intro,
        snapshots=snapshots,
        events=ending,
        special_readings=specials,
        progress_observations=progress,
    )
    backward = GameFlowSources(
        analysis_id="analysis-1",
        intro=intro,
        snapshots=list(reversed(snapshots)),
        events=ending,
        special_readings=list(reversed(specials)),
        progress_observations=list(reversed(progress)),
    )
    return forward, backward


def _states(flow: GameFlow, track: str) -> set[str]:
    return {item.state for item in flow.segments if item.track == track}


def test_same_timestamp_conflict_is_order_independent() -> None:
    forward, backward = _conflict_sources()
    first_flow = build_game_flow(forward)
    second_flow = build_game_flow(backward)
    first = serialize_game_flow(first_flow).encode("utf-8")
    second = serialize_game_flow(second_flow).encode("utf-8")
    assert first == second
    assert _states(first_flow, "player_lifecycle") == {"alive", "dead"}
    assert _states(first_flow, "zone_control") == {"ally_control", "opponent_control"}
    assert _states(first_flow, "roster") == {"4v4", "1v4"}
    at_conflict = [item for item in first_flow.situations if item.anchor_time == 10.0]
    assert at_conflict
    for item in at_conflict:
        facets = item.facets
        assert facets.lifecycle == "unknown"
        assert facets.ally_alive_count is None
        assert facets.opponent_alive_count is None
        assert facets.numbers_state is None
        assert facets.zone_control == "unknown"
        assert facets.zone_control_quality == "unknown"
        assert facets.remaining_count_differential is None
        assert facets.special_gauge is SpecialGaugeState.NOT_OBSERVED
        assert facets.progress == "unknown"
        assert set(item.provenance.evidence_ids) >= {
            "ev-alive",
            "ev-dead",
            "gauge-ready",
            "gauge-idle",
        }


def test_explicit_empty_roster_does_not_use_snapshot_counts() -> None:
    flow = _flow(
        roster_points=[],
        snapshots=[_snapshot(10.0, ally_alive_count=4, opponent_alive_count=4)],
    )
    assert [item for item in flow.segments if item.track == "roster"] == []
    at_ten = [item for item in flow.situations if item.anchor_time == 10.0]
    assert at_ten
    for item in at_ten:
        assert item.facets.numbers_state is None
        assert item.facets.ally_alive_count is None
        assert item.facets.opponent_alive_count is None
    row = next(item for item in flow.availability if item.kind == "roster")
    assert row.coverage_note is None


def test_facet_defaults_do_not_invent_even_numbers() -> None:
    flow = _flow(snapshots=[_snapshot(10.0)])
    situation = next(item for item in flow.situations if item.anchor_time == 10.0)
    assert situation.facets == FacetVector(lifecycle="alive")
    text = serialize_game_flow(flow)
    assert '"numbers_state":null' in text
    assert '"low_ink":null' in text
