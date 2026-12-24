"""Validate one whole-match coaching report against its context.

The check covers schema shape, evidence-alias membership, knowledge-id
membership, player-facing times against the cited aliases, and death-at-clock
claims against cited local-player death observations. It does not scan
wording for a winner or a causal claim, call a provider, or write a file.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from splatoon3_ai_coach.coach.match_context import (
    EvidenceGameClock,
    MatchCoachingContext,
)
from splatoon3_ai_coach.coach.match_report_facts import require_cited_death_clocks
from splatoon3_ai_coach.coach.match_report_time import (
    PlayerTimeValidationError,
    _sentences,
    require_cited_player_times,
)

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


@dataclass(frozen=True)
class MatchReportClaimRejection:
    """One statement withheld during claim-level publication validation."""

    statement_site: str
    sentence_index: int | None
    error: MatchReportValidationError


@dataclass(frozen=True)
class MatchReportPublicationValidation:
    """Fatal-or-normalized validation result for one raw completion.

    ``fatal_error`` means no report may be published. A report with one or more
    rejections is normalized to only the claim units that passed the existing
    time and death-evidence validators.
    """

    report: MatchCoachingReport | None
    rejections: tuple[MatchReportClaimRejection, ...] = ()
    accepted_claim_count: int = 0
    fatal_error: MatchReportValidationError | None = None

    @property
    def outcome(self) -> Literal["success", "report_partial", "report_invalid"]:
        if self.fatal_error is not None or self.report is None:
            return "report_invalid"
        return "report_partial" if self.rejections else "success"


def validate_match_coaching_report(
    raw: str,
    context: MatchCoachingContext,
    *,
    alias_durations: dict[str, list[float]] | None = None,
    alias_end_clocks: dict[str, list[EvidenceGameClock]] | None = None,
    death_timestamp_tolerance_seconds: int | None = None,
) -> MatchCoachingReport:
    """Parse one raw completion and check it against ``context``.

    Schema failure, an unknown alias, an unknown knowledge id, a
    player-facing time that the cited evidence does not support, or a
    death-at-clock claim without a cited death observation raises
    ``MatchReportValidationError``. The raw string is not repaired.
    """
    if not isinstance(raw, str):
        raise MatchReportValidationError("match report response must be a string")
    report = _parse_report(raw)
    _require_known_aliases(report, context)
    _require_knowledge_membership(report, context)
    try:
        require_cited_player_times(
            report,
            context,
            alias_durations=alias_durations,
            alias_end_clocks=alias_end_clocks,
        )
    except PlayerTimeValidationError as exc:
        raise MatchReportValidationError(str(exc)) from exc
    try:
        require_cited_death_clocks(
            report,
            context,
            death_timestamp_tolerance_seconds=death_timestamp_tolerance_seconds,
        )
    except PlayerTimeValidationError as exc:
        raise MatchReportValidationError(str(exc)) from exc
    return report


def validate_match_coaching_report_for_publication(
    raw: str,
    context: MatchCoachingContext,
    *,
    alias_durations: dict[str, list[float]] | None = None,
    alias_end_clocks: dict[str, list[EvidenceGameClock]] | None = None,
    death_timestamp_tolerance_seconds: int | None = None,
) -> MatchReportPublicationValidation:
    """Return a fatal result or a report with unsupported claim units withheld.

    The strict ``validate_match_coaching_report`` entry point remains available
    for callers that require all-or-nothing validation. This publication path
    keeps schema, report-level knowledge, and summary evidence membership
    fail-closed while applying the established time/death rules one sentence at
    a time to player-facing claim sites.
    """
    if not isinstance(raw, str):
        return _fatal("match report response must be a string")
    try:
        report = _parse_report(raw)
        _require_known_supporting_aliases(report, context)
        _require_knowledge_membership(report, context)
    except MatchReportValidationError as exc:
        return MatchReportPublicationValidation(report=None, fatal_error=exc)

    known = {item.alias for item in context.evidence}
    rejections: list[MatchReportClaimRejection] = []
    accepted = 0
    narrative = 0

    summary, count = _filter_claim_text(
        report,
        "match_summary",
        report.match_summary,
        lambda text: _claim_report(report, match_summary=text),
        context,
        alias_durations,
        alias_end_clocks,
        death_timestamp_tolerance_seconds,
        rejections,
    )
    accepted += count
    narrative += count

    key_moments, count = _filter_items(
        report,
        "key_moments",
        report.key_moments,
        known,
        context,
        alias_durations,
        alias_end_clocks,
        death_timestamp_tolerance_seconds,
        rejections,
    )
    accepted += count
    narrative += count

    strengths, count = _filter_items(
        report,
        "strengths",
        report.strengths,
        known,
        context,
        alias_durations,
        alias_end_clocks,
        death_timestamp_tolerance_seconds,
        rejections,
    )
    accepted += count
    narrative += count

    opportunity = report.improvement_opportunity
    if opportunity is None:
        normalized_opportunity = None
    else:
        filtered, count = _filter_items(
            report,
            "improvement_opportunity",
            [opportunity],
            known,
            context,
            alias_durations,
            alias_end_clocks,
            death_timestamp_tolerance_seconds,
            rejections,
        )
        normalized_opportunity = filtered[0] if filtered else None
        accepted += count
        narrative += count

    advice, count = _filter_string_list(
        report,
        "next_match_advice",
        report.next_match_advice,
        context,
        alias_durations,
        alias_end_clocks,
        death_timestamp_tolerance_seconds,
        rejections,
        lambda text: _claim_report(report, next_match_advice=[text]),
    )
    accepted += count
    narrative += count

    limitations, count = _filter_string_list(
        report,
        "limitations",
        report.limitations,
        context,
        alias_durations,
        alias_end_clocks,
        death_timestamp_tolerance_seconds,
        rejections,
        lambda text: _claim_report(report, limitations=[text]),
    )
    accepted += count

    normalized = report.model_copy(
        update={
            "match_summary": summary,
            "key_moments": key_moments,
            "strengths": strengths,
            "improvement_opportunity": normalized_opportunity,
            "next_match_advice": advice,
            "limitations": limitations,
        }
    )
    if rejections and narrative == 0:
        return _fatal(
            "match report has no supported player-facing claims",
            rejections=tuple(rejections),
            accepted_claim_count=accepted,
        )
    return MatchReportPublicationValidation(
        report=normalized,
        rejections=tuple(rejections),
        accepted_claim_count=accepted,
    )


def _fatal(
    message: str,
    *,
    rejections: tuple[MatchReportClaimRejection, ...] = (),
    accepted_claim_count: int = 0,
) -> MatchReportPublicationValidation:
    return MatchReportPublicationValidation(
        report=None,
        rejections=rejections,
        accepted_claim_count=accepted_claim_count,
        fatal_error=MatchReportValidationError(message),
    )


def _filter_items(
    report: MatchCoachingReport,
    field: Literal["key_moments", "strengths", "improvement_opportunity"],
    items: list[MatchReportItem],
    known_aliases: set[str],
    context: MatchCoachingContext,
    alias_durations: dict[str, list[float]] | None,
    alias_end_clocks: dict[str, list[EvidenceGameClock]] | None,
    death_timestamp_tolerance_seconds: int | None,
    rejections: list[MatchReportClaimRejection],
) -> tuple[list[MatchReportItem], int]:
    surviving: list[MatchReportItem] = []
    accepted = 0
    for index, item in enumerate(items):
        site = f"{field}[{index}]"
        unknown = [alias for alias in item.evidence_aliases if alias not in known_aliases]
        if unknown:
            _reject_unknown_item_aliases(site, item.text, unknown, rejections)
            continue
        text, count = _filter_claim_text(
            report,
            site,
            item.text,
            lambda value, item=item, field=field: _item_claim_report(
                report, field, item.model_copy(update={"text": value})
            ),
            context,
            alias_durations,
            alias_end_clocks,
            death_timestamp_tolerance_seconds,
            rejections,
        )
        accepted += count
        if text:
            surviving.append(item.model_copy(update={"text": text}))
    return surviving, accepted


def _filter_string_list(
    report: MatchCoachingReport,
    field: Literal["next_match_advice", "limitations"],
    values: list[str],
    context: MatchCoachingContext,
    alias_durations: dict[str, list[float]] | None,
    alias_end_clocks: dict[str, list[EvidenceGameClock]] | None,
    death_timestamp_tolerance_seconds: int | None,
    rejections: list[MatchReportClaimRejection],
    candidate,
) -> tuple[list[str], int]:
    surviving: list[str] = []
    accepted = 0
    for index, value in enumerate(values):
        text, count = _filter_claim_text(
            report,
            f"{field}[{index}]",
            value,
            candidate,
            context,
            alias_durations,
            alias_end_clocks,
            death_timestamp_tolerance_seconds,
            rejections,
        )
        accepted += count
        if text:
            surviving.append(text)
    return surviving, accepted


def _filter_claim_text(
    report: MatchCoachingReport,
    site: str,
    text: str,
    candidate,
    context: MatchCoachingContext,
    alias_durations: dict[str, list[float]] | None,
    alias_end_clocks: dict[str, list[EvidenceGameClock]] | None,
    death_timestamp_tolerance_seconds: int | None,
    rejections: list[MatchReportClaimRejection],
) -> tuple[str, int]:
    surviving: list[str] = []
    for sentence_index, sentence in enumerate(_sentences(text)):
        try:
            _validate_claim(
                candidate(sentence),
                context,
                alias_durations=alias_durations,
                alias_end_clocks=alias_end_clocks,
                death_timestamp_tolerance_seconds=death_timestamp_tolerance_seconds,
            )
        except MatchReportValidationError as exc:
            rejections.append(
                MatchReportClaimRejection(
                    statement_site=site,
                    sentence_index=sentence_index,
                    error=exc,
                )
            )
        else:
            surviving.append(sentence)
    return " ".join(surviving), len(surviving)


def _reject_unknown_item_aliases(
    site: str,
    text: str,
    aliases: list[str],
    rejections: list[MatchReportClaimRejection],
) -> None:
    sentences = _sentences(text)
    if not sentences:
        sentences = [""]
    error = MatchReportValidationError(f"unknown alias in {site}: {', '.join(aliases)}")
    for sentence_index, _ in enumerate(sentences):
        rejections.append(
            MatchReportClaimRejection(
                statement_site=site,
                sentence_index=sentence_index,
                error=error,
            )
        )


def _claim_report(
    report: MatchCoachingReport,
    **updates: object,
) -> MatchCoachingReport:
    blank: dict[str, object] = {
        "match_summary": "",
        "key_moments": [],
        "strengths": [],
        "improvement_opportunity": None,
        "next_match_advice": [],
        "limitations": [],
    }
    blank.update(updates)
    return report.model_copy(update=blank)


def _item_claim_report(
    report: MatchCoachingReport,
    field: Literal["key_moments", "strengths", "improvement_opportunity"],
    item: MatchReportItem,
) -> MatchCoachingReport:
    if field == "improvement_opportunity":
        return _claim_report(report, improvement_opportunity=item)
    return _claim_report(report, **{field: [item]})


def _validate_claim(
    report: MatchCoachingReport,
    context: MatchCoachingContext,
    *,
    alias_durations: dict[str, list[float]] | None,
    alias_end_clocks: dict[str, list[EvidenceGameClock]] | None,
    death_timestamp_tolerance_seconds: int | None,
) -> None:
    try:
        require_cited_player_times(
            report,
            context,
            alias_durations=alias_durations,
            alias_end_clocks=alias_end_clocks,
        )
        require_cited_death_clocks(
            report,
            context,
            death_timestamp_tolerance_seconds=death_timestamp_tolerance_seconds,
        )
    except PlayerTimeValidationError as exc:
        raise MatchReportValidationError(str(exc)) from exc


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


def _require_known_supporting_aliases(
    report: MatchCoachingReport,
    context: MatchCoachingContext,
) -> None:
    known = {item.alias for item in context.evidence}
    unknown = [alias for alias in report.supporting_evidence if alias not in known]
    if unknown:
        raise MatchReportValidationError(
            f"unknown alias in supporting_evidence: {', '.join(unknown)}"
        )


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
