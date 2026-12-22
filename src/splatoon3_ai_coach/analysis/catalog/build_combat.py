"""Combat catalog items from frozen ENGAGEMENT splat clusters."""

from __future__ import annotations

from collections.abc import Sequence

from splatoon3_ai_coach.analysis.catalog.adapters import CatalogSources
from splatoon3_ai_coach.analysis.catalog.bounds import (
    end_basis_from_reason,
    start_basis_from_certainty,
    starts_before_end,
)
from splatoon3_ai_coach.analysis.catalog.clocks import ClockLookup
from splatoon3_ai_coach.analysis.catalog.emit import make_interval
from splatoon3_ai_coach.analysis.catalog.models import CatalogItem, CatalogProvenance
from splatoon3_ai_coach.analysis.scenario_models import ScenarioType
from splatoon3_ai_coach.analysis.timeline.models import ContinuityInterval


def build_combat_items(
    sources: CatalogSources,
    *,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
    intervals: Sequence[ContinuityInterval],
) -> list[CatalogItem]:
    """Emit splat clusters and absence-gated no-splat intervals."""
    items: list[CatalogItem] = []
    items.extend(_splat_clusters(sources, match_end, clock_lookup))
    items.extend(_no_splat_intervals(sources, match_end, clock_lookup, intervals))
    return items


def _splat_clusters(
    sources: CatalogSources,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> list[CatalogItem]:
    items: list[CatalogItem] = []
    for scenario in sources.scenarios:
        if scenario.scenario_type is not ScenarioType.ENGAGEMENT:
            continue
        if not starts_before_end(scenario.start_time, match_end):
            continue
        end = scenario.end_time
        if match_end is not None and end >= match_end:
            end = scenario.start_time
        items.append(
            make_interval(
                analysis_id=sources.analysis_id,
                catalog_type="local_splat_cluster",
                occurrence_key=scenario.scenario_id,
                start=scenario.start_time,
                end=end,
                evidence_basis="fused_deterministic",
                start_basis="observed_event",
                end_basis="observed_event",
                start_certainty="exact",
                end_certainty="exact",
                provenance=CatalogProvenance(
                    scenario_id=scenario.scenario_id,
                    event_keys=list(scenario.event_ids),
                ),
                clock_lookup=clock_lookup,
                match_end=match_end,
                counts={"splats": len(scenario.event_ids)},
                values={"splat_count": scenario.context.get("splat_count")},
            )
        )
    return items


def _no_splat_intervals(
    sources: CatalogSources,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
    intervals: Sequence[ContinuityInterval],
) -> list[CatalogItem]:
    items: list[CatalogItem] = []
    for interval in intervals:
        if interval.dimension != "player_lifecycle":
            continue
        if interval.observations.splats != 0:
            continue
        if not _absence_ok(interval):
            continue
        items.append(
            make_interval(
                analysis_id=sources.analysis_id,
                catalog_type="no_splat_interval",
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
                state=interval.state,
                coverage_status=_splat_coverage(interval),
                end_time_observed=interval.end_time_observed,
                counts={"splats": 0},
            )
        )
    return items


def _absence_ok(interval: ContinuityInterval) -> bool:
    if interval.coverage_gaps:
        return False
    splat = interval.coverage.get("splat_detection")
    return splat is not None and splat.status == "continuous"


def _splat_coverage(interval: ContinuityInterval) -> str | None:
    splat = interval.coverage.get("splat_detection")
    return None if splat is None else splat.status
