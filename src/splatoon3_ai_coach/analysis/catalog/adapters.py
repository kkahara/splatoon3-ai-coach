"""Read-only loaders for stored analysis artifacts.

Does not rebuild scenarios, Game Flow, or timeline producers. When
``timeline.json`` is absent, the existing timeline compiler may be called
to read stored artifacts; that compiler is not modified.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from splatoon3_ai_coach.analysis.catalog.clocks import ClockLookup
from splatoon3_ai_coach.analysis.game_flow.models import GameFlow
from splatoon3_ai_coach.analysis.scenario_context import ScenarioContext
from splatoon3_ai_coach.analysis.scenario_models import Scenario
from splatoon3_ai_coach.analysis.timeline.build import build_match_timeline_from_dir
from splatoon3_ai_coach.analysis.timeline.models import MatchTimeline, TimelineClock
from splatoon3_ai_coach.media.vision_manifest import load_vision_manifest
from splatoon3_ai_coach.vision.map_ink import MapObservation
from splatoon3_ai_coach.vision.models import GameEvent, GameStateSnapshot, VisionManifest

TIMELINE_FILENAME = "timeline.json"
COACH_MATCH_TIMELINE = Path("coach_match") / TIMELINE_FILENAME


class CatalogLoadError(ValueError):
    """Stored artifacts cannot produce catalog inputs."""


@dataclass(frozen=True)
class CatalogSources:
    """In-memory inputs for ``build_catalog``. Callers own the objects."""

    analysis_id: str
    events: tuple[GameEvent, ...]
    snapshots: tuple[GameStateSnapshot, ...]
    scenarios: tuple[Scenario, ...]
    scenario_contexts: tuple[ScenarioContext, ...]
    game_flow: GameFlow | None
    timeline: MatchTimeline
    map_observations: tuple[MapObservation, ...] = field(default_factory=tuple)
    battle_mode_id: str | None = None
    stage_id: str | None = None


def load_catalog_sources(
    analysis_dir: Path,
    *,
    clock_lookup: ClockLookup | None = None,
) -> CatalogSources:
    """Load stored artifacts from ``analysis_dir`` without rewriting them."""
    root = Path(analysis_dir)
    manifest = load_vision_manifest(root)
    analysis_id = manifest.analysis.analysis_id
    if not analysis_id or not analysis_id.strip():
        raise CatalogLoadError("vision_manifest.json is missing analysis_id")
    timeline = _load_or_compile_timeline(root, clock_lookup)
    game_flow = _load_game_flow(root)
    mode = timeline.battle_mode_id
    stage = timeline.stage_id
    if game_flow is not None:
        mode = mode or game_flow.match.battle_mode_id
        stage = stage or game_flow.match.stage_id
    return CatalogSources(
        analysis_id=analysis_id,
        events=tuple(manifest.game_events),
        snapshots=tuple(manifest.state_snapshots),
        scenarios=tuple(_load_scenarios(root)),
        scenario_contexts=tuple(_load_scenario_contexts(root)),
        game_flow=game_flow,
        timeline=timeline,
        map_observations=tuple(_load_map_observations(root)),
        battle_mode_id=mode,
        stage_id=stage,
    )


def _load_or_compile_timeline(
    root: Path,
    clock_lookup: ClockLookup | None,
) -> MatchTimeline:
    for candidate in (root / TIMELINE_FILENAME, root / COACH_MATCH_TIMELINE):
        if candidate.is_file():
            payload = json.loads(candidate.read_text(encoding="utf-8"))
            return MatchTimeline.model_validate(payload)
    return build_match_timeline_from_dir(
        root, clock_lookup=_timeline_lookup(clock_lookup)
    )


def _timeline_lookup(clock_lookup: ClockLookup | None):
    if clock_lookup is None:
        return None

    def lookup(video_time: float):
        clock = clock_lookup(video_time)
        if clock is None:
            return None
        return TimelineClock(
            seconds_remaining=clock.seconds_remaining,
            display=clock.display,
            observation_video_time=clock.observation_video_time,
            gap_seconds=clock.gap_seconds,
            source=clock.source,
        )

    return lookup


def _load_game_flow(root: Path) -> GameFlow | None:
    path = root / "game_flow.json"
    if not path.is_file():
        return None
    return GameFlow.model_validate(json.loads(path.read_text(encoding="utf-8")))


def _load_scenarios(root: Path) -> list[Scenario]:
    path = root / "scenarios.json"
    if not path.is_file():
        raise CatalogLoadError(f"scenarios.json not found: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise CatalogLoadError("scenarios.json must be a list")
    return [Scenario.model_validate(item) for item in payload]


def _load_scenario_contexts(root: Path) -> list[ScenarioContext]:
    path = root / "scenario_contexts.json"
    if not path.is_file():
        raise CatalogLoadError(f"scenario_contexts.json not found: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise CatalogLoadError("scenario_contexts.json must be a list")
    return [ScenarioContext.model_validate(item) for item in payload]


def _load_map_observations(root: Path) -> list[MapObservation]:
    path = root / "map_observations.json"
    if not path.is_file():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        return []
    out: list[MapObservation] = []
    for item in payload:
        if isinstance(item, dict):
            out.append(MapObservation.model_validate(item))
    out.sort(key=lambda obs: obs.video_time)
    return out


def sources_from_manifest(
    manifest: VisionManifest,
    *,
    timeline: MatchTimeline,
    scenarios: list[Scenario],
    scenario_contexts: list[ScenarioContext],
    game_flow: GameFlow | None = None,
    map_observations: list[MapObservation] | None = None,
) -> CatalogSources:
    """Build sources from already-loaded objects. Does not touch disk."""
    analysis_id = manifest.analysis.analysis_id
    if not analysis_id:
        raise CatalogLoadError("manifest is missing analysis_id")
    return CatalogSources(
        analysis_id=analysis_id,
        events=tuple(manifest.game_events),
        snapshots=tuple(manifest.state_snapshots),
        scenarios=tuple(scenarios),
        scenario_contexts=tuple(scenario_contexts),
        game_flow=game_flow,
        timeline=timeline,
        map_observations=tuple(map_observations or ()),
        battle_mode_id=timeline.battle_mode_id,
        stage_id=timeline.stage_id,
    )
