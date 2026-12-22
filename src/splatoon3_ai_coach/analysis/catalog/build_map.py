"""Sparse map-ink catalog items. No interpolation between openings."""

from __future__ import annotations

from splatoon3_ai_coach.analysis.catalog.adapters import CatalogSources
from splatoon3_ai_coach.analysis.catalog.bounds import starts_before_end
from splatoon3_ai_coach.analysis.catalog.clocks import ClockLookup
from splatoon3_ai_coach.analysis.catalog.emit import make_interval, make_transition
from splatoon3_ai_coach.analysis.catalog.models import CatalogItem, CatalogProvenance
from splatoon3_ai_coach.vision.map_ink import MapObservation


def build_map_items(
    sources: CatalogSources,
    *,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> list[CatalogItem]:
    """Emit sparse whole-polygon ink samples and consecutive deltas."""
    samples = [
        obs
        for obs in sources.map_observations
        if starts_before_end(obs.video_time, match_end)
    ]
    items = [
        _ink_sample(sources, obs, match_end, clock_lookup) for obs in samples
    ]
    for index in range(0, len(samples) - 1):
        items.append(
            _ink_delta(
                sources, samples[index], samples[index + 1], match_end, clock_lookup
            )
        )
    return items


def _ink_sample(
    sources: CatalogSources,
    obs: MapObservation,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> CatalogItem:
    ally, opponent = _polygon_fractions(obs)
    return make_transition(
        analysis_id=sources.analysis_id,
        catalog_type="map_ink_sample",
        occurrence_key=f"{obs.video_time:.3f}",
        video_time=obs.video_time,
        state_before=None,
        state_after=None,
        evidence_basis="directly_observed",
        provenance=CatalogProvenance(),
        clock_lookup=clock_lookup,
        match_end=match_end,
        values={
            "ally_polygon_fraction": ally,
            "opponent_polygon_fraction": opponent,
            "visible_ink_fraction": obs.visible_ink_fraction,
            "ally_share_of_detected_ink": obs.ally_share_of_detected_ink,
            "opponent_share_of_detected_ink": obs.opponent_share_of_detected_ink,
        },
    )


def _ink_delta(
    sources: CatalogSources,
    first: MapObservation,
    second: MapObservation,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> CatalogItem:
    ally_a, opp_a = _polygon_fractions(first)
    ally_b, opp_b = _polygon_fractions(second)
    return make_interval(
        analysis_id=sources.analysis_id,
        catalog_type="map_ink_sample_delta",
        occurrence_key=f"{first.video_time:.3f}|{second.video_time:.3f}",
        start=first.video_time,
        end=second.video_time,
        evidence_basis="directly_observed",
        start_basis="observed_event",
        end_basis="observed_event",
        start_certainty="bounded",
        end_certainty="bounded",
        provenance=CatalogProvenance(),
        clock_lookup=clock_lookup,
        match_end=match_end,
        values={
            "ally_polygon_fraction_delta": _delta(ally_a, ally_b),
            "opponent_polygon_fraction_delta": _delta(opp_a, opp_b),
            "visible_ink_fraction_delta": _delta(
                first.visible_ink_fraction, second.visible_ink_fraction
            ),
        },
    )


def _polygon_fractions(
    obs: MapObservation,
) -> tuple[float | None, float | None]:
    total = obs.total_sample_pixels
    if total <= 0:
        return None, None
    return obs.ally_ink_pixels / total, obs.opponent_ink_pixels / total


def _delta(before: float | None, after: float | None) -> float | None:
    if before is None or after is None:
        return None
    return after - before
