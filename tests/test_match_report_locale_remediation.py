"""Remediation: request locale reaches narrative fields; limitations are player copy."""

from __future__ import annotations

from pathlib import Path

from public_site.match_localize import localize_public_match_report
from public_site.match_report_public import (
    apply_localized_limitations,
    project_public_match_report,
)
from public_site.models import PublicMatchReport

from splatoon3_ai_coach.coach.match_report import MatchCoachingReport, MatchReportItem


def _internal(**updates: object) -> MatchCoachingReport:
    base = MatchCoachingReport(
        report_schema_version="m4d-1",
        match_summary="Hold mid and rotate.",
        key_moments=[
            MatchReportItem(
                text="You contested the zone alone.",
                role="observation",
                evidence_aliases=["E1"],
            )
        ],
        strengths=[
            MatchReportItem(
                text="You checked the map before pushing.",
                role="interpretation",
                evidence_aliases=["E2"],
            )
        ],
        improvement_opportunity=MatchReportItem(
            text="Wait for a teammate before the next entry.",
            role="interpretation",
            evidence_aliases=["E1"],
        ),
        supporting_evidence=["E1"],
        next_match_advice=["Enter with a teammate when the zone flips."],
        knowledge_ids=[],
        knowledge_grounding="none",
        limitations=[
            "match_result_unavailable",
            "phases_unavailable",
            "knowledge_pack_empty",
        ],
        lens="holistic",
    )
    return base.model_copy(update=updates)


class _Translator:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, text: str, locale: str = "ja") -> str:
        self.calls.append(text)
        return f"[{locale}] {text}"


def test_every_narrative_field_is_localized_when_translator_works(
    tmp_path: Path,
) -> None:
    english = project_public_match_report(_internal(), "en")
    translator = _Translator()
    japanese = localize_public_match_report(english, "ja", tmp_path, translator)
    japanese = apply_localized_limitations(japanese, _internal(), "ja")

    assert japanese.match_summary.startswith("[ja] ")
    assert japanese.key_moments[0].text.startswith("[ja] ")
    assert japanese.strengths[0].text.startswith("[ja] ")
    assert japanese.improvement_opportunity is not None
    assert japanese.improvement_opportunity.text.startswith("[ja] ")
    assert japanese.next_match_advice[0].startswith("[ja] ")
    # Limitations use closed templates, not the LLM.
    assert japanese.limitations == [
        "この録画からは試合結果を確認できません。",
        "このレビューでは試合の流れの区切りを使えません。",
        "この試合に適用できる承認済みのコーチング知識がありませんでした。",
    ]
    assert japanese.prose_shows_english_original is False
    assert "match_result_unavailable" not in japanese.limitations
    assert set(translator.calls) == {
        "Hold mid and rotate.",
        "You contested the zone alone.",
        "You checked the map before pushing.",
        "Wait for a teammate before the next entry.",
        "Enter with a teammate when the zone flips.",
    }


def test_limitations_localize_without_translator() -> None:
    english = project_public_match_report(_internal(), "en")
    # No translator: narrative stays English; limitations must still be JA.
    stuck = localize_public_match_report(english, "ja", None, None)
    assert stuck.match_summary == english.match_summary
    assert stuck.prose_shows_english_original is True
    fixed = apply_localized_limitations(stuck, _internal(), "ja")
    assert fixed.match_summary == english.match_summary
    assert fixed.prose_shows_english_original is True
    assert fixed.limitations[0] == "この録画からは試合結果を確認できません。"
    assert "match_result_unavailable" not in fixed.limitations
    assert "The match result" not in " ".join(fixed.limitations)


def test_apply_localized_limitations_overwrites_english_templates() -> None:
    report = PublicMatchReport(
        match_summary="Summary.",
        key_moments=[],
        limitations=[
            "The match result is not available from this recording.",
            "Match phase breakdown is not available for this review.",
        ],
    )
    fixed = apply_localized_limitations(report, _internal(), "fr")
    assert fixed.limitations[0].startswith("Le résultat")
    assert "match_result_unavailable" not in fixed.limitations


def test_prefixed_limitation_codes_map_without_diagnostic_notes() -> None:
    internal = _internal(
        limitations=[
            "match_result_unavailable: timer never reached zero",
            "weird_internal_flag - debug only",
            "Freeform diagnostic never for players.",
        ]
    )
    public = project_public_match_report(internal, "ja")
    assert public.limitations == [
        "この録画からは試合結果を確認できません。",
        "この試合の一部の情報は利用できませんでした。",
    ]
    assert "timer" not in " ".join(public.limitations)
    assert "debug" not in " ".join(public.limitations)
    assert "Freeform" not in " ".join(public.limitations)
