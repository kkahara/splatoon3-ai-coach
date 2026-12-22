"""Integration tests for the persisted Game Flow analysis artifact."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from splatoon3_ai_coach.analysis.game_flow.build import serialize_game_flow
from splatoon3_ai_coach.analysis.game_flow.models import GameFlow
from splatoon3_ai_coach.analysis.pipeline import (
    GAME_FLOW_JSON_FILENAME,
    SCENARIOS_JSON_FILENAME,
    write_scenarios,
)
from splatoon3_ai_coach.coach.llm_client import LLMProvider
from splatoon3_ai_coach.config.models import (
    AppConfig,
    MapOverlayDetectorConfig,
    ScenarioBuilderConfig,
    SpecialGaugeDetectorConfig,
    VisionConfig,
)
from splatoon3_ai_coach.vision.models import (
    AnalysisIdentity,
    GameEvent,
    GameEventReason,
    GameEventType,
    GameStateSnapshot,
    SourceFrameReference,
    VisionManifest,
)


def _snapshot(timestamp: float, lifecycle: str = "alive") -> GameStateSnapshot:
    return GameStateSnapshot(
        timestamp=timestamp,
        match_phase="in_match",
        player_lifecycle=lifecycle,
        evidence_ids=[f"snapshot-{timestamp}-{lifecycle}"],
        source_frame=SourceFrameReference(
            frame_id=f"frame-{timestamp}-{lifecycle}", timestamp=timestamp
        ),
    )


def _event(
    event_type: GameEventType,
    timestamp: float,
    *,
    reason: GameEventReason | None = None,
) -> GameEvent:
    return GameEvent(
        start_time=timestamp,
        event_type=event_type,
        reason=reason,
        confidence=1.0,
        evidence_ids=[f"event-{event_type.value}-{timestamp}"],
        source_frames=[
            SourceFrameReference(
                frame_id=f"event-frame-{event_type.value}-{timestamp}",
                timestamp=timestamp,
            )
        ],
    )


def _manifest(
    *,
    snapshots: list[GameStateSnapshot] | None = None,
    events: list[GameEvent] | None = None,
) -> VisionManifest:
    return VisionManifest(
        analysis=AnalysisIdentity(
            analysis_id="analysis-integration-1",
            package_version="test",
            vision_config_sha256="config-hash",
            video_identity="video-identity",
            language="en",
        ),
        video_identity="video-identity",
        state_snapshots=snapshots
        if snapshots is not None
        else [
            _snapshot(5.0, "alive"),
            _snapshot(10.0, "dead"),
            _snapshot(15.0, "alive"),
        ],
        game_events=events
        if events is not None
        else [
            _event(
                GameEventType.DEATH,
                10.0,
                reason=GameEventReason.ALIVE_TO_DEAD,
            ),
            _event(GameEventType.RESPAWN, 15.0),
            _event(GameEventType.ACTIVE_AGAIN, 16.0),
            _event(
                GameEventType.MATCH_END,
                30.0,
                reason=GameEventReason.CLOCK_ZERO,
            ),
        ],
    )


def _config() -> AppConfig:
    return AppConfig.model_construct(
        scenarios=ScenarioBuilderConfig(),
        vision=VisionConfig.model_construct(
            map_overlay=MapOverlayDetectorConfig(),
            special_gauge=SpecialGaugeDetectorConfig(),
        ),
    )


def _write(tmp_path: Path, manifest: VisionManifest) -> Path:
    write_scenarios(manifest.game_events, _config(), tmp_path, manifest=manifest)
    return tmp_path / GAME_FLOW_JSON_FILENAME


def test_write_scenarios_persists_canonical_game_flow_for_manifest(
    tmp_path: Path,
) -> None:
    manifest = _manifest()
    path = _write(tmp_path, manifest)

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["analysis_id"] == manifest.analysis.analysis_id
    contexts = json.loads(
        (tmp_path / "scenario_contexts.json").read_text(encoding="utf-8")
    )
    death_end_reasons = {
        item["scenario_id"]: item["death_episode"]["end_reason"]
        for item in contexts
        if item.get("death_episode") is not None
        and item["death_episode"].get("end_reason") is not None
    }
    assert any(
        sequence["end_reason"] == death_end_reasons[sequence["scenario_id"]]
        for sequence in payload["sequences"]
        if sequence["scenario_id"] in death_end_reasons
    )
    assert path.read_text(encoding="utf-8") == serialize_game_flow(
        GameFlow.model_validate(payload)
    ) + "\n"


def test_reversed_manifest_snapshots_and_events_produce_identical_bytes(
    tmp_path: Path,
) -> None:
    manifest = _manifest()
    first = _write(tmp_path / "first", manifest)
    reversed_manifest = manifest.model_copy(
        update={
            "state_snapshots": list(reversed(manifest.state_snapshots)),
            "game_events": list(reversed(manifest.game_events)),
        }
    )
    second = _write(tmp_path / "second", reversed_manifest)

    assert first.read_bytes() == second.read_bytes()


def test_same_timestamp_lifecycle_conflict_stays_unknown_and_keeps_segments(
    tmp_path: Path,
) -> None:
    manifest = _manifest(
        snapshots=[_snapshot(10.0, "alive"), _snapshot(10.0, "dead")],
        events=[],
    )
    payload = json.loads(_write(tmp_path, manifest).read_text(encoding="utf-8"))

    assert any(
        item["anchor_time"] == 10.0 and item["facets"]["lifecycle"] == "unknown"
        for item in payload["situations"]
    )
    lifecycle_states = {
        item["state"]
        for item in payload["segments"]
        if item["track"] == "player_lifecycle"
    }
    assert lifecycle_states == {"alive", "dead"}


def test_missing_match_identity_leaves_intro_fields_null(tmp_path: Path) -> None:
    manifest = _manifest()
    payload = json.loads(_write(tmp_path, manifest).read_text(encoding="utf-8"))

    assert not (tmp_path / "match_identity.json").exists()
    assert payload["match"]["battle_mode_id"] is None
    assert payload["match"]["stage_id"] is None


def test_scenarios_json_remains_scenario_list_separate_from_game_flow(
    tmp_path: Path,
) -> None:
    manifest = _manifest()
    _write(tmp_path, manifest)

    scenarios = json.loads(
        (tmp_path / SCENARIOS_JSON_FILENAME).read_text(encoding="utf-8")
    )
    game_flow = json.loads(
        (tmp_path / GAME_FLOW_JSON_FILENAME).read_text(encoding="utf-8")
    )
    assert isinstance(scenarios, list)
    assert all("scenario_type" in item for item in scenarios)
    assert "analysis_id" in game_flow
    assert "match" in game_flow
    assert scenarios != game_flow




def test_missing_analysis_id_skips_game_flow_file(tmp_path: Path) -> None:
    write_scenarios([], _config(), tmp_path)

    assert not (tmp_path / GAME_FLOW_JSON_FILENAME).exists()

def test_match_identity_supplies_intro_fields(tmp_path: Path) -> None:
    manifest = _manifest()
    (tmp_path / "match_identity.json").write_text(
        json.dumps({"stage_id": "stage-test", "battle_mode_id": "rainmaker"}),
        encoding="utf-8",
    )
    payload = json.loads(_write(tmp_path, manifest).read_text(encoding="utf-8"))

    assert payload["match"]["stage_id"] == "stage-test"
    assert payload["match"]["battle_mode_id"] == "rainmaker"


def test_reloaded_manifest_supplies_analysis_id(tmp_path: Path) -> None:
    manifest = _manifest()
    (tmp_path / "vision_manifest.json").write_text(
        json.dumps(manifest.model_dump(mode="json")),
        encoding="utf-8",
    )

    write_scenarios(manifest.game_events, _config(), tmp_path)
    payload = json.loads(
        (tmp_path / GAME_FLOW_JSON_FILENAME).read_text(encoding="utf-8")
    )

    assert payload["analysis_id"] == manifest.analysis.analysis_id

def test_write_scenarios_does_not_call_llm_provider(tmp_path: Path) -> None:
    manifest = _manifest()
    config = _config()

    with patch.object(LLMProvider, "complete", autospec=True) as complete:
        write_scenarios(
            manifest.game_events, config, tmp_path, manifest=manifest
        )

    complete.assert_not_called()
