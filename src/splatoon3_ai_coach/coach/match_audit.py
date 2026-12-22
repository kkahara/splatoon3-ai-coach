"""Read-only wording audit for one match coaching report.

Findings do not block publication, retry a provider, or write a file. An empty
list means this lexical check found nothing. It does not prove the coaching
is true.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict

from splatoon3_ai_coach.coach.match_context import EvidenceRef, MatchCoachingContext
from splatoon3_ai_coach.coach.match_report import MatchCoachingReport, MatchReportItem

AuditCode = Literal[
    "value_not_in_cited_records",
    "unobservable_claim",
    "causal_claim_not_qualified",
]

_STATE_WORDS = frozenset(
    {
        "alive",
        "dead",
        "countdown",
        "respawned",
        "awaiting_control",
        "unknown",
        "even",
        "advantage",
        "disadvantage",
        "open",
        "closed_observed",
        "low_ink",
        "not_low_ink_observed",
        "ready_observed",
        "not_ready_observed",
        "not_observed",
        "neutral",
        "ally_control",
        "opponent_control",
        "progressing",
        "no_progress_observed",
    }
)
_NUMBER = re.compile(r"\b\d+(?:\.\d+)?\b")
_CLOCK = re.compile(r"\b\d{1,2}:\d{2}\b")
_CAUSAL = re.compile(r"\b(because|caused|led to|resulted in|due to)\b", re.I)
_UNCERTAINTY = re.compile(r"\b(may|might|could|possibly|uncertain)\b", re.I)
_MECHANISM = re.compile(r"\b(?:because|by)\b(?:\s+\w+){2,}", re.I)
_UNOBSERVABLE: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(winner|won|victory|defeat)\b", re.I), "winner"),
    (re.compile(r"\b(final score|score was)\b", re.I), "score"),
    (re.compile(r"\b(we lost|they lost|lost because)\b", re.I), "loss_reason"),
    (re.compile(r"\b\d+(?:\.\d+)?\s*%|\bink percentage\b", re.I), "map_ink"),
    (re.compile(r"\bphase\b", re.I), "phase"),
    (
        re.compile(
            r"\bspecial was used\b|\bactivated (?:the |their )?special\b",
            re.I,
        ),
        "special_activation",
    ),
    (re.compile(r"\bposition(?:ed)?\b", re.I), "position"),
    (re.compile(r"\bassist", re.I), "assist"),
    (
        re.compile(
            r"\b(?:carried|rode) the (?:rainmaker|objective|tower)\b|\bwho carried\b",
            re.I,
        ),
        "carried_objective",
    ),
)


class MatchAuditFinding(BaseModel):
    """One lexical finding. The report sentence is not copied or rewritten."""

    model_config = ConfigDict(extra="forbid")

    code: AuditCode
    field: str
    detail: str
    alias: str | None = None


def audit_match_report(
    report: MatchCoachingReport,
    context: MatchCoachingContext,
) -> list[MatchAuditFinding]:
    """Return wording findings for ``report``. This function writes nothing."""
    by_alias = {item.alias: item for item in context.evidence}
    findings: list[MatchAuditFinding] = []
    for field, text, aliases, role in _statements(report):
        findings.extend(_value_findings(field, text, aliases, role, by_alias))
        findings.extend(_unobservable_findings(field, text, aliases))
        findings.extend(_causal_findings(field, text, aliases))
    return findings


def _statements(
    report: MatchCoachingReport,
) -> list[tuple[str, str, list[str], str | None]]:
    rows: list[tuple[str, str, list[str], str | None]] = [
        ("match_summary", report.match_summary, list(report.supporting_evidence), None)
    ]
    rows.extend(_item_rows("key_moments", report.key_moments))
    rows.extend(_item_rows("strengths", report.strengths))
    if report.improvement_opportunity is not None:
        rows.extend(
            _item_rows("improvement_opportunity", [report.improvement_opportunity])
        )
    for index, advice in enumerate(report.next_match_advice):
        rows.append((f"next_match_advice[{index}]", advice, [], None))
    return rows


def _item_rows(
    name: str,
    items: list[MatchReportItem],
) -> list[tuple[str, str, list[str], str | None]]:
    return [
        (f"{name}[{index}]", item.text, list(item.evidence_aliases), item.role)
        for index, item in enumerate(items)
    ]


def _value_findings(
    field: str,
    text: str,
    aliases: list[str],
    role: str | None,
    by_alias: dict[str, EvidenceRef],
) -> list[MatchAuditFinding]:
    if role != "interpretation":
        return []
    cited = [by_alias[alias] for alias in aliases if alias in by_alias]
    allowed_numbers = (
        set().union(*(_numbers_of(item) for item in cited)) if cited else set()
    )
    allowed_states = {item.state for item in cited if item.state}
    findings: list[MatchAuditFinding] = []
    for token in _numeric_tokens(text):
        if token not in allowed_numbers:
            findings.append(_finding("value_not_in_cited_records", field, token, aliases))
    for word in _STATE_WORDS:
        if re.search(rf"\b{re.escape(word)}\b", text) and word not in allowed_states:
            findings.append(_finding("value_not_in_cited_records", field, word, aliases))
    return findings


def _unobservable_findings(
    field: str,
    text: str,
    aliases: list[str],
) -> list[MatchAuditFinding]:
    return [
        _finding("unobservable_claim", field, label, aliases)
        for pattern, label in _UNOBSERVABLE
        if pattern.search(text)
    ]


def _causal_findings(
    field: str,
    text: str,
    aliases: list[str],
) -> list[MatchAuditFinding]:
    if _CAUSAL.search(text) is None:
        return []
    if not aliases:
        detail = "citation"
    elif _UNCERTAINTY.search(text) is None:
        detail = "uncertainty"
    elif _MECHANISM.search(text) is None:
        detail = "mechanism"
    else:
        return []
    return [_finding("causal_claim_not_qualified", field, detail, aliases)]


def _finding(
    code: AuditCode,
    field: str,
    detail: str,
    aliases: list[str],
) -> MatchAuditFinding:
    return MatchAuditFinding(
        code=code,
        field=field,
        detail=detail,
        alias=aliases[0] if aliases else None,
    )


def _numeric_tokens(text: str) -> list[str]:
    tokens = [match.group(0) for match in _NUMBER.finditer(text)]
    for clock in _CLOCK.finditer(text):
        tokens.append(clock.group(0))
        minutes, seconds = clock.group(0).split(":")
        tokens.extend(_number_forms(int(minutes) * 60 + int(seconds)))
    return tokens


def _numbers_of(ref: EvidenceRef) -> set[str]:
    values = [
        ref.anchor_time,
        ref.start_earliest,
        ref.end_latest,
        *ref.snapshot_times,
    ]
    forms: set[str] = set()
    for value in values:
        if value is not None:
            forms.update(_number_forms(value))
    clock = ref.game_clock
    if clock is not None:
        forms.update(_number_forms(clock.seconds_remaining))
        if clock.display:
            forms.add(clock.display)
            for match in _CLOCK.finditer(clock.display):
                minutes_text, seconds_text = match.group(0).split(":")
                minutes = int(minutes_text)
                seconds = int(seconds_text)
                forms.update(_number_forms(minutes * 60 + seconds))
                # ``_numeric_tokens`` also extracts bare minute/second digits
                # from ``m:ss`` via ``_NUMBER`` word boundaries.
                forms.update(_number_forms(minutes))
                forms.update(_number_forms(seconds))
    return forms


def _number_forms(value: float) -> set[str]:
    forms = {format(value, "g"), f"{value:.1f}"}
    if float(value).is_integer():
        forms.add(str(int(value)))
    return forms
