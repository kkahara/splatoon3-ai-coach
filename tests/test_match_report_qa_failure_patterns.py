"""Regression coverage for the 2026-12-24 Ryzen QA match-report rejects.

These fixtures reconstruct the five validation paths. They lock the current
fail-closed checks. They do not rewrite clocks, add aliases, or relax death
ownership.
"""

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


def _segment(
    alias: str,
    *,
    track: str,
    state: str,
    display: str,
    seconds: int,
    video_time: float,
    start: float,
    end: float,
) -> EvidenceRef:
    return EvidenceRef(
        alias=alias,
        source="segment",
        track=track,
        state=state,
        start_earliest=start,
        end_latest=end,
        snapshot_times=[video_time],
        evidence_ids=[f"id-{alias}"],
        game_clock=_clock(display, seconds, video_time),
    )


def _context(evidence: list[EvidenceRef]) -> MatchCoachingContext:
    return MatchCoachingContext(
        analysis_id="qa-failure-pattern",
        battle_mode_id="rainmaker",
        stage_id="stage-a",
        game_flow_sha256="abc",
        match={
            "domain_start": None,
            "domain_end": None,
            "domain_end_reason": None,
            "battle_mode_id": "rainmaker",
            "stage_id": "stage-a",
        },
        evidence=evidence,
    )


def _payload(
    text: str,
    aliases: list[str],
    *,
    site: str = "key_moments",
    summary: str = "The match evidence is thin.",
) -> dict[str, object]:
    item = {"text": text, "role": "observation", "evidence_aliases": aliases}
    payload: dict[str, object] = {
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "match_summary": summary,
        "key_moments": [item] if site == "key_moments" else [],
        "strengths": [item] if site == "strengths" else [],
        "improvement_opportunity": item if site == "improvement_opportunity" else None,
        "supporting_evidence": aliases,
        "next_match_advice": [],
        "knowledge_ids": [],
        "knowledge_grounding": "none",
        "limitations": [],
        "lens": "holistic",
    }
    return payload


def _validate(payload: dict[str, object], context: MatchCoachingContext) -> object:
    return validate_match_coaching_report(json.dumps(payload), context)


def _invalid(payload: dict[str, object], context: MatchCoachingContext) -> str:
    try:
        _validate(payload, context)
    except MatchReportValidationError as exc:
        return str(exc)
    raise AssertionError("expected MatchReportValidationError")


def test_alive_clock_does_not_support_a_nearby_death_claim() -> None:
    """3b71129f: death claimed at 2:18 while cited E402 is alive at 2:18."""
    context = _context(
        [
            _segment(
                "E402",
                track="player_lifecycle",
                state="alive",
                display="2:18",
                seconds=138,
                video_time=176.0,
                start=176.0,
                end=301.0,
            ),
            _segment(
                "E365",
                track="player_lifecycle",
                state="dead",
                display="2:26",
                seconds=146,
                video_time=167.5,
                start=167.5,
                end=171.0,
            ),
            _segment(
                "E630",
                track="player_lifecycle",
                state="dead",
                display="0:12",
                seconds=12,
                video_time=301.5,
                start=301.5,
                end=305.5,
            ),
        ]
    )
    message = _invalid(
        _payload(
            "You stayed effective after the death at 2:18 remaining.",
            ["E402", "E630"],
            site="strengths",
        ),
        context,
    )
    assert "statement=strengths[0]" in message
    assert "temporal_expression=2:18" in message
    assert "reason=death_not_on_cited_evidence" in message
    assert "cited_aliases=E402, E630" in message


def test_nearby_uncited_death_clock_is_rejected() -> None:
    """8c167702: 3:25 named while cited clocks stop at 3:24."""
    context = _context(
        [
            _segment(
                "E288",
                track="roster",
                state="3v4",
                display="3:24",
                seconds=204,
                video_time=118.5,
                start=118.5,
                end=125.0,
            ),
            _segment(
                "E281",
                track="player_lifecycle",
                state="dead",
                display="3:25",
                seconds=205,
                video_time=117.0,
                start=117.0,
                end=118.0,
            ),
        ]
    )
    message = _invalid(
        _payload(
            "The later death at 3:25 remaining was the improvement point.",
            ["E288"],
            site="improvement_opportunity",
        ),
        context,
    )
    assert "statement=improvement_opportunity[0]" in message
    assert "temporal_expression=3:25" in message
    assert "reason=match_time_not_on_cited_hud_clock" in message


def test_summary_interpolated_clock_absent_from_evidence_is_rejected() -> None:
    """50ae9d23: match_summary named 4:53, which no evidence clock carries."""
    context = _context(
        [
            _segment(
                "E38",
                track="roster",
                state="4v4",
                display="4:49",
                seconds=289,
                video_time=40.0,
                start=40.0,
                end=41.0,
            ),
            _segment(
                "E35",
                track="special_gauge",
                state="not_ready",
                display="4:56",
                seconds=296,
                video_time=36.0,
                start=36.0,
                end=37.0,
            ),
        ]
    )
    message = _invalid(
        _payload(
            "The opening fight set the tone.",
            ["E38"],
            summary="With 4:53 remaining, the first fight began.",
        ),
        context,
    )
    assert "statement=match_summary" in message
    assert "temporal_expression=4:53" in message
    assert "reason=match_time_not_on_cited_hud_clock" in message


def test_two_cited_deaths_still_require_unambiguous_clock_ownership() -> None:
    """71ce4dc0: 1:19 and 0:20 deaths are cited, but ownership is ambiguous."""
    context = _context(
        [
            _segment(
                "E621",
                track="roster",
                state="4v4",
                display="1:19",
                seconds=79,
                video_time=238.5,
                start=238.5,
                end=238.5,
            ),
            _segment(
                "E622",
                track="player_lifecycle",
                state="dead",
                display="1:19",
                seconds=79,
                video_time=238.5,
                start=238.5,
                end=240.0,
            ),
            _segment(
                "E629",
                track="roster",
                state="3v4",
                display="1:19",
                seconds=79,
                video_time=239.0,
                start=239.0,
                end=243.0,
            ),
            _segment(
                "E738",
                track="player_lifecycle",
                state="dead",
                display="0:20",
                seconds=20,
                video_time=297.5,
                start=297.5,
                end=300.0,
            ),
            _segment(
                "E743",
                track="roster",
                state="2v4",
                display="0:20",
                seconds=20,
                video_time=298.0,
                start=298.0,
                end=303.0,
            ),
        ]
    )
    aliases = ["E621", "E622", "E629", "E738", "E743"]
    message = _invalid(
        _payload(
            "You died while 1:19 remaining and 0:20 remaining were observed.",
            aliases,
        ),
        context,
    )
    assert "statement=key_moments[0]" in message
    assert "temporal_expression=1:19" in message
    assert "reason=ambiguous_death_clock_ownership" in message
    assert "unambiguous ownership of a death clock" in message

    remaining_death = _invalid(
        _payload(
            "The 1:19 remaining death left you at 3v4, and the 0:20 remaining "
            "death left you at 2v4.",
            aliases,
        ),
        context,
    )
    assert "temporal_expression=1:19" in remaining_death
    assert "unambiguous ownership of a death clock" in remaining_death

    report = _validate(
        _payload(
            "You died at 1:19 remaining, then died at 0:20 remaining.",
            aliases,
        ),
        context,
    )
    assert "1:19" in report.key_moments[0].text
    assert "0:20" in report.key_moments[0].text


def test_rounded_clock_absent_from_cited_evidence_is_rejected() -> None:
    """3f57ae13: 3:00 named while the nearest cited clock is 2:58."""
    context = _context(
        [
            _segment(
                "E261",
                track="player_lifecycle",
                state="alive",
                display="2:58",
                seconds=178,
                video_time=140.0,
                start=140.0,
                end=188.0,
            ),
            _segment(
                "E249",
                track="player_lifecycle",
                state="respawned",
                display="3:00",
                seconds=180,
                video_time=138.0,
                start=138.0,
                end=139.5,
            ),
        ]
    )
    message = _invalid(
        _payload(
            "You re-entered the fight at 3:00 remaining.",
            ["E261"],
            site="strengths",
        ),
        context,
    )
    assert "statement=strengths[0]" in message
    assert "temporal_expression=3:00" in message
    assert "reason=match_time_not_on_cited_hud_clock" in message
