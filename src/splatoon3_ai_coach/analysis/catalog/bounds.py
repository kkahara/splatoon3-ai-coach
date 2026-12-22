"""MATCH_END clipping and timeline boundary mapping."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from splatoon3_ai_coach.analysis.catalog.models import (
    BoundaryBasis,
    BoundaryCertainty,
)
from splatoon3_ai_coach.analysis.match_bounds import before_match_end, match_end_time
from splatoon3_ai_coach.analysis.timeline.models import (
    ContinuityInterval,
    SignificantEvent,
)
from splatoon3_ai_coach.vision.models import GameEvent

_END_REASON_BASIS: dict[str, BoundaryBasis] = {
    "state_change": "state_transition",
    "quality_change": "fused_state",
    "unknown_state": "unknown",
    "coverage_gap": "coverage_gap",
    "match_end": "match_end_clip",
    "event_closed": "observed_event",
    "end_of_stream": "observation_end",
}


def catalog_match_end(events: Iterable[GameEvent]) -> float | None:
    """First MATCH_END start time, or ``None``."""
    return match_end_time(events)


def starts_before_end(video_time: float, match_end: float | None) -> bool:
    """True when ``video_time`` is inside the coaching domain."""
    return match_end is None or video_time < match_end


def interval_in_domain(
    start: float, end: float, match_end: float | None
) -> bool:
    """True when an interval may be emitted. End may equal MATCH_END."""
    if start > end:
        return False
    if match_end is None:
        return True
    return start < match_end and end <= match_end


def events_before_end(
    events: Sequence[GameEvent], match_end: float | None
) -> list[GameEvent]:
    """GameEvents strictly before MATCH_END."""
    return before_match_end(events, lambda event: event.start_time, match_end)


def timeline_events_before_end(
    events: Sequence[SignificantEvent], match_end: float | None
) -> list[SignificantEvent]:
    """Timeline events strictly before MATCH_END."""
    return before_match_end(events, lambda event: event.video_time, match_end)


def timeline_intervals_before_end(
    intervals: Sequence[ContinuityInterval], match_end: float | None
) -> list[ContinuityInterval]:
    """Timeline intervals that start strictly before MATCH_END."""
    return before_match_end(
        intervals, lambda interval: interval.start_video_time, match_end
    )


def end_basis_from_reason(end_reason: str) -> BoundaryBasis:
    """Map a timeline interval end_reason onto a catalog edge basis."""
    return _END_REASON_BASIS.get(end_reason, "unknown")


def start_basis_from_certainty(certainty: BoundaryCertainty) -> BoundaryBasis:
    """Infer a start-edge basis from copied certainty when no event is attached."""
    if certainty == "exact":
        return "state_transition"
    if certainty == "bounded":
        return "fused_state"
    return "unknown"
