"""Pure Game Flow builder over already-stored objects.

Does not decode video, run detectors, or call ``analyze`` / ``run_analysis``.
Does not mutate the caller's snapshots, events, scenarios, or evidence.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel

from splatoon3_ai_coach.analysis.game_flow.models import (
    AvailabilityRow,
    FacetVector,
    GameFlow,
    GameFlowProvenance,
    GameFlowSegment,
    GameFlowSequence,
    GameFlowSituation,
    IntervalEdge,
    MatchDomain,
    SegmentTrack,
)
from splatoon3_ai_coach.analysis.low_ink_context import interval_bounds
from splatoon3_ai_coach.analysis.match_bounds import before_match_end, match_end_time
from splatoon3_ai_coach.analysis.objective_progress import ObjectiveProgressObservation
from splatoon3_ai_coach.analysis.player_count_series import numbers_state
from splatoon3_ai_coach.analysis.scenario_evidence import (
    PlayerCountPoint,
    SpecialGaugeState,
    SpecialReading,
    special_gauge_state,
)
from splatoon3_ai_coach.analysis.scenario_models import Scenario, ScenarioType
from splatoon3_ai_coach.analysis.scenarios import event_id
from splatoon3_ai_coach.vision.canonical import canonical_json
from splatoon3_ai_coach.vision.models import (
    GameEvent,
    GameEventReason,
    GameEventType,
    GameStateSnapshot,
    MatchIntroReading,
    ZoneControlQuality,
)

AVAILABILITY_KINDS: tuple[str, ...] = (
    "player_lifecycle",
    "roster",
    "special_gauge",
    "low_ink",
    "map_overlay",
    "zone_control",
    "objective_progress",
    "tower_control",
    "rainmaker_possession",
    "clam_basket",
    "score",
)

_SPLAT_ZONES = "splat_zones"
_END_REASONS = {
    GameEventReason.CLOCK_ZERO: "clock_zero",
    GameEventReason.HUD_LOSS: "hud_loss",
}


@dataclass(frozen=True)
class GameFlowSources:
    """Stored inputs. ``roster_points is None`` derives reliable counts from snapshots.

    An explicit roster list is used as given. ``reliable=False`` points are not
    observed counts. Passing an empty list does not fall back to snapshots.
    """

    analysis_id: str
    snapshots: Sequence[GameStateSnapshot] = ()
    events: Sequence[GameEvent] = ()
    scenarios: Sequence[Scenario] = ()
    intro: MatchIntroReading | None = None
    roster_points: Sequence[PlayerCountPoint] | None = None
    special_readings: Sequence[SpecialReading] = ()
    progress_observations: Sequence[ObjectiveProgressObservation] = ()
    death_end_reasons: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class _Point:
    """One stored observation on one track. Not a synthesized sample."""

    time: float
    state: str
    quality: ZoneControlQuality | None
    event_keys: tuple[str, ...]
    snapshot_times: tuple[float, ...]
    evidence_ids: tuple[str, ...]
    source_frames: tuple[str, ...]


@dataclass(frozen=True)
class _Prepared:
    """In-domain copies. Source sequences are not reordered."""

    sources: GameFlowSources
    match_end: float | None
    snapshots: tuple[GameStateSnapshot, ...]
    events: tuple[GameEvent, ...]
    scenarios: tuple[Scenario, ...]
    roster: tuple[PlayerCountPoint, ...]
    specials: tuple[SpecialReading, ...]
    progress: tuple[ObjectiveProgressObservation, ...]
    mode: str | None


def build_game_flow(sources: GameFlowSources) -> GameFlow:
    """Build one artifact. Identical inputs produce identical model contents."""
    prepared = _prepare(sources)
    segments = _segments(prepared)
    sequences = _sequences(prepared)
    situations = _situations(prepared, segments, sequences)
    flow = GameFlow(
        analysis_id=sources.analysis_id,
        match=_match_domain(prepared),
        availability=_availability(prepared),
        phases=[],
        segments=segments,
        sequences=sequences,
        situations=situations,
    )
    return _sorted_flow(flow)


def serialize_game_flow(flow: GameFlow) -> str:
    """Canonical UTF-8 JSON text. ``None`` stays ``null``; ``phases`` stays ``[]``."""
    payload = flow.model_dump(mode="json", exclude_none=False)
    return canonical_json(payload)


def _prepare(sources: GameFlowSources) -> _Prepared:
    end = match_end_time(sources.events)
    snapshots = tuple(
        before_match_end(sources.snapshots, lambda item: item.timestamp, end)
    )
    events = tuple(before_match_end(sources.events, lambda item: item.start_time, end))
    scenarios = tuple(
        before_match_end(sources.scenarios, lambda item: item.start_time, end)
    )
    roster = _roster_points(sources, snapshots, end)
    specials = tuple(
        before_match_end(sources.special_readings, lambda item: item.video_time, end)
    )
    progress = tuple(
        before_match_end(
            sources.progress_observations, lambda item: item.video_time, end
        )
    )
    mode = sources.intro.battle_mode_id if sources.intro is not None else None
    return _Prepared(
        sources=sources,
        match_end=end,
        snapshots=snapshots,
        events=events,
        scenarios=scenarios,
        roster=roster,
        specials=specials,
        progress=progress,
        mode=mode,
    )


def _roster_points(
    sources: GameFlowSources,
    snapshots: tuple[GameStateSnapshot, ...],
    match_end: float | None,
) -> tuple[PlayerCountPoint, ...]:
    if sources.roster_points is None:
        derived = [
            PlayerCountPoint(
                video_time=float(item.timestamp),
                ally_alive_count=int(item.ally_alive_count),
                opponent_alive_count=int(item.opponent_alive_count),
                reliable=True,
            )
            for item in snapshots
            if item.ally_alive_count is not None and item.opponent_alive_count is not None
        ]
        points: Sequence[PlayerCountPoint] = derived
    else:
        points = before_match_end(
            sources.roster_points, lambda item: item.video_time, match_end
        )
    return tuple(item for item in points if item.reliable)


def _match_domain(prepared: _Prepared) -> MatchDomain:
    ending = _first_match_end(prepared.sources.events)
    in_match = [
        float(item.timestamp)
        for item in prepared.snapshots
        if item.match_phase == "in_match"
    ]
    intro = prepared.sources.intro
    reason = None
    if ending is not None and ending.reason in _END_REASONS:
        reason = _END_REASONS[ending.reason]
    return MatchDomain(
        domain_start=min(in_match) if in_match else None,
        domain_end=prepared.match_end,
        domain_end_reason=reason,
        battle_mode_id=None if intro is None else intro.battle_mode_id,
        stage_id=None if intro is None else intro.stage_id,
    )


def _first_match_end(events: Sequence[GameEvent]) -> GameEvent | None:
    found = [item for item in events if item.event_type is GameEventType.MATCH_END]
    if not found:
        return None
    return min(found, key=lambda item: (item.start_time, event_id(item)))


def _segments(prepared: _Prepared) -> list[GameFlowSegment]:
    built = [
        *_merge_points("player_lifecycle", _lifecycle_points(prepared)),
        *_merge_points("roster", _roster_track(prepared)),
        *_merge_points("special_gauge", _special_points(prepared)),
        *_event_segments(prepared, GameEventType.LOW_INK, "low_ink"),
        *_event_segments(prepared, GameEventType.MAP_OVERLAY, "map_overlay"),
        *_merge_points("zone_control", _zone_points(prepared)),
        *_merge_points("objective_progress", _progress_points(prepared)),
        *_merge_points("tower_control", _snapshot_state(prepared, "tower_control")),
        *_merge_points(
            "rainmaker_possession", _snapshot_state(prepared, "rainmaker_possession")
        ),
        *_merge_points("clam_basket", _snapshot_state(prepared, "clam_basket")),
    ]
    return _sort_segments(built)


def _lifecycle_points(prepared: _Prepared) -> list[_Point]:
    return [
        _snapshot_point(item, item.player_lifecycle, None) for item in prepared.snapshots
    ]


def _roster_track(prepared: _Prepared) -> list[_Point]:
    return [
        _Point(
            time=float(item.video_time),
            state=f"{item.ally_alive_count}v{item.opponent_alive_count}",
            quality=None,
            event_keys=(),
            snapshot_times=(float(item.video_time),),
            evidence_ids=(),
            source_frames=(),
        )
        for item in prepared.roster
    ]


def _special_points(prepared: _Prepared) -> list[_Point]:
    points: list[_Point] = []
    for item in prepared.specials:
        evidence = () if item.observation_id is None else (item.observation_id,)
        points.append(
            _Point(
                time=float(item.video_time),
                state=special_gauge_state(item).value,
                quality=None,
                event_keys=(),
                snapshot_times=(float(item.video_time),),
                evidence_ids=evidence,
                source_frames=(),
            )
        )
    return points


def _zone_points(prepared: _Prepared) -> list[_Point]:
    """Snapshot samples only. A ``ZoneControlTransition`` is not a sample."""
    if prepared.mode != _SPLAT_ZONES:
        return []
    return [
        _snapshot_point(item, item.zone_control_state, item.zone_control_quality)
        for item in prepared.snapshots
    ]


def _progress_points(prepared: _Prepared) -> list[_Point]:
    return [
        _Point(
            time=float(item.video_time),
            state=f"{item.team}:{item.progress_state_from_previous}",
            quality=None,
            event_keys=(),
            snapshot_times=(float(item.video_time),),
            evidence_ids=tuple(item.objective_evidence_ids),
            source_frames=(),
        )
        for item in prepared.progress
    ]


def _snapshot_state(prepared: _Prepared, track: SegmentTrack) -> list[_Point]:
    return [
        _snapshot_point(item, _snapshot_track_state(item, track), None)
        for item in prepared.snapshots
    ]


def _snapshot_track_state(snapshot: GameStateSnapshot, track: SegmentTrack) -> str:
    if track == "tower_control":
        return snapshot.tower_control_state
    if track == "rainmaker_possession":
        return snapshot.rainmaker_possession_state
    return snapshot.basket_state


def _snapshot_point(
    snapshot: GameStateSnapshot,
    state: str,
    quality: ZoneControlQuality | None,
) -> _Point:
    frame = () if snapshot.source_frame is None else (snapshot.source_frame.frame_id,)
    return _Point(
        time=float(snapshot.timestamp),
        state=state,
        quality=quality,
        event_keys=(),
        snapshot_times=(float(snapshot.timestamp),),
        evidence_ids=tuple(snapshot.evidence_ids),
        source_frames=frame,
    )


def _merge_points(track: SegmentTrack, points: list[_Point]) -> list[GameFlowSegment]:
    """Merge adjacent identical observations. No time-gap threshold is applied."""
    ordered = sorted(points, key=_point_sort_key)
    if not ordered:
        return []
    groups: list[list[_Point]] = [[ordered[0]]]
    for item in ordered[1:]:
        previous = groups[-1][-1]
        if item.state == previous.state and item.quality == previous.quality:
            groups[-1].append(item)
        else:
            groups.append([item])
    return [_segment_from_points(track, group) for group in groups]


def _point_sort_key(point: _Point) -> tuple[float, str]:
    return (point.time, _point_provenance_key(point))


def _point_provenance_key(point: _Point) -> str:
    return canonical_json(
        {
            "event_keys": sorted(point.event_keys),
            "evidence_ids": sorted(point.evidence_ids),
            "snapshot_times": sorted(point.snapshot_times),
        }
    )


def _segment_from_points(track: SegmentTrack, points: list[_Point]) -> GameFlowSegment:
    return GameFlowSegment(
        track=track,
        state=points[0].state,
        quality=points[0].quality,
        end_time_observed=None,
        start=_edge(points[0].time),
        end=_edge(points[-1].time),
        provenance=_provenance_from_points(points),
    )


def _event_segments(
    prepared: _Prepared, event_type: GameEventType, track: SegmentTrack
) -> list[GameFlowSegment]:
    """One segment per stored interval. Events are not merged across a gap."""
    segments: list[GameFlowSegment] = []
    for item in prepared.events:
        if item.event_type is not event_type:
            continue
        if not _interval_in_domain(item, prepared.match_end):
            continue
        start, end = interval_bounds(item)
        observed = item.end_time is not None
        segments.append(
            GameFlowSegment(
                track=track,
                state="present",
                quality=None,
                end_time_observed=observed if track == "low_ink" else None,
                start=_edge(start),
                end=_edge(end),
                provenance=_provenance_from_event(item),
            )
        )
    return segments


def _interval_in_domain(event: GameEvent, match_end: float | None) -> bool:
    """Keep an interval only when both bounds are strictly before match end."""
    if match_end is None or event.end_time is None:
        return True
    return float(event.end_time) < match_end


def _sequences(prepared: _Prepared) -> list[GameFlowSequence]:
    built = [
        sequence
        for scenario in prepared.scenarios
        if (sequence := _sequence_for(scenario, prepared.sources.death_end_reasons))
        is not None
    ]
    return _sort_sequences(built)


def _sequence_for(
    scenario: Scenario, death_end_reasons: Mapping[str, str]
) -> GameFlowSequence | None:
    if scenario.scenario_type is ScenarioType.DEATH_EPISODE:
        kind = "death_recovery"
    elif scenario.scenario_type is ScenarioType.ENGAGEMENT:
        kind = "splat_cluster"
    else:
        return None
    if not scenario.scenario_id:
        return None
    keys = sorted(scenario.event_ids)
    end_reason = death_end_reasons.get(scenario.scenario_id)
    return GameFlowSequence(
        kind=kind,
        anchor_time=float(scenario.start_time),
        scenario_id=scenario.scenario_id,
        event_keys=keys,
        end_reason=end_reason,
        provenance=GameFlowProvenance(
            event_keys=keys,
            scenario_id=scenario.scenario_id,
        ),
    )


def _situations(
    prepared: _Prepared,
    segments: list[GameFlowSegment],
    sequences: list[GameFlowSequence],
) -> list[GameFlowSituation]:
    built: list[GameFlowSituation] = []
    for segment in segments:
        built.append(_situation(prepared, segment.start.earliest, scenario_id=None))
    for sequence in sequences:
        built.append(
            _situation(prepared, sequence.anchor_time, scenario_id=sequence.scenario_id)
        )
    return _sort_situations(built)


def _situation(
    prepared: _Prepared, anchor: float, *, scenario_id: str | None
) -> GameFlowSituation:
    """Facets come only from observations at ``anchor``. Nothing is carried forward."""
    facets, bag = _facets_at(prepared, anchor)
    return GameFlowSituation(
        anchor_time=anchor,
        facets=facets,
        provenance=bag.provenance(scenario_id),
    )


def _facets_at(
    prepared: _Prepared, anchor: float
) -> tuple[FacetVector, _CiteBag]:
    bag = _CiteBag()
    lifecycle = _lifecycle_at(prepared, anchor, bag)
    ally, opponent, numbers = _roster_at(prepared, anchor, bag)
    zone, zone_quality = _zone_at(prepared, anchor, bag)
    differential = _differential_at(prepared, anchor, bag)
    gauge = _gauge_at(prepared, anchor, bag)
    low_ink = _low_ink_at(prepared, anchor, bag)
    _cite_map_overlay(prepared, anchor, bag)
    progress = _progress_at(prepared, anchor, bag)
    facets = FacetVector(
        lifecycle=lifecycle,
        numbers_state=numbers,
        ally_alive_count=ally,
        opponent_alive_count=opponent,
        zone_control=zone,
        zone_control_quality=zone_quality,
        remaining_count_differential=differential,
        special_gauge=gauge,
        low_ink=low_ink,
        progress=progress,
    )
    return facets, bag


def _lifecycle_at(prepared: _Prepared, anchor: float, bag: _CiteBag) -> str:
    snaps = [item for item in prepared.snapshots if item.timestamp == anchor]
    if not snaps:
        return "unknown"
    bag.add_snapshots(snaps)
    states = {item.player_lifecycle for item in snaps}
    return snaps[0].player_lifecycle if len(states) == 1 else "unknown"


def _roster_at(
    prepared: _Prepared, anchor: float, bag: _CiteBag
) -> tuple[int | None, int | None, str | None]:
    points = [item for item in prepared.roster if item.video_time == anchor]
    if not points:
        return None, None, None
    bag.snapshot_times.extend(float(item.video_time) for item in points)
    counts = {(item.ally_alive_count, item.opponent_alive_count) for item in points}
    if len(counts) != 1:
        return None, None, None
    ally, opponent = points[0].ally_alive_count, points[0].opponent_alive_count
    return ally, opponent, numbers_state(ally, opponent)


def _zone_at(
    prepared: _Prepared, anchor: float, bag: _CiteBag
) -> tuple[str, ZoneControlQuality]:
    if prepared.mode != _SPLAT_ZONES:
        return "unknown", "unknown"
    snaps = [
        item
        for item in prepared.snapshots
        if item.timestamp == anchor and item.zone_control_quality in {"observed", "held"}
    ]
    if not snaps:
        return "unknown", "unknown"
    bag.add_snapshots(snaps)
    states = {(item.zone_control_state, item.zone_control_quality) for item in snaps}
    if len(states) != 1:
        return "unknown", "unknown"
    return snaps[0].zone_control_state, snaps[0].zone_control_quality


def _differential_at(prepared: _Prepared, anchor: float, bag: _CiteBag) -> int | None:
    if prepared.mode != _SPLAT_ZONES:
        return None
    snaps = [item for item in prepared.snapshots if _score_observed(item, anchor)]
    if not snaps:
        return None
    bag.add_snapshots(snaps)
    values = {
        int(item.ally_remaining) - int(item.opponent_remaining) for item in snaps
    }
    if len(values) != 1:
        return None
    return next(iter(values))


def _score_observed(snapshot: GameStateSnapshot, anchor: float) -> bool:
    return (
        snapshot.timestamp == anchor
        and snapshot.ally_score_quality == "observed"
        and snapshot.opponent_score_quality == "observed"
        and snapshot.ally_remaining is not None
        and snapshot.opponent_remaining is not None
    )


def _gauge_at(
    prepared: _Prepared, anchor: float, bag: _CiteBag
) -> SpecialGaugeState:
    readings = [item for item in prepared.specials if item.video_time == anchor]
    if not readings:
        return special_gauge_state(None)
    bag.snapshot_times.extend(float(item.video_time) for item in readings)
    bag.evidence_ids.extend(
        item.observation_id for item in readings if item.observation_id is not None
    )
    states = {special_gauge_state(item) for item in readings}
    if len(states) != 1:
        return special_gauge_state(None)
    return next(iter(states))


def _low_ink_at(prepared: _Prepared, anchor: float, bag: _CiteBag) -> bool | None:
    overlapped = _events_covering(prepared, anchor, GameEventType.LOW_INK)
    if not overlapped:
        return None
    _cite_events(overlapped, bag)
    return True


def _cite_map_overlay(prepared: _Prepared, anchor: float, bag: _CiteBag) -> None:
    """A map-overlay interval covering the anchor is evidence used at that time."""
    _cite_events(_events_covering(prepared, anchor, GameEventType.MAP_OVERLAY), bag)


def _events_covering(
    prepared: _Prepared, anchor: float, event_type: GameEventType
) -> list[GameEvent]:
    covering: list[GameEvent] = []
    for item in prepared.events:
        if item.event_type is not event_type:
            continue
        if not _interval_in_domain(item, prepared.match_end):
            continue
        start, end = interval_bounds(item)
        if start <= anchor <= end:
            covering.append(item)
    return covering


def _cite_events(events: Sequence[GameEvent], bag: _CiteBag) -> None:
    for item in events:
        bag.event_keys.append(event_id(item))
        bag.evidence_ids.extend(item.evidence_ids)
        bag.source_frames.extend(frame.frame_id for frame in item.source_frames)


def _progress_at(prepared: _Prepared, anchor: float, bag: _CiteBag) -> str:
    rows = [item for item in prepared.progress if item.video_time == anchor]
    if not rows:
        return "unknown"
    bag.snapshot_times.extend(float(item.video_time) for item in rows)
    for item in rows:
        bag.evidence_ids.extend(item.objective_evidence_ids)
    states = {item.progress_state_from_previous for item in rows}
    if len(states) != 1:
        return "unknown"
    return next(iter(states))


def _availability(prepared: _Prepared) -> list[AvailabilityRow]:
    counts = {
        "player_lifecycle": len(prepared.snapshots),
        "roster": len(prepared.roster),
        "special_gauge": len(prepared.specials),
        "low_ink": _event_count(prepared, GameEventType.LOW_INK),
        "map_overlay": _event_count(prepared, GameEventType.MAP_OVERLAY),
        "zone_control": len(_zone_points(prepared)),
        "objective_progress": len(prepared.progress),
        "tower_control": len(prepared.snapshots),
        "rainmaker_possession": len(prepared.snapshots),
        "clam_basket": len(prepared.snapshots),
        "score": sum(
            1 for item in prepared.snapshots if _score_observed(item, item.timestamp)
        ),
    }
    rows = [
        AvailabilityRow(
            kind=kind,
            coaching_allowed=None,
            coverage_note=None if counts[kind] == 0 else f"{counts[kind]} observations",
        )
        for kind in AVAILABILITY_KINDS
    ]
    return sorted(rows, key=lambda item: (item.kind, _row_json(item)))


def _event_count(prepared: _Prepared, event_type: GameEventType) -> int:
    return sum(
        1
        for item in prepared.events
        if item.event_type is event_type and _interval_in_domain(item, prepared.match_end)
    )


@dataclass
class _CiteBag:
    """References gathered from observations actually read at one anchor."""

    event_keys: list[str] = field(default_factory=list)
    snapshot_times: list[float] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)
    source_frames: list[str] = field(default_factory=list)

    def add_snapshots(self, snapshots: Sequence[GameStateSnapshot]) -> None:
        for item in snapshots:
            self.snapshot_times.append(float(item.timestamp))
            self.evidence_ids.extend(item.evidence_ids)
            if item.source_frame is not None:
                self.source_frames.append(item.source_frame.frame_id)

    def provenance(self, scenario_id: str | None = None) -> GameFlowProvenance:
        return GameFlowProvenance(
            event_keys=_unique_text(self.event_keys),
            scenario_id=scenario_id,
            snapshot_times=_unique_floats(self.snapshot_times),
            evidence_ids=_unique_text(self.evidence_ids),
            source_frames=_unique_text(self.source_frames),
        )


def _provenance_from_points(points: Sequence[_Point]) -> GameFlowProvenance:
    return GameFlowProvenance(
        event_keys=_unique_text(key for point in points for key in point.event_keys),
        snapshot_times=_unique_floats(
            value for point in points for value in point.snapshot_times
        ),
        evidence_ids=_unique_text(key for point in points for key in point.evidence_ids),
        source_frames=_unique_text(
            key for point in points for key in point.source_frames
        ),
    )


def _provenance_from_event(event: GameEvent) -> GameFlowProvenance:
    return GameFlowProvenance(
        event_keys=[event_id(event)],
        evidence_ids=_unique_text(event.evidence_ids),
        source_frames=_unique_text(frame.frame_id for frame in event.source_frames),
    )


def _edge(video_time: float) -> IntervalEdge:
    """A point bound. The clock stays null until D5 sets a gap."""
    return IntervalEdge(earliest=video_time, latest=video_time, clock=None)


def _unique_text(values: Iterable[str]) -> list[str]:
    return sorted(set(values))


def _unique_floats(values: Iterable[float]) -> list[float]:
    return sorted(set(values))


def _sorted_flow(flow: GameFlow) -> GameFlow:
    return flow.model_copy(
        update={
            "segments": _sort_segments(flow.segments),
            "sequences": _sort_sequences(flow.sequences),
            "situations": _sort_situations(flow.situations),
            "availability": sorted(
                flow.availability, key=lambda item: (item.kind, _row_json(item))
            ),
        }
    )


def _sort_segments(rows: list[GameFlowSegment]) -> list[GameFlowSegment]:
    return sorted(rows, key=lambda item: _row_key(item, item.start.earliest, item.track))


def _sort_sequences(rows: list[GameFlowSequence]) -> list[GameFlowSequence]:
    return sorted(rows, key=lambda item: _row_key(item, item.anchor_time, ""))


def _sort_situations(rows: list[GameFlowSituation]) -> list[GameFlowSituation]:
    return sorted(rows, key=lambda item: _row_key(item, item.anchor_time, ""))


def _row_key(
    row: GameFlowSegment | GameFlowSequence | GameFlowSituation,
    timestamp: float,
    track: str,
) -> tuple[float, str, str, str]:
    dumped = row.provenance.model_dump(mode="json", exclude_none=False)
    return (timestamp, canonical_json(dumped), track, _row_json(row))


def _row_json(row: BaseModel) -> str:
    return canonical_json(row.model_dump(mode="json", exclude_none=False))
