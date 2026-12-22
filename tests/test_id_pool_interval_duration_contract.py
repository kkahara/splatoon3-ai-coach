"""Work item 2 contract tests for cited id_pool continuity-segment durations.

These tests call the production id_pool validation path: no
``alias_durations`` map is supplied. They encode
``WORK_ITEM_2_IMPLEMENTATION_CONTRACT.md``.
"""

from __future__ import annotations

import json

import pytest

from splatoon3_ai_coach.coach.match_context import (
    EvidenceGameClock,
    EvidenceRef,
    MatchCoachingContext,
)
from splatoon3_ai_coach.coach.match_report import (
    REPORT_SCHEMA_VERSION,
    MatchReportValidationError,
    validate_match_coaching_report,
)


def _clock(display: str, seconds: int, video_time: float) -> EvidenceGameClock:
    return EvidenceGameClock(
        seconds_remaining=seconds,
        display=display,
        observation_video_time=video_time,
        gap_seconds=0.0,
        source="timer_detection",
    )


def _segment(
    alias: str,
    *,
    start: float,
    end: float,
    state: str = "ally_control",
    clock: EvidenceGameClock | None = None,
) -> EvidenceRef:
    return EvidenceRef(
        alias=alias,
        source="segment",
        track="zone_control",
        start_earliest=start,
        end_latest=end,
        state=state,
        snapshot_times=[start, end],
        evidence_ids=[f"id-{alias}"],
        game_clock=clock,
    )


def _scenario_ref(alias: str, scenario_id: str) -> EvidenceRef:
    return EvidenceRef(
        alias=alias,
        source="scenario",
        anchor_time=87.0,
        scenario_id=scenario_id,
        snapshot_times=[87.0],
        evidence_ids=[f"id-{alias}"],
        game_clock=_clock("3:41", 221, 87.0),
    )


def _context(
    evidence: list[EvidenceRef],
    scenarios: list[dict[str, object]] | None = None,
) -> MatchCoachingContext:
    return MatchCoachingContext(
        analysis_id="id-pool-duration-contract",
        battle_mode_id="splat_zones",
        stage_id="stage-a",
        game_flow_sha256="abc",
        match={
            "domain_start": None,
            "domain_end": None,
            "domain_end_reason": None,
            "battle_mode_id": "splat_zones",
            "stage_id": "stage-a",
        },
        evidence=evidence,
        scenarios=list(scenarios or []),
    )


def _payload(
    text: str,
    aliases: list[str],
    *,
    summary: str | None = None,
) -> dict[str, object]:
    cited = list(aliases)
    return {
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "match_summary": (
            summary if summary is not None else "The match evidence is thin."
        ),
        "key_moments": [
            {"text": text, "role": "observation", "evidence_aliases": cited}
        ],
        "strengths": [],
        "improvement_opportunity": None,
        "supporting_evidence": cited,
        "next_match_advice": [],
        "knowledge_ids": [],
        "knowledge_grounding": "none",
        "limitations": [],
        "lens": "holistic",
    }


def _validate(payload: dict[str, object], context: MatchCoachingContext) -> object:
    return validate_match_coaching_report(json.dumps(payload), context)


def _invalid(payload: dict[str, object], context: MatchCoachingContext) -> str:
    with pytest.raises(MatchReportValidationError) as caught:
        _validate(payload, context)
    return str(caught.value)


def _seventeen_second_context() -> MatchCoachingContext:
    return _context(
        [
            _segment(
                "E66",
                start=41.0,
                end=58.0,
                clock=_clock("4:38", 278, 41.0),
            ),
            _segment(
                "E48",
                start=32.5,
                end=37.5,
                clock=_clock("4:47", 287, 32.5),
            ),
            _segment(
                "E200",
                start=105.5,
                end=122.5,
                clock=_clock("3:34", 214, 105.5),
            ),
        ]
    )


def test_cited_seventeen_second_segment_supports_seventeen_second_claim() -> None:
    report = _validate(
        _payload(
            "Your team held a sustained 17-second control period.",
            ["E66"],
        ),
        _seventeen_second_context(),
    )
    assert report.key_moments[0].evidence_aliases == ["E66"]


def test_cited_seventeen_second_segment_supports_summary_claim() -> None:
    report = _validate(
        _payload(
            "The later fight stayed even.",
            ["E66"],
            summary="Your team held a sustained 17-second control period.",
        ),
        _seventeen_second_context(),
    )
    assert "17-second" in report.match_summary


def test_uncited_seventeen_second_segment_cannot_support_claim() -> None:
    message = _invalid(
        _payload(
            "Your team held a sustained 17-second control period.",
            ["E48"],
        ),
        _seventeen_second_context(),
    )
    assert "temporal_expression=17" in message
    assert "cited_aliases=E48" in message
    assert "reason=duration_not_on_cited_evidence" in message


def test_cited_segment_with_unrelated_duration_cannot_support_claim() -> None:
    message = _invalid(
        _payload(
            "Your team held a sustained 17-second control period.",
            ["E48"],
        ),
        _seventeen_second_context(),
    )
    assert "reason=duration_not_on_cited_evidence" in message


def test_same_duration_intervals_are_not_interchangeable_when_uncited() -> None:
    message = _invalid(
        _payload(
            "Your team held a sustained 17-second control period.",
            ["E48"],
        ),
        _seventeen_second_context(),
    )
    assert "cited_aliases=E48" in message
    assert "E66" not in message.split("cited_aliases=", 1)[1].split(";", 1)[0]
    assert "E200" not in message.split("cited_aliases=", 1)[1].split(";", 1)[0]
    assert "reason=duration_not_on_cited_evidence" in message


def test_citing_one_seventeen_second_segment_does_not_cite_the_other() -> None:
    report = _validate(
        _payload(
            "Your team held a sustained 17-second control period.",
            ["E66"],
        ),
        _seventeen_second_context(),
    )
    assert report.key_moments[0].evidence_aliases == ["E66"]
    assert "E200" not in report.key_moments[0].evidence_aliases


def test_two_separate_seventeen_second_segments_do_not_sum_to_thirty_four() -> None:
    message = _invalid(
        _payload(
            "Your team held a sustained 34-second control period.",
            ["E66", "E200"],
        ),
        _seventeen_second_context(),
    )
    assert "temporal_expression=34" in message
    assert "reason=duration_not_on_cited_evidence" in message


def test_death_episode_duration_validation_remains_intact() -> None:
    context = _context(
        [_scenario_ref("E1", "death_episode:87.000")],
        scenarios=[
            {
                "scenario_id": "death_episode:87.000",
                "death_episode": {
                    "death_time": 87.0,
                    "death_to_respawn": 128.0,
                    "death_to_active_again": 130.0,
                    "time_since_previous_splat": None,
                    "seconds_since_roster_change": None,
                },
            }
        ],
    )
    report = _validate(
        _payload("The recovery lasted 128.0 seconds.", ["E1"]),
        context,
    )
    assert "128.0 seconds" in report.key_moments[0].text


def test_death_episode_duration_still_rejects_missing_cited_value() -> None:
    context = _context(
        [_scenario_ref("E1", "death_episode:87.000")],
        scenarios=[
            {
                "scenario_id": "death_episode:87.000",
                "death_episode": {
                    "death_time": 87.0,
                    "death_to_respawn": 4.5,
                    "death_to_active_again": 6.0,
                    "time_since_previous_splat": None,
                    "seconds_since_roster_change": None,
                },
            }
        ],
    )
    message = _invalid(
        _payload("The recovery lasted 128.0 seconds.", ["E1"]),
        context,
    )
    assert "reason=duration_not_on_cited_evidence" in message
