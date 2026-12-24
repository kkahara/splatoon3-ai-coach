"""M4E shadow command tests. The provider is always a stub."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from splatoon3_ai_coach.analysis.game_flow.models import (
    AvailabilityRow,
    FacetVector,
    GameFlow,
    GameFlowProvenance,
    GameFlowSegment,
    GameFlowSequence,
    GameFlowSituation,
    IntervalEdge,
    MatchDomain,
)
from splatoon3_ai_coach.analysis.pipeline import write_scenarios
from splatoon3_ai_coach.cli.app import app
from splatoon3_ai_coach.coach.artifacts import UPSTREAM_COACH_EVIDENCE_FILES
from splatoon3_ai_coach.coach.llm_client import LLMProvider
from splatoon3_ai_coach.coach.match_context import MatchCoachingContext
from splatoon3_ai_coach.coach.match_context_build import (
    build_match_coaching_context,
    serialize_match_coaching_context,
)
from splatoon3_ai_coach.coach.match_payload import (
    decode_id_pool_payload,
    serialize_coach_payload,
)
from splatoon3_ai_coach.coach.match_shadow import run_coach_match
from splatoon3_ai_coach.config import default_config_path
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

runner = CliRunner()
PREVIOUS_REPORT = b"previous-valid-report-v1\n"
UPSTREAM_NAMES = ("game_flow.json", "scenarios.json", "scenario_contexts.json")


class _Stub(LLMProvider):
    """In-process provider. It does not open a network connection."""

    def __init__(
        self, *, result: str = "one assessment", error: Exception | None = None
    ) -> None:
        self.calls: list[tuple[str, str]] = []
        self.result = result
        self._error = error
        self.model = "stub-model"

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        self.calls.append((system_prompt, user_prompt))
        if self._error is not None:
            raise self._error
        return self.result


def _flow() -> GameFlow:
    provenance = GameFlowProvenance
    return GameFlow(
        analysis_id="m4e-test",
        match=MatchDomain(
            domain_start=1.0,
            domain_end=100.0,
            domain_end_reason="clock_zero",
            battle_mode_id="rainmaker",
            stage_id="stage-a",
        ),
        availability=[AvailabilityRow(kind="score", coaching_allowed=None)],
        segments=[
            GameFlowSegment(
                track="player_lifecycle",
                state="alive",
                start=IntervalEdge(earliest=4.0, latest=4.0),
                end=IntervalEdge(earliest=8.0, latest=8.0),
                provenance=provenance(snapshot_times=[4.0], evidence_ids=["life-4"]),
            )
        ],
        sequences=[
            GameFlowSequence(
                kind="death_recovery",
                anchor_time=10.0,
                scenario_id="death-1",
                event_keys=["death-event-1"],
                provenance=provenance(
                    event_keys=["death-event-1"], scenario_id="death-1"
                ),
            )
        ],
        situations=[
            GameFlowSituation(
                anchor_time=5.0,
                facets=FacetVector(lifecycle="alive"),
                provenance=provenance(snapshot_times=[5.0], evidence_ids=["snap-5"]),
            )
        ],
    )


def _scenario(scenario_id: str) -> dict[str, object]:
    return {
        "scenario_id": scenario_id,
        "death_episode": {
            "end_reason": "active_again",
            "death_time": 10.0,
            "respawn_time": 20.0,
            "active_again_time": 25.0,
            "death_to_respawn": 10.0,
            "death_to_active_again": 15.0,
            "numbers_state_at_death": "even",
            "is_first_death": True,
            "time_since_previous_splat": None,
            "seconds_since_roster_change": None,
            "preceded_by_trade_candidate": False,
        },
        "relations": {
            "leads_to_death_episode_id": None,
            "follows_death_episode_id": None,
            "preceded_by_engagement_id": None,
            "next_engagement_id": None,
        },
        "map": {"ink": {"observations": [], "nearest_before_anchor": None}},
    }


def _analysis(tmp_path: Path) -> Path:
    directory = tmp_path / "analysis"
    directory.mkdir()
    flow = _flow().model_dump(mode="json", exclude_none=False)
    (directory / "game_flow.json").write_text(
        json.dumps(flow, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    (directory / "scenario_contexts.json").write_text(
        json.dumps([_scenario("death-1")], ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    (directory / "scenarios.json").write_text(
        '[{"scenario_id":"death-1"}]\n', encoding="utf-8"
    )
    (directory / "vision_manifest.json").write_text(
        VisionManifest(
            analysis=AnalysisIdentity(
                analysis_id="m4e-test",
                package_version="test",
                vision_config_sha256="config-hash",
                video_identity="video-identity",
                language="en",
            ),
            video_identity="video-identity",
        ).model_dump_json(),
        encoding="utf-8",
    )
    return directory


def _report(alias: str = "E1", **updates: object) -> str:
    payload: dict[str, object] = {
        "report_schema_version": "m4d-1",
        "match_summary": "The evidence is thin. The match result is unavailable.",
        "key_moments": [
            {
                "text": "The life state was alive.",
                "role": "observation",
                "evidence_aliases": [alias],
            }
        ],
        "strengths": [],
        "improvement_opportunity": None,
        "supporting_evidence": [alias],
        "next_match_advice": [],
        "knowledge_ids": [],
        "knowledge_grounding": "none",
        "limitations": [],
        "lens": "holistic",
    }
    payload.update(updates)
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _upstream(directory: Path) -> dict[str, str]:
    return {name: _sha(directory / name) for name in UPSTREAM_NAMES}


def _execution(directory: Path) -> dict[str, object]:
    return json.loads(
        (directory / "coach_match" / "execution.json").read_text(encoding="utf-8")
    )


def _plant(directory: Path) -> Path:
    report = directory / "coach_match" / "report.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_bytes(PREVIOUS_REPORT)
    return report


def test_default_cli_makes_zero_provider_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse_provider(**_kwargs: object) -> tuple[LLMProvider, str]:
        raise AssertionError("default coach-match must not build a provider")

    monkeypatch.setattr(
        "splatoon3_ai_coach.cli.coach_match.resolve_match_provider",
        refuse_provider,
    )
    directory = _analysis(tmp_path)
    monkeypatch.setattr(
        "splatoon3_ai_coach.cli.coach_match.default_local_diagnostic_root",
        lambda: tmp_path / "diagnostics",
    )
    result = runner.invoke(app, ["coach-match", str(directory)])

    assert result.exit_code == 0, result.stdout
    execution = _execution(directory)
    assert execution["call_count"] == 0
    assert execution["outcome"] == "success"
    assert execution["prompt_hashes"] is None
    assert execution["model"] is None
    assert execution["provider"] is None
    assert execution["context_sha256"]
    assert not (directory / "coach_match" / "report.json").exists()


def test_call_llm_makes_exactly_one_provider_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _Stub(result=_report())

    def fake_provider(**_kwargs: object) -> tuple[LLMProvider, str]:
        return provider, "stub-model", "openai"

    monkeypatch.setattr(
        "splatoon3_ai_coach.cli.coach_match.resolve_match_provider",
        fake_provider,
    )
    directory = _analysis(tmp_path)
    monkeypatch.setattr(
        "splatoon3_ai_coach.cli.coach_match.default_local_diagnostic_root",
        lambda: tmp_path / "diagnostics",
    )
    result = runner.invoke(app, ["coach-match", str(directory), "--call-llm"])

    assert result.exit_code == 0, result.stdout
    assert len(provider.calls) == 1
    execution = _execution(directory)
    assert execution["call_count"] == 1
    assert execution["outcome"] == "success"
    assert execution["model"] == "stub-model"
    assert execution["provider"] == "openai"
    assert execution["context_sha256"]
    assert execution["prompt_hashes"]["system_prompt_sha256"]
    assert execution["payload_format"] == "r1_r5_v1"
    stored_context = (directory / "coach_match" / "context.json").read_text(
        encoding="utf-8"
    )
    parsed = MatchCoachingContext.model_validate_json(stored_context)
    assert serialize_match_coaching_context(parsed) == stored_context
    assert "evidence_id_pool" not in stored_context
    sent = json.loads(provider.calls[0][1])
    assert "evidence_id_pool" not in sent
    assert "experiment_meta" not in sent
    assert [row["alias"] for row in sent["evidence"]] == [
        row.alias for row in parsed.evidence
    ]
    assert provider.calls[0][1] == serialize_coach_payload(parsed, "r1_r5_v1")
    assert execution["payload_bytes"] == len(provider.calls[0][1].encode("utf-8"))
    assert execution["payload_sha256"] == hashlib.sha256(
        provider.calls[0][1].encode("utf-8")
    ).hexdigest()
    assert (directory / "coach_match" / "report.json").read_bytes() == _report().encode(
        "utf-8"
    )
    stored = json.dumps(execution)
    assert provider.calls[0][0] not in stored
    assert provider.calls[0][1] not in stored


def test_explicit_original_v1_is_the_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _Stub(result=_report())

    def fake_provider(**_kwargs: object) -> tuple[LLMProvider, str]:
        return provider, "stub-model", "openai"

    monkeypatch.setattr(
        "splatoon3_ai_coach.cli.coach_match.resolve_match_provider",
        fake_provider,
    )
    raw_config = yaml.safe_load(default_config_path().read_text(encoding="utf-8"))
    raw_config["coach"]["payload_format"] = "original_v1"
    config_path = tmp_path / "original.yaml"
    config_path.write_text(yaml.safe_dump(raw_config), encoding="utf-8")
    directory = _analysis(tmp_path)
    monkeypatch.setattr(
        "splatoon3_ai_coach.cli.coach_match.default_local_diagnostic_root",
        lambda: tmp_path / "diagnostics",
    )

    result = runner.invoke(
        app,
        ["coach-match", str(directory), "--config", str(config_path), "--call-llm"],
    )

    assert result.exit_code == 0, result.stdout
    execution = _execution(directory)
    assert execution["payload_format"] == "original_v1"
    stored_context = (directory / "coach_match" / "context.json").read_text(
        encoding="utf-8"
    )
    assert provider.calls[0][1] == stored_context
    assert "evidence_id_pool" not in provider.calls[0][1]
    assert execution["payload_sha256"] == hashlib.sha256(
        stored_context.encode("utf-8")
    ).hexdigest()


def test_id_pool_config_sends_compact_payload_and_persists_original_context(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _Stub(result=_report())

    def fake_provider(**_kwargs: object) -> tuple[LLMProvider, str]:
        return provider, "stub-model", "openai"

    monkeypatch.setattr(
        "splatoon3_ai_coach.cli.coach_match.resolve_match_provider",
        fake_provider,
    )
    raw_config = yaml.safe_load(default_config_path().read_text(encoding="utf-8"))
    raw_config["coach"]["payload_format"] = "id_pool_v1"
    config_path = tmp_path / "id-pool.yaml"
    config_path.write_text(yaml.safe_dump(raw_config), encoding="utf-8")
    directory = _analysis(tmp_path)
    monkeypatch.setattr(
        "splatoon3_ai_coach.cli.coach_match.default_local_diagnostic_root",
        lambda: tmp_path / "diagnostics",
    )

    result = runner.invoke(
        app,
        ["coach-match", str(directory), "--config", str(config_path), "--call-llm"],
    )

    assert result.exit_code == 0, result.stdout
    assert len(provider.calls) == 1
    sent = json.loads(provider.calls[0][1])
    assert sent["evidence_id_pool"]
    execution = _execution(directory)
    assert execution["payload_format"] == "id_pool_v1"
    assert execution["payload_bytes"] == len(provider.calls[0][1].encode("utf-8"))
    assert execution["payload_sha256"] == hashlib.sha256(
        provider.calls[0][1].encode("utf-8")
    ).hexdigest()
    persisted = json.loads(
        (directory / "coach_match" / "context.json").read_text(encoding="utf-8")
    )
    assert "evidence_id_pool" not in persisted
    restored = decode_id_pool_payload(sent)
    assert restored.model_dump(mode="json") == persisted


def test_non_string_evidence_id_is_payload_invalid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = _analysis(tmp_path)
    context = build_match_coaching_context(directory)
    context.segments[0]["provenance"]["evidence_ids"] = [None]

    def fake_build(*_args: object, **_kwargs: object) -> MatchCoachingContext:
        return context

    monkeypatch.setattr(
        "splatoon3_ai_coach.coach.match_shadow.build_match_coaching_context",
        fake_build,
    )
    provider = _Stub(result=_report())
    record = run_coach_match(
        directory,
        call_llm=True,
        provider=provider,
        provider_name="openai",
        model="stub-model",
        payload_format="id_pool_v1",
    )

    assert record.outcome == "payload_invalid"
    assert record.call_count == 0
    assert provider.calls == []
    assert not (directory / "coach_match" / "report.json").exists()
    execution = _execution(directory)
    assert execution["outcome"] == "payload_invalid"
    assert execution["payload_format"] == "id_pool_v1"
    assert execution["call_count"] == 0
    assert execution["payload_sha256"] is None
    assert execution["context_sha256"]


def test_prose_around_json_is_not_a_report(tmp_path: Path) -> None:
    raw = (
        "I'm checking the preserved match context before finalizing the grounded JSON.\n"
        + _report()
    )
    directory = _analysis(tmp_path)
    provider = _Stub(result=raw)

    record = run_coach_match(
        directory, call_llm=True, provider=provider, model="stub-model"
    )

    assert record.outcome == "report_invalid"
    assert record.call_count == 1
    assert len(provider.calls) == 1
    assert not (directory / "coach_match" / "report.json").exists()


def test_partial_report_withholds_invalid_sentence_and_keeps_one_call(
    tmp_path: Path,
) -> None:
    directory = _analysis(tmp_path)
    payload = json.loads(_report())
    payload["key_moments"][0]["text"] = (
        "The life state was alive. The state changed at 4:02."
    )
    root = tmp_path / "diagnostics"
    provider = _Stub(result=json.dumps(payload))

    record = run_coach_match(
        directory,
        call_llm=True,
        provider=provider,
        model="stub-model",
        diagnostic_root=root,
    )

    assert record.outcome == "report_partial"
    assert record.call_count == 1
    assert record.accepted_claim_count is not None
    assert record.rejected_claim_count == 1
    assert record.report_sha256 is not None
    assert len(provider.calls) == 1
    stored = json.loads(
        (directory / "coach_match" / "report.json").read_text(encoding="utf-8")
    )
    assert stored["key_moments"][0]["text"] == "The life state was alive."
    sidecar = next(root.glob("*.sidecar.json"))
    assert json.loads(sidecar.read_text(encoding="utf-8"))["outcome"] == "report_partial"


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        _report("E999"),
        _report(
            knowledge_ids=["rainmaker.only_in_source_yaml"],
            knowledge_grounding="accepted",
        ),
    ],
)
def test_invalid_response_creates_no_report(tmp_path: Path, raw: str) -> None:
    directory = _analysis(tmp_path)
    provider = _Stub(result=raw)

    record = run_coach_match(
        directory, call_llm=True, provider=provider, model="stub-model"
    )

    assert len(provider.calls) == 1
    assert record.outcome == "report_invalid"
    assert record.call_count == 1
    assert not (directory / "coach_match" / "report.json").exists()


@pytest.mark.parametrize(
    ("raw", "error"),
    [
        ("not json", None),
        (_report("E999"), None),
        (
            _report(
                knowledge_ids=["rainmaker.only_in_source_yaml"],
                knowledge_grounding="accepted",
            ),
            None,
        ),
        (None, RuntimeError("provider down")),
    ],
)
def test_failure_preserves_report_bytes(
    tmp_path: Path, raw: str | None, error: Exception | None
) -> None:
    directory = _analysis(tmp_path)
    report = _plant(directory)
    inode = report.stat().st_ino
    upstream = _upstream(directory)
    provider = _Stub(result=raw or "", error=error)

    record = run_coach_match(
        directory, call_llm=True, provider=provider, model="stub-model"
    )

    assert len(provider.calls) == 1
    assert report.stat().st_ino == inode
    assert report.read_bytes() == PREVIOUS_REPORT
    assert _upstream(directory) == upstream
    execution_bytes = (directory / "coach_match" / "execution.json").read_bytes()
    assert b"provider down" not in execution_bytes
    assert b"You are a Splatoon 3 coach" not in execution_bytes
    if error is None:
        assert record.outcome == "report_invalid"
    else:
        assert record.outcome == "provider_error"


def test_repeated_runs_replace_context_and_execution_only(tmp_path: Path) -> None:
    directory = _analysis(tmp_path)
    first = _Stub(result=_report())
    run_coach_match(directory, call_llm=True, provider=first, model="stub-model")
    report = directory / "coach_match" / "report.json"
    context = directory / "coach_match" / "context.json"
    report_inode = report.stat().st_ino
    canonical_context = context.read_bytes()
    context.write_bytes(b"corrupt\n")

    idle_provider = _Stub()
    idle = run_coach_match(directory, call_llm=False, provider=idle_provider)

    assert idle.call_count == 0
    assert idle_provider.calls == []
    assert context.read_bytes() == canonical_context
    assert report.stat().st_ino == report_inode
    assert report.read_bytes() == _report().encode("utf-8")

    replacement = _report().replace("The evidence is thin", "A later reading")
    second = _Stub(result=replacement)
    run_coach_match(directory, call_llm=True, provider=second, model="stub-model")
    assert report.read_bytes() == replacement.encode("utf-8")
    kept = report.read_bytes()

    failed = _Stub(error=RuntimeError("provider down"))
    run_coach_match(directory, call_llm=True, provider=failed, model="stub-model")
    assert report.read_bytes() == kept
    assert len(first.calls) == 1
    assert len(second.calls) == 1
    assert len(failed.calls) == 1


def test_context_build_failure_does_not_touch_an_existing_report(tmp_path: Path) -> None:
    directory = _analysis(tmp_path)
    report = _plant(directory)
    (directory / "game_flow.json").unlink()

    with pytest.raises(FileNotFoundError):
        run_coach_match(directory, call_llm=True, provider=_Stub(), model="stub-model")

    assert report.read_bytes() == PREVIOUS_REPORT
    assert not (directory / "coach_match" / "execution.json").exists()
    assert not (directory / "coach_match" / "context.json").exists()


def test_write_scenarios_leaves_shadow_report_unchanged(tmp_path: Path) -> None:
    report = tmp_path / "coach_match" / "report.json"
    report.parent.mkdir()
    report.write_bytes(PREVIOUS_REPORT)
    inode = report.stat().st_ino
    manifest = VisionManifest(
        analysis=AnalysisIdentity(
            analysis_id="analysis-integration-1",
            package_version="test",
            vision_config_sha256="config-hash",
            video_identity="video-identity",
            language="en",
        ),
        video_identity="video-identity",
        state_snapshots=[
            GameStateSnapshot(
                timestamp=5.0,
                match_phase="in_match",
                player_lifecycle="alive",
                evidence_ids=["snapshot-5-alive"],
                source_frame=SourceFrameReference(frame_id="frame-5", timestamp=5.0),
            )
        ],
        game_events=[
            GameEvent(
                start_time=30.0,
                event_type=GameEventType.MATCH_END,
                reason=GameEventReason.CLOCK_ZERO,
                confidence=1.0,
                evidence_ids=["event-match-end"],
                source_frames=[
                    SourceFrameReference(frame_id="event-frame-match-end", timestamp=30.0)
                ],
            )
        ],
    )
    config = AppConfig.model_construct(
        scenarios=ScenarioBuilderConfig(),
        vision=VisionConfig.model_construct(
            map_overlay=MapOverlayDetectorConfig(),
            special_gauge=SpecialGaugeDetectorConfig(),
        ),
    )

    write_scenarios(manifest.game_events, config, tmp_path, manifest=manifest)

    assert report.stat().st_ino == inode
    assert report.read_bytes() == PREVIOUS_REPORT
    assert "game_flow.json" not in UPSTREAM_COACH_EVIDENCE_FILES
    assert all("coach_match" not in name for name in UPSTREAM_COACH_EVIDENCE_FILES)
