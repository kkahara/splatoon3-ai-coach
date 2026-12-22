"""Integration tests for opt-in ``timeline_v1`` in coach-match shadow runner."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from splatoon3_ai_coach.analysis.game_flow.models import (
    GameFlow,
    GameFlowProvenance,
    GameFlowSegment,
    IntervalEdge,
    MatchDomain,
)
from splatoon3_ai_coach.coach.match_shadow import (
    CONTEXT_FILENAME,
    EXECUTION_FILENAME,
    REPORT_FILENAME,
    run_coach_match,
)
from splatoon3_ai_coach.coach.match_timeline import (
    TIMELINE_FILENAME,
    TIMELINE_PROMPT_VERSION,
)
from splatoon3_ai_coach.config.models import CoachConfig
from splatoon3_ai_coach.vision.models import (
    DetectorResult,
    GameEvent,
    GameEventSource,
    GameEventType,
    GameStateSnapshot,
    TimerReading,
    VisionFrameResult,
)


class _StubProvider:
    model = "stub-model"

    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.calls: list[tuple[str, str]] = []

    def input_hashes(self, system_prompt: str, user_prompt: str) -> dict[str, str]:
        return {
            "system_prompt_sha256": hashlib.sha256(system_prompt.encode()).hexdigest(),
            "user_prompt_sha256": hashlib.sha256(user_prompt.encode()).hexdigest(),
        }

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        self.calls.append((system_prompt, user_prompt))
        return self.reply


def _write_minimal_analysis(tmp_path: Path) -> Path:
    d = tmp_path / "run1"
    d.mkdir()
    aid = "a" * 64
    snaps = [
        GameStateSnapshot(
            timestamp=10.0,
            match_phase="in_match",
            player_lifecycle="alive",
            ally_alive_count=4,
            opponent_alive_count=4,
            zone_control_state="ally_control",
            zone_control_quality="observed",
            quality="observed",
            evidence_ids=[f"{aid}:result:600:zone_control:zone_control@0.2.0:0001"],
        ),
        GameStateSnapshot(
            timestamp=11.0,
            match_phase="in_match",
            player_lifecycle="alive",
            ally_alive_count=4,
            opponent_alive_count=4,
            zone_control_state="ally_control",
            zone_control_quality="observed",
            quality="observed",
            evidence_ids=[f"{aid}:result:660:zone_control:zone_control@0.2.0:0002"],
        ),
    ]
    frames = [
        VisionFrameResult(
            frame_id=f"{aid}:frame:600",
            timestamp=10.0,
            source="cadence",
            detections=[
                DetectorResult(
                    id=f"{aid}:result:600:timer:timer@0.2.0:t1",
                    detector_name="timer",
                    detector_version="timer@0.2.0",
                    confidence=0.99,
                    reading=TimerReading(
                        seconds_remaining=240, display="4:00", timestamp=10.0
                    ),
                )
            ],
        ),
        VisionFrameResult(
            frame_id=f"{aid}:frame:660",
            timestamp=11.0,
            source="cadence",
            detections=[
                DetectorResult(
                    id=f"{aid}:result:660:timer:timer@0.2.0:t2",
                    detector_name="timer",
                    detector_version="timer@0.2.0",
                    confidence=0.99,
                    reading=TimerReading(
                        seconds_remaining=239, display="3:59", timestamp=11.0
                    ),
                )
            ],
        ),
    ]
    events = [
        GameEvent(
            event_type=GameEventType.SPLAT,
            start_time=10.5,
            confidence=1.0,
            source=GameEventSource.SPLAT_EPISODE,
            evidence_ids=[f"{aid}:result:630:splat:splat@0.2.0:s1"],
        )
    ]
    manifest = {
        "schema_version": 1,
        "analysis": {
            "analysis_id": aid,
            "detector_versions": {
                "zone_control": "zone_control@0.2.0",
                "player_count": "player_count@0.2.0",
                "death": "death@0.2.0",
                "splat": "splat@0.2.0",
                "timer": "timer@0.2.0",
            },
            "vision_config_sha256": "v" * 64,
            "package_version": "0.2.0",
            "pipeline_version": "3.0.0",
            "git_sha": "0" * 7,
            "language": "en",
            "extraction_manifest_sha256": "",
            "video_identity": "b" * 64,
        },
        "extraction_manifest_path": "",
        "video_identity": "b" * 64,
        "video": {
            "analysis_height": 1080,
            "analysis_width": 1920,
            "original_height": 1080,
            "original_width": 1920,
            "source": "screen_capture",
            "source_determination": "default",
            "map_overlay_observability": "observable",
            "review_icon_detected": False,
        },
        "frame_results": [f.model_dump(mode="json") for f in frames],
        "state_snapshots": [s.model_dump(mode="json") for s in snaps],
        "game_events": [e.model_dump(mode="json") for e in events],
    }
    (d / "vision_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    flow = GameFlow(
        analysis_id=aid,
        match=MatchDomain(
            domain_start=10.0,
            domain_end=None,
            battle_mode_id="splat_zones",
            stage_id="mahi_mahi_resort",
        ),
        segments=[
            GameFlowSegment(
                track="zone_control",
                state="ally_control",
                quality="observed",
                start=IntervalEdge(earliest=10.0, latest=10.0),
                end=IntervalEdge(earliest=11.0, latest=11.0),
                provenance=GameFlowProvenance(
                    snapshot_times=[10.0, 11.0],
                    evidence_ids=[
                        f"{aid}:result:600:zone_control:zone_control@0.2.0:0001"
                    ],
                ),
            )
        ],
    )
    (d / "game_flow.json").write_text(flow.model_dump_json(), encoding="utf-8")
    (d / "scenario_contexts.json").write_text("[]", encoding="utf-8")
    return d


def test_default_payload_format_unchanged() -> None:
    assert CoachConfig().payload_format == "r1_r5_v1"


def test_timeline_prompt_requires_player_facing_language() -> None:
    from splatoon3_ai_coach.coach.prompts import load_match_timeline_system_prompt

    prompt = load_match_timeline_system_prompt()
    assert "Player-facing language" in prompt
    assert "held by fusion" in prompt
    assert "preparation only" in prompt
    assert "routine return-to-play after a death" in prompt
    assert "fusion carried forward" not in prompt
    assert "No routine respawn praise" in prompt
    assert "Contextual survival" in prompt
    assert "Suppress routine opening narration" in prompt
    assert "Suppress ordinary clock narration" in prompt
    assert "whether the team is ahead, even, or behind" in prompt
    assert "do not treat respawn duration as a strength" in prompt
    assert "Describe meaningful sequences, not disconnected telemetry" in prompt
    assert "Prefer player language for a wipe" in prompt
    assert "Describe sustained control as a period" in prompt
    assert "Do not exaggerate a short control interval" in prompt
    assert "Do not narrate evidence coverage unless it changes a conclusion" in prompt
    assert "Distinguish survival from passivity" in prompt
    assert "Cite the aliases that establish the sequence and any named duration" in prompt
    assert "Citation completeness" in prompt


def test_timeline_v1_dry_run_writes_context_and_timeline(tmp_path: Path) -> None:
    d = _write_minimal_analysis(tmp_path)
    rec = run_coach_match(
        d,
        call_llm=False,
        min_usable_confidence=0.5,
        game_clock_max_lookup_gap_seconds=2.0,
        payload_format="timeline_v1",
    )
    assert rec.call_count == 0
    assert rec.payload_format == "timeline_v1"
    assert rec.prompt_version == TIMELINE_PROMPT_VERSION
    assert rec.timeline_sha256 is not None
    assert (d / "coach_match" / CONTEXT_FILENAME).is_file()
    assert (d / "coach_match" / TIMELINE_FILENAME).is_file()
    assert (d / "coach_match" / EXECUTION_FILENAME).is_file()
    assert not (d / "coach_match" / REPORT_FILENAME).exists()


def test_timeline_v1_single_call_accepts_valid_duration_and_end_clock(
    tmp_path: Path,
) -> None:
    d = _write_minimal_analysis(tmp_path)
    # First discover the zone_control interval alias from dry run.
    run_coach_match(
        d,
        call_llm=False,
        min_usable_confidence=0.5,
        game_clock_max_lookup_gap_seconds=2.0,
        payload_format="timeline_v1",
    )
    tl_data = json.loads((d / "coach_match" / TIMELINE_FILENAME).read_text())
    zone_alias = next(
        iv["evidence_alias"]
        for iv in tl_data["intervals"]
        if iv["dimension"] == "zone_control"
    )
    reply = json.dumps(
        {
            "report_schema_version": "m4d-1",
            "match_summary": "Allies held the zone from 4:00 to 3:59 remaining.",
            "key_moments": [
                {
                    "text": "Zone control lasted 1 seconds until 3:59 remaining.",
                    "role": "observation",
                    "evidence_aliases": [zone_alias],
                }
            ],
            "strengths": [],
            "improvement_opportunity": None,
            "supporting_evidence": [zone_alias],
            "next_match_advice": [],
            "knowledge_ids": [],
            "knowledge_grounding": "none",
            "limitations": ["match_result_unavailable"],
            "lens": "holistic",
        }
    )
    provider = _StubProvider(reply)
    rec = run_coach_match(
        d,
        call_llm=True,
        provider=provider,
        min_usable_confidence=0.5,
        game_clock_max_lookup_gap_seconds=2.0,
        payload_format="timeline_v1",
    )
    assert rec.outcome == "success"
    assert rec.call_count == 1
    assert len(provider.calls) == 1
    assert "timeline-payload-v1" in provider.calls[0][1]
    assert "evidence_ids" not in provider.calls[0][1]
    assert (d / "coach_match" / REPORT_FILENAME).is_file()


def test_timeline_v1_rejects_unsupported_duration_without_retry(
    tmp_path: Path,
) -> None:
    d = _write_minimal_analysis(tmp_path)
    run_coach_match(
        d,
        call_llm=False,
        min_usable_confidence=0.5,
        game_clock_max_lookup_gap_seconds=2.0,
        payload_format="timeline_v1",
    )
    tl_data = json.loads((d / "coach_match" / TIMELINE_FILENAME).read_text())
    zone_alias = next(
        iv["evidence_alias"]
        for iv in tl_data["intervals"]
        if iv["dimension"] == "zone_control"
    )
    bad_reply = json.dumps(
        {
            "report_schema_version": "m4d-1",
            "match_summary": "Summary.",
            "key_moments": [
                {
                    "text": "Zone control lasted 99 seconds.",
                    "role": "observation",
                    "evidence_aliases": [zone_alias],
                }
            ],
            "strengths": [],
            "improvement_opportunity": None,
            "supporting_evidence": [zone_alias],
            "next_match_advice": [],
            "knowledge_ids": [],
            "knowledge_grounding": "none",
            "limitations": [],
            "lens": "holistic",
        }
    )
    provider = _StubProvider(bad_reply)
    rec = run_coach_match(
        d,
        call_llm=True,
        provider=provider,
        min_usable_confidence=0.5,
        game_clock_max_lookup_gap_seconds=2.0,
        payload_format="timeline_v1",
    )
    assert rec.outcome == "report_invalid"
    assert rec.call_count == 1
    assert len(provider.calls) == 1
    assert not (d / "coach_match" / REPORT_FILENAME).exists()


def test_execution_record_captures_response_model_and_token_usage(
    tmp_path: Path, monkeypatch
) -> None:
    """OpenAICompatibleProvider records response model + usage; shadow persists it."""
    from splatoon3_ai_coach.coach.llm_client import OpenAICompatibleProvider
    from splatoon3_ai_coach.coach.match_shadow import MatchExecutionRecord

    d = _write_minimal_analysis(tmp_path)
    run_coach_match(
        d,
        call_llm=False,
        min_usable_confidence=0.5,
        game_clock_max_lookup_gap_seconds=2.0,
        payload_format="timeline_v1",
    )
    tl_data = json.loads((d / "coach_match" / TIMELINE_FILENAME).read_text())
    alias = tl_data["intervals"][0]["evidence_alias"]
    content = json.dumps(
        {
            "report_schema_version": "m4d-1",
            "match_summary": "Summary.",
            "key_moments": [],
            "strengths": [],
            "improvement_opportunity": None,
            "supporting_evidence": [alias],
            "next_match_advice": [],
            "knowledge_ids": [],
            "knowledge_grounding": "none",
            "limitations": [],
            "lens": "holistic",
        }
    )
    body = json.dumps(
        {
            "model": "gpt-5.6-luna-2026-12-01",
            "choices": [{"message": {"content": content}}],
            "usage": {
                "prompt_tokens": 1234,
                "completion_tokens": 567,
                "total_tokens": 1801,
                "prompt_tokens_details": {"cached_tokens": 100},
                "completion_tokens_details": {"reasoning_tokens": 200},
                "ignored_bool": True,
                "ignored_str": "nope",
            },
        }
    ).encode("utf-8")

    class _FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self) -> bytes:
            return body

    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: _FakeResp())
    provider = OpenAICompatibleProvider(
        "gpt-5.6-luna", api_key="test-key", base_url="https://api.openai.com/v1"
    )
    rec = run_coach_match(
        d,
        call_llm=True,
        provider=provider,
        provider_name="openai",
        min_usable_confidence=0.5,
        game_clock_max_lookup_gap_seconds=2.0,
        payload_format="timeline_v1",
    )
    assert rec.model == "gpt-5.6-luna"
    assert rec.response_model == "gpt-5.6-luna-2026-12-01"
    assert rec.token_usage == {
        "prompt_tokens": 1234,
        "completion_tokens": 567,
        "total_tokens": 1801,
        "cached_tokens": 100,
        "reasoning_tokens": 200,
    }
    persisted = json.loads((d / "coach_match" / EXECUTION_FILENAME).read_text())
    assert persisted["response_model"] == "gpt-5.6-luna-2026-12-01"
    assert persisted["token_usage"]["prompt_tokens"] == 1234
    # Legacy execution.json without the two new optional fields still validates.
    del persisted["response_model"]
    del persisted["token_usage"]
    legacy = MatchExecutionRecord.model_validate(persisted)
    assert legacy.response_model is None
    assert legacy.token_usage is None
