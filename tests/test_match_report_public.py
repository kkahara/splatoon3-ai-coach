"""Public match report projection: no E# prose, no raw limitation codes."""

from __future__ import annotations

from public_site.match_report_public import (
    apply_match_report_quality,
    project_public_match_report,
)

from splatoon3_ai_coach.coach.match_report import MatchCoachingReport, MatchReportItem


def test_project_public_match_report_withholds_aliases_and_maps_limits() -> None:
    internal = MatchCoachingReport(
        report_schema_version="m4d-1",
        match_summary="Hold after E20.",
        key_moments=[
            MatchReportItem(
                text="You contested the zone.",
                role="observation",
                evidence_aliases=["E20"],
            ),
            MatchReportItem(
                text="Then E298 flipped the zone.",
                role="interpretation",
                evidence_aliases=["E298"],
            ),
        ],
        strengths=[
            MatchReportItem(
                text="Map check before the push.",
                role="observation",
                evidence_aliases=["E3"],
            )
        ],
        improvement_opportunity=MatchReportItem(
            text="Wait for E1 support.",
            role="interpretation",
            evidence_aliases=["E1"],
        ),
        supporting_evidence=["E20", "E298", "E3", "E1"],
        next_match_advice=["Enter together.", "Review E4 later."],
        knowledge_ids=["k1"],
        knowledge_grounding="accepted",
        limitations=["match_result_unavailable", "phases_unavailable"],
        lens="holistic",
    )
    public = project_public_match_report(internal, "ja")
    payload = public.model_dump(mode="json")
    serialized = str(payload)
    assert "E20" not in serialized
    assert "E298" not in serialized
    assert "E1" not in serialized
    assert "E4" not in serialized
    assert "match_result_unavailable" not in serialized
    assert "phases_unavailable" not in serialized
    assert "supporting_evidence" not in payload
    assert "knowledge_ids" not in payload
    assert "evidence_aliases" not in serialized
    assert public.match_summary == ""
    assert [item.text for item in public.key_moments] == ["You contested the zone."]
    assert public.improvement_opportunity is None
    assert public.next_match_advice == ["Enter together."]
    assert public.limitations == [
        "この録画からは試合結果を確認できません。",
        "このレビューでは試合の流れの区切りを使えません。",
    ]
    # Durable internal report stays untouched for audit.
    assert internal.match_summary == "Hold after E20."
    assert internal.key_moments[1].evidence_aliases == ["E298"]


def test_partial_report_notice_is_deterministic_presentation_chrome() -> None:
    report = project_public_match_report(
        MatchCoachingReport(
            report_schema_version="m4d-1",
            match_summary="Supported summary.",
            key_moments=[],
            strengths=[],
            improvement_opportunity=None,
            supporting_evidence=[],
            next_match_advice=[],
            knowledge_ids=[],
            knowledge_grounding="none",
            limitations=[],
            lens="holistic",
        ),
        "en",
    )

    partial = apply_match_report_quality(report, "partial", "ja")

    assert partial.report_quality == "partial"
    assert partial.partial_notice == (
        "根拠を確認できない記述は、このレポートを公開する前に除外されました。"
    )
