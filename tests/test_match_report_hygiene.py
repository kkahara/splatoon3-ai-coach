"""Alias-in-prose withholding and limitation localization for match reports."""

from __future__ import annotations

from splatoon3_ai_coach.coach.match_report import MatchCoachingReport, MatchReportItem
from splatoon3_ai_coach.coach.match_report_hygiene import (
    extract_limitation_code,
    find_prose_alias_hits,
    player_limitation_text,
    player_limitations,
    prose_contains_evidence_alias,
    withhold_prose_alias_statements,
)


def _item(text: str, aliases: list[str] | None = None) -> MatchReportItem:
    return MatchReportItem(
        text=text,
        role="observation",
        evidence_aliases=aliases or ["E1"],
    )


def _report(**updates: object) -> MatchCoachingReport:
    base = MatchCoachingReport(
        report_schema_version="m4d-1",
        match_summary="The match stayed contested.",
        key_moments=[_item("You contested the zone.")],
        strengths=[_item("You checked the map.")],
        improvement_opportunity=_item("Wait for a teammate."),
        supporting_evidence=["E1"],
        next_match_advice=["Enter with a teammate."],
        knowledge_ids=[],
        knowledge_grounding="none",
        limitations=["match_result_unavailable"],
        lens="holistic",
    )
    return base.model_copy(update=updates)


def test_prose_alias_detection_uses_word_boundary() -> None:
    assert prose_contains_evidence_alias("See E20 before the push.")
    assert prose_contains_evidence_alias("Aliases (E1, E2) must not appear.")
    assert not prose_contains_evidence_alias("Episode review stays fine.")
    assert not prose_contains_evidence_alias("You contested the zone.")


def test_find_and_withhold_keep_internal_aliases_intact() -> None:
    dirty = _report(
        match_summary="Push after E20.",
        key_moments=[
            _item("Clean moment."),
            _item("Cited E298 in prose.", ["E298"]),
        ],
        strengths=[_item("Also E1 here.")],
        improvement_opportunity=_item("Skip E2 wording."),
        next_match_advice=["Keep mid.", "Use E3 next time."],
        limitations=["match_result_unavailable", "Avoid E9 codes."],
    )
    hits = find_prose_alias_hits(dirty)
    assert hits == [
        "match_summary",
        "key_moments[1].text",
        "strengths[0].text",
        "improvement_opportunity.text",
        "next_match_advice[1]",
        "limitations[1]",
    ]
    # Internal durable report is unchanged by detection.
    assert dirty.match_summary == "Push after E20."
    assert dirty.key_moments[1].evidence_aliases == ["E298"]

    safe = withhold_prose_alias_statements(dirty)
    assert safe.match_summary == ""
    assert [item.text for item in safe.key_moments] == ["Clean moment."]
    assert safe.strengths == []
    assert safe.improvement_opportunity is None
    assert safe.next_match_advice == ["Keep mid."]
    assert safe.limitations == ["match_result_unavailable"]
    # Sibling that stayed keeps its structured aliases for audit copies.
    assert safe.key_moments[0].evidence_aliases == ["E1"]
    # Original report still has the withheld prose.
    assert dirty.match_summary == "Push after E20."
    assert len(dirty.key_moments) == 2


def test_extract_limitation_code_shapes() -> None:
    assert extract_limitation_code("match_result_unavailable") == (
        "match_result_unavailable"
    )
    assert (
        extract_limitation_code("match_result_unavailable: timer never zero")
        == "match_result_unavailable"
    )
    assert (
        extract_limitation_code("phases_unavailable - overlay missing")
        == "phases_unavailable"
    )
    assert (
        extract_limitation_code("mode_unresolved：intro label absent")
        == "mode_unresolved"
    )
    assert extract_limitation_code("unknown_snake_code") == "unknown_snake_code"
    assert (
        extract_limitation_code("weird_internal_code: diagnostic detail")
        == "weird_internal_code"
    )
    assert extract_limitation_code("Special activation is not observed.") is None
    assert extract_limitation_code("Open prose limitation.") is None
    assert extract_limitation_code("") is None


def test_player_limitations_map_codes_and_omit_freeform() -> None:
    lines = player_limitations(
        [
            "match_result_unavailable",
            "Some open prose limitation.",
            "unknown_snake_code",
            "Avoid E20 here.",
            "match_result_unavailable",
            "phases_unavailable: phase builder skipped",
            "track_not_authorized - unused track",
        ],
        "en",
    )
    assert lines == [
        "The match result is not available from this recording.",
        "Some evidence for this match was unavailable.",
        "Match phase breakdown is not available for this review.",
        (
            "Some game tracks were omitted because they are not authorized "
            "for coaching."
        ),
    ]
    ja = player_limitation_text("match_result_unavailable", "ja")
    assert ja is not None
    assert "試合結果" in ja
    assert player_limitation_text("match_result_unavailable", "en") != ja
    # Prefixed diagnostic notes never leak.
    prefixed = player_limitation_text(
        "match_result_unavailable: timer never zero", "ja"
    )
    assert prefixed == ja
    assert "timer" not in (prefixed or "")
    assert player_limitation_text("Open diagnostic note.", "ja") is None


def test_player_limitations_ja_templates_for_mixed_inputs() -> None:
    lines = player_limitations(
        [
            "match_result_unavailable: note",
            "unknown_code_xyz",
            "Freeform English diagnostic.",
            "phases_unavailable",
        ],
        "ja",
    )
    assert lines == [
        "この録画からは試合結果を確認できません。",
        "この試合の一部の情報は利用できませんでした。",
        "このレビューでは試合の流れの区切りを使えません。",
    ]
