"""Splat Zones control and score catalog items."""

from __future__ import annotations

from collections.abc import Sequence

from splatoon3_ai_coach.analysis.catalog.adapters import CatalogSources
from splatoon3_ai_coach.analysis.catalog.bounds import (
    end_basis_from_reason,
    start_basis_from_certainty,
    starts_before_end,
)
from splatoon3_ai_coach.analysis.catalog.clocks import ClockLookup
from splatoon3_ai_coach.analysis.catalog.emit import (
    make_interval,
    make_pattern,
    make_transition,
)
from splatoon3_ai_coach.analysis.catalog.models import CatalogItem, CatalogProvenance
from splatoon3_ai_coach.analysis.scenario_models import ScenarioType
from splatoon3_ai_coach.analysis.timeline.models import (
    ContinuityInterval,
    SignificantEvent,
)
from splatoon3_ai_coach.vision.models import GameStateSnapshot

_TRANSITION_TYPES = {
    ("neutral", "ally_control"): "zone_neutral_to_ally",
    ("neutral", "opponent_control"): "zone_neutral_to_opponent",
    ("ally_control", "neutral"): "zone_ally_to_neutral",
    ("opponent_control", "neutral"): "zone_opponent_to_neutral",
    ("ally_control", "opponent_control"): "zone_ally_to_opponent",
    ("opponent_control", "ally_control"): "zone_opponent_to_ally",
}
_DURATION_TYPES = {
    "neutral": "zone_neutral_duration",
    "ally_control": "zone_ally_control_duration",
    "opponent_control": "zone_opponent_control_duration",
}


def build_zone_items(
    sources: CatalogSources,
    *,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
    intervals: Sequence[ContinuityInterval],
    timeline_events: Sequence[SignificantEvent],
) -> list[CatalogItem]:
    """Emit Splat Zones items. Other modes yield an empty list."""
    if sources.battle_mode_id != "splat_zones":
        return []
    changes = [
        event
        for event in timeline_events
        if event.event_type == "zone_control_changed"
    ]
    zone_intervals = [
        interval
        for interval in intervals
        if interval.dimension == "zone_control" and interval.state in _DURATION_TYPES
    ]
    items: list[CatalogItem] = []
    for event in changes:
        item = _zone_transition(sources, event, match_end, clock_lookup)
        if item is not None:
            items.append(item)
    for interval in zone_intervals:
        items.append(_zone_duration(sources, interval, match_end, clock_lookup))
    items.extend(_zone_patterns(sources, changes, match_end, clock_lookup))
    items.extend(_zone_regain_lose(sources, changes, match_end, clock_lookup))
    items.extend(_zone_at_death(sources, match_end, clock_lookup, zone_intervals))
    items.extend(_zone_at_match_end(sources, match_end, clock_lookup, zone_intervals))
    items.extend(_score_items(sources, match_end, clock_lookup))
    return items


def _zone_transition(
    sources: CatalogSources,
    event: SignificantEvent,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> CatalogItem | None:
    catalog_type = _TRANSITION_TYPES.get(
        (event.state_before or "", event.state_after or "")
    )
    if catalog_type is None:
        return None
    return make_transition(
        analysis_id=sources.analysis_id,
        catalog_type=catalog_type,
        occurrence_key=event.id,
        video_time=event.video_time,
        state_before=event.state_before,
        state_after=event.state_after,
        evidence_basis=event.evidence_basis,
        provenance=CatalogProvenance(timeline_event_id=event.id),
        clock_lookup=clock_lookup,
        match_end=match_end,
        stored_clock=event.game_clock,
    )


def _zone_duration(
    sources: CatalogSources,
    interval: ContinuityInterval,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> CatalogItem:
    return make_interval(
        analysis_id=sources.analysis_id,
        catalog_type=_DURATION_TYPES[interval.state],
        occurrence_key=interval.id,
        start=interval.start_video_time,
        end=interval.end_video_time,
        evidence_basis=interval.evidence_basis,
        start_basis=start_basis_from_certainty(interval.start_boundary_certainty),
        end_basis=end_basis_from_reason(interval.end_reason),
        start_certainty=interval.start_boundary_certainty,
        end_certainty=interval.end_boundary_certainty,
        provenance=CatalogProvenance(timeline_interval_id=interval.id),
        clock_lookup=clock_lookup,
        match_end=match_end,
        stored_start_clock=interval.start_clock,
        stored_end_clock=interval.end_clock,
        state=interval.state,
        coverage_status=_coverage_status(interval),
        quality=interval.quality,
        end_time_observed=interval.end_time_observed,
        counts={"deaths": interval.observations.deaths},
    )


def _zone_patterns(
    sources: CatalogSources,
    changes: Sequence[SignificantEvent],
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> list[CatalogItem]:
    domain_start = sources.timeline.domain_start or 0.0
    domain_end = (
        match_end
        if match_end is not None
        else (sources.timeline.domain_end or domain_start)
    )
    items = [
        make_pattern(
            analysis_id=sources.analysis_id,
            catalog_type="zone_control_change_count",
            occurrence_key=sources.analysis_id,
            start=domain_start,
            end=max(domain_end, domain_start),
            evidence_basis="fused_deterministic",
            provenance=CatalogProvenance(
                member_timeline_ids=[event.id for event in changes]
            ),
            clock_lookup=clock_lookup,
            match_end=match_end,
            counts={"zone_control_changes": len(changes)},
        )
    ]
    for index in range(0, len(changes) - 1):
        first = changes[index]
        second = changes[index + 1]
        items.append(
            make_pattern(
                analysis_id=sources.analysis_id,
                catalog_type="consecutive_zone_control_changes",
                occurrence_key=f"{first.id}|{second.id}",
                start=first.video_time,
                end=second.video_time,
                evidence_basis="fused_deterministic",
                provenance=CatalogProvenance(
                    member_timeline_ids=[first.id, second.id]
                ),
                clock_lookup=clock_lookup,
                match_end=match_end,
            )
        )
    return items


def _zone_regain_lose(
    sources: CatalogSources,
    changes: Sequence[SignificantEvent],
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> list[CatalogItem]:
    items: list[CatalogItem] = []
    lost_at: float | None = None
    lost_id: str | None = None
    for event in changes:
        if event.state_before == "ally_control" and event.state_after != "ally_control":
            lost_at = event.video_time
            lost_id = event.id
            items.append(
                _lose_control(sources, event, match_end, clock_lookup)
            )
        if (
            lost_at is not None
            and event.state_after == "ally_control"
            and event.video_time > lost_at
        ):
            items.append(
                _regain_control(
                    sources, lost_id or "", lost_at, event, match_end, clock_lookup
                )
            )
            lost_at = None
            lost_id = None
    return items


def _lose_control(
    sources: CatalogSources,
    event: SignificantEvent,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> CatalogItem:
    return make_transition(
        analysis_id=sources.analysis_id,
        catalog_type="zone_time_to_lose_control",
        occurrence_key=event.id,
        video_time=event.video_time,
        state_before=event.state_before,
        state_after=event.state_after,
        evidence_basis=event.evidence_basis,
        provenance=CatalogProvenance(timeline_event_id=event.id),
        clock_lookup=clock_lookup,
        match_end=match_end,
        stored_clock=event.game_clock,
    )


def _regain_control(
    sources: CatalogSources,
    lost_id: str,
    lost_at: float,
    event: SignificantEvent,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> CatalogItem:
    return make_interval(
        analysis_id=sources.analysis_id,
        catalog_type="zone_time_to_regain_control",
        occurrence_key=f"{lost_id}|{event.id}",
        start=lost_at,
        end=event.video_time,
        evidence_basis="fused_deterministic",
        start_basis="state_transition",
        end_basis="state_transition",
        start_certainty="exact",
        end_certainty="exact",
        provenance=CatalogProvenance(member_timeline_ids=[lost_id, event.id]),
        clock_lookup=clock_lookup,
        match_end=match_end,
    )


def _zone_at_death(
    sources: CatalogSources,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
    zone_intervals: Sequence[ContinuityInterval],
) -> list[CatalogItem]:
    items: list[CatalogItem] = []
    contexts = {ctx.scenario_id: ctx for ctx in sources.scenario_contexts}
    for scenario in sources.scenarios:
        if scenario.scenario_type is not ScenarioType.DEATH_EPISODE:
            continue
        ctx = contexts.get(scenario.scenario_id)
        if ctx is None or ctx.death_episode is None:
            continue
        death_time = ctx.death_episode.death_time
        if death_time is None or not starts_before_end(death_time, match_end):
            continue
        covering = _covering(zone_intervals, death_time)
        items.append(
            _death_control_item(
                sources, scenario.scenario_id, death_time, covering, match_end,
                clock_lookup,
            )
        )
    return items


def _death_control_item(
    sources: CatalogSources,
    scenario_id: str,
    death_time: float,
    covering: ContinuityInterval | None,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> CatalogItem:
    state = "unknown" if covering is None else covering.state
    basis = "unavailable" if covering is None else covering.evidence_basis
    return make_transition(
        analysis_id=sources.analysis_id,
        catalog_type="zone_control_at_death",
        occurrence_key=scenario_id,
        video_time=death_time,
        state_before=state,
        state_after=state,
        evidence_basis=basis,
        provenance=CatalogProvenance(
            scenario_id=scenario_id,
            timeline_interval_id=None if covering is None else covering.id,
        ),
        clock_lookup=clock_lookup,
        match_end=match_end,
        values={"quality": None if covering is None else covering.quality},
    )


def _zone_at_match_end(
    sources: CatalogSources,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
    zone_intervals: Sequence[ContinuityInterval],
) -> list[CatalogItem]:
    if not zone_intervals:
        return []
    last = max(zone_intervals, key=lambda item: (item.end_video_time, item.id))
    video_time = last.end_video_time
    if match_end is not None and video_time >= match_end:
        video_time = last.start_video_time
    if not starts_before_end(video_time, match_end):
        return []
    return [
        make_transition(
            analysis_id=sources.analysis_id,
            catalog_type="zone_control_at_match_end",
            occurrence_key=last.id,
            video_time=video_time,
            state_before=last.state,
            state_after=last.state,
            evidence_basis=last.evidence_basis,
            provenance=CatalogProvenance(timeline_interval_id=last.id),
            clock_lookup=clock_lookup,
            match_end=match_end,
            values={
                "end_reason": last.end_reason,
                "observed_through_match_end": last.end_reason == "match_end",
            },
        )
    ]


def _score_items(
    sources: CatalogSources,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> list[CatalogItem]:
    items: list[CatalogItem] = []
    last_remaining: tuple[int | None, int | None] | None = None
    observed_penalties: list[tuple[float, str, int]] = []
    for snapshot in sources.snapshots:
        if not starts_before_end(snapshot.timestamp, match_end):
            continue
        remaining = _remaining_pair(snapshot)
        if remaining is not None and remaining != last_remaining:
            items.append(
                _remaining_sample(sources, snapshot, remaining, match_end, clock_lookup)
            )
            last_remaining = remaining
        penalty = _penalty_sample(sources, snapshot, match_end, clock_lookup)
        if penalty is not None:
            items.append(penalty)
        observed_penalties.extend(_observed_penalties(snapshot))
    items.extend(_penalty_changes(sources, observed_penalties, match_end, clock_lookup))
    return items


def _remaining_pair(
    snapshot: GameStateSnapshot,
) -> tuple[int | None, int | None] | None:
    ally = (
        snapshot.ally_remaining
        if snapshot.ally_score_quality == "observed"
        else None
    )
    opponent = (
        snapshot.opponent_remaining
        if snapshot.opponent_score_quality == "observed"
        else None
    )
    if ally is None and opponent is None:
        return None
    return ally, opponent


def _remaining_sample(
    sources: CatalogSources,
    snapshot: GameStateSnapshot,
    remaining: tuple[int | None, int | None],
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> CatalogItem:
    return make_transition(
        analysis_id=sources.analysis_id,
        catalog_type="sz_remaining_count_sample",
        occurrence_key=f"{snapshot.timestamp:.3f}",
        video_time=snapshot.timestamp,
        state_before=None,
        state_after=None,
        evidence_basis="directly_observed",
        provenance=CatalogProvenance(),
        clock_lookup=clock_lookup,
        match_end=match_end,
        values={
            "ally_remaining": remaining[0],
            "opponent_remaining": remaining[1],
        },
    )


def _penalty_sample(
    sources: CatalogSources,
    snapshot: GameStateSnapshot,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> CatalogItem | None:
    qualities = {snapshot.ally_penalty_quality, snapshot.opponent_penalty_quality}
    if qualities.isdisjoint({"observed", "not_shown"}):
        return None
    return make_transition(
        analysis_id=sources.analysis_id,
        catalog_type="sz_penalty_sample",
        occurrence_key=f"{snapshot.timestamp:.3f}",
        video_time=snapshot.timestamp,
        state_before=None,
        state_after=None,
        evidence_basis="directly_observed",
        provenance=CatalogProvenance(),
        clock_lookup=clock_lookup,
        match_end=match_end,
        values={
            "ally_penalty": snapshot.ally_penalty
            if snapshot.ally_penalty_quality == "observed"
            else None,
            "ally_penalty_quality": snapshot.ally_penalty_quality,
            "opponent_penalty": snapshot.opponent_penalty
            if snapshot.opponent_penalty_quality == "observed"
            else None,
            "opponent_penalty_quality": snapshot.opponent_penalty_quality,
        },
    )


def _observed_penalties(snapshot: GameStateSnapshot) -> list[tuple[float, str, int]]:
    out: list[tuple[float, str, int]] = []
    if snapshot.ally_penalty_quality == "observed" and snapshot.ally_penalty is not None:
        out.append((snapshot.timestamp, "ally", snapshot.ally_penalty))
    if (
        snapshot.opponent_penalty_quality == "observed"
        and snapshot.opponent_penalty is not None
    ):
        out.append((snapshot.timestamp, "opponent", snapshot.opponent_penalty))
    return out


def _penalty_changes(
    sources: CatalogSources,
    samples: Sequence[tuple[float, str, int]],
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> list[CatalogItem]:
    items: list[CatalogItem] = []
    last: dict[str, tuple[float, int]] = {}
    applied_at: dict[str, float] = {}
    for time, side, value in samples:
        previous = last.get(side)
        if previous is None or previous[1] == 0:
            if value > 0:
                applied_at[side] = time
                items.append(
                    _penalty_transition(
                        sources, "sz_penalty_applied", side, time, value,
                        match_end, clock_lookup,
                    )
                )
        elif previous[1] > 0 and value == 0:
            items.extend(
                _penalty_cleared(
                    sources, side, applied_at.get(side, previous[0]), time,
                    match_end, clock_lookup,
                )
            )
        last[side] = (time, value)
    return items


def _penalty_cleared(
    sources: CatalogSources,
    side: str,
    start: float,
    time: float,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> list[CatalogItem]:
    return [
        _penalty_transition(
            sources, "sz_penalty_cleared", side, time, 0, match_end, clock_lookup
        ),
        make_interval(
            analysis_id=sources.analysis_id,
            catalog_type="sz_penalty_clear_duration",
            occurrence_key=f"{side}:{start:.3f}:{time:.3f}",
            start=start,
            end=time,
            evidence_basis="directly_observed",
            start_basis="observed_event",
            end_basis="observed_event",
            start_certainty="bounded",
            end_certainty="bounded",
            provenance=CatalogProvenance(),
            clock_lookup=clock_lookup,
            match_end=match_end,
            values={"side": side},
        ),
    ]


def _penalty_transition(
    sources: CatalogSources,
    catalog_type: str,
    side: str,
    time: float,
    value: int,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> CatalogItem:
    return make_transition(
        analysis_id=sources.analysis_id,
        catalog_type=catalog_type,
        occurrence_key=f"{side}:{time:.3f}",
        video_time=time,
        state_before=None,
        state_after=str(value),
        evidence_basis="directly_observed",
        provenance=CatalogProvenance(),
        clock_lookup=clock_lookup,
        match_end=match_end,
        values={"side": side, "penalty": value},
    )


def _covering(
    intervals: Sequence[ContinuityInterval], video_time: float
) -> ContinuityInterval | None:
    matches = [
        interval
        for interval in intervals
        if interval.start_video_time <= video_time <= interval.end_video_time
    ]
    if not matches:
        return None
    return max(matches, key=lambda item: (item.start_video_time, item.id))


def _coverage_status(interval: ContinuityInterval) -> str | None:
    coverage = interval.coverage.get(interval.dimension)
    return None if coverage is None else coverage.status
