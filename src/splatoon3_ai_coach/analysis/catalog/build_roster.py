"""Roster catalog items from timeline transitions and continuity intervals."""

from __future__ import annotations

from collections.abc import Sequence

from splatoon3_ai_coach.analysis.catalog.adapters import CatalogSources
from splatoon3_ai_coach.analysis.catalog.bounds import (
    end_basis_from_reason,
    start_basis_from_certainty,
)
from splatoon3_ai_coach.analysis.catalog.clocks import ClockLookup
from splatoon3_ai_coach.analysis.catalog.emit import (
    make_interval,
    make_pattern,
    make_transition,
)
from splatoon3_ai_coach.analysis.catalog.models import CatalogItem, CatalogProvenance
from splatoon3_ai_coach.analysis.player_count_series import numbers_state
from splatoon3_ai_coach.analysis.timeline.models import (
    ContinuityInterval,
    SignificantEvent,
)


def build_roster_items(
    sources: CatalogSources,
    *,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
    intervals: Sequence[ContinuityInterval],
    timeline_events: Sequence[SignificantEvent],
) -> list[CatalogItem]:
    """Emit roster transitions, durations, and family-consecutive patterns."""
    items: list[CatalogItem] = []
    transitions = [
        event
        for event in timeline_events
        if event.event_type == "player_count_changed"
    ]
    for event in transitions:
        items.extend(_roster_transition(sources, event, match_end, clock_lookup))
    for interval in intervals:
        if interval.dimension == "roster":
            items.extend(
                _roster_interval_items(sources, interval, match_end, clock_lookup)
            )
    items.extend(_consecutive_roster(sources, transitions, match_end, clock_lookup))
    return items


def _roster_transition(
    sources: CatalogSources,
    event: SignificantEvent,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> list[CatalogItem]:
    before = _parse_counts(event.state_before)
    after = _parse_counts(event.state_after)
    values = _transition_values(before, after)
    item = make_transition(
        analysis_id=sources.analysis_id,
        catalog_type="roster_transition",
        occurrence_key=event.id,
        video_time=event.video_time,
        state_before=event.state_before,
        state_after=event.state_after,
        evidence_basis=event.evidence_basis,
        provenance=CatalogProvenance(timeline_event_id=event.id),
        clock_lookup=clock_lookup,
        match_end=match_end,
        stored_clock=event.game_clock,
        values=values,
    )
    items = [item]
    if (
        values["numbers_state_before"] is not None
        and values["numbers_state_before"] == values["numbers_state_after"]
    ):
        items.append(
            make_transition(
                analysis_id=sources.analysis_id,
                catalog_type="roster_same_class_transition",
                occurrence_key=event.id,
                video_time=event.video_time,
                state_before=event.state_before,
                state_after=event.state_after,
                evidence_basis=event.evidence_basis,
                provenance=CatalogProvenance(timeline_event_id=event.id),
                clock_lookup=clock_lookup,
                match_end=match_end,
                stored_clock=event.game_clock,
                values=values,
            )
        )
    return items


def _transition_values(
    before: tuple[int, int] | None, after: tuple[int, int] | None
) -> dict[str, object]:
    return {
        "ally_before": None if before is None else before[0],
        "opponent_before": None if before is None else before[1],
        "ally_after": None if after is None else after[0],
        "opponent_after": None if after is None else after[1],
        "numbers_state_before": None
        if before is None
        else numbers_state(before[0], before[1]),
        "numbers_state_after": None
        if after is None
        else numbers_state(after[0], after[1]),
    }


def _roster_interval_items(
    sources: CatalogSources,
    interval: ContinuityInterval,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> list[CatalogItem]:
    counts = _parse_counts(interval.state)
    items = [
        _roster_interval(
            sources,
            interval,
            match_end,
            clock_lookup,
            "roster_state_duration",
            counts,
        ),
        _roster_interval(
            sources,
            interval,
            match_end,
            clock_lookup,
            "living_roster_counts",
            counts,
        ),
    ]
    if counts is not None and counts[0] == 0:
        items.append(
            _roster_interval(
                sources,
                interval,
                match_end,
                clock_lookup,
                "roster_ally_count_zero",
                counts,
            )
        )
    if counts is not None and counts[1] == 0:
        items.append(
            _roster_interval(
                sources,
                interval,
                match_end,
                clock_lookup,
                "roster_opponent_count_zero",
                counts,
            )
        )
    return items


def _roster_interval(
    sources: CatalogSources,
    interval: ContinuityInterval,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
    catalog_type: str,
    counts: tuple[int, int] | None,
) -> CatalogItem:
    return make_interval(
        analysis_id=sources.analysis_id,
        catalog_type=catalog_type,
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
        values={
            "ally_alive_count": None if counts is None else counts[0],
            "opponent_alive_count": None if counts is None else counts[1],
        },
    )


def _consecutive_roster(
    sources: CatalogSources,
    transitions: Sequence[SignificantEvent],
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> list[CatalogItem]:
    items: list[CatalogItem] = []
    for index in range(0, len(transitions) - 1):
        first = transitions[index]
        second = transitions[index + 1]
        items.append(
            make_pattern(
                analysis_id=sources.analysis_id,
                catalog_type="consecutive_roster_transitions",
                occurrence_key=f"{first.id}|{second.id}",
                start=first.video_time,
                end=second.video_time,
                evidence_basis="fused_deterministic",
                provenance=CatalogProvenance(
                    member_timeline_ids=[first.id, second.id]
                ),
                clock_lookup=clock_lookup,
                match_end=match_end,
                values={
                    "first_before": first.state_before,
                    "first_after": first.state_after,
                    "second_before": second.state_before,
                    "second_after": second.state_after,
                },
            )
        )
    return items


def _parse_counts(state: str | None) -> tuple[int, int] | None:
    if state is None or "v" not in state:
        return None
    left, right = state.split("v", 1)
    try:
        return int(left), int(right)
    except ValueError:
        return None


def _coverage_status(interval: ContinuityInterval) -> str | None:
    coverage = interval.coverage.get(interval.dimension)
    return None if coverage is None else coverage.status
