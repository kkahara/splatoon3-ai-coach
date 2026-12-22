"""Match context game-clock attachment: GameClock.at only, never invent remaining."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from pydantic import ValidationError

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
from splatoon3_ai_coach.coach.game_clock import GameClock, GameClockObservation
from splatoon3_ai_coach.coach.match_audit import audit_match_report
from splatoon3_ai_coach.coach.match_context import (
    CONTEXT_SCHEMA_VERSION,
    EvidenceGameClock,
    EvidenceRef,
    MatchCoachingContext,
)
from splatoon3_ai_coach.coach.match_context_build import (
    MatchContextBuildError,
    _attach_game_clock,
    build_match_coaching_context,
)
from splatoon3_ai_coach.coach.match_report import MatchCoachingReport, MatchReportItem
from splatoon3_ai_coach.vision.models import (
    AnalysisIdentity,
    DetectorResult,
    GameEvent,
    GameEventReason,
    GameEventType,
    SourceFrameReference,
    TimerReading,
    VisionFrameResult,
    VisionManifest,
)


def _empty_manifest(*, events: list[GameEvent] | None = None) -> VisionManifest:
    return VisionManifest(
        analysis=AnalysisIdentity(
            analysis_id="clock-test",
            package_version="test",
            vision_config_sha256="config-hash",
            video_identity="video-identity",
            language="en",
        ),
        video_identity="video-identity",
        frame_results=[],
        game_events=list(events or []),
    )


def _timer_frame(
    timestamp: float, seconds: int, *, confidence: float = 0.9
) -> VisionFrameResult:
    display = f"{seconds // 60}:{seconds % 60:02d}"
    return VisionFrameResult(
        frame_id=f"f{timestamp}",
        timestamp=timestamp,
        source="cadence",
        detections=[
            DetectorResult(
                id=f"timer:{timestamp}",
                detector_name="timer",
                detector_version="timer@test",
                confidence=confidence,
                reading=TimerReading(
                    display=display, seconds_remaining=float(seconds)
                ),
            )
        ],
    )


def _flow() -> GameFlow:
    return GameFlow(
        analysis_id="clock-test",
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
                start=IntervalEdge(earliest=10.0, latest=10.0),
                end=IntervalEdge(earliest=12.0, latest=12.0),
                provenance=GameFlowProvenance(
                    snapshot_times=[10.0], evidence_ids=["life-10"]
                ),
            )
        ],
        sequences=[
            GameFlowSequence(
                kind="death_recovery",
                anchor_time=20.0,
                scenario_id="death-1",
                event_keys=["death-event-1"],
                provenance=GameFlowProvenance(
                    event_keys=["death-event-1"], scenario_id="death-1"
                ),
            )
        ],
        situations=[
            GameFlowSituation(
                anchor_time=15.0,
                facets=FacetVector(lifecycle="alive"),
                provenance=GameFlowProvenance(
                    snapshot_times=[15.0], evidence_ids=["snap-15"]
                ),
            )
        ],
    )


def _write_analysis(
    directory: Path,
    *,
    frames: list[VisionFrameResult] | None = None,
    events: list[GameEvent] | None = None,
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    flow = _flow()
    (directory / "game_flow.json").write_text(
        flow.model_dump_json(),
        encoding="utf-8",
    )
    (directory / "scenario_contexts.json").write_text(
        '[{"scenario_id":"death-1","death_episode":{"end_reason":"active_again"},'
        '"relations":{}}]',
        encoding="utf-8",
    )
    manifest = _empty_manifest(events=events)
    manifest = manifest.model_copy(update={"frame_results": list(frames or [])})
    (directory / "vision_manifest.json").write_text(
        manifest.model_dump_json(),
        encoding="utf-8",
    )
    return directory


def test_builder_attaches_within_gap_observation(tmp_path: Path) -> None:
    directory = _write_analysis(
        tmp_path / "within",
        frames=[_timer_frame(20.0, 153)],
    )
    context = build_match_coaching_context(
        directory,
        min_usable_confidence=0.5,
        game_clock_max_lookup_gap_seconds=1.0,
    )
    assert context.context_schema_version == "m4a-2"
    cited = next(item for item in context.evidence if item.anchor_time == 20.0)
    assert cited.game_clock is not None
    assert cited.game_clock.seconds_remaining == 153
    assert cited.game_clock.display == "2:33"
    assert cited.game_clock.observation_video_time == pytest.approx(20.0)
    assert cited.game_clock.gap_seconds == pytest.approx(0.0)
    assert cited.game_clock.source == "timer_detection"


def test_builder_outside_gap_leaves_null(tmp_path: Path) -> None:
    directory = _write_analysis(
        tmp_path / "outside",
        frames=[_timer_frame(50.0, 100)],
    )
    context = build_match_coaching_context(
        directory,
        min_usable_confidence=0.5,
        game_clock_max_lookup_gap_seconds=1.0,
    )
    cited = next(item for item in context.evidence if item.anchor_time == 20.0)
    assert cited.game_clock is None


def test_attach_helper_no_lookup_time_stays_null() -> None:
    clock = GameClock(
        observations=(
            GameClockObservation(
                video_time=10.0,
                seconds_remaining=100,
                confidence=0.9,
                display="1:40",
            ),
        )
    )
    ref = EvidenceRef(
        alias="E1",
        source="scenario",
        scenario_id="death-1",
        event_keys=["death-1"],
    )
    assert ref.anchor_time is None
    assert ref.start_earliest is None
    assert _attach_game_clock(ref, clock, max_gap_seconds=1.0).game_clock is None


def test_anchor_time_takes_precedence_over_start_earliest() -> None:
    clock = GameClock(
        observations=(
            GameClockObservation(
                video_time=20.0,
                seconds_remaining=153,
                confidence=0.9,
                display="2:33",
            ),
            GameClockObservation(
                video_time=10.0,
                seconds_remaining=200,
                confidence=0.9,
                display="3:20",
            ),
        )
    )
    ref = EvidenceRef(
        alias="E1",
        source="segment",
        track="player_lifecycle",
        anchor_time=20.0,
        start_earliest=10.0,
        evidence_ids=["life"],
    )
    attached = _attach_game_clock(ref, clock, max_gap_seconds=1.0)
    assert attached.game_clock is not None
    assert attached.game_clock.seconds_remaining == 153
    assert attached.game_clock.observation_video_time == pytest.approx(20.0)


def test_observation_video_time_and_gap_are_from_sample() -> None:
    clock = GameClock(
        observations=(
            GameClockObservation(
                video_time=19.7,
                seconds_remaining=153,
                confidence=0.9,
                display="2:33",
            ),
        )
    )
    ref = EvidenceRef(
        alias="E1",
        source="situation",
        anchor_time=20.0,
        snapshot_times=[20.0],
        evidence_ids=["snap"],
    )
    attached = _attach_game_clock(ref, clock, max_gap_seconds=1.0)
    assert attached.game_clock is not None
    assert attached.game_clock.observation_video_time == pytest.approx(19.7)
    assert attached.game_clock.gap_seconds == pytest.approx(0.3)


def test_post_match_end_samples_are_excluded(tmp_path: Path) -> None:
    directory = _write_analysis(
        tmp_path / "match-end",
        frames=[
            _timer_frame(20.0, 153),
            _timer_frame(40.0, 90),
        ],
        events=[
            GameEvent(
                start_time=30.0,
                event_type=GameEventType.MATCH_END,
                reason=GameEventReason.CLOCK_ZERO,
                confidence=1.0,
                evidence_ids=["event-match-end"],
                source_frames=[
                    SourceFrameReference(
                        frame_id="event-frame-match-end", timestamp=30.0
                    )
                ],
            )
        ],
    )
    context = build_match_coaching_context(
        directory,
        min_usable_confidence=0.5,
        game_clock_max_lookup_gap_seconds=1.0,
    )
    # Anchor at 20.0 still attaches the pre-MATCH_END sample.
    cited = next(item for item in context.evidence if item.anchor_time == 20.0)
    assert cited.game_clock is not None
    assert cited.game_clock.seconds_remaining == 153
    # A lookup that would only hit the post-MATCH_END sample stays null.
    late = EvidenceRef(
        alias="E99",
        source="situation",
        anchor_time=40.0,
        snapshot_times=[40.0],
        evidence_ids=["late"],
    )
    # Rebuild truncated clock the same way the builder does.
    from splatoon3_ai_coach.coach.match_context_build import _load_match_game_clock

    clock = _load_match_game_clock(directory, min_usable_confidence=0.5)
    assert clock.at(40.0, max_gap_seconds=1.0) is None
    assert _attach_game_clock(late, clock, max_gap_seconds=1.0).game_clock is None


def test_missing_vision_manifest_raises(tmp_path: Path) -> None:
    directory = tmp_path / "missing"
    flow = _flow()
    directory.mkdir()
    (directory / "game_flow.json").write_text(flow.model_dump_json(), encoding="utf-8")
    (directory / "scenario_contexts.json").write_text(
        '[{"scenario_id":"death-1","death_episode":{},"relations":{}}]',
        encoding="utf-8",
    )
    with pytest.raises(MatchContextBuildError, match="Vision manifest"):
        build_match_coaching_context(
            directory,
            min_usable_confidence=0.5,
            game_clock_max_lookup_gap_seconds=1.0,
        )


def test_invalid_vision_manifest_raises(tmp_path: Path) -> None:
    directory = _write_analysis(tmp_path / "invalid")
    (directory / "vision_manifest.json").write_text("{not-json", encoding="utf-8")
    with pytest.raises(MatchContextBuildError):
        build_match_coaching_context(
            directory,
            min_usable_confidence=0.5,
            game_clock_max_lookup_gap_seconds=1.0,
        )


def test_video_time_alone_cannot_invent_game_clock(tmp_path: Path) -> None:
    directory = _write_analysis(tmp_path / "no-timer", frames=[])
    context = build_match_coaching_context(
        directory,
        min_usable_confidence=0.5,
        game_clock_max_lookup_gap_seconds=1.0,
    )
    assert all(item.game_clock is None for item in context.evidence)
    source = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "splatoon3_ai_coach"
        / "coach"
        / "match_context_build.py"
    ).read_text(encoding="utf-8")
    assert "300 -" not in source
    assert not re.search(r"seconds_remaining\s*=\s*.*video", source)
    assert "match_time_remaining" not in source


def test_schema_round_trip_and_defaults() -> None:
    assert CONTEXT_SCHEMA_VERSION == "m4a-2"
    ref = EvidenceRef(
        alias="E1",
        source="situation",
        anchor_time=10.0,
        snapshot_times=[10.0],
        evidence_ids=["snap"],
    )
    assert ref.game_clock is None
    payload = ref.model_dump(mode="json")
    assert payload["game_clock"] is None
    again = EvidenceRef.model_validate(payload)
    assert again.game_clock is None

    clock = EvidenceGameClock(
        seconds_remaining=153,
        display="2:33",
        observation_video_time=19.7,
        gap_seconds=0.3,
        source="timer_detection",
    )
    with pytest.raises(ValidationError):
        EvidenceGameClock.model_validate({**clock.model_dump(), "extra": True})

    context = MatchCoachingContext(
        analysis_id="id",
        battle_mode_id=None,
        stage_id=None,
        game_flow_sha256="abc",
        match={},
        evidence=[
            ref.model_copy(
                update={"game_clock": clock, "alias": "E2"}
            )
        ],
    )
    restored = MatchCoachingContext.model_validate_json(
        context.model_dump_json()
    )
    assert restored.context_schema_version == "m4a-2"
    assert restored.evidence[0].game_clock is not None
    assert restored.evidence[0].game_clock.display == "2:33"


def _audit_context(ref: EvidenceRef) -> MatchCoachingContext:
    return MatchCoachingContext(
        analysis_id="audit",
        battle_mode_id="rainmaker",
        stage_id=None,
        game_flow_sha256="abc",
        match={},
        evidence=[ref],
    )


def _audit_report(text: str, alias: str) -> MatchCoachingReport:
    return MatchCoachingReport(
        report_schema_version="m4d-1",
        match_summary="The evidence is thin.",
        key_moments=[
            MatchReportItem(
                text=text, role="interpretation", evidence_aliases=[alias]
            )
        ],
        strengths=[],
        improvement_opportunity=None,
        supporting_evidence=[alias],
        next_match_advice=[],
        knowledge_ids=[],
        knowledge_grounding="none",
        limitations=[],
        lens="holistic",
    )


def test_audit_allows_display_and_seconds_from_cited_clock() -> None:
    ref = EvidenceRef(
        alias="E1",
        source="situation",
        anchor_time=20.0,
        snapshot_times=[20.0],
        evidence_ids=["snap"],
        game_clock=EvidenceGameClock(
            seconds_remaining=153,
            display="2:33",
            observation_video_time=20.0,
            gap_seconds=0.0,
            source="timer_detection",
        ),
    )
    context = _audit_context(ref)
    findings = audit_match_report(
        _audit_report("The push failed with 2:33 remaining.", "E1"),
        context,
    )
    assert not any(item.code == "value_not_in_cited_records" for item in findings)

    findings_seconds = audit_match_report(
        _audit_report("There were 153 seconds remaining.", "E1"),
        context,
    )
    assert not any(
        item.code == "value_not_in_cited_records" for item in findings_seconds
    )


def test_audit_rejects_ungrounded_clock_value() -> None:
    ref = EvidenceRef(
        alias="E1",
        source="situation",
        anchor_time=20.0,
        snapshot_times=[20.0],
        evidence_ids=["snap"],
        game_clock=None,
    )
    findings = audit_match_report(
        _audit_report("The push failed with 2:33 remaining.", "E1"),
        _audit_context(ref),
    )
    assert any(item.code == "value_not_in_cited_records" for item in findings)


def test_audit_still_allows_cited_video_time() -> None:
    ref = EvidenceRef(
        alias="E1",
        source="situation",
        anchor_time=20.0,
        snapshot_times=[20.0],
        evidence_ids=["snap"],
    )
    findings = audit_match_report(
        _audit_report("The event was at video time 20.0 seconds.", "E1"),
        _audit_context(ref),
    )
    assert not any(item.code == "value_not_in_cited_records" for item in findings)
