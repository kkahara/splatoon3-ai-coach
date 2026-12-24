"""Project an internal match report for players (no E# prose, no raw codes)."""

from __future__ import annotations

from public_site.models import PublicMatchReport, PublicMatchReportItem
from splatoon3_ai_coach.coach.match_report import MatchCoachingReport, MatchReportItem
from splatoon3_ai_coach.coach.match_report_hygiene import (
    player_limitations,
    withhold_prose_alias_statements,
)

_PARTIAL_NOTICE = {
    "en": "Some unsupported statements were removed before this report was published.",
    "ja": "根拠を確認できない記述は、このレポートを公開する前に除外されました。",
    "fr": "Certaines affirmations non étayées ont été retirées avant la publication de ce rapport.",
    "es": "Algunas afirmaciones sin respaldo se eliminaron antes de publicar este informe.",
}


def project_public_match_report(
    report: MatchCoachingReport,
    locale: str,
) -> PublicMatchReport:
    """Player view of one durable match report.

    Withholds statements whose prose embeds evidence aliases. Maps limitation
    codes to localized copy. Omits structured alias lists. The internal report
    is not mutated.
    """
    safe = withhold_prose_alias_statements(report)
    return PublicMatchReport(
        report_schema_version="m4d-1",
        match_summary=safe.match_summary.strip(),
        key_moments=[_item(item) for item in safe.key_moments],
        strengths=[_item(item) for item in safe.strengths],
        improvement_opportunity=(
            None
            if safe.improvement_opportunity is None
            else _item(safe.improvement_opportunity)
        ),
        next_match_advice=[line.strip() for line in safe.next_match_advice if line.strip()],
        limitations=player_limitations(list(safe.limitations), locale),
        lens="holistic",
    )


def apply_localized_limitations(
    report: PublicMatchReport,
    source: MatchCoachingReport,
    locale: str,
) -> PublicMatchReport:
    """Replace ``limitations`` from withheld source codes for ``locale``.

    Coaching prose may still be mid-localization; limitation codes always map
    through the closed template table for the request locale so players never
    see raw codes or English templates under a non-English chrome.
    """
    safe = withhold_prose_alias_statements(source)
    return report.model_copy(
        update={"limitations": player_limitations(list(safe.limitations), locale)}
    )


def apply_match_report_quality(
    report: PublicMatchReport,
    quality: str,
    locale: str,
) -> PublicMatchReport:
    """Attach deterministic partial-report chrome after narrative localization."""
    if quality != "partial":
        return report.model_copy(
            update={"report_quality": "full", "partial_notice": None}
        )
    notice = _PARTIAL_NOTICE.get(locale, _PARTIAL_NOTICE["en"])
    return report.model_copy(
        update={"report_quality": "partial", "partial_notice": notice}
    )


def _item(item: MatchReportItem) -> PublicMatchReportItem:
    return PublicMatchReportItem(text=item.text.strip(), role=item.role)
