"""Special-gauge catalog items. Gauge state is not special activation."""

from __future__ import annotations

from collections.abc import Sequence

from splatoon3_ai_coach.analysis.catalog.adapters import CatalogSources
from splatoon3_ai_coach.analysis.catalog.bounds import (
    end_basis_from_reason,
    start_basis_from_certainty,
)
from splatoon3_ai_coach.analysis.catalog.clocks import ClockLookup
from splatoon3_ai_coach.analysis.catalog.emit import make_interval, make_transition
from splatoon3_ai_coach.analysis.catalog.models import CatalogItem, CatalogProvenance
from splatoon3_ai_coach.analysis.timeline.models import (
    ContinuityInterval,
    SignificantEvent,
)

_UNKNOWN_ENDS = {"unknown_state", "coverage_gap"}
_OBSERVATION_ENDS = {"end_of_stream", "quality_change"}


def build_special_items(
    sources: CatalogSources,
    *,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
    intervals: Sequence[ContinuityInterval],
    timeline_events: Sequence[SignificantEvent],
) -> list[CatalogItem]:
    """Emit ready-gauge facts. Never emit special activation."""
    items: list[CatalogItem] = []
    for event in timeline_events:
        if event.event_type == "special_gauge_reached_100":
            items.append(_reached_ready(sources, event, match_end, clock_lookup))
    ready = [
        interval
        for interval in intervals
        if interval.dimension == "special_gauge" and interval.state == "ready"
    ]
    for interval in ready:
        items.append(_ready_interval(sources, interval, match_end, clock_lookup))
        items.extend(_ready_termination(sources, interval, match_end, clock_lookup))
    return items


def _reached_ready(
    sources: CatalogSources,
    event: SignificantEvent,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> CatalogItem:
    return make_transition(
        analysis_id=sources.analysis_id,
        catalog_type="special_gauge_reached_ready",
        occurrence_key=event.id,
        video_time=event.video_time,
        state_before=event.state_before,
        state_after=event.state_after or "ready",
        evidence_basis=event.evidence_basis,
        provenance=CatalogProvenance(timeline_event_id=event.id),
        clock_lookup=clock_lookup,
        match_end=match_end,
        stored_clock=event.game_clock,
    )


def _ready_interval(
    sources: CatalogSources,
    interval: ContinuityInterval,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> CatalogItem:
    return make_interval(
        analysis_id=sources.analysis_id,
        catalog_type="special_ready_interval",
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
        state="ready",
        coverage_status=_coverage_status(interval),
        quality=interval.quality,
        end_time_observed=interval.end_time_observed,
        counts={"special_activations": None},
    )


def _ready_termination(
    sources: CatalogSources,
    interval: ContinuityInterval,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> list[CatalogItem]:
    catalog_type = _termination_type(interval, match_end)
    if catalog_type is None:
        return []
    return [
        make_interval(
            analysis_id=sources.analysis_id,
            catalog_type=catalog_type,
            occurrence_key=interval.id,
            start=interval.start_video_time,
            end=interval.end_video_time,
            evidence_basis=interval.evidence_basis,
            start_basis=start_basis_from_certainty(
                interval.start_boundary_certainty
            ),
            end_basis=end_basis_from_reason(interval.end_reason),
            start_certainty=interval.start_boundary_certainty,
            end_certainty=interval.end_boundary_certainty,
            provenance=CatalogProvenance(timeline_interval_id=interval.id),
            clock_lookup=clock_lookup,
            match_end=match_end,
            stored_start_clock=interval.start_clock,
            stored_end_clock=interval.end_clock,
            state="ready",
            coverage_status=_coverage_status(interval),
            end_time_observed=interval.end_time_observed,
            values={"end_reason": interval.end_reason},
        )
    ]


def _termination_type(
    interval: ContinuityInterval, match_end: float | None
) -> str | None:
    if (
        match_end is not None
        and interval.end_reason == "match_end"
        and interval.evidence_basis != "held"
        and not interval.coverage_gaps
    ):
        return "special_ready_through_match_end"
    if interval.end_reason in _UNKNOWN_ENDS:
        return "special_ready_then_unknown"
    if interval.end_reason in _OBSERVATION_ENDS or interval.evidence_basis == "held":
        return "special_ready_observation_ended"
    return None


def _coverage_status(interval: ContinuityInterval) -> str | None:
    coverage = interval.coverage.get(interval.dimension)
    return None if coverage is None else coverage.status
