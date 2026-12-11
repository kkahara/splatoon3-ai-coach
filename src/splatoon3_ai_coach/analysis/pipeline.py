"""Orchestration for the cadence analyze command."""

import json
from pathlib import Path
from typing import Any

from loguru import logger

from splatoon3_ai_coach.analysis.game_flow.build import (
    GameFlowSources,
    build_game_flow,
    serialize_game_flow,
)
from splatoon3_ai_coach.analysis.map_coverage import MapOverlaySample
from splatoon3_ai_coach.analysis.match_bounds import before_match_end, match_end_time
from splatoon3_ai_coach.analysis.scenario_context import (
    ScenarioContext,
    build_scenario_contexts,
    serialize_scenario_contexts,
)
from splatoon3_ai_coach.analysis.scenario_evidence import (
    ScenarioEvidencePack,
    SpecialReading,
    special_reading_from_persisted,
)
from splatoon3_ai_coach.analysis.scenario_models import Scenario
from splatoon3_ai_coach.analysis.scenarios import (
    build_scenarios,
    format_scenario_timeline,
)
from splatoon3_ai_coach.config.models import AppConfig, VisionLanguage
from splatoon3_ai_coach.media.video_source import Observability, VideoSource
from splatoon3_ai_coach.media.vision_manifest import (
    load_vision_manifest,
    save_vision_manifest,
)
from splatoon3_ai_coach.vision.game_language import GameLanguageProbeOutcome
from splatoon3_ai_coach.vision.map_ink import MAP_OBSERVATIONS_FILENAME, MapObservation
from splatoon3_ai_coach.vision.models import (
    GameEvent,
    GameStateSnapshot,
    MapOverlayReading,
    MatchIntroReading,
    SpecialGaugeReading,
    VisionFrameResult,
    VisionManifest,
)
from splatoon3_ai_coach.vision.pipeline import refuse_vision_manifest, run_vision

SCENARIOS_JSON_FILENAME = "scenarios.json"
SCENARIOS_TXT_FILENAME = "scenarios.txt"
SCENARIO_CONTEXTS_JSON_FILENAME = "scenario_contexts.json"
GAME_FLOW_JSON_FILENAME = "game_flow.json"


def run_analysis(
    video: Path,
    config: AppConfig,
    output_dir: Path,
    *,
    debug_persist_cadence_frames: bool = False,
    video_source: VideoSource | None = None,
    game_language: GameLanguageProbeOutcome | None = None,
) -> VisionManifest:
    """Run cadence vision analysis, then derive scenarios from GameEvents.

    The game language is detected from the recording (see :func:`run_vision`);
    an undetermined language raises before any scenario is built.
    """
    manifest = run_vision(
        video,
        config,
        output_dir,
        debug_persist_cadence_frames=debug_persist_cadence_frames,
        video_source=video_source,
        game_language=game_language,
    )
    write_scenarios(
        manifest.game_events,
        config,
        output_dir,
        manifest=manifest,
    )
    return manifest


def refuse_analysis(analysis_dir: Path, config: AppConfig) -> VisionManifest:
    """Re-fuse an existing analysis from its stored readings, then rebuild scenarios.

    Rewrites the vision manifest's snapshots and events, scenarios, and
    scenario contexts in place, and regenerates ``game_flow.json``. Map ink
    and match identity files are reused. The analysis language recorded in
    the manifest overrides ``config``.
    """
    manifest = load_vision_manifest(analysis_dir)
    config = config.model_copy(deep=True)
    config.vision.language = VisionLanguage(manifest.analysis.language)
    refused = refuse_vision_manifest(manifest, config)
    save_vision_manifest(refused, analysis_dir)
    write_scenarios(refused.game_events, config, analysis_dir, manifest=refused)
    return refused


def write_scenarios(
    events: list[GameEvent],
    config: AppConfig,
    output_dir: Path,
    *,
    manifest: VisionManifest | None = None,
) -> list[Scenario]:
    """Persist scenarios.json and a debug timeline beside the vision manifest."""
    scenarios = build_scenarios(events, config.scenarios)
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / SCENARIOS_JSON_FILENAME
    json_path.write_text(
        json.dumps(
            [item.model_dump(mode="json") for item in scenarios],
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    text_path = output_dir / SCENARIOS_TXT_FILENAME
    text_path.write_text(
        format_scenario_timeline(events, scenarios),
        encoding="utf-8",
    )
    contexts = _write_scenario_contexts(
        events, scenarios, config, output_dir, manifest=manifest
    )
    _write_game_flow(scenarios, contexts, output_dir, manifest=manifest)
    logger.info(
        "Wrote {} scenarios to {} and {}",
        len(scenarios),
        json_path,
        text_path,
    )
    return scenarios


def _write_game_flow(
    scenarios: list[Scenario],
    contexts: list[ScenarioContext],
    analysis_dir: Path,
    *,
    manifest: VisionManifest | None = None,
) -> Path | None:
    """Persist Game Flow from stored analysis evidence; never synthesize inputs."""
    raw_manifest = (
        None
        if manifest is not None
        else _read_json_object(analysis_dir / "vision_manifest.json")
    )
    analysis_data = raw_manifest.get("analysis") if raw_manifest else None
    analysis_id = (
        manifest.analysis.analysis_id
        if manifest is not None
        else analysis_data.get("analysis_id")
        if isinstance(analysis_data, dict)
        else None
    )
    if not isinstance(analysis_id, str) or not analysis_id:
        logger.warning(
            "Skipping Game Flow write in {}: stored analysis_id is unavailable",
            analysis_dir,
        )
        return None

    if manifest is not None:
        snapshots = list(manifest.state_snapshots)
        stored_events = list(manifest.game_events)
        frames = list(manifest.frame_results)
    else:
        raw = raw_manifest or {}
        snapshots = [
            GameStateSnapshot.model_validate(item)
            for item in (raw.get("state_snapshots") or [])
            if isinstance(item, dict)
        ]
        stored_events = [
            GameEvent.model_validate(item)
            for item in (raw.get("game_events") or [])
            if isinstance(item, dict)
        ]
        frames = [
            VisionFrameResult.model_validate(item)
            for item in (raw.get("frame_results") or [])
            if isinstance(item, dict)
        ]

    identity = _read_json_object(analysis_dir / "match_identity.json")
    intro = (
        MatchIntroReading(
            stage_id=identity.get("stage_id"),
            battle_mode_id=identity.get("battle_mode_id"),
        )
        if identity is not None
        else None
    )
    death_end_reasons = {
        context.scenario_id: context.death_episode.end_reason
        for context in contexts
        if context.death_episode is not None
        and context.death_episode.end_reason is not None
    }
    flow = build_game_flow(
        GameFlowSources(
            analysis_id=analysis_id,
            snapshots=snapshots,
            events=stored_events,
            scenarios=scenarios,
            intro=intro,
            roster_points=None,
            special_readings=extract_special_readings(frames),
            progress_observations=(),
            death_end_reasons=death_end_reasons,
        )
    )
    path = analysis_dir / GAME_FLOW_JSON_FILENAME
    path.write_text(serialize_game_flow(flow) + "\n", encoding="utf-8")
    logger.info("Wrote Game Flow to {}", path)
    return path


def _write_scenario_contexts(
    events: list[GameEvent],
    scenarios: list[Scenario],
    config: AppConfig,
    output_dir: Path,
    *,
    manifest: VisionManifest | None = None,
) -> list[ScenarioContext]:
    """Persist scenario_contexts.json. Does not change scenarios.json."""
    evidence = load_scenario_evidence_pack(
        output_dir,
        manifest=manifest,
        map_overlay_min_confidence=config.vision.map_overlay.min_usable_confidence,
        special_ring_fill_threshold=config.vision.special_gauge.ready_fill_threshold,
    )
    observability = Observability.OBSERVABLE
    if manifest is not None and manifest.video is not None:
        observability = manifest.video.map_overlay_observability
    contexts = build_scenario_contexts(
        events,
        scenarios,
        config.scenarios,
        evidence=evidence,
        map_overlay_observability=observability,
    )
    path = output_dir / SCENARIO_CONTEXTS_JSON_FILENAME
    path.write_text(
        json.dumps(serialize_scenario_contexts(contexts), indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    logger.info("Wrote {} scenario contexts to {}", len(contexts), path)
    return contexts


def load_scenario_evidence_pack(
    analysis_dir: Path,
    *,
    manifest: VisionManifest | None = None,
    map_overlay_min_confidence: float = 0.5,
    special_ring_fill_threshold: float | None = None,
) -> ScenarioEvidencePack:
    """Load persisted secondary evidence for ScenarioContext enrichment.

    Every sample at or after ``MATCH_END`` is dropped (see ``match_bounds``).
    """
    map_obs = _load_map_observations(analysis_dir / MAP_OBSERVATIONS_FILENAME)
    snapshots: list[GameStateSnapshot] = []
    frames: list[VisionFrameResult] = []
    events: list[GameEvent] = []
    if manifest is not None:
        snapshots = list(manifest.state_snapshots)
        frames = list(manifest.frame_results)
        events = list(manifest.game_events)
    else:
        # Fallback: read vision_manifest.json beside scenarios when re-run.
        raw = _read_json_object(analysis_dir / "vision_manifest.json")
        if raw:
            snapshots = [
                GameStateSnapshot.model_validate(item)
                for item in (raw.get("state_snapshots") or [])
                if isinstance(item, dict)
            ]
            frames = [
                VisionFrameResult.model_validate(item)
                for item in (raw.get("frame_results") or [])
                if isinstance(item, dict)
            ]
            events = [
                GameEvent.model_validate(item)
                for item in (raw.get("game_events") or [])
                if isinstance(item, dict)
            ]
    match_end = match_end_time(events)
    map_obs = before_match_end(map_obs, lambda item: item.video_time, match_end)
    snapshots = before_match_end(snapshots, lambda item: item.timestamp, match_end)
    frames = before_match_end(frames, lambda item: item.timestamp, match_end)
    identity = _read_json_object(analysis_dir / "match_identity.json")
    return ScenarioEvidencePack(
        map_observations=map_obs,
        state_snapshots=snapshots,
        special_readings=extract_special_readings(frames),
        map_overlay_samples=extract_map_overlay_samples(
            frames, min_confidence=map_overlay_min_confidence
        ),
        cadence_times=sorted(float(frame.timestamp) for frame in frames),
        special_ring_fill_threshold=special_ring_fill_threshold,
        battle_mode_id=(identity.get("battle_mode_id") if identity else None),
    )


def extract_map_overlay_samples(
    frame_results: list[VisionFrameResult],
    *,
    min_confidence: float,
) -> list[MapOverlaySample]:
    """Raw map_overlay readings; ``usable`` = confidence ≥ the detector floor."""
    out: list[MapOverlaySample] = []
    for frame in frame_results:
        for det in frame.detections:
            if not isinstance(det.reading, MapOverlayReading):
                continue
            confidence = float(det.confidence)
            out.append(
                MapOverlaySample(
                    video_time=float(frame.timestamp),
                    present=bool(det.reading.present),
                    confidence=confidence,
                    usable=confidence >= min_confidence,
                )
            )
    out.sort(key=lambda item: item.video_time)
    return out


def extract_special_readings(
    frame_results: list[VisionFrameResult],
) -> list[SpecialReading]:
    """Pull persisted special_gauge readings from vision frame results."""
    out: list[SpecialReading] = []
    for frame in frame_results:
        ts = float(frame.timestamp)
        for det in frame.detections:
            reading = det.reading
            if not isinstance(reading, SpecialGaugeReading):
                continue
            out.append(
                special_reading_from_persisted(
                    reading,
                    video_time=ts,
                    observation_id=str(det.id),
                    confidence=float(det.confidence),
                )
            )
    out.sort(key=lambda r: r.video_time)
    return out


def _load_map_observations(path: Path) -> list[MapObservation]:
    """Load map_observations.json; missing file → []."""
    if not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(payload, list):
        return []
    out: list[MapObservation] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        try:
            out.append(MapObservation.model_validate(item))
        except Exception:
            continue
    return out


def _read_json_object(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None
