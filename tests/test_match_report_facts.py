"""Death-at-clock claims must be supported by cited death observations."""

from __future__ import annotations

import json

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


def _situation_ref(
    alias: str,
    *,
    anchor_time: float,
    clock: EvidenceGameClock,
    evidence_id: str,
) -> EvidenceRef:
    return EvidenceRef(
        alias=alias,
        source="situation",
        anchor_time=anchor_time,
        snapshot_times=[anchor_time],
        evidence_ids=[evidence_id],
        game_clock=clock,
    )


def _situation(
    *,
    anchor_time: float,
    lifecycle: str,
    evidence_id: str,
) -> dict[str, object]:
    return {
        "anchor_time": anchor_time,
        "facets": {"lifecycle": lifecycle},
        "provenance": {"evidence_ids": [evidence_id]},
    }


def _context() -> MatchCoachingContext:
    return MatchCoachingContext(
        analysis_id="death-clock-test",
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
        evidence=[
            _situation_ref(
                "E69",
                anchor_time=49.5,
                clock=_clock("4:31", 271, 49.5),
                evidence_id="dead-431",
            ),
            _situation_ref(
                "E112",
                anchor_time=62.0,
                clock=_clock("4:18", 258, 62.0),
                evidence_id="alive-418",
            ),
            _situation_ref(
                "E143",
                anchor_time=87.0,
                clock=_clock("3:49", 229, 87.0),
                evidence_id="dead-349",
            ),
            _situation_ref(
                "E149",
                anchor_time=88.5,
                clock=_clock("3:47", 227, 88.5),
                evidence_id="dead-347",
            ),
            EvidenceRef(
                alias="E166",
                source="segment",
                track="player_lifecycle",
                state="alive",
                start_earliest=96.5,
                end_latest=138.5,
                snapshot_times=[96.5],
                evidence_ids=["alive-339"],
                game_clock=_clock("3:39", 219, 96.5),
            ),
            _situation_ref(
                "E268",
                anchor_time=139.0,
                clock=_clock("2:57", 177, 139.0),
                evidence_id="dead-257",
            ),
            EvidenceRef(
                alias="E304",
                source="segment",
                track="player_lifecycle",
                state="alive",
                start_earliest=148.0,
                end_latest=203.0,
                snapshot_times=[148.0],
                evidence_ids=["alive-248"],
                game_clock=_clock("2:48", 168, 148.0),
            ),
            _situation_ref(
                "E427",
                anchor_time=203.5,
                clock=_clock("1:52", 112, 203.5),
                evidence_id="dead-152",
            ),
        ],
        situations=[
            _situation(anchor_time=49.5, lifecycle="dead", evidence_id="dead-431"),
            _situation(anchor_time=62.0, lifecycle="alive", evidence_id="alive-418"),
            _situation(anchor_time=87.0, lifecycle="dead", evidence_id="dead-349"),
            _situation(anchor_time=88.5, lifecycle="dead", evidence_id="dead-347"),
            _situation(anchor_time=139.0, lifecycle="dead", evidence_id="dead-257"),
            _situation(anchor_time=203.5, lifecycle="dead", evidence_id="dead-152"),
        ],
    )


def _payload(text: str, aliases: list[str]) -> dict[str, object]:
    return {
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "match_summary": "The match evidence is thin.",
        "key_moments": [
            {"text": text, "role": "observation", "evidence_aliases": aliases}
        ],
        "strengths": [],
        "improvement_opportunity": None,
        "supporting_evidence": aliases,
        "next_match_advice": [],
        "knowledge_ids": [],
        "knowledge_grounding": "none",
        "limitations": [],
        "lens": "holistic",
    }


def _validate(text: str, aliases: list[str]) -> object:
    return validate_match_coaching_report(
        json.dumps(_payload(text, aliases)),
        _context(),
    )


def _invalid(text: str, aliases: list[str]) -> str:
    try:
        _validate(text, aliases)
    except MatchReportValidationError as exc:
        return str(exc)
    raise AssertionError("expected MatchReportValidationError")


def test_death_at_clock_requires_cited_death_observation() -> None:
    report = _validate(
        "At 3:49 remaining, you were recorded as dead.",
        ["E143"],
    )
    assert "3:49" in report.key_moments[0].text


def test_alive_clock_does_not_support_a_death_claim() -> None:
    message = _invalid(
        "The records show a death during a disadvantage at 4:18.",
        ["E69", "E112"],
    )
    assert "reason=death_not_on_cited_evidence" in message
    assert "temporal_expression=4:18" in message
    assert "cited_aliases=E69, E112" in message


def test_plural_deaths_require_a_cited_death_for_every_named_clock() -> None:
    message = _invalid(
        "Deaths occurred at 3:49 and at 4:18.",
        ["E143", "E112"],
    )
    assert "reason=death_not_on_cited_evidence" in message
    assert "temporal_expression=4:18" in message


def test_recovery_clocks_after_a_death_are_not_treated_as_death_clocks() -> None:
    report = _validate(
        "After each documented death episode, the sequence records you "
        "becoming active again: by 4:18.",
        ["E143", "E112"],
    )
    assert "4:18" in report.key_moments[0].text


def test_wipe_clock_after_deaths_is_not_treated_as_a_death_clock() -> None:
    report = _validate(
        "Your deaths while disadvantaged were followed by a wipe at 4:18.",
        ["E143", "E112"],
    )
    assert "4:18" in report.key_moments[0].text


def test_roster_clock_after_a_death_clause_is_not_a_death_clock() -> None:
    report = _validate(
        "Around 3:49: your death was recorded while your team was already "
        "at a disadvantage, followed shortly by a 1v3 state at 3:47.",
        ["E143", "E149"],
    )
    assert "3:47" in report.key_moments[0].text


def test_from_to_interval_clocks_are_not_treated_as_death_clocks() -> None:
    report = _validate(
        "You stayed active through several long stretches between deaths, "
        "including from 3:39 to 2:57 remaining and from 2:48 to 1:52 remaining.",
        ["E166", "E268", "E304", "E427"],
    )
    assert "3:39" in report.key_moments[0].text
    assert "2:57" in report.key_moments[0].text


def test_explicit_death_at_an_interval_end_still_requires_death_evidence() -> None:
    message = _invalid(
        "You stayed alive from 4:18 to 3:49, then a death occurred at 4:18.",
        ["E112", "E143"],
    )
    assert "reason=death_not_on_cited_evidence" in message
    assert "temporal_expression=4:18" in message


def test_later_roster_clocks_in_a_death_sentence_stay_allowed() -> None:
    report = _validate(
        "At 3:49 remaining, you were recorded as dead; the roster then "
        "showed 2-versus-4 at 3:47.",
        ["E143", "E149"],
    )
    assert "3:47" in report.key_moments[0].text


def test_uncited_clock_remains_a_distinct_hud_clock_failure() -> None:
    message = _invalid(
        "A later life started at 1:54.",
        ["E112"],
    )
    assert "reason=match_time_not_on_cited_hud_clock" in message
    assert "reason=death_not_on_cited_evidence" not in message


def test_video_time_with_hud_clock_remains_a_distinct_failure() -> None:
    message = _invalid(
        "Ally control began at 62.0.",
        ["E112"],
    )
    assert "reason=unlabeled_time" in message
    labeled = _invalid(
        "Ally control began at video time 62.0 seconds.",
        ["E112"],
    )
    assert "reason=video_time_when_hud_clock_exists" in labeled
