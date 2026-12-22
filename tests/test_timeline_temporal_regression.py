"""Temporal regression cases for the match-report timeline contract.

Positive and negative cases cover death/alive boundaries, multiple
death/respawn cycles, duration expressions, HUD-clock attribution, and
unsupported temporal claims. Stored historical artifacts are diagnostics
only; missing files skip.
"""

from __future__ import annotations

import json
from pathlib import Path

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
from splatoon3_ai_coach.coach.match_report_time import extract_time_expressions
from splatoon3_ai_coach.coach.match_timeline import (
    MatchTimeline,
    build_timeline_validation_context,
)

_REPO = Path(__file__).resolve().parents[1]
_DIAG = Path.home() / "Library/Application Support/s3-coach/diagnostics"


def _clock(display: str, seconds: int, video_time: float) -> EvidenceGameClock:
    return EvidenceGameClock(
        seconds_remaining=seconds,
        display=display,
        observation_video_time=video_time,
        gap_seconds=0.0,
        source="timer_detection",
    )


def _situation(
    alias: str,
    *,
    anchor_time: float,
    clock: EvidenceGameClock,
    evidence_id: str,
    lifecycle: str,
) -> tuple[EvidenceRef, dict[str, object]]:
    ref = EvidenceRef(
        alias=alias,
        source="situation",
        anchor_time=anchor_time,
        snapshot_times=[anchor_time],
        evidence_ids=[evidence_id],
        game_clock=clock,
    )
    situation = {
        "anchor_time": anchor_time,
        "facets": {"lifecycle": lifecycle},
        "provenance": {"evidence_ids": [evidence_id]},
    }
    return ref, situation


def _alive_segment(
    alias: str,
    *,
    start: float,
    end: float,
    clock: EvidenceGameClock,
) -> EvidenceRef:
    return EvidenceRef(
        alias=alias,
        source="segment",
        track="player_lifecycle",
        state="alive",
        start_earliest=start,
        end_latest=end,
        snapshot_times=[start, end],
        evidence_ids=[f"id-{alias}"],
        game_clock=clock,
    )


def _context(
    evidence: list[EvidenceRef],
    situations: list[dict[str, object]] | None = None,
    scenarios: list[dict[str, object]] | None = None,
) -> MatchCoachingContext:
    return MatchCoachingContext(
        analysis_id="temporal-regression",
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
        situations=list(situations or []),
        scenarios=list(scenarios or []),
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


def _validate(text: str, aliases: list[str], context: MatchCoachingContext) -> object:
    return validate_match_coaching_report(json.dumps(_payload(text, aliases)), context)


def _invalid(text: str, aliases: list[str], context: MatchCoachingContext) -> str:
    with pytest.raises(MatchReportValidationError) as caught:
        _validate(text, aliases, context)
    return str(caught.value)


def _clocked_situation(
    alias: str,
    anchor_time: float,
    display: str,
    seconds: int,
    evidence_id: str,
    lifecycle: str,
) -> tuple[EvidenceRef, dict[str, object]]:
    return _situation(
        alias,
        anchor_time=anchor_time,
        clock=_clock(display, seconds, anchor_time),
        evidence_id=evidence_id,
        lifecycle=lifecycle,
    )


def _lifecycle_evidence() -> tuple[list[EvidenceRef], list[dict[str, object]]]:
    pairs = [
        _clocked_situation("E143", 87.0, "3:49", 229, "dead-349", "dead"),
        _clocked_situation("E150", 87.0, "3:49", 229, "alive-349", "alive"),
        _clocked_situation("E171", 136.0, "3:39", 219, "dead-339", "dead"),
        _clocked_situation("E268", 139.0, "2:57", 177, "dead-257", "dead"),
        _clocked_situation("E270", 139.0, "2:57", 177, "alive-257", "alive"),
        _clocked_situation("E427", 203.5, "1:52", 112, "dead-152", "dead"),
        _clocked_situation("E120", 236.0, "1:20", 80, "alive-120", "alive"),
    ]
    interior = EvidenceRef(
        alias="E168",
        source="segment",
        track="special_gauge",
        state="ready",
        start_earliest=134.5,
        end_latest=135.5,
        snapshot_times=[134.5],
        evidence_ids=["id-E168"],
        game_clock=_clock("3:41", 221, 134.5),
    )
    evidence = [
        _alive_segment("E96", start=96.5, end=135.5, clock=_clock("4:19", 259, 96.5)),
        interior,
        _alive_segment("E166", start=148.0, end=160.0, clock=_clock("3:39", 219, 148.0)),
        _alive_segment("E304", start=170.0, end=203.0, clock=_clock("2:48", 168, 170.0)),
        *[ref for ref, _situation_row in pairs],
    ]
    return evidence, [row for _ref, row in pairs]


def _lifecycle_context() -> MatchCoachingContext:
    evidence, situations = _lifecycle_evidence()
    return _context(evidence, situations=situations)


def test_alive_stretch_accepts_clock_inside_cited_interval() -> None:
    report = _validate(
        "You stayed active from 4:19 to 3:41 remaining.",
        ["E96"],
        _lifecycle_context(),
    )
    assert "3:41" in report.key_moments[0].text


def test_death_onset_clock_is_not_the_alive_stretch_end() -> None:
    message = _invalid(
        "You stayed active from 4:19 to 3:39 remaining.",
        ["E96"],
        _lifecycle_context(),
    )
    assert "temporal_expression=3:39" in message
    assert "reason=match_time_not_on_cited_hud_clock" in message


def test_citing_the_death_alias_supports_the_named_death_clock() -> None:
    report = _validate(
        "You stayed active from 4:19 to 3:39 remaining.",
        ["E96", "E171"],
        _lifecycle_context(),
    )
    assert report.key_moments[0].evidence_aliases == ["E96", "E171"]


def test_alive_clock_does_not_support_a_death_at_that_clock() -> None:
    message = _invalid(
        "A death occurred at 3:39 remaining.",
        ["E166"],
        _lifecycle_context(),
    )
    assert "reason=death_not_on_cited_evidence" in message
    assert "temporal_expression=3:39" in message


def test_cited_death_observation_supports_death_at_clock() -> None:
    report = _validate(
        "A death occurred at 3:39 remaining.",
        ["E171"],
        _lifecycle_context(),
    )
    assert "3:39" in report.key_moments[0].text


def test_two_from_to_cycles_are_interval_clocks_not_death_claims() -> None:
    report = _validate(
        "You stayed active from 3:39 to 2:57 remaining and from 2:48 to 1:52 remaining.",
        ["E166", "E268", "E304", "E427"],
        _lifecycle_context(),
    )
    assert "2:57" in report.key_moments[0].text
    assert "1:52" in report.key_moments[0].text


def test_explicit_death_after_an_interval_still_needs_death_evidence() -> None:
    message = _invalid(
        "You stayed alive from 3:39 to 2:57, then a death occurred at 3:49.",
        ["E166", "E268", "E150"],
        _lifecycle_context(),
    )
    assert "reason=death_not_on_cited_evidence" in message
    assert "temporal_expression=3:49" in message


def test_second_death_in_a_cycle_requires_its_own_cited_death() -> None:
    message = _invalid(
        "Deaths occurred at 3:49 and at 2:57.",
        ["E143", "E270"],
        _lifecycle_context(),
    )
    assert "reason=death_not_on_cited_evidence" in message
    assert "temporal_expression=2:57" in message


def test_recovery_clocks_after_deaths_are_not_death_clocks() -> None:
    report = _validate(
        "After each documented death, you became active again by 3:39.",
        ["E143", "E166"],
        _lifecycle_context(),
    )
    assert "3:39" in report.key_moments[0].text


def _h12_context() -> MatchCoachingContext:
    refs = []
    situations = []
    for alias, anchor, display, seconds, evidence_id, scenario_id in (
        ("E49", 87.0, "3:49", 229, "dead-349", "death:1"),
        ("E110", 139.0, "2:57", 177, "dead-257", "death:2"),
        ("E277", 236.0, "1:20", 80, "dead-120", "death:3"),
    ):
        ref, situation = _situation(
            alias,
            anchor_time=anchor,
            clock=_clock(display, seconds, anchor),
            evidence_id=evidence_id,
            lifecycle="dead",
        )
        refs.append(ref.model_copy(update={"scenario_id": scenario_id}))
        situations.append(situation)
    return _context(
        refs,
        situations=situations,
        scenarios=[
            {"scenario_id": "death:1", "death_episode": {"death_to_active_again": 9.5}},
            {"scenario_id": "death:2", "death_episode": {"death_to_active_again": 9.0}},
            {"scenario_id": "death:3", "death_episode": {"death_to_active_again": 8.5}},
        ],
    )


_H12_SENTENCE = (
    "three eliminations at 3:49, 2:57, and 1:20, with roughly 9.5, 9, and "
    "8.5 seconds respectively before active again."
)


def test_h12_recovery_durations_pass_when_cited_episodes_carry_them() -> None:
    report = _validate(_H12_SENTENCE, ["E49", "E110", "E277"], _h12_context())
    assert "9.5, 9, and 8.5 seconds" in report.key_moments[0].text


def test_h12_recovery_durations_fail_without_cited_episode_fields() -> None:
    message = _invalid(
        _H12_SENTENCE,
        ["E150", "E270", "E120"],
        _lifecycle_context(),
    )
    assert "reason=duration_not_on_cited_evidence" in message


def _zone_segment(end: float) -> MatchCoachingContext:
    return _context(
        [
            EvidenceRef(
                alias="E158",
                source="segment",
                track="zone_control",
                state="opponent_control",
                start_earliest=113.5,
                end_latest=end,
                snapshot_times=[113.5, end],
                evidence_ids=["id-E158"],
                game_clock=_clock("2:32", 152, 113.5),
            )
        ]
    )


def test_followed_by_duration_requires_cited_matching_interval() -> None:
    found = extract_time_expressions("followed by 15.5 seconds of opponent control.")
    assert [(item.kind, item.token) for item in found] == [("duration", "15.5")]
    report = _validate(
        "followed by 15.5 seconds of opponent control.",
        ["E158"],
        _zone_segment(129.0),
    )
    assert "15.5" in report.key_moments[0].text
    message = _invalid(
        "followed by 15.5 seconds of opponent control.",
        ["E158"],
        _zone_segment(120.5),
    )
    assert "reason=duration_not_on_cited_evidence" in message


def test_isolated_seconds_of_state_stays_unextracted() -> None:
    assert extract_time_expressions("16 seconds of opponent control") == []
    assert extract_time_expressions("15.5 seconds of opponent control") == []


def test_uncited_hud_clock_is_rejected() -> None:
    context = _context(
        [
            _situation(
                "E116",
                anchor_time=100.0,
                clock=_clock("3:36", 216, 100.0),
                evidence_id="roster-336",
                lifecycle="alive",
            )[0],
            _situation(
                "E167",
                anchor_time=125.5,
                clock=_clock("3:11", 191, 125.5),
                evidence_id="roster-311",
                lifecycle="alive",
            )[0],
        ]
    )
    message = _invalid(
        "The roster reached 4v2 at 3:11 remaining.",
        ["E116"],
        context,
    )
    assert "reason=match_time_not_on_cited_hud_clock" in message
    report = _validate(
        "The roster reached 4v2 at 3:11 remaining.",
        ["E167"],
        context,
    )
    assert "3:11" in report.key_moments[0].text


def test_remaining_wording_and_display_are_match_time() -> None:
    remaining = extract_time_expressions("with 12 seconds remaining")
    display = extract_time_expressions("at 0:12")
    unlabeled = extract_time_expressions("at 12 seconds")
    assert [(item.kind, item.token) for item in remaining] == [
        ("match_time", "12 seconds remaining")
    ]
    assert [(item.kind, item.token) for item in display] == [("match_time", "0:12")]
    assert [(item.kind, item.token) for item in unlabeled] == [("unlabeled_time", "12")]


def test_unlabeled_at_seconds_is_rejected_even_when_hud_clock_exists() -> None:
    context = _context(
        [
            EvidenceRef(
                alias="E228",
                source="segment",
                track="roster",
                state="3v4",
                start_earliest=183.0,
                end_latest=188.5,
                snapshot_times=[183.0],
                evidence_ids=["id-E228"],
                game_clock=_clock("0:12", 12, 183.0),
            )
        ]
    )
    message = _invalid(
        "The team was at a 3-versus-4 disadvantage at 12 seconds.",
        ["E228"],
        context,
    )
    assert "reason=unlabeled_time" in message
    report = _validate(
        "The team was at a 3-versus-4 disadvantage with 12 seconds remaining.",
        ["E228"],
        context,
    )
    assert "12 seconds remaining" in report.key_moments[0].text


def test_video_time_is_rejected_when_cited_alias_has_hud_clock() -> None:
    context = _context(
        [
            EvidenceRef(
                alias="E75",
                source="segment",
                track="zone_control",
                state="ally_control",
                start_earliest=44.5,
                end_latest=54.0,
                snapshot_times=[44.5, 54.0],
                evidence_ids=["id-E75"],
                game_clock=_clock("4:27", 267, 44.5),
            )
        ]
    )
    labeled = _invalid(
        "Ally control began at video time 44.5.",
        ["E75"],
        context,
    )
    assert "reason=video_time_when_hud_clock_exists" in labeled
    report = _validate("Ally control began at 4:27.", ["E75"], context)
    assert "4:27" in report.key_moments[0].text


def _load_id_pool(context_path: Path) -> MatchCoachingContext:
    return MatchCoachingContext.model_validate_json(context_path.read_text())


def _load_timeline(
    timeline_path: Path, context_path: Path
) -> tuple[MatchCoachingContext, dict[str, list[float]], dict]:
    timeline = MatchTimeline.model_validate_json(timeline_path.read_text())
    context = MatchCoachingContext.model_validate_json(context_path.read_text())
    return build_timeline_validation_context(timeline, context)


def _stored_validate(
    raw: str,
    context: MatchCoachingContext,
    *,
    alias_durations: dict[str, list[float]] | None = None,
    alias_end_clocks: dict | None = None,
) -> object:
    return validate_match_coaching_report(
        raw,
        context,
        alias_durations=alias_durations,
        alias_end_clocks=alias_end_clocks,
    )


_FR_ES = _REPO / "evaluations/fr_es_1080p_live_20261219"
_FR1_RAW = _FR_ES / "preserved_diagnostics/fr_1/raw.txt"
_FR1_CTX = _FR_ES / "fr_1/coach_match/context.json"
_FR2_RAW = _FR_ES / "preserved_diagnostics/fr_2/raw.txt"
_FR2_CTX = _FR_ES / "fr_2/coach_match/context.json"
_ES2_RAW = _FR_ES / "preserved_diagnostics/es_2/raw.txt"
_ES2_CTX = _FR_ES / "es_2/coach_match/context.json"
_H14_RAW = _DIAG / "4ecc8bba662e0e52d089891a837d14f9.raw.txt"
_H14_CTX = (
    _REPO
    / "evaluations/timeline_rejection_reliability_20261219/recurrence_20261219"
    / "H14_match_G/coach_match/context.json"
)
_H14_TL = (
    _REPO
    / "evaluations/timeline_rejection_reliability_20261219/recurrence_20261219"
    / "H14_match_G/coach_match/timeline.json"
)
_MATCH_D_RAW = _DIAG / "e13684953e06cbb2d1872eea970d8d1f.raw.txt"
_MATCH_D_CTX = (
    _REPO
    / "evaluations/current_path_qa_narrowed_rerun_20261221/match_D/coach_match"
    / "context.json"
)
_H12_TL = (
    _REPO
    / "evaluations/m7_timeline_comparison_20261218/from_frozen/match_D/coach_match"
    / "timeline.json"
)
_H12_CTX = (
    _REPO
    / "evaluations/m7_timeline_comparison_20261218/from_frozen/match_D/coach_match"
    / "context.json"
)
_H19_TL = (
    _REPO
    / "evaluations/sequence_prompt_ja_blind_20261219/match_1/timeline_v1/coach_match"
    / "timeline.json"
)
_H19_CTX = (
    _REPO
    / "evaluations/sequence_prompt_ja_blind_20261219/match_1/timeline_v1/coach_match"
    / "context.json"
)


@pytest.mark.skipif(
    not _FR1_RAW.is_file() or not _FR1_CTX.is_file(),
    reason="fr_1 stored artifacts are not in this tree",
)
def test_stored_fr1_completion_still_fails_uncited_death_clock() -> None:
    with pytest.raises(MatchReportValidationError) as caught:
        _stored_validate(_FR1_RAW.read_text(), _load_id_pool(_FR1_CTX))
    message = str(caught.value)
    assert "temporal_expression=3:39" in message
    assert "reason=match_time_not_on_cited_hud_clock" in message


@pytest.mark.skipif(
    not _FR2_RAW.is_file() or not _FR2_CTX.is_file(),
    reason="fr_2 stored artifacts are not in this tree",
)
def test_stored_fr2_completion_now_validates() -> None:
    report = _stored_validate(_FR2_RAW.read_text(), _load_id_pool(_FR2_CTX))
    assert "17-second" in report.match_summary


@pytest.mark.skipif(
    not _ES2_RAW.is_file() or not _ES2_CTX.is_file(),
    reason="es_2 stored artifacts are not in this tree",
)
def test_stored_es2_completion_still_fails_unlabeled_twelve() -> None:
    with pytest.raises(MatchReportValidationError) as caught:
        _stored_validate(_ES2_RAW.read_text(), _load_id_pool(_ES2_CTX))
    message = str(caught.value)
    assert "temporal_expression=12" in message
    assert "reason=unlabeled_time" in message


@pytest.mark.skipif(
    not _H14_RAW.is_file() or not _H14_CTX.is_file() or not _H14_TL.is_file(),
    reason="H14 recurrence artifacts are not in this tree",
)
def test_stored_h14_recurrence_still_fails_uncited_311() -> None:
    context, durations, end_clocks = _load_timeline(_H14_TL, _H14_CTX)
    with pytest.raises(MatchReportValidationError) as caught:
        _stored_validate(
            _H14_RAW.read_text(),
            context,
            alias_durations=durations,
            alias_end_clocks=end_clocks,
        )
    message = str(caught.value)
    assert "temporal_expression=3:11" in message
    assert "reason=match_time_not_on_cited_hud_clock" in message


@pytest.mark.skipif(
    not _MATCH_D_RAW.is_file() or not _MATCH_D_CTX.is_file(),
    reason="match_D interval completion is not in this tree",
)
def test_stored_match_d_interval_completion_now_validates() -> None:
    report = _stored_validate(_MATCH_D_RAW.read_text(), _load_id_pool(_MATCH_D_CTX))
    assert "from 3:39 to 2:57 remaining" in report.strengths[0].text


@pytest.mark.skipif(
    not _H12_TL.is_file() or not _H12_CTX.is_file(),
    reason="H12 stored artifacts are not in this tree",
)
def test_stored_h12_logged_sentence_is_supported_by_cited_episodes() -> None:
    context, durations, end_clocks = _load_timeline(_H12_TL, _H12_CTX)
    payload = _payload(_H12_SENTENCE, ["E49", "E110", "E277"])
    report = _stored_validate(
        json.dumps(payload),
        context,
        alias_durations=durations,
        alias_end_clocks=end_clocks,
    )
    assert "9.5, 9, and 8.5 seconds" in report.key_moments[0].text


@pytest.mark.skipif(
    not _H19_TL.is_file() or not _H19_CTX.is_file(),
    reason="H19 stored artifacts are not in this tree",
)
def test_stored_h19_logged_sentence_passes_with_cited_duration() -> None:
    context, durations, end_clocks = _load_timeline(_H19_TL, _H19_CTX)
    sentence = (
        "At 2:35 remaining, you were eliminated while your team was already "
        "down a player; the roster then reached 1v4, followed by 15.5 seconds "
        "of opponent control."
    )
    payload = _payload(sentence, ["E149", "E154", "E158"])
    report = _stored_validate(
        json.dumps(payload),
        context,
        alias_durations=durations,
        alias_end_clocks=end_clocks,
    )
    assert "followed by 15.5 seconds" in report.key_moments[0].text
