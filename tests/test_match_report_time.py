"""Player-facing time validation against cited match evidence."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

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
    validate_match_coaching_report_for_publication,
)
from splatoon3_ai_coach.coach.match_report_time import extract_time_expressions


def _clock(display: str, seconds: int, video_time: float) -> EvidenceGameClock:
    return EvidenceGameClock(
        seconds_remaining=seconds,
        display=display,
        observation_video_time=video_time,
        gap_seconds=0.0,
        source="timer_detection",
    )


def _ref(
    alias: str,
    *,
    anchor_time: float | None = None,
    start_earliest: float | None = None,
    end_latest: float | None = None,
    scenario_id: str | None = None,
    game_clock: EvidenceGameClock | None = None,
    source: Literal["segment", "situation", "sequence", "scenario"] = "situation",
) -> EvidenceRef:
    return EvidenceRef(
        alias=alias,
        source=source,
        track="zone_control" if source == "segment" else None,
        anchor_time=anchor_time,
        start_earliest=start_earliest,
        end_latest=end_latest,
        scenario_id=scenario_id,
        snapshot_times=[anchor_time] if anchor_time is not None else [],
        evidence_ids=[f"id-{alias}"],
        game_clock=game_clock,
    )


def _context(
    evidence: list[EvidenceRef],
    scenarios: list[dict[str, object]] | None = None,
) -> MatchCoachingContext:
    return MatchCoachingContext(
        analysis_id="time-test",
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
    summary: str = "The match evidence is thin.",
    advice: list[str] | None = None,
) -> dict[str, object]:
    return {
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "match_summary": summary,
        "key_moments": [
            {"text": text, "role": "observation", "evidence_aliases": aliases}
        ],
        "strengths": [],
        "improvement_opportunity": None,
        "supporting_evidence": aliases,
        "next_match_advice": list(advice or []),
        "knowledge_ids": [],
        "knowledge_grounding": "none",
        "limitations": [],
        "lens": "holistic",
    }


def _validate(
    payload: dict[str, object],
    context: MatchCoachingContext,
    *,
    alias_durations: dict[str, list[float]] | None = None,
) -> object:
    return validate_match_coaching_report(
        json.dumps(payload),
        context,
        alias_durations=alias_durations,
    )


def _hud_pair() -> MatchCoachingContext:
    return _context(
        [
            _ref(
                "E77",
                anchor_time=128.0,
                game_clock=_clock("2:08", 128, 128.0),
            ),
            _ref(
                "E78",
                start_earliest=128.5,
                source="segment",
                game_clock=None,
            ),
        ]
    )


def _invalid(
    payload: dict[str, object],
    context: MatchCoachingContext,
    *,
    alias_durations: dict[str, list[float]] | None = None,
) -> str:
    with pytest.raises(MatchReportValidationError) as caught:
        _validate(payload, context, alias_durations=alias_durations)
    return str(caught.value)


def _assert_diagnostic(
    message: str,
    *,
    statement: str,
    sentence: str,
    expression: str,
    aliases: str,
    expected: str,
    actual: str,
    reason: str,
) -> None:
    assert f"statement={statement}" in message
    assert f"sentence={sentence!r}" in message
    assert f"temporal_expression={expression}" in message
    assert f"cited_aliases={aliases}" in message
    assert f"expected_evidence={expected}" in message
    assert actual in message
    assert f"reason={reason}" in message


def test_cited_hud_display_is_accepted() -> None:
    report = _validate(
        _payload("With 2:08 remaining, the player loses control of the zone.", ["E77"]),
        _hud_pair(),
    )
    assert report.key_moments[0].text.startswith("With 2:08 remaining")


def test_partial_validation_withholds_only_the_unsupported_sentence() -> None:
    result = validate_match_coaching_report_for_publication(
        json.dumps(
            _payload(
                "With 2:08 remaining, the player lost control. "
                "At 1:42, the player recovered.",
                ["E77"],
            )
        ),
        _hud_pair(),
    )

    assert result.outcome == "report_partial"
    assert result.report is not None
    assert result.report.key_moments[0].text == (
        "With 2:08 remaining, the player lost control."
    )
    assert len(result.rejections) == 1
    assert result.rejections[0].statement_site == "key_moments[0]"
    assert result.rejections[0].sentence_index == 1


def test_multi_alias_sentence_needs_one_cited_clock() -> None:
    report = _validate(
        _payload(
            "With 2:08 remaining, the player loses control of the zone.",
            ["E77", "E78"],
        ),
        _hud_pair(),
    )
    assert report.key_moments[0].evidence_aliases == ["E77", "E78"]


def test_cited_interval_accepts_clock_inside_segment_bounds() -> None:
    context = _context(
        [
            _ref(
                "E256",
                start_earliest=90.5,
                end_latest=92.0,
                source="segment",
                game_clock=_clock("3:45", 225, 90.5),
            ),
            _ref(
                "E258",
                start_earliest=92.0,
                end_latest=92.0,
                source="segment",
                game_clock=_clock("3:44", 224, 92.0),
            ),
            _ref(
                "E300",
                start_earliest=95.0,
                end_latest=95.0,
                source="segment",
                game_clock=_clock("3:41", 221, 95.0),
            ),
        ]
    )
    report = _validate(
        _payload("A neutral interval ran around 3:45 to 3:44.", ["E256"]),
        context,
    )
    assert "3:44" in report.key_moments[0].text

    message = _invalid(
        _payload("A neutral interval ran around 3:45 to 3:41.", ["E256"]),
        context,
    )
    assert "statement=key_moments[0]" in message
    assert "temporal_expression=3:41" in message
    assert "reason=match_time_not_on_cited_hud_clock" in message


def test_uncited_hud_clock_does_not_support_the_sentence() -> None:
    sentence = "With 2:08 remaining, the zone changed."
    message = _invalid(
        _payload(sentence, ["E78"]),
        _context(
            [
                _ref(
                    "E77",
                    anchor_time=128.0,
                    game_clock=_clock("2:08", 128, 128.0),
                ),
                _ref("E78", anchor_time=140.0, game_clock=None),
            ]
        ),
    )
    _assert_diagnostic(
        message,
        statement="key_moments[0]",
        sentence=sentence,
        expression="2:08",
        aliases="E78",
        expected=(
            "cited alias with game_clock.display or seconds_remaining matching 2:08"
        ),
        actual="E78(anchor_time=140.0, start_earliest=None, game_clock.display=None",
        reason="match_time_not_on_cited_hud_clock",
    )


def test_labeled_video_time_is_rejected_when_hud_clock_exists() -> None:
    sentence = "At video time 128.0 seconds, the zone changed."
    message = _invalid(_payload(sentence, ["E77"]), _hud_pair())
    _assert_diagnostic(
        message,
        statement="key_moments[0]",
        sentence=sentence,
        expression="128.0",
        aliases="E77",
        expected="HUD clock of the cited alias that owns this video timestamp",
        actual="E77(anchor_time=128.0, start_earliest=None, game_clock.display=2:08",
        reason="video_time_when_hud_clock_exists",
    )


def test_unlabeled_video_time_is_rejected() -> None:
    sentence = "At 128.0 seconds, the zone changed."
    message = _invalid(_payload(sentence, ["E77"]), _hud_pair())
    _assert_diagnostic(
        message,
        statement="key_moments[0]",
        sentence=sentence,
        expression="128.0",
        aliases="E77",
        expected="HUD display 2:08",
        actual="E77(anchor_time=128.0, start_earliest=None, game_clock.display=2:08",
        reason="unlabeled_time",
    )


def test_labeled_video_time_is_accepted_when_clock_is_null() -> None:
    context = _context([_ref("E1", anchor_time=35.0, game_clock=None)])
    report = _validate(
        _payload("At video time 35.0 seconds, the count was even.", ["E1"]),
        context,
    )
    assert "video time 35.0" in report.key_moments[0].text


def test_sibling_hud_clock_does_not_block_null_clock_video_time() -> None:
    context = _context(
        [
            _ref(
                "E77",
                anchor_time=128.0,
                game_clock=_clock("2:08", 128, 128.0),
            ),
            _ref("E90", anchor_time=93.5, game_clock=None),
        ]
    )
    report = _validate(
        _payload(
            "At video time 93.5 seconds, the map overlay was present.",
            ["E77", "E90"],
        ),
        context,
    )
    assert "93.5" in report.key_moments[0].text


def test_duration_is_not_treated_as_a_timestamp() -> None:
    context = _context(
        [
            _ref(
                "E1",
                anchor_time=87.0,
                scenario_id="death_episode:87.000",
                game_clock=_clock("3:41", 221, 87.0),
            )
        ],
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


@pytest.mark.parametrize(
    ("text", "accepted"),
    [
        ("With 35 seconds remaining, the player was splatted.", True),
        ("With 0:35 remaining, the player was splatted.", True),
        ("At 35.0 seconds, the player was splatted.", False),
        ("At video time 35.0 seconds, the player was splatted.", False),
    ],
)
def test_coincidence_uses_hud_provenance(text: str, accepted: bool) -> None:
    context = _context(
        [
            _ref(
                "E1",
                anchor_time=35.0,
                game_clock=_clock("0:35", 35, 35.0),
            )
        ]
    )
    payload = _payload(text, ["E1"])
    if accepted:
        report = _validate(payload, context)
        assert report.key_moments[0].text == text
        return
    message = _invalid(payload, context)
    assert "statement=key_moments[0]" in message
    assert f"sentence={text!r}" in message
    assert "cited_aliases=E1" in message
    assert "reason=" in message


def test_summary_time_uses_supporting_evidence() -> None:
    context = _hud_pair()
    payload = _payload(
        "The zone changed.",
        ["E77"],
        summary="With 2:08 remaining, control changed.",
    )
    report = _validate(payload, context)
    assert "2:08" in report.match_summary


def test_summary_match_time_accepts_any_context_evidence_clock() -> None:
    context = _context(
        [
            _ref("E326", anchor_time=154.0, game_clock=_clock("0:43", 43, 154.0)),
            _ref("E330", anchor_time=154.5, game_clock=_clock("0:42", 42, 154.5)),
        ]
    )
    payload = _payload(
        "You were down in numbers.",
        ["E326"],
        summary="Your team played 1v4 at 0:42.",
    )
    report = _validate(payload, context)
    assert "0:42" in report.match_summary


def test_summary_match_time_rejects_unobserved_clock() -> None:
    context = _hud_pair()
    message = _invalid(
        _payload(
            "The zone changed.",
            ["E77"],
            summary="With 1:23 remaining, control changed.",
        ),
        context,
    )
    assert "statement=match_summary" in message
    assert "temporal_expression=1:23" in message
    assert "reason=match_time_not_on_cited_hud_clock" in message


def test_next_match_advice_skips_observed_match_time_check() -> None:
    context = _context(
        [_ref("E215", anchor_time=180.5, game_clock=_clock("0:22", 22, 180.5))]
    )
    report = _validate(
        _payload(
            "You were down in numbers.",
            ["E215"],
            advice=["At 30 seconds remaining, switch your priority to survival."],
        ),
        context,
    )
    assert "30 seconds remaining" in report.next_match_advice[0]

    message = _invalid(
        _payload(
            "You were down in numbers.",
            ["E215"],
            advice=["At 180.5 seconds, play safe."],
        ),
        context,
    )
    assert "statement=next_match_advice[0]" in message
    assert "reason=unlabeled_time" in message


@pytest.mark.parametrize(
    ("phrase", "expected_seconds"),
    [
        ("With about 30 seconds or less remaining, reject isolated engagements.", 30.0),
        ("With 30 seconds or fewer remaining, stay alive.", 30.0),
        ("With 30 seconds or more remaining, look for a coordinated push.", 30.0),
        ("With 30 seconds or under remaining, stay alive.", 30.0),
        ("With 30 seconds left, hold position.", 30.0),
        ("With about 30 seconds or less left, stay alive.", 30.0),
        ("With 1 second remaining, contest the zone.", 1.0),
    ],
)
def test_qualified_seconds_remaining_is_match_time_not_duration(
    phrase: str, expected_seconds: float
) -> None:
    expressions = extract_time_expressions(phrase)
    assert [(e.kind, e.seconds) for e in expressions] == [
        ("match_time", expected_seconds)
    ]
    context = _context(
        [_ref("E215", anchor_time=180.5, game_clock=_clock("0:22", 22, 180.5))]
    )
    report = _validate(
        _payload("You were down in numbers.", ["E215"], advice=[phrase]),
        context,
    )
    assert report.next_match_advice == [phrase]

    message = _invalid(_payload(phrase, ["E215"]), context)
    assert "reason=match_time_not_on_cited_hud_clock" in message


def test_multi_timestamp_statement_requires_alias_for_every_clock() -> None:
    context = _context(
        [
            _ref("E126", anchor_time=54.0, game_clock=_clock("4:24", 264, 54.0)),
            _ref("E210", anchor_time=75.0, game_clock=_clock("4:03", 243, 75.0)),
        ]
    )
    context = context.model_copy(
        update={
            "situations": [
                {
                    "anchor_time": 54.0,
                    "facets": {"lifecycle": "dead"},
                    "provenance": {"evidence_ids": ["id-E126"]},
                },
                {
                    "anchor_time": 75.0,
                    "facets": {"lifecycle": "dead"},
                    "provenance": {"evidence_ids": ["id-E210"]},
                },
            ]
        }
    )
    text = "Deaths occurred at 4:24 while 3-versus-4 and at 4:03 while 3-versus-4."
    assert "reason=match_time_not_on_cited_hud_clock" in _invalid(
        _payload(text, ["E210"]), context
    )
    report = _validate(_payload(text, ["E126", "E210"]), context)
    assert report.key_moments[0].text == text


def test_report_without_times_is_accepted() -> None:
    report = _validate(
        _payload("The zone changed after the opening contest.", ["E77"]),
        _hud_pair(),
    )
    assert report.key_moments[0].text.startswith("The zone changed")


def test_classifier_separates_duration_from_unlabeled_time() -> None:
    duration = extract_time_expressions("The recovery lasted 128.0 seconds.")
    unlabeled = extract_time_expressions("At 128.0 seconds, the zone changed.")
    assert [item.kind for item in duration] == ["duration"]
    assert [item.kind for item in unlabeled] == ["unlabeled_time"]


@pytest.mark.parametrize(
    "text",
    [
        "The next recorded state was 2-versus-3, followed by 1-versus-3 and 1-versus-2.",
        "The count moved from 2-versus-3 to 1-versus-3.",
        "The team played 1v3 after the trade.",
        "The team played 2v3 after the trade.",
        "The recorded state was followed by 1v3.",
        "The recorded state was followed by 2v3.",
    ],
)
def test_player_count_expressions_are_not_timestamps(text: str) -> None:
    assert extract_time_expressions(text) == []
    report = _validate(_payload(text, ["E77"]), _hud_pair())
    assert report.key_moments[0].text == text


def test_by_clock_display_remains_match_time() -> None:
    expressions = extract_time_expressions("The zone changed by 1:42.")
    assert [(item.kind, item.token) for item in expressions] == [("match_time", "1:42")]
    context = _context(
        [_ref("E1", anchor_time=198.0, game_clock=_clock("1:42", 102, 198.0))]
    )
    report = _validate(_payload("The zone changed by 1:42.", ["E1"]), context)
    assert "1:42" in report.key_moments[0].text


def test_uncited_later_control_clock_still_fails_strict_check() -> None:
    context = _context(
        [
            _ref(
                "E78",
                start_earliest=102.0,
                end_latest=105.0,
                source="segment",
                game_clock=_clock("4:42", 282, 102.0),
            ),
            _ref(
                "E224",
                start_earliest=142.0,
                end_latest=146.0,
                source="segment",
                game_clock=_clock("4:02", 242, 142.0),
            ),
        ]
    )
    message = _invalid(
        _payload(
            "That control continued through 4:02.",
            ["E78"],
        ),
        context,
    )
    assert "temporal_expression=4:02" in message
    assert "reason=match_time_not_on_cited_hud_clock" in message


@pytest.mark.parametrize(
    "text",
    [
        "Ahead by 1 player.",
        "Ahead by 10 points.",
        "At 3 alive the team held.",
        "Around 4 players were alive.",
        "The count was 4 vs. 3 and then 2 vs. 3.",
        "The count was 4 v. 3.",
        "A 3-on-4 situation followed.",
        "Ink was at 100% here.",
        "A 1.5x multiplier applied.",
    ],
)
def test_counts_scores_and_roster_states_are_not_timestamps(text: str) -> None:
    found = extract_time_expressions(text)
    assert [i for i in found if i.kind == "unlabeled_time"] == []


@pytest.mark.parametrize(
    ("text", "tokens"),
    [
        ("The opponents held the zone from 115.0 to 128.5.", ["115.0", "128.5"]),
        ("The opponents held the zone between 115.0 and 128.5.", ["115.0", "128.5"]),
        ("Control held during 133.5-138.5.", ["133.5", "138.5"]),
        ("Control held around 133.5-138.5.", ["133.5", "138.5"]),
        ("Control held until 138.5.", ["138.5"]),
        ("It happened at 133.5s.", ["133.5"]),
        ("The control start was 133.5.", ["133.5"]),
        ("Control (133.5) began.", ["133.5"]),
        ("From 115 to 128 the opponents held the zone.", ["115", "128"]),
    ],
)
def test_raw_video_seconds_are_unlabeled_time_whatever_the_lead_in(
    text: str, tokens: list[str]
) -> None:
    found = extract_time_expressions(text)
    assert [i.token for i in found if i.kind == "unlabeled_time"] == tokens


def test_decimal_duration_and_integer_duration_range_stay_durations() -> None:
    assert [i.kind for i in extract_time_expressions("Respawn took 7.5 seconds.")] == [
        "duration"
    ]
    kinds = [i.kind for i in extract_time_expressions("It took 8 to 10 seconds.")]
    assert "unlabeled_time" not in kinds


def test_video_time_run_does_not_swallow_a_following_count() -> None:
    found = [
        (i.kind, i.token)
        for i in extract_time_expressions(
            "At video time 133.5, 3 players were alive and 4 remained."
        )
    ]
    assert found == [("video_time", "133.5")]


@pytest.mark.parametrize(
    "label", ["video second", "video-time", "video timestamp", "video time"]
)
def test_video_time_label_spellings_are_labeled_and_hud_gated(label: str) -> None:
    context = _context(
        [
            _ref(
                "E1",
                start_earliest=133.5,
                end_latest=138.5,
                source="segment",
                game_clock=_clock("3:05", 185, 133.5),
            )
        ]
    )
    text = f"Control began at {label} 133.5."
    expressions = extract_time_expressions(text)
    assert [(i.kind, i.token) for i in expressions] == [("video_time", "133.5")]
    assert "reason=video_time_when_hud_clock_exists" in _invalid(
        _payload(text, ["E1"]), context
    )


def test_sentence_splitter_keeps_vs_period_inside_the_sentence() -> None:
    text = "The state moved from 4 vs. 3 to 2 vs. 3."
    assert extract_time_expressions(text) == []


def test_uncited_owner_alias_is_named_in_the_diagnostic() -> None:
    context = _context(
        [
            _ref("E1", anchor_time=10.0),
            _ref(
                "E2",
                start_earliest=133.5,
                end_latest=138.5,
                source="segment",
                game_clock=_clock("3:05", 185, 133.5),
            ),
        ]
    )
    message = _invalid(_payload("Control began around 133.5.", ["E1"]), context)
    assert "reason=unlabeled_time" in message
    assert "3:05 (E2, not cited)" in message


_ROOT = Path(__file__).resolve().parents[1]
_INKBLOT_CONTEXT = _ROOT / "evaluations/m7/formal/match_F/coach_match/context.json"
_INKBLOT_REPORT = _ROOT / "evaluations/m7/formal/match_F/coach_match/report.json"
_MINCEMEAT_CONTEXT = _ROOT / "evaluations/m7/formal/match_I/coach_match/context.json"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.skipif(
    not _INKBLOT_CONTEXT.is_file() or not _INKBLOT_REPORT.is_file(),
    reason="Inkblot evaluation artifacts are not in this tree",
)
def test_inkblot_stored_hud_report_stays_valid_and_unchanged() -> None:
    before = _sha256(_INKBLOT_REPORT)
    context = MatchCoachingContext.model_validate_json(_INKBLOT_CONTEXT.read_text())
    report = validate_match_coaching_report(_INKBLOT_REPORT.read_text(), context)
    assert "4:50" in report.match_summary
    assert _sha256(_INKBLOT_REPORT) == before


@pytest.mark.skipif(
    not _INKBLOT_CONTEXT.is_file(),
    reason="Inkblot evaluation context is not in this tree",
)
def test_inkblot_unlabeled_128_is_rejected_against_real_context() -> None:
    context = MatchCoachingContext.model_validate_json(_INKBLOT_CONTEXT.read_text())
    cited = next(
        item
        for item in context.evidence
        if item.anchor_time == 128.0 and item.game_clock is not None
    )
    sentence = "The fight was at 128.0."
    message = _invalid(_payload(sentence, [cited.alias]), context)
    assert "reason=unlabeled_time" in message
    assert cited.alias in message
    assert cited.game_clock is not None
    assert cited.game_clock.display is not None
    assert cited.game_clock.display in message


@pytest.mark.skipif(
    not _MINCEMEAT_CONTEXT.is_file(),
    reason="Mincemeat evaluation context is not in this tree",
)
def test_mincemeat_hud_times_from_real_context_are_accepted() -> None:
    context = MatchCoachingContext.model_validate_json(_MINCEMEAT_CONTEXT.read_text())
    early = next(
        item
        for item in context.evidence
        if item.game_clock is not None and item.game_clock.display == "4:48"
    )
    late = next(
        item
        for item in context.evidence
        if item.game_clock is not None and item.game_clock.display == "3:03"
    )
    payload = _payload(
        "With 4:48 remaining, zone control changed.",
        [early.alias],
        summary="With 3:03 remaining, the recorded sequence continued.",
    )
    payload["supporting_evidence"] = [early.alias, late.alias]
    report = _validate(payload, context)
    assert "4:48" in report.key_moments[0].text
    assert "3:03" in report.match_summary


@pytest.mark.parametrize(
    ("phrase", "expected"),
    [
        (
            "roughly 9.5, 9, and 8.5 seconds respectively before you became active again",
            [9.5, 9.0, 8.5],
        ),
        ("recoveries of 9, 8, and 7 seconds followed", [9.0, 8.0, 7.0]),
        ("the two gaps were 9.5 and 8.5 seconds", [9.5, 8.5]),
        ("either 9.5 or 8.5 seconds elapsed", [9.5, 8.5]),
    ],
)
def test_duration_list_extracts_all_members_as_durations(
    phrase: str, expected: list[float]
) -> None:
    expressions = extract_time_expressions(phrase)
    assert [(e.kind, e.seconds) for e in expressions] == [
        ("duration", value) for value in expected
    ]


def test_duration_list_accepted_only_when_every_value_supported() -> None:
    context = _context(
        [
            _ref(
                "E49",
                anchor_time=87.0,
                scenario_id="death:1",
                game_clock=_clock("3:49", 229, 87.0),
            ),
            _ref(
                "E110",
                anchor_time=139.0,
                scenario_id="death:2",
                game_clock=_clock("2:57", 177, 139.0),
            ),
            _ref(
                "E277",
                anchor_time=236.0,
                scenario_id="death:3",
                game_clock=_clock("1:20", 80, 236.0),
            ),
        ],
        scenarios=[
            {"scenario_id": "death:1", "death_episode": {"death_to_active_again": 9.5}},
            {"scenario_id": "death:2", "death_episode": {"death_to_active_again": 9.0}},
            {"scenario_id": "death:3", "death_episode": {"death_to_active_again": 8.5}},
        ],
    )
    sentence = (
        "Three eliminations occurred at 3:49, 2:57, and 1:20, with roughly "
        "9.5, 9, and 8.5 seconds respectively before you became active again; "
        "the first two were followed by especially severe 2v4, 1v3, or 2v3 states."
    )
    report = _validate(_payload(sentence, ["E49", "E110", "E277"]), context)
    assert "9.5, 9, and 8.5 seconds" in report.key_moments[0].text

    bad_sentence = sentence.replace("9.5, 9, and 8.5", "9.5, 11, and 8.5")
    message = _invalid(_payload(bad_sentence, ["E49", "E110", "E277"]), context)
    assert "temporal_expression=11" in message
    assert "reason=duration_not_on_cited_evidence" in message

    missing_alias = _invalid(
        _payload(
            "Recoveries lasted 9.5 and 8.5 seconds.",
            ["E49"],
        ),
        context,
    )
    assert "temporal_expression=8.5" in missing_alias
    assert "reason=duration_not_on_cited_evidence" in missing_alias


def test_duration_list_preserves_unlabeled_decimal_and_video_time_rejections() -> None:
    context = _context(
        [
            _ref("E1", anchor_time=42.5, scenario_id="d1"),
            _ref("E2", anchor_time=52.0, scenario_id="d2"),
        ],
        scenarios=[
            {"scenario_id": "d1", "death_episode": {"death_to_active_again": 9.5}},
            {"scenario_id": "d2", "death_episode": {"death_to_active_again": 8.5}},
        ],
    )
    # Unrelated bare decimal in a sentence containing a duration list is still rejected.
    msg = _invalid(
        _payload(
            "Gaps were 9.5 and 8.5 seconds, then play resumed at 42.5.",
            ["E1", "E2"],
        ),
        context,
    )
    assert "temporal_expression=42.5" in msg
    assert "reason=unlabeled_time" in msg

    # Lead-in preposition ("at") keeps the list as unlabeled timestamps, not durations.
    at_exprs = extract_time_expressions("Eliminations occurred at 9.5 and 8.5 seconds.")
    assert all(e.kind == "unlabeled_time" for e in at_exprs)
    assert [e.seconds for e in at_exprs] == [9.5, 8.5]

    # Explicit "video seconds" remains video_time, not duration.
    vid_exprs = extract_time_expressions(
        "Events occurred at 10.5 and 20.5 video seconds."
    )
    assert [(e.kind, e.seconds) for e in vid_exprs] == [
        ("video_time", 10.5),
        ("video_time", 20.5),
    ]

    # "seconds into the video" is not treated as a duration list.
    into_exprs = extract_time_expressions(
        "Events occurred 9.5 and 8.5 seconds into the video."
    )
    assert not any(e.kind == "duration" for e in into_exprs)


_H19_FOLLOWED_BY = "followed by 15.5 seconds of opponent control."
_H19_EXACT = (
    "At 2:35 remaining, you were eliminated while your team was already "
    "down a player; the roster then reached 1v4, followed by 15.5 seconds "
    "of opponent control."
)


def _h19_context() -> MatchCoachingContext:
    context = _context(
        [
            _ref(
                "E149",
                anchor_time=111.5,
                game_clock=_clock("2:35", 155, 111.5),
            ),
            _ref(
                "E154",
                anchor_time=113.0,
                game_clock=_clock("2:33", 153, 113.0),
            ),
            _ref(
                "E158",
                start_earliest=113.5,
                end_latest=129.0,
                source="segment",
                game_clock=_clock("2:32", 152, 113.5),
            ),
            _ref(
                "E147",
                start_earliest=90.0,
                end_latest=97.0,
                source="segment",
                game_clock=_clock("3:10", 190, 90.0),
            ),
        ]
    )
    return context.model_copy(
        update={
            "situations": [
                {
                    "anchor_time": 111.5,
                    "facets": {"lifecycle": "dead"},
                    "provenance": {"evidence_ids": ["id-E149"]},
                }
            ]
        }
    )


def test_followed_by_seconds_is_a_duration() -> None:
    found = extract_time_expressions(_H19_FOLLOWED_BY)
    assert [(item.kind, item.token) for item in found] == [("duration", "15.5")]


def test_followed_by_seconds_passes_when_cited_interval_has_that_duration() -> None:
    report = _validate(
        _payload(_H19_FOLLOWED_BY, ["E158"]),
        _h19_context(),
        alias_durations={"E158": [15.5], "E147": [7.0]},
    )
    assert report.key_moments[0].evidence_aliases == ["E158"]


def test_followed_by_seconds_rejects_when_supporting_alias_is_absent() -> None:
    message = _invalid(
        _payload(_H19_FOLLOWED_BY, ["E149"]),
        _h19_context(),
        alias_durations={"E158": [15.5], "E147": [7.0]},
    )
    assert "temporal_expression=15.5" in message
    assert "cited_aliases=E149" in message
    assert "reason=duration_not_on_cited_evidence" in message


def test_followed_by_seconds_rejects_a_different_cited_duration() -> None:
    message = _invalid(
        _payload(_H19_FOLLOWED_BY, ["E147"]),
        _h19_context(),
        alias_durations={"E158": [15.5], "E147": [7.0]},
    )
    assert "temporal_expression=15.5" in message
    assert "cited_aliases=E147" in message
    assert "reason=duration_not_on_cited_evidence" in message


def test_historical_h19_sentence_passes_only_with_cited_duration() -> None:
    report = _validate(
        _payload(_H19_EXACT, ["E149", "E154", "E158"]),
        _h19_context(),
        alias_durations={"E158": [15.5]},
    )
    assert "followed by 15.5 seconds" in report.key_moments[0].text

    message = _invalid(
        _payload(_H19_EXACT, ["E149", "E154"]),
        _h19_context(),
        alias_durations={"E158": [15.5]},
    )
    assert "reason=duration_not_on_cited_evidence" in message
    assert "temporal_expression=15.5" in message


def test_at_seconds_and_bare_video_timestamp_stay_unlabeled() -> None:
    at_seconds = extract_time_expressions("At 15.5 seconds, the zone changed.")
    bare = extract_time_expressions("The fight was at 15.5.")
    assert [(item.kind, item.token) for item in at_seconds] == [
        ("unlabeled_time", "15.5")
    ]
    assert [(item.kind, item.token) for item in bare] == [("unlabeled_time", "15.5")]


def test_lasted_for_seconds_wording_stays_a_duration() -> None:
    found = extract_time_expressions(
        "Opponent control began at 2:32 and lasted for 15.5 seconds."
    )
    assert [(item.kind, item.token) for item in found] == [
        ("match_time", "2:32"),
        ("duration", "15.5"),
    ]


def _duration_context() -> MatchCoachingContext:
    return _context(
        [
            _ref(
                "E166",
                start_earliest=138.5,
                end_latest=144.5,
                source="segment",
                game_clock=_clock("3:02", 182, 138.5),
            ),
            _ref(
                "E167",
                start_earliest=138.5,
                end_latest=152.5,
                source="segment",
                game_clock=_clock("3:02", 182, 138.5),
            ),
            _ref(
                "E103",
                start_earliest=98.5,
                end_latest=109.5,
                source="segment",
                game_clock=_clock("3:42", 222, 98.5),
            ),
            _ref(
                "E147",
                start_earliest=118.0,
                end_latest=125.0,
                source="segment",
                game_clock=_clock("3:22", 202, 118.0),
            ),
        ]
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ally control for 14 seconds", [("duration", "14")]),
        ("held it for 9.5 seconds", [("duration", "9.5")]),
        (
            "for 11 seconds from 3:42",
            [("duration", "11"), ("match_time", "3:42")],
        ),
        ("for 14 seconds remaining", [("match_time", "14 seconds remaining")]),
        ("At 14 seconds, the zone changed.", [("unlabeled_time", "14")]),
        ("The fight was at 15.5.", [("unlabeled_time", "15.5")]),
    ],
)
def test_for_seconds_contract_classifications(
    text: str, expected: list[tuple[str, str]]
) -> None:
    found = extract_time_expressions(text)
    assert [(item.kind, item.token) for item in found] == expected


def test_for_seconds_passes_when_any_cited_alias_has_that_duration() -> None:
    report = _validate(
        _payload("ally control for 14 seconds", ["E166", "E167"]),
        _duration_context(),
        alias_durations={"E166": [6.0], "E167": [14.0], "E147": [7.0]},
    )
    assert report.key_moments[0].evidence_aliases == ["E166", "E167"]


def test_for_seconds_rejects_when_cited_duration_is_absent() -> None:
    message = _invalid(
        _payload("ally control for 14 seconds", ["E166"]),
        _duration_context(),
        alias_durations={"E166": [6.0], "E167": [14.0]},
    )
    assert "temporal_expression=14" in message
    assert "cited_aliases=E166" in message
    assert "reason=duration_not_on_cited_evidence" in message


def test_for_seconds_rejects_a_different_cited_duration() -> None:
    message = _invalid(
        _payload("held it for 9.5 seconds", ["E147"]),
        _duration_context(),
        alias_durations={"E147": [7.0], "E167": [9.5]},
    )
    assert "temporal_expression=9.5" in message
    assert "cited_aliases=E147" in message
    assert "reason=duration_not_on_cited_evidence" in message


def test_for_seconds_from_clock_still_requires_cited_duration() -> None:
    report = _validate(
        _payload(
            "Earlier, your team also held ally control for 11 seconds from 3:42.",
            ["E103"],
        ),
        _duration_context(),
        alias_durations={"E103": [11.0]},
    )
    assert "for 11 seconds from 3:42" in report.key_moments[0].text

    message = _invalid(
        _payload(
            "Earlier, your team also held ally control for 11 seconds from 3:42.",
            ["E147"],
        ),
        _duration_context(),
        alias_durations={"E103": [11.0], "E147": [7.0]},
    )
    assert "reason=duration_not_on_cited_evidence" in message


def test_next_match_advice_excludes_instructional_for_seconds() -> None:
    report = _validate(
        _payload(
            "You were down in numbers.",
            ["E167"],
            advice=["Hold the zone for 10 seconds."],
        ),
        _duration_context(),
        alias_durations={"E167": [14.0]},
    )
    assert report.next_match_advice == ["Hold the zone for 10 seconds."]


def test_next_match_advice_still_checks_prior_duration_wording() -> None:
    message = _invalid(
        _payload(
            "You were down in numbers.",
            ["E167"],
            advice=["Hold the zone; ally control lasted 10 seconds."],
        ),
        _duration_context(),
        alias_durations={"E167": [14.0]},
    )
    assert "statement=next_match_advice[0]" in message
    assert "reason=duration_not_on_cited_evidence" in message


def test_bare_seconds_of_state_stays_unextracted() -> None:
    assert extract_time_expressions("16 seconds of opponent control") == []
    assert extract_time_expressions("14 seconds of opponent control") == []
