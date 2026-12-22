"""Player-lifecycle catalog items from timeline intervals and death episodes."""

from __future__ import annotations

from collections.abc import Sequence

from splatoon3_ai_coach.analysis.catalog.adapters import CatalogSources
from splatoon3_ai_coach.analysis.catalog.bounds import (
    end_basis_from_reason,
    interval_in_domain,
    start_basis_from_certainty,
    starts_before_end,
)
from splatoon3_ai_coach.analysis.catalog.clocks import ClockLookup
from splatoon3_ai_coach.analysis.catalog.emit import make_interval, make_pattern
from splatoon3_ai_coach.analysis.catalog.models import CatalogItem, CatalogProvenance
from splatoon3_ai_coach.analysis.scenario_context import DeathEpisodeContext
from splatoon3_ai_coach.analysis.scenario_models import ScenarioType
from splatoon3_ai_coach.analysis.scenarios import event_id
from splatoon3_ai_coach.analysis.timeline.models import (
    ContinuityInterval,
    SignificantEvent,
)
from splatoon3_ai_coach.vision.models import GameEvent, GameEventType

_START_EVENTS = {"match_started", "player_active_again"}
_END_EVENTS = {"player_eliminated", "match_ended"}
_AUTHORIZED_AFTER_ACTIVE = {
    "player_splat",
    "map_overlay_opened",
    "player_eliminated",
    "zone_control_changed",
}


def build_lifecycle_items(
    sources: CatalogSources,
    *,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
    intervals: Sequence[ContinuityInterval],
    timeline_events: Sequence[SignificantEvent],
) -> list[CatalogItem]:
    """Emit alive stretches, death-episode durations, and death patterns."""
    items: list[CatalogItem] = []
    items.extend(
        _alive_items(sources, match_end, clock_lookup, intervals, timeline_events)
    )
    items.extend(_death_episode_items(sources, match_end, clock_lookup))
    items.extend(_death_sequence_items(sources, match_end, clock_lookup))
    items.extend(_map_check_items(sources, match_end, clock_lookup, timeline_events))
    items.extend(_lifecycle_proportions(sources, match_end, clock_lookup, intervals))
    items.extend(
        _active_again_followups(sources, match_end, clock_lookup, timeline_events)
    )
    return items


def _alive_items(
    sources: CatalogSources,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
    intervals: Sequence[ContinuityInterval],
    timeline_events: Sequence[SignificantEvent],
) -> list[CatalogItem]:
    alive = [
        interval
        for interval in intervals
        if interval.dimension == "player_lifecycle" and interval.state == "alive"
    ]
    items = [
        _alive_stretch(
            sources,
            interval,
            match_end,
            clock_lookup,
            timeline_events,
            "alive_stretch",
        )
        for interval in alive
    ]
    if not alive:
        return items
    last = max(alive, key=lambda item: (item.end_video_time, item.id))
    items.append(
        _alive_stretch(
            sources,
            last,
            match_end,
            clock_lookup,
            timeline_events,
            "final_observed_alive_stretch",
        )
    )
    if match_end is not None and last.end_reason == "match_end":
        items.append(
            _alive_stretch(
                sources,
                last,
                match_end,
                clock_lookup,
                timeline_events,
                "alive_at_match_end",
            )
        )
    return items


def _alive_stretch(
    sources: CatalogSources,
    interval: ContinuityInterval,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
    timeline_events: Sequence[SignificantEvent],
    catalog_type: str,
) -> CatalogItem:
    start_event = _timeline_event_at(
        timeline_events, interval.start_video_time, _START_EVENTS
    )
    end_event = _timeline_event_at(
        timeline_events, interval.end_video_time, _END_EVENTS
    )
    start_basis = (
        "observed_event"
        if start_event is not None
        else start_basis_from_certainty(interval.start_boundary_certainty)
    )
    return make_interval(
        analysis_id=sources.analysis_id,
        catalog_type=catalog_type,
        occurrence_key=interval.id,
        start=interval.start_video_time,
        end=interval.end_video_time,
        evidence_basis=interval.evidence_basis,
        start_basis=start_basis,
        end_basis=end_basis_from_reason(interval.end_reason),
        start_certainty=interval.start_boundary_certainty,
        end_certainty=interval.end_boundary_certainty,
        provenance=CatalogProvenance(
            timeline_interval_id=interval.id,
            timeline_event_id=None if start_event is None else start_event.id,
            event_keys=_keys_for_timeline_events(
                sources.events, start_event, end_event
            ),
        ),
        clock_lookup=clock_lookup,
        match_end=match_end,
        stored_start_clock=interval.start_clock,
        stored_end_clock=interval.end_clock,
        state="alive",
        coverage_status=_coverage_status(interval),
        start_event_key=_game_event_key(sources.events, start_event),
        end_event_key=_game_event_key(sources.events, end_event),
        end_time_observed=interval.end_time_observed,
        counts=_gated_counts(interval),
        values=_alive_values(interval),
    )


def _alive_values(interval: ContinuityInterval) -> dict[str, bool]:
    if interval.start_video_time == interval.end_video_time:
        return {"point_observation": True}
    return {}


def _death_episode_items(
    sources: CatalogSources,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> list[CatalogItem]:
    contexts = {ctx.scenario_id: ctx for ctx in sources.scenario_contexts}
    items: list[CatalogItem] = []
    deaths = _typed_events(sources.events, GameEventType.DEATH, match_end)
    for scenario in sources.scenarios:
        if scenario.scenario_type is not ScenarioType.DEATH_EPISODE:
            continue
        ctx = contexts.get(scenario.scenario_id)
        if ctx is None or ctx.death_episode is None:
            continue
        episode = ctx.death_episode
        if episode.death_time is None or not starts_before_end(
            episode.death_time, match_end
        ):
            continue
        items.extend(
            _episode_durations(
                sources, scenario.scenario_id, episode, match_end, clock_lookup
            )
        )
        items.extend(
            _death_without_splat(
                sources,
                scenario.scenario_id,
                episode,
                deaths,
                match_end,
                clock_lookup,
            )
        )
    return items


def _episode_durations(
    sources: CatalogSources,
    scenario_id: str,
    episode: DeathEpisodeContext,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> list[CatalogItem]:
    items: list[CatalogItem] = []
    death_time = episode.death_time
    if death_time is None:
        return items
    items.extend(
        _recovery_spans(
            sources, scenario_id, episode, death_time, match_end, clock_lookup
        )
    )
    items.extend(
        _pre_death_spans(
            sources, scenario_id, episode, death_time, match_end, clock_lookup
        )
    )
    items.extend(
        _post_recovery_spans(
            sources, scenario_id, episode, death_time, match_end, clock_lookup
        )
    )
    return items


def _recovery_spans(
    sources: CatalogSources,
    scenario_id: str,
    episode: DeathEpisodeContext,
    death_time: float,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> list[CatalogItem]:
    items: list[CatalogItem] = []
    pairs = (
        ("death_to_respawn", episode.respawn_time),
        ("death_to_active_again", episode.active_again_time),
    )
    for catalog_type, end in pairs:
        if end is None or not interval_in_domain(death_time, end, match_end):
            continue
        items.append(
            _simple_span(
                sources,
                catalog_type,
                scenario_id,
                death_time,
                end,
                match_end,
                clock_lookup,
                scenario_id,
            )
        )
    return items


def _pre_death_spans(
    sources: CatalogSources,
    scenario_id: str,
    episode: DeathEpisodeContext,
    death_time: float,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> list[CatalogItem]:
    items: list[CatalogItem] = []
    if episode.time_since_previous_splat is not None:
        start = death_time - episode.time_since_previous_splat
        if start >= 0 and interval_in_domain(start, death_time, match_end):
            items.append(
                _simple_span(
                    sources,
                    "splat_to_death",
                    scenario_id,
                    start,
                    death_time,
                    match_end,
                    clock_lookup,
                    scenario_id,
                )
            )
    if episode.is_first_death and sources.timeline.domain_start is not None:
        items.append(
            _simple_span(
                sources,
                "match_start_to_first_death",
                scenario_id,
                sources.timeline.domain_start,
                death_time,
                match_end,
                clock_lookup,
                scenario_id,
            )
        )
    return items


def _post_recovery_spans(
    sources: CatalogSources,
    scenario_id: str,
    episode: DeathEpisodeContext,
    death_time: float,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> list[CatalogItem]:
    items: list[CatalogItem] = []
    next_death = _next_time(
        death_time,
        _typed_events(sources.events, GameEventType.DEATH, match_end),
    )
    spans = (
        ("respawn_to_next_death", episode.respawn_time),
        ("active_again_to_next_death", episode.active_again_time),
    )
    for catalog_type, start in spans:
        if start is None or next_death is None:
            continue
        items.append(
            _simple_span(
                sources,
                catalog_type,
                scenario_id,
                start,
                next_death,
                match_end,
                clock_lookup,
                scenario_id,
            )
        )
    return items


def _death_sequence_items(
    sources: CatalogSources,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> list[CatalogItem]:
    deaths = _typed_events(sources.events, GameEventType.DEATH, match_end)
    items: list[CatalogItem] = []
    for index, death in enumerate(deaths[:-1]):
        nxt = deaths[index + 1]
        items.append(
            _simple_span(
                sources,
                "death_to_next_death",
                event_id(death),
                death.start_time,
                nxt.start_time,
                match_end,
                clock_lookup,
                None,
                event_keys=[event_id(death), event_id(nxt)],
            )
        )
    items.extend(_consecutive_deaths(sources, deaths, match_end, clock_lookup, 2))
    items.extend(_consecutive_deaths(sources, deaths, match_end, clock_lookup, 3))
    items.extend(_consecutive_deaths_4plus(sources, deaths, match_end, clock_lookup))
    return items


def _consecutive_deaths(
    sources: CatalogSources,
    deaths: Sequence[GameEvent],
    match_end: float | None,
    clock_lookup: ClockLookup | None,
    width: int,
) -> list[CatalogItem]:
    catalog_type = f"consecutive_deaths_{width}"
    items: list[CatalogItem] = []
    for index in range(0, len(deaths) - width + 1):
        members = deaths[index : index + width]
        items.append(
            _death_pattern(
                sources, catalog_type, members, match_end, clock_lookup
            )
        )
    return items


def _consecutive_deaths_4plus(
    sources: CatalogSources,
    deaths: Sequence[GameEvent],
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> list[CatalogItem]:
    items: list[CatalogItem] = []
    for index in range(0, max(0, len(deaths) - 3)):
        members = deaths[index:]
        if len(members) < 4:
            continue
        items.append(
            _death_pattern(
                sources,
                "consecutive_deaths_4plus",
                members,
                match_end,
                clock_lookup,
            )
        )
    return items


def _death_pattern(
    sources: CatalogSources,
    catalog_type: str,
    members: Sequence[GameEvent],
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> CatalogItem:
    keys = [event_id(event) for event in members]
    return make_pattern(
        analysis_id=sources.analysis_id,
        catalog_type=catalog_type,
        occurrence_key="|".join(keys),
        start=members[0].start_time,
        end=members[-1].start_time,
        evidence_basis="fused_deterministic",
        provenance=CatalogProvenance(member_event_keys=keys, event_keys=keys),
        clock_lookup=clock_lookup,
        match_end=match_end,
        counts={"deaths": len(members)},
        values={"member_times": [event.start_time for event in members]},
    )


def _death_without_splat(
    sources: CatalogSources,
    scenario_id: str,
    episode: DeathEpisodeContext,
    deaths: Sequence[GameEvent],
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> list[CatalogItem]:
    if episode.death_time is None:
        return []
    previous = _previous_time(episode.death_time, deaths)
    start = previous if previous is not None else sources.timeline.domain_start
    if start is None:
        return []
    splats = [
        event
        for event in _typed_events(sources.events, GameEventType.SPLAT, match_end)
        if start <= event.start_time < episode.death_time
    ]
    if splats:
        return []
    if not _splat_coverage_continuous(sources, start, episode.death_time):
        return []
    return [
        make_pattern(
            analysis_id=sources.analysis_id,
            catalog_type="death_without_preceding_splat",
            occurrence_key=scenario_id,
            start=start,
            end=episode.death_time,
            evidence_basis="fused_deterministic",
            provenance=CatalogProvenance(scenario_id=scenario_id),
            clock_lookup=clock_lookup,
            match_end=match_end,
            counts={"splats": 0},
        )
    ]


def _map_check_items(
    sources: CatalogSources,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
    timeline_events: Sequence[SignificantEvent],
) -> list[CatalogItem]:
    overlays = [
        event
        for event in timeline_events
        if event.event_type == "map_overlay_opened"
    ]
    items = [
        _map_check_count(sources, overlays, match_end, clock_lookup)
    ]
    items.extend(_map_check_to_death(sources, match_end, clock_lookup))
    items.extend(
        _map_to_next(
            sources,
            overlays,
            timeline_events,
            match_end,
            clock_lookup,
            "player_splat",
            "map_check_to_splat_cluster",
        )
    )
    if sources.battle_mode_id == "splat_zones":
        items.extend(
            _map_to_next(
                sources,
                overlays,
                timeline_events,
                match_end,
                clock_lookup,
                "zone_control_changed",
                "map_check_to_zone_control_change",
            )
        )
    return items


def _map_check_count(
    sources: CatalogSources,
    overlays: Sequence[SignificantEvent],
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> CatalogItem:
    domain_start = sources.timeline.domain_start or 0.0
    domain_end = (
        match_end
        if match_end is not None
        else (sources.timeline.domain_end or domain_start)
    )
    if domain_end < domain_start:
        domain_end = domain_start
    minutes = (domain_end - domain_start) / 60.0
    rate = (len(overlays) / minutes) if minutes > 0 else None
    return make_pattern(
        analysis_id=sources.analysis_id,
        catalog_type="map_check_count",
        occurrence_key=sources.analysis_id,
        start=domain_start,
        end=domain_end,
        evidence_basis="directly_observed",
        provenance=CatalogProvenance(
            member_timeline_ids=[event.id for event in overlays]
        ),
        clock_lookup=clock_lookup,
        match_end=match_end,
        counts={"map_checks": len(overlays)},
        values={"map_checks_per_minute": rate},
    )


def _map_check_to_death(
    sources: CatalogSources,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
) -> list[CatalogItem]:
    items: list[CatalogItem] = []
    contexts = {ctx.scenario_id: ctx for ctx in sources.scenario_contexts}
    for scenario in sources.scenarios:
        if scenario.scenario_type is not ScenarioType.DEATH_EPISODE:
            continue
        ctx = contexts.get(scenario.scenario_id)
        if ctx is None or ctx.map is None or ctx.death_episode is None:
            continue
        gap = ctx.map.seconds_since_map_check_before_death
        death_time = ctx.death_episode.death_time
        if gap is None or death_time is None:
            continue
        items.append(
            _simple_span(
                sources,
                "map_check_to_death",
                scenario.scenario_id,
                death_time - gap,
                death_time,
                match_end,
                clock_lookup,
                scenario.scenario_id,
            )
        )
    return items


def _map_to_next(
    sources: CatalogSources,
    overlays: Sequence[SignificantEvent],
    timeline_events: Sequence[SignificantEvent],
    match_end: float | None,
    clock_lookup: ClockLookup | None,
    next_type: str,
    catalog_type: str,
) -> list[CatalogItem]:
    later = [event for event in timeline_events if event.event_type == next_type]
    items: list[CatalogItem] = []
    for overlay in overlays:
        nxt = next(
            (event for event in later if event.video_time > overlay.video_time),
            None,
        )
        if nxt is None:
            continue
        items.append(
            _simple_span(
                sources,
                catalog_type,
                overlay.id,
                overlay.video_time,
                nxt.video_time,
                match_end,
                clock_lookup,
                None,
                timeline_ids=[overlay.id, nxt.id],
            )
        )
    return items


def _lifecycle_proportions(
    sources: CatalogSources,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
    intervals: Sequence[ContinuityInterval],
) -> list[CatalogItem]:
    totals: dict[str, float] = {}
    unknown = 0.0
    for interval in intervals:
        if interval.dimension != "player_lifecycle":
            continue
        if interval.state == "unknown":
            unknown += interval.duration
        else:
            totals[interval.state] = totals.get(interval.state, 0.0) + interval.duration
    domain_start = sources.timeline.domain_start or 0.0
    domain_end = match_end if match_end is not None else (
        sources.timeline.domain_end or domain_start
    )
    return [
        make_pattern(
            analysis_id=sources.analysis_id,
            catalog_type="lifecycle_time_proportions",
            occurrence_key=sources.analysis_id,
            start=domain_start,
            end=max(domain_end, domain_start),
            evidence_basis="fused_deterministic",
            provenance=CatalogProvenance(
                member_timeline_ids=[
                    interval.id
                    for interval in intervals
                    if interval.dimension == "player_lifecycle"
                ]
            ),
            clock_lookup=clock_lookup,
            match_end=match_end,
            values={"seconds_by_state": totals, "unknown_seconds": unknown},
        )
    ]


def _active_again_followups(
    sources: CatalogSources,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
    timeline_events: Sequence[SignificantEvent],
) -> list[CatalogItem]:
    items: list[CatalogItem] = []
    actives = [
        event
        for event in timeline_events
        if event.event_type == "player_active_again"
    ]
    for active in actives:
        nxt = next(
            (
                event
                for event in timeline_events
                if event.video_time > active.video_time
                and event.event_type in _AUTHORIZED_AFTER_ACTIVE
            ),
            None,
        )
        if nxt is None:
            continue
        items.append(
            _simple_span(
                sources,
                "active_again_to_next_authorized_event",
                active.id,
                active.video_time,
                nxt.video_time,
                match_end,
                clock_lookup,
                None,
                timeline_ids=[active.id, nxt.id],
            )
        )
    return items


def _simple_span(
    sources: CatalogSources,
    catalog_type: str,
    occurrence_key: str,
    start: float,
    end: float,
    match_end: float | None,
    clock_lookup: ClockLookup | None,
    scenario_id: str | None,
    event_keys: list[str] | None = None,
    timeline_ids: list[str] | None = None,
) -> CatalogItem:
    return make_interval(
        analysis_id=sources.analysis_id,
        catalog_type=catalog_type,
        occurrence_key=occurrence_key,
        start=start,
        end=end,
        evidence_basis="fused_deterministic",
        start_basis="observed_event",
        end_basis="observed_event",
        start_certainty="exact",
        end_certainty="exact",
        provenance=CatalogProvenance(
            scenario_id=scenario_id,
            event_keys=event_keys or [],
            member_timeline_ids=timeline_ids or [],
        ),
        clock_lookup=clock_lookup,
        match_end=match_end,
    )


def _typed_events(
    events: Sequence[GameEvent],
    event_type: GameEventType,
    match_end: float | None,
) -> list[GameEvent]:
    selected = [
        event
        for event in events
        if event.event_type is event_type
        and starts_before_end(event.start_time, match_end)
    ]
    selected.sort(key=lambda event: (event.start_time, event_id(event)))
    return selected


def _next_time(after: float, events: Sequence[GameEvent]) -> float | None:
    for event in events:
        if event.start_time > after:
            return event.start_time
    return None


def _previous_time(before: float, events: Sequence[GameEvent]) -> float | None:
    prior = [event.start_time for event in events if event.start_time < before]
    return prior[-1] if prior else None


def _timeline_event_at(
    events: Sequence[SignificantEvent],
    video_time: float,
    types: set[str],
) -> SignificantEvent | None:
    for event in events:
        if event.event_type in types and abs(event.video_time - video_time) <= 1e-6:
            return event
    return None


def _game_event_key(
    events: Sequence[GameEvent], timeline_event: SignificantEvent | None
) -> str | None:
    if timeline_event is None:
        return None
    mapping = {
        "player_eliminated": GameEventType.DEATH,
        "player_active_again": GameEventType.ACTIVE_AGAIN,
        "match_ended": GameEventType.MATCH_END,
    }
    wanted = mapping.get(timeline_event.event_type)
    if wanted is None:
        return None
    for event in events:
        if (
            event.event_type is wanted
            and abs(event.start_time - timeline_event.video_time) <= 1e-6
        ):
            return event_id(event)
    return None


def _keys_for_timeline_events(
    events: Sequence[GameEvent],
    start_event: SignificantEvent | None,
    end_event: SignificantEvent | None,
) -> list[str]:
    keys = [
        key
        for key in (
            _game_event_key(events, start_event),
            _game_event_key(events, end_event),
        )
        if key is not None
    ]
    return keys


def _coverage_status(interval: ContinuityInterval) -> str | None:
    coverage = interval.coverage.get(interval.dimension)
    if coverage is None:
        return None
    return coverage.status


def _gated_counts(interval: ContinuityInterval) -> dict[str, int | None]:
    observations = interval.observations
    return {
        "deaths": observations.deaths,
        "splats": observations.splats,
    }


def _splat_coverage_continuous(
    sources: CatalogSources, start: float, end: float
) -> bool:
    covering = [
        interval
        for interval in sources.timeline.intervals
        if interval.start_video_time <= start and interval.end_video_time >= end
    ]
    for interval in covering:
        splat = interval.coverage.get("splat_detection")
        if (
            splat is not None
            and splat.status == "continuous"
            and not interval.coverage_gaps
        ):
            return True
    return False
