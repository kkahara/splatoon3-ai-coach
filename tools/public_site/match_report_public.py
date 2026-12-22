"""Project an internal match report for players (no E# prose, no raw codes)."""

from __future__ import annotations

from public_site.models import PublicMatchReport, PublicMatchReportItem
from splatoon3_ai_coach.coach.match_report import MatchCoachingReport, MatchReportItem
from splatoon3_ai_coach.coach.match_report_hygiene import (
    player_limitations,
    withhold_prose_alias_statements,
)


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


def _item(item: MatchReportItem) -> PublicMatchReportItem:
    return PublicMatchReportItem(text=item.text.strip(), role=item.role)
