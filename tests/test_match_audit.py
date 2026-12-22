"""M5 wording audit. Findings do not publish or withhold a report."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from splatoon3_ai_coach.analysis.pipeline import write_scenarios
from splatoon3_ai_coach.coach.llm_client import LLMProvider
from splatoon3_ai_coach.coach.match_audit import audit_match_report
from splatoon3_ai_coach.coach.match_context import (
    ContextLimitation,
    EvidenceRef,
    MatchCoachingContext,
)
from splatoon3_ai_coach.coach.match_context_build import (
    build_match_coaching_context,
    serialize_match_coaching_context,
)
from splatoon3_ai_coach.coach.match_report import MatchCoachingReport, MatchReportItem
from splatoon3_ai_coach.coach.match_shadow import run_coach_match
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

PREVIOUS_REPORT = b"previous-valid-report-v1\n"
_QUALIFIED = (
    "Pushing forward may have caused the death by leaving no escape, "
    "and that is uncertain."
)


class _Stub(LLMProvider):
    """In-process provider. It does not open a network connection."""

    def __init__(self, result: str) -> None:
        self.calls: list[tuple[str, str]] = []
        self._result = result
        self.model = "stub-model"

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        self.calls.append((system_prompt, user_prompt))
        return self._result


def _context() -> MatchCoachingContext:
    return MatchCoachingContext(
        analysis_id="m5-audit",
        battle_mode_id="rainmaker",
        stage_id="stage-a",
        game_flow_sha256="abc",
        match={
            "domain_start": 1.0,
            "domain_end": 100.0,
            "domain_end_reason": "clock_zero",
            "battle_mode_id": "rainmaker",
            "stage_id": "stage-a",
        },
        evidence=[
            EvidenceRef(
                alias="E1",
                source="segment",
                track="player_lifecycle",
                state="alive",
                start_earliest=4.0,
                end_latest=8.0,
                snapshot_times=[4.0],
                evidence_ids=["life-4"],
            )
        ],
        limitations=[
            ContextLimitation(
                code="match_result_unavailable",
                note="No match result was observed.",
            )
        ],
    )


def _item(text: str, aliases: list[str], role: str = "interpretation") -> MatchReportItem:
    return MatchReportItem(text=text, role=role, evidence_aliases=aliases)


def _report(
    text: str, *, aliases: list[str] | None = None, role: str = "interpretation"
) -> MatchCoachingReport:
    cited = ["E1"] if aliases is None else aliases
    return MatchCoachingReport(
        report_schema_version="m4d-1",
        match_summary="The evidence is thin. The match result is unavailable.",
        key_moments=[_item(text, cited, role)],
        strengths=[],
        improvement_opportunity=None,
        supporting_evidence=cited,
        next_match_advice=[],
        knowledge_ids=[],
        knowledge_grounding="none",
        limitations=["The match result is not available."],
        lens="holistic",
    )


def _codes(text: str, **kwargs: object) -> set[str]:
    report = _report(text, **kwargs)  # type: ignore[arg-type]
    return {item.code for item in audit_match_report(report, _context())}


def test_grounded_interpretation_has_no_findings() -> None:
    findings = audit_match_report(
        _report("The state was alive at 4."),
        _context(),
    )

    assert findings == []


def test_absent_clock_count_and_state_are_flagged() -> None:
    findings = audit_match_report(
        _report("The state was dead at 1:05 with 9 allies."),
        _context(),
    )
    details = {item.detail for item in findings}

    assert {item.code for item in findings} == {"value_not_in_cited_records"}
    assert {"dead", "1:05", "9"} <= details


def test_unobservable_claims_are_flagged() -> None:
    sentences = [
        "We won the match.",
        "The final score was decisive.",
        "We lost the match.",
        "Allies held 40% of the map.",
        "The opening phase favored one side.",
        "The special was used immediately.",
        "The player was out of position.",
        "An assist secured the fight.",
        "They carried the Rainmaker.",
    ]
    for sentence in sentences:
        report = _report(sentence, role="observation")
        assert report.improvement_opportunity is None
        findings = audit_match_report(report, _context())
        assert any(item.code == "unobservable_claim" for item in findings)


def test_causal_wording_needs_citation_mechanism_and_uncertainty() -> None:
    missing_citation = _codes(_QUALIFIED, aliases=[])
    missing_uncertainty = _codes("Pushing forward caused the death by leaving no escape.")
    missing_mechanism = _codes("This may have caused the death.")
    qualified = _codes(_QUALIFIED)

    assert missing_citation == {"causal_claim_not_qualified"}
    assert missing_uncertainty == {"causal_claim_not_qualified"}
    assert missing_mechanism == {"causal_claim_not_qualified"}
    assert qualified == set()


def test_auditor_does_not_modify_a_planted_report(tmp_path: Path) -> None:
    report_path = tmp_path / "report.json"
    report_path.write_bytes(PREVIOUS_REPORT)
    inode = report_path.stat().st_ino
    report = _report("We won the match.", role="observation")

    findings = audit_match_report(report, _context())

    assert any(item.code == "unobservable_claim" for item in findings)
    assert report_path.stat().st_ino == inode
    assert report_path.read_bytes() == PREVIOUS_REPORT


def _manifest() -> VisionManifest:
    return VisionManifest(
        analysis=AnalysisIdentity(
            analysis_id="m5-pipeline",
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


def _config() -> AppConfig:
    return AppConfig.model_construct(
        scenarios=ScenarioBuilderConfig(),
        vision=VisionConfig.model_construct(
            map_overlay=MapOverlayDetectorConfig(),
            special_gauge=SpecialGaugeDetectorConfig(),
        ),
    )


def _pipeline_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "analysis"
    directory.mkdir()
    manifest = _manifest()
    write_scenarios(manifest.game_events, _config(), directory, manifest=manifest)
    (directory / "vision_manifest.json").write_text(
        manifest.model_dump_json(),
        encoding="utf-8",
    )
    return directory


def _flow_values(directory: Path) -> set[object]:
    payload = json.loads((directory / "game_flow.json").read_text(encoding="utf-8"))

    def walk(node: object) -> set[object]:
        if isinstance(node, dict):
            found: set[object] = set()
            for value in node.values():
                found.update(walk(value))
            return found
        if isinstance(node, list):
            found = set()
            for value in node:
                found.update(walk(value))
            return found
        return {node}

    return walk(payload)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_pipeline_grounded_report_is_deterministic_and_audits_clean(
    tmp_path: Path,
) -> None:
    directory = _pipeline_dir(tmp_path)
    upstream = {
        name: _sha(directory / name)
        for name in ("game_flow.json", "scenarios.json", "scenario_contexts.json")
    }
    context = build_match_coaching_context(directory)
    again = serialize_match_coaching_context(build_match_coaching_context(directory))
    cited = next(item for item in context.evidence if item.state)
    number = cited.snapshot_times[0] if cited.snapshot_times else cited.start_earliest
    assert number is not None
    if cited.game_clock is not None and cited.game_clock.display:
        time_phrase = f"with {cited.game_clock.display} remaining"
    else:
        time_phrase = f"at video time {number:g} seconds"
    report = _report(
        f"The state was {cited.state} {time_phrase}.", aliases=[cited.alias]
    )
    report = report.model_copy(update={"match_summary": "The evidence is thin."})
    provider = _Stub(result=report.model_dump_json())
    values = _flow_values(directory)

    record = run_coach_match(
        directory, call_llm=True, provider=provider, model="stub-model"
    )
    published = MatchCoachingReport.model_validate_json(
        (directory / "coach_match" / "report.json").read_text(encoding="utf-8")
    )

    assert record.call_count == 1
    assert len(provider.calls) == 1
    assert again == serialize_match_coaching_context(context)
    assert any(item.code == "match_result_unavailable" for item in context.limitations)
    assert all(item.get("track") != "rainmaker_possession" for item in context.segments)
    for ref in context.evidence:
        assert all(key in values for key in ref.event_keys)
        assert all(stamp in values for stamp in ref.snapshot_times)
    assert audit_match_report(published, context) == []
    assert {
        name: _sha(directory / name)
        for name in ("game_flow.json", "scenarios.json", "scenario_contexts.json")
    } == upstream


def test_structurally_invalid_response_preserves_the_planted_report(
    tmp_path: Path,
) -> None:
    directory = _pipeline_dir(tmp_path)
    report_path = directory / "coach_match" / "report.json"
    report_path.parent.mkdir()
    report_path.write_bytes(PREVIOUS_REPORT)
    inode = report_path.stat().st_ino

    record = run_coach_match(
        directory,
        call_llm=True,
        provider=_Stub("not json"),
        model="stub-model",
    )

    assert record.outcome == "report_invalid"
    assert report_path.stat().st_ino == inode
    assert report_path.read_bytes() == PREVIOUS_REPORT


def test_structurally_valid_winner_is_still_published(tmp_path: Path) -> None:
    directory = _pipeline_dir(tmp_path)
    context = build_match_coaching_context(directory)
    cited = next(item for item in context.evidence if item.state)
    report = _report("The state was recorded.", aliases=[cited.alias], role="observation")
    report = report.model_copy(update={"match_summary": "We won the match."})
    provider = _Stub(result=report.model_dump_json())

    record = run_coach_match(
        directory, call_llm=True, provider=provider, model="stub-model"
    )
    written = (directory / "coach_match" / "report.json").read_text(encoding="utf-8")
    published = MatchCoachingReport.model_validate_json(written)

    assert record.outcome == "success"
    assert "We won the match." in written
    assert any(
        item.code == "unobservable_claim"
        for item in audit_match_report(published, context)
    )
