"""Catalog item constructors."""

from __future__ import annotations

from typing import Any

from splatoon3_ai_coach.analysis.catalog.clocks import ClockLookup, resolve_clock
from splatoon3_ai_coach.analysis.catalog.identity import make_catalog_id
from splatoon3_ai_coach.analysis.catalog.models import (
    BoundaryBasis,
    BoundaryCertainty,
    CatalogClock,
    CatalogItem,
    CatalogProvenance,
    EvidenceBasis,
)
from splatoon3_ai_coach.analysis.timeline.models import TimelineClock


def make_interval(
    *,
    analysis_id: str,
    catalog_type: str,
    occurrence_key: str,
    start: float,
    end: float,
    evidence_basis: EvidenceBasis,
    start_basis: BoundaryBasis,
    end_basis: BoundaryBasis,
    start_certainty: BoundaryCertainty,
    end_certainty: BoundaryCertainty,
    provenance: CatalogProvenance,
    clock_lookup: ClockLookup | None,
    match_end: float | None,
    stored_start_clock: TimelineClock | None = None,
    stored_end_clock: TimelineClock | None = None,
    state: str | None = None,
    coverage_status: str | None = None,
    quality: str | None = None,
    start_event_key: str | None = None,
    end_event_key: str | None = None,
    end_time_observed: bool | None = None,
    counts: dict[str, int | None] | None = None,
    values: dict[str, Any] | None = None,
) -> CatalogItem:
    """Build one closed interval occurrence."""
    return CatalogItem(
        catalog_id=make_catalog_id(analysis_id, catalog_type, occurrence_key),
        catalog_type=catalog_type,
        kind="interval",
        start_video_time=start,
        end_video_time=end,
        duration=end - start,
        start_clock=_edge_clock(start, clock_lookup, stored_start_clock, match_end),
        end_clock=_edge_clock(end, clock_lookup, stored_end_clock, match_end),
        start_boundary_basis=start_basis,
        end_boundary_basis=end_basis,
        start_boundary_certainty=start_certainty,
        end_boundary_certainty=end_certainty,
        start_event_key=start_event_key,
        end_event_key=end_event_key,
        end_time_observed=end_time_observed,
        state=state,
        evidence_basis=evidence_basis,
        coverage_status=coverage_status,
        quality=quality,
        counts=counts or {},
        values=values or {},
        provenance=provenance,
    )


def _edge_clock(
    video_time: float,
    clock_lookup: ClockLookup | None,
    stored: TimelineClock | None,
    match_end: float | None,
) -> CatalogClock | None:
    return resolve_clock(
        video_time,
        clock_lookup=clock_lookup,
        stored=stored,
        match_end=match_end,
    )


def make_transition(
    *,
    analysis_id: str,
    catalog_type: str,
    occurrence_key: str,
    video_time: float,
    state_before: str | None,
    state_after: str | None,
    evidence_basis: EvidenceBasis,
    provenance: CatalogProvenance,
    clock_lookup: ClockLookup | None,
    match_end: float | None,
    stored_clock: TimelineClock | None = None,
    values: dict[str, Any] | None = None,
) -> CatalogItem:
    """Build one transition occurrence."""
    return CatalogItem(
        catalog_id=make_catalog_id(analysis_id, catalog_type, occurrence_key),
        catalog_type=catalog_type,
        kind="transition",
        video_time=video_time,
        clock=resolve_clock(
            video_time,
            clock_lookup=clock_lookup,
            stored=stored_clock,
            match_end=match_end,
        ),
        state_before=state_before,
        state_after=state_after,
        evidence_basis=evidence_basis,
        values=values or {},
        provenance=provenance,
    )


def make_pattern(
    *,
    analysis_id: str,
    catalog_type: str,
    occurrence_key: str,
    start: float,
    end: float,
    evidence_basis: EvidenceBasis,
    provenance: CatalogProvenance,
    clock_lookup: ClockLookup | None,
    match_end: float | None,
    counts: dict[str, int | None] | None = None,
    values: dict[str, Any] | None = None,
) -> CatalogItem:
    """Build one event-pattern occurrence. Members stay in provenance."""
    return CatalogItem(
        catalog_id=make_catalog_id(analysis_id, catalog_type, occurrence_key),
        catalog_type=catalog_type,
        kind="event_pattern",
        start_video_time=start,
        end_video_time=end,
        duration=end - start,
        start_clock=resolve_clock(
            start, clock_lookup=clock_lookup, match_end=match_end
        ),
        end_clock=resolve_clock(end, clock_lookup=clock_lookup, match_end=match_end),
        evidence_basis=evidence_basis,
        counts=counts or {},
        values=values or {},
        provenance=provenance,
    )
