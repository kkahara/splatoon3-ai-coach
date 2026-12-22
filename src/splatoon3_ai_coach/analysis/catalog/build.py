"""Pure deterministic catalog builder.

Filesystem loading and clock construction sit outside this module.
"""

from __future__ import annotations

from collections.abc import Sequence

from splatoon3_ai_coach.analysis.catalog.adapters import CatalogSources
from splatoon3_ai_coach.analysis.catalog.bounds import (
    catalog_match_end,
    interval_in_domain,
    starts_before_end,
    timeline_events_before_end,
    timeline_intervals_before_end,
)
from splatoon3_ai_coach.analysis.catalog.build_combat import build_combat_items
from splatoon3_ai_coach.analysis.catalog.build_lifecycle import build_lifecycle_items
from splatoon3_ai_coach.analysis.catalog.build_map import build_map_items
from splatoon3_ai_coach.analysis.catalog.build_roster import build_roster_items
from splatoon3_ai_coach.analysis.catalog.build_special import build_special_items
from splatoon3_ai_coach.analysis.catalog.build_zone import build_zone_items
from splatoon3_ai_coach.analysis.catalog.clocks import ClockLookup
from splatoon3_ai_coach.analysis.catalog.models import CatalogItem, MatchCatalog
from splatoon3_ai_coach.analysis.catalog.vocabulary import (
    UNRESOLVED_CATALOG_TYPES,
    V0_CATALOG_TYPES,
)
from splatoon3_ai_coach.analysis.game_flow.models import GameFlow
from splatoon3_ai_coach.analysis.scenario_context import ScenarioContext
from splatoon3_ai_coach.analysis.scenario_models import Scenario
from splatoon3_ai_coach.analysis.timeline.models import MatchTimeline
from splatoon3_ai_coach.vision.map_ink import MapObservation
from splatoon3_ai_coach.vision.models import GameEvent, GameStateSnapshot


def build_catalog(
    events: Sequence[GameEvent],
    scenarios: Sequence[Scenario],
    game_flow: GameFlow | None,
    timeline: MatchTimeline,
    clock_lookup: ClockLookup | None = None,
    *,
    scenario_contexts: Sequence[ScenarioContext] = (),
    snapshots: Sequence[GameStateSnapshot] = (),
    map_observations: Sequence[MapObservation] = (),
    analysis_id: str | None = None,
    battle_mode_id: str | None = None,
    stage_id: str | None = None,
) -> MatchCatalog:
    """Build one catalog from in-memory evidence. Same inputs, same items."""
    sources = CatalogSources(
        analysis_id=analysis_id or timeline.analysis_id,
        events=tuple(events),
        snapshots=tuple(snapshots),
        scenarios=tuple(scenarios),
        scenario_contexts=tuple(scenario_contexts),
        game_flow=game_flow,
        timeline=timeline,
        map_observations=tuple(map_observations),
        battle_mode_id=battle_mode_id or timeline.battle_mode_id,
        stage_id=stage_id or timeline.stage_id,
    )
    return build_catalog_from_sources(sources, clock_lookup=clock_lookup)


def build_catalog_from_sources(
    sources: CatalogSources,
    *,
    clock_lookup: ClockLookup | None = None,
) -> MatchCatalog:
    """Build a catalog from adapter-loaded sources."""
    match_end = catalog_match_end(sources.events)
    items = _collect_items(sources, match_end, clock_lookup)
    kept = _keep_in_domain(items, match_end)
    kept.sort(key=_item_sort_key)
    return MatchCatalog(
        analysis_id=sources.analysis_id,
        battle_mode_id=sources.battle_mode_id,
        stage_id=sources.stage_id,
        domain_end=match_end if match_end is not None else sources.timeline.domain_end,
        items=kept,
    )


def _collect_items(
    sources: CatalogSources,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> list[CatalogItem]:
    intervals = timeline_intervals_before_end(sources.timeline.intervals, match_end)
    timeline_events = timeline_events_before_end(sources.timeline.events, match_end)
    common = {
        "match_end": match_end,
        "clock_lookup": clock_lookup,
        "intervals": intervals,
        "timeline_events": timeline_events,
    }
    items: list[CatalogItem] = []
    items.extend(build_lifecycle_items(sources, **common))
    items.extend(build_roster_items(sources, **common))
    items.extend(build_zone_items(sources, **common))
    items.extend(build_special_items(sources, **common))
    items.extend(
        build_combat_items(
            sources,
            match_end=match_end,
            clock_lookup=clock_lookup,
            intervals=intervals,
        )
    )
    items.extend(
        build_map_items(sources, match_end=match_end, clock_lookup=clock_lookup)
    )
    return items


def _keep_in_domain(
    items: Sequence[CatalogItem], match_end: float | None
) -> list[CatalogItem]:
    kept: list[CatalogItem] = []
    for item in items:
        if item.catalog_type not in V0_CATALOG_TYPES:
            continue
        if item.catalog_type in UNRESOLVED_CATALOG_TYPES:
            continue
        if item.kind == "transition":
            if item.video_time is None or not starts_before_end(
                item.video_time, match_end
            ):
                continue
        else:
            start = item.start_video_time
            end = item.end_video_time
            if start is None or end is None:
                continue
            if not interval_in_domain(start, end, match_end):
                continue
        kept.append(item)
    return kept


def _item_sort_key(item: CatalogItem) -> tuple[float, str, str]:
    time = item.video_time
    if time is None:
        time = item.start_video_time or 0.0
    return (time, item.catalog_type, item.catalog_id)
