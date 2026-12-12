"""Validate one whole-match coaching report against its context.

The check covers schema shape, evidence-alias membership, and knowledge-id
membership. It does not decide whether a statement is true, scan wording for
a winner or a causal claim, call a provider, or write a file.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from splatoon3_ai_coach.coach.match_context import MatchCoachingContext

REPORT_SCHEMA_VERSION = "m4d-1"


class MatchReportValidationError(ValueError):
    """The raw response is not a valid match coaching report."""


class MatchReportItem(BaseModel):
    """One moment, strength, or improvement opportunity."""

    model_config = ConfigDict(extra="forbid", strict=True)

    text: str
    role: Literal["observation", "interpretation"]
    evidence_aliases: list[str]

    @model_validator(mode="after")
    def _observation_cites_alias(self) -> MatchReportItem:
        if self.role == "observation" and not self.evidence_aliases:
            raise ValueError("observation requires at least one evidence alias")
        return self


class MatchCoachingReport(BaseModel):
    """Whole-match coaching assessment. Not a per-unit CoachingAssessment."""

    model_config = ConfigDict(extra="forbid", strict=True)

    report_schema_version: Literal["m4d-1"]
    match_summary: str
    key_moments: list[MatchReportItem]
    strengths: list[MatchReportItem]
    improvement_opportunity: MatchReportItem | None
    supporting_evidence: list[str]
    next_match_advice: list[str]
    knowledge_ids: list[str]
    knowledge_grounding: Literal["accepted", "none"]
    limitations: list[str]
    lens: Literal["holistic"]


def validate_match_coaching_report(
    raw: str,
    context: MatchCoachingContext,
) -> MatchCoachingReport:
    """Parse one raw completion and check it against ``context``.

    Schema failure, an unknown alias, or an unknown knowledge id raises
    ``MatchReportValidationError``. The raw string is not repaired.
    """
    if not isinstance(raw, str):
        raise MatchReportValidationError("match report response must be a string")
    report = _parse_report(raw)
    _require_known_aliases(report, context)
    _require_knowledge_membership(report, context)
    return report


def _parse_report(raw: str) -> MatchCoachingReport:
    payload = _json_object(raw)
    try:
        return MatchCoachingReport.model_validate(payload)
    except ValidationError as exc:
        count = exc.error_count()
        raise MatchReportValidationError(
            f"match report schema is invalid ({count} errors)"
        ) from exc


def _json_object(raw: str) -> dict[str, Any]:
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise MatchReportValidationError("match report is not JSON") from exc
    if not isinstance(payload, dict):
        raise MatchReportValidationError("match report JSON must be an object")
    return payload


def _require_known_aliases(
    report: MatchCoachingReport,
    context: MatchCoachingContext,
) -> None:
    known = {item.alias for item in context.evidence}
    for site, aliases in _alias_sites(report):
        unknown = [alias for alias in aliases if alias not in known]
        if unknown:
            joined = ", ".join(unknown)
            raise MatchReportValidationError(f"unknown alias in {site}: {joined}")


def _alias_sites(report: MatchCoachingReport) -> list[tuple[str, list[str]]]:
    sites = [
        (f"key_moments[{index}]", item.evidence_aliases)
        for index, item in enumerate(report.key_moments)
    ]
    sites.extend(
        (f"strengths[{index}]", item.evidence_aliases)
        for index, item in enumerate(report.strengths)
    )
    opportunity = report.improvement_opportunity
    if opportunity is not None:
        sites.append(("improvement_opportunity", opportunity.evidence_aliases))
    sites.append(("supporting_evidence", report.supporting_evidence))
    return sites


def _require_knowledge_membership(
    report: MatchCoachingReport,
    context: MatchCoachingContext,
) -> None:
    injected = {entry.id for entry in context.knowledge}
    missing = [item for item in report.knowledge_ids if item not in injected]
    if missing:
        joined = ", ".join(missing)
        raise MatchReportValidationError(f"knowledge id is not in the context: {joined}")
    expected = "accepted" if report.knowledge_ids else "none"
    if report.knowledge_grounding != expected:
        raise MatchReportValidationError(f"knowledge_grounding must be {expected}")
