"""Match media index: alias → recording video time; never invent seeks."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from public_site.match_media import (
    build_match_media_index,
    load_match_media_index,
    primary_video_time,
    write_match_media_index,
)

from splatoon3_ai_coach.coach.match_context import (
    EvidenceGameClock,
    EvidenceRef,
    MatchCoachingContext,
)
from splatoon3_ai_coach.coach.match_report import (
    MatchCoachingReport,
    MatchReportItem,
    validate_match_coaching_report_for_publication,
)


def _ref(**updates: object) -> EvidenceRef:
    base = EvidenceRef(
        alias="E1",
        source="situation",
        anchor_time=20.0,
        snapshot_times=[20.0],
        evidence_ids=["snap"],
    )
    return base.model_copy(update=updates)


def _item(text: str, aliases: list[str]) -> MatchReportItem:
    return MatchReportItem(text=text, role="observation", evidence_aliases=aliases)


def _report(*items: MatchReportItem) -> MatchCoachingReport:
    return MatchCoachingReport(
        report_schema_version="m4d-1",
        match_summary="Summary.",
        key_moments=list(items),
        strengths=[],
        improvement_opportunity=None,
        supporting_evidence=[],
        next_match_advice=[],
        knowledge_ids=[],
        knowledge_grounding="none",
        limitations=[],
        lens="holistic",
    )


def _context(*refs: EvidenceRef) -> MatchCoachingContext:
    return MatchCoachingContext(
        analysis_id="media",
        battle_mode_id="rainmaker",
        stage_id=None,
        game_flow_sha256="abc",
        match={},
        evidence=list(refs),
    )


def test_primary_video_time_precedence() -> None:
    assert primary_video_time(_ref(anchor_time=12.0, start_earliest=1.0)) == 12.0
    assert primary_video_time(_ref(anchor_time=None, start_earliest=8.0)) == 8.0
    assert (
        primary_video_time(
            _ref(anchor_time=None, start_earliest=None, snapshot_times=[3.5, 9.0])
        )
        == 3.5
    )
    assert (
        primary_video_time(
            _ref(anchor_time=None, start_earliest=None, snapshot_times=[])
        )
        is None
    )


def test_index_uses_first_alias_with_time_and_public_order() -> None:
    report = _report(
        _item("Hold mid.", ["E1"]),
        _item("Then E2 flipped.", ["E2"]),  # withheld: alias in prose
        _item("Rotate together.", ["E3"]),
        _item("No time here.", ["E4"]),
    )
    context = _context(
        _ref(alias="E1", anchor_time=10.0),
        _ref(alias="E2", anchor_time=20.0),
        _ref(alias="E3", anchor_time=None, start_earliest=30.0),
        _ref(
            alias="E4",
            anchor_time=None,
            start_earliest=None,
            snapshot_times=[],
            evidence_ids=["x"],
        ),
    )
    index = build_match_media_index(report, context)
    assert [entry.index for entry in index.entries] == [0, 1]
    assert index.entries[0].safe_id == "match_km_000"
    assert index.entries[0].video_time == 10.0
    assert index.entries[0].aliases_used == ["E1"]
    assert index.report_sha256 is not None
    # After withhold, "Rotate together" is public index 1 (alias-prose item dropped).
    assert index.entries[1].safe_id == "match_km_001"
    assert index.entries[1].video_time == 30.0
    assert index.entries[1].aliases_used == ["E3"]


def test_game_clock_does_not_create_a_seek() -> None:
    ref = _ref(
        alias="E1",
        anchor_time=None,
        start_earliest=None,
        snapshot_times=[],
        evidence_ids=["x"],
        game_clock=EvidenceGameClock(
            seconds_remaining=153,
            display="2:33",
            observation_video_time=40.0,
            gap_seconds=0.0,
            source="timer_detection",
        ),
    )
    assert primary_video_time(ref) is None
    index = build_match_media_index(
        _report(_item("Push now.", ["E1"])),
        _context(ref),
    )
    assert index.entries == []


def test_media_index_uses_the_normalized_partial_report() -> None:
    context = _context(
        _ref(
            alias="E1",
            anchor_time=10.0,
            game_clock=EvidenceGameClock(
                seconds_remaining=128,
                display="2:08",
                observation_video_time=10.0,
                gap_seconds=0.0,
                source="timer_detection",
            ),
        )
    )
    raw = json.dumps(
        {
            "report_schema_version": "m4d-1",
            "match_summary": "Supported summary.",
            "key_moments": [
                {
                    "text": "Hold mid.",
                    "role": "observation",
                    "evidence_aliases": ["E1"],
                },
                {
                    "text": "The state changed at 1:42.",
                    "role": "observation",
                    "evidence_aliases": ["E1"],
                },
            ],
            "strengths": [],
            "improvement_opportunity": None,
            "supporting_evidence": ["E1"],
            "next_match_advice": [],
            "knowledge_ids": [],
            "knowledge_grounding": "none",
            "limitations": [],
            "lens": "holistic",
        }
    )

    normalized = validate_match_coaching_report_for_publication(raw, context)

    assert normalized.outcome == "report_partial"
    assert normalized.report is not None
    index = build_match_media_index(normalized.report, context)
    assert [entry.index for entry in index.entries] == [0]
    assert [entry.aliases_used for entry in index.entries] == [["E1"]]


def test_write_and_load_index(tmp_path: Path) -> None:
    index = build_match_media_index(
        _report(_item("Hold mid.", ["E1"])),
        _context(_ref(alias="E1", anchor_time=11.5)),
    )
    write_match_media_index(tmp_path, index)
    loaded = load_match_media_index(tmp_path)
    assert loaded is not None
    assert loaded.entries[0].video_time == pytest.approx(11.5)
