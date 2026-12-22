"""Clock annotation helpers. Video time stays canonical."""

from __future__ import annotations

from collections.abc import Callable

from splatoon3_ai_coach.analysis.catalog.models import CatalogClock
from splatoon3_ai_coach.analysis.timeline.models import TimelineClock

ClockLookup = Callable[[float], CatalogClock | None]


def catalog_clock_from_timeline(clock: TimelineClock | None) -> CatalogClock | None:
    """Copy a stored timeline clock. Does not invent a sample."""
    if clock is None:
        return None
    return CatalogClock(
        seconds_remaining=clock.seconds_remaining,
        display=clock.display,
        observation_video_time=clock.observation_video_time,
        gap_seconds=clock.gap_seconds,
        source=clock.source,
    )


def resolve_clock(
    video_time: float,
    *,
    clock_lookup: ClockLookup | None,
    stored: TimelineClock | None = None,
    match_end: float | None = None,
) -> CatalogClock | None:
    """Return an observed clock, or ``None``. Never synthesizes remaining time."""
    if match_end is not None and video_time >= match_end:
        return None
    if clock_lookup is not None:
        found = clock_lookup(video_time)
        if found is None:
            return None
        if match_end is not None and found.observation_video_time >= match_end:
            return None
        return found
    stored_clock = catalog_clock_from_timeline(stored)
    if stored_clock is None:
        return None
    if match_end is not None and stored_clock.observation_video_time >= match_end:
        return None
    return stored_clock
