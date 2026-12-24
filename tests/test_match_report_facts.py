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
                alias="E150",
                source="segment",
                track="roster",
                state="2v3",
                start_earliest=87.0,
                end_latest=88.0,
                snapshot_times=[87.0],
                evidence_ids=["roster-349"],
                game_clock=_clock("3:49", 229, 87.0),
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


def test_survival_until_death_keeps_the_end_clock_and_drops_the_start() -> None:
    report = _validate(
        "You were alive from 4:18 until your 3:49 death.",
        ["E112", "E143"],
    )
    assert "4:18" in report.key_moments[0].text
    assert "3:49" in report.key_moments[0].text


def test_survival_until_death_still_requires_the_death_clock() -> None:
    message = _invalid(
        "You were alive from 4:18 until your 3:49 death.",
        ["E112", "E150"],
    )
    assert "reason=death_not_on_cited_evidence" in message
    assert "temporal_expression=3:49" in message
    assert "temporal_expression=4:18" not in message


def test_survived_until_dying_at_clock_owns_the_death_clock() -> None:
    report = _validate(
        "You survived from 4:18 until dying at 3:49.",
        ["E112", "E143"],
    )
    assert "3:49" in report.key_moments[0].text


def test_survived_until_dying_does_not_bind_the_survival_start() -> None:
    message = _invalid(
        "You survived from 4:18 until dying at 3:49.",
        ["E112", "E150"],
    )
    assert "reason=death_not_on_cited_evidence" in message
    assert "temporal_expression=3:49" in message
    assert "temporal_expression=4:18" not in message


def test_without_dying_interval_clocks_are_not_death_clocks() -> None:
    report = _validate(
        "You stayed active from 3:39 to 2:57 without dying.",
        ["E166", "E268"],
    )
    assert "3:39" in report.key_moments[0].text
    assert "2:57" in report.key_moments[0].text


def test_avoid_dying_does_not_bind_a_nearby_alive_clock() -> None:
    report = _validate(
        "You stayed alive at 4:18 remaining to avoid dying.",
        ["E112"],
    )
    assert "4:18" in report.key_moments[0].text


def test_without_dying_does_not_bind_a_nearby_alive_clock() -> None:
    report = _validate(
        "You remained active at 4:18 remaining without dying.",
        ["E112"],
    )
    assert "4:18" in report.key_moments[0].text


def test_kept_from_dying_until_clock_is_not_a_death_clock() -> None:
    report = _validate(
        "You kept from dying until 4:18 remaining.",
        ["E112"],
    )
    assert "4:18" in report.key_moments[0].text


def test_dying_sequence_clock_is_not_a_death_clock() -> None:
    report = _validate(
        "The dying sequence ended at 4:18 remaining.",
        ["E112"],
    )
    assert "4:18" in report.key_moments[0].text


def test_risk_of_dying_does_not_bind_a_nearby_alive_clock() -> None:
    report = _validate(
        "There was a risk of dying at 4:18 remaining.",
        ["E112"],
    )
    assert "4:18" in report.key_moments[0].text


def test_remained_alive_until_death_at_clock_requires_death_evidence() -> None:
    report = _validate(
        "You remained alive until your death at 3:49.",
        ["E143"],
    )
    assert "3:49" in report.key_moments[0].text
    message = _invalid(
        "You remained alive until your death at 3:49.",
        ["E150"],
    )
    assert "reason=death_not_on_cited_evidence" in message
    assert "temporal_expression=3:49" in message


def test_wipeout_with_clock_is_not_an_elimination_clock() -> None:
    report = _validate(
        "You were eliminated twice, followed by a wipeout with 4:18 remaining.",
        ["E143", "E112"],
    )
    assert "4:18" in report.key_moments[0].text


def test_eliminated_with_clock_still_requires_death_evidence() -> None:
    message = _invalid(
        "You were eliminated with 4:18 remaining.",
        ["E112"],
    )
    assert "reason=death_not_on_cited_evidence" in message
    assert "temporal_expression=4:18" in message
    report = _validate(
        "You were eliminated with 3:49 remaining.",
        ["E143"],
    )
    assert "3:49" in report.key_moments[0].text


def test_alive_clock_still_cannot_support_a_named_death() -> None:
    message = _invalid(
        "A death occurred at 4:18.",
        ["E112"],
    )
    assert "reason=death_not_on_cited_evidence" in message
    assert "temporal_expression=4:18" in message


def test_roster_count_clocks_do_not_compete_with_a_nearby_death() -> None:
    report = _validate(
        "The clearest example is the 2v4 at 4:18, followed by 2v3 at 3:49 "
        "when you died and 0v3 by 3:47.",
        ["E112", "E143", "E149"],
    )
    assert "3:49" in report.key_moments[0].text


def test_ambiguous_unowned_clocks_are_not_assigned_to_a_death() -> None:
    message = _invalid(
        "You were recorded as dead while the clocks 3:49 remaining and "
        "4:31 remaining were observed.",
        ["E143", "E69"],
    )
    assert "reason=ambiguous_death_clock_ownership" in message
    assert "unambiguous ownership of a death clock" in message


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


_PRODUCTION_DEATH_SENTENCE = (
    "Protect your life more deliberately when your team is already ahead. "
    "The 4:11 death happened during a 3-versus-2 advantage, and the next "
    "observed state was even at 4:07; the records do not show why the death "
    "occurred, but preserving that life would have maintained your team’s "
    "available numbers during the favorable situation."
)


def _segment(
    alias: str,
    *,
    track: str,
    state: str,
    clock: EvidenceGameClock,
    start: float,
    end: float,
    evidence_id: str,
) -> EvidenceRef:
    return EvidenceRef(
        alias=alias,
        source="segment",
        track=track,
        state=state,
        start_earliest=start,
        end_latest=end,
        snapshot_times=[start],
        evidence_ids=[evidence_id],
        game_clock=clock,
    )


def _s3_ekqw3fug_context() -> MatchCoachingContext:
    return MatchCoachingContext(
        analysis_id="s3-ekqw3fug",
        battle_mode_id="rainmaker",
        stage_id="undertow_spillway",
        game_flow_sha256="abc",
        match={
            "domain_start": 18.0,
            "domain_end": None,
            "domain_end_reason": None,
            "battle_mode_id": "rainmaker",
            "stage_id": "undertow_spillway",
        },
        evidence=[
            _segment(
                "E84",
                track="roster",
                state="3v2",
                clock=_clock("4:15", 255, 62.5),
                start=62.5,
                end=68.5,
                evidence_id="roster-415",
            ),
            _segment(
                "E86",
                track="player_lifecycle",
                state="dead",
                clock=_clock("4:11", 251, 66.5),
                start=66.5,
                end=69.0,
                evidence_id="dead-411",
            ),
            _segment(
                "E99",
                track="roster",
                state="3v3",
                clock=_clock("4:07", 247, 70.5),
                start=70.5,
                end=73.5,
                evidence_id="roster-407",
            ),
        ],
    )


def _validate_against(
    text: str,
    aliases: list[str],
    context: MatchCoachingContext,
    *,
    site: str = "key_moments",
    death_timestamp_tolerance_seconds: int | None = None,
) -> object:
    payload = _payload(text, aliases)
    if site == "improvement_opportunity":
        payload["key_moments"] = []
        payload["improvement_opportunity"] = {
            "text": text,
            "role": "interpretation",
            "evidence_aliases": aliases,
        }
    return validate_match_coaching_report(
        json.dumps(payload),
        context,
        death_timestamp_tolerance_seconds=death_timestamp_tolerance_seconds,
    )


def test_established_death_keeps_its_clock_when_a_later_state_clock_appears() -> None:
    report = _validate_against(
        _PRODUCTION_DEATH_SENTENCE,
        ["E84", "E86", "E99"],
        _s3_ekqw3fug_context(),
        site="improvement_opportunity",
    )
    assert report.improvement_opportunity is not None
    assert "4:11" in report.improvement_opportunity.text
    assert "4:07" in report.improvement_opportunity.text


def test_unsupported_death_timestamp_is_still_rejected() -> None:
    try:
        _validate_against(
            "A death occurred at 4:07.",
            ["E84", "E86", "E99"],
            _s3_ekqw3fug_context(),
        )
    except MatchReportValidationError as exc:
        message = str(exc)
    else:
        raise AssertionError("expected MatchReportValidationError")
    assert "reason=death_not_on_cited_evidence" in message
    assert "temporal_expression=4:07" in message
    assert "cited_aliases=E84, E86, E99" in message


def test_anaphoric_death_does_not_excuse_a_new_death_clock() -> None:
    try:
        _validate_against(
            "The 4:11 death happened during a 3-versus-2 advantage, "
            "and the death occurred at 4:07.",
            ["E84", "E86", "E99"],
            _s3_ekqw3fug_context(),
        )
    except MatchReportValidationError as exc:
        message = str(exc)
    else:
        raise AssertionError("expected MatchReportValidationError")
    assert "reason=death_not_on_cited_evidence" in message
    assert "temporal_expression=4:07" in message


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


def _death_tolerance_context() -> MatchCoachingContext:
    return MatchCoachingContext(
        analysis_id="death-tolerance-test",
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
            _segment(
                "E218",
                track="player_lifecycle",
                state="dead",
                clock=_clock("3:19", 199, 121.5),
                start=121.5,
                end=124.0,
                evidence_id="dead-319",
            ),
            _segment(
                "E224",
                track="roster",
                state="0v3",
                clock=_clock("3:18", 198, 122.0),
                start=122.0,
                end=123.0,
                evidence_id="roster-318",
            ),
            _segment(
                "E240",
                track="player_lifecycle",
                state="dead",
                clock=_clock("3:14", 194, 126.5),
                start=126.5,
                end=129.0,
                evidence_id="dead-314",
            ),
            _segment(
                "E210",
                track="roster",
                state="2v3",
                clock=_clock("3:21", 201, 119.5),
                start=119.5,
                end=120.5,
                evidence_id="roster-321",
            ),
            _segment(
                "E230",
                track="roster",
                state="0v3",
                clock=_clock("3:16", 196, 124.0),
                start=124.0,
                end=125.0,
                evidence_id="roster-316",
            ),
            _segment(
                "E232",
                track="roster",
                state="0v3",
                clock=_clock("3:15", 195, 125.0),
                start=125.0,
                end=126.0,
                evidence_id="roster-315",
            ),
        ],
    )


def test_death_clock_within_three_seconds_is_allowed() -> None:
    report = _validate_against(
        "You died at 3:21 remaining.",
        ["E218", "E210"],
        _death_tolerance_context(),
    )
    assert "3:21" in report.key_moments[0].text
    earlier = _validate_against(
        "You died at 3:16 remaining.",
        ["E218", "E230"],
        _death_tolerance_context(),
    )
    assert "3:16" in earlier.key_moments[0].text


def test_death_clock_four_seconds_away_is_rejected() -> None:
    try:
        _validate_against(
            "You died at 3:15 remaining.",
            ["E218", "E232"],
            _death_tolerance_context(),
        )
    except MatchReportValidationError as exc:
        message = str(exc)
    else:
        raise AssertionError("expected MatchReportValidationError")
    assert "reason=death_not_on_cited_evidence" in message
    assert "temporal_expression=3:15" in message


def test_nearby_roster_does_not_establish_a_death() -> None:
    try:
        _validate_against(
            "You died at 3:18 remaining.",
            ["E224"],
            _death_tolerance_context(),
        )
    except MatchReportValidationError as exc:
        message = str(exc)
    else:
        raise AssertionError("expected MatchReportValidationError")
    assert "reason=death_not_on_cited_evidence" in message
    assert "temporal_expression=3:18" in message


def test_cited_death_can_support_an_approximate_nearby_clock() -> None:
    report = _validate_against(
        "At 3:19 remaining, you died in a 2v3; by 3:18 the roster was 0v3.",
        ["E218", "E224"],
        _death_tolerance_context(),
    )
    assert "3:18" in report.key_moments[0].text


def test_ambiguous_nearby_deaths_are_rejected() -> None:
    try:
        _validate_against(
            "You died at 3:16 remaining.",
            ["E218", "E240", "E230"],
            _death_tolerance_context(),
        )
    except MatchReportValidationError as exc:
        message = str(exc)
    else:
        raise AssertionError("expected MatchReportValidationError")
    assert "reason=death_not_on_cited_evidence" in message
    assert "temporal_expression=3:16" in message


def test_roster_clocks_still_require_an_exact_cited_hud_clock() -> None:
    try:
        _validate_against(
            "The roster was 0v3 at 3:17 remaining.",
            ["E224"],
            _death_tolerance_context(),
        )
    except MatchReportValidationError as exc:
        message = str(exc)
    else:
        raise AssertionError("expected MatchReportValidationError")
    assert "reason=match_time_not_on_cited_hud_clock" in message
    assert "temporal_expression=3:17" in message


def test_yaml_default_tolerance_allows_a_three_second_death_clock() -> None:
    report = _validate_against(
        "You died at 3:21 remaining.",
        ["E218", "E210"],
        _death_tolerance_context(),
    )
    assert "3:21" in report.key_moments[0].text


def test_configured_one_second_tolerance_rejects_a_two_second_death_clock() -> None:
    try:
        _validate_against(
            "You died at 3:21 remaining.",
            ["E218", "E210"],
            _death_tolerance_context(),
            death_timestamp_tolerance_seconds=1,
        )
    except MatchReportValidationError as exc:
        message = str(exc)
    else:
        raise AssertionError("expected MatchReportValidationError")
    assert "reason=death_not_on_cited_evidence" in message
    assert "within 1s of HUD clock 3:21" in message


def test_configured_four_second_tolerance_allows_a_four_second_death_clock() -> None:
    report = _validate_against(
        "You died at 3:15 remaining.",
        ["E218", "E232"],
        _death_tolerance_context(),
        death_timestamp_tolerance_seconds=4,
    )
    assert "3:15" in report.key_moments[0].text
