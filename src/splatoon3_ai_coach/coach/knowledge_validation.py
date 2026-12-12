"""Read-only validation for one runtime knowledge entry.

Findings do not rewrite the entry, call a provider, or set status to accepted.
An empty finding list means the entry is eligible for human acceptance. It is
not acceptance.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict

from splatoon3_ai_coach.coach.knowledge_pack import KnowledgeEntry, allowlist_for

KnowledgeValidationCode = Literal[
    "missing_required_text",
    "evidence_kinds_empty",
    "evidence_kind_not_allowlisted",
    "id_mode_mismatch",
    "unobservable_claim_in_entry",
]

_TEXT_FIELDS = (
    "title",
    "principle",
    "situation",
    "sequence_or_transition",
    "evidence_needed_to_apply",
    "cannot_be_concluded",
)
_PROSE_FIELDS = (
    "principle",
    "situation",
    "sequence_or_transition",
    "evidence_needed_to_apply",
)
_PLACEHOLDERS = frozenset(
    {
        "n/a",
        "na",
        "none",
        "todo",
        "tbd",
        "placeholder",
        "fill later",
    }
)
# The collection template tells authors to write "none" for a steady state.
_FIELD_ALLOWED_VALUES: dict[str, frozenset[str]] = {
    "sequence_or_transition": frozenset({"none"}),
}
# Duplicated from match_audit so M5 behavior is not changed by a shared import.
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


class KnowledgeValidationFinding(BaseModel):
    """One closed-code finding. Entry prose is not copied or rewritten."""

    model_config = ConfigDict(extra="forbid")

    code: KnowledgeValidationCode
    field: str
    detail: str
    entry_id: str | None = None


def validate_knowledge_entry(
    entry: KnowledgeEntry,
) -> list[KnowledgeValidationFinding]:
    """Return closed-code findings. Writes nothing. Does not change status."""
    findings: list[KnowledgeValidationFinding] = []
    findings.extend(_text_findings(entry))
    findings.extend(_evidence_findings(entry))
    findings.extend(_id_findings(entry))
    findings.extend(_unobservable_findings(entry))
    return findings


def entry_is_eligible(findings: list[KnowledgeValidationFinding]) -> bool:
    """True iff findings is empty. Eligibility is not acceptance."""
    return not findings


def _text_findings(entry: KnowledgeEntry) -> list[KnowledgeValidationFinding]:
    findings: list[KnowledgeValidationFinding] = []
    for name in _TEXT_FIELDS:
        value = getattr(entry, name)
        if not isinstance(value, str) or _is_placeholder(name, value):
            findings.append(_finding("missing_required_text", name, name, entry.id))
    return findings


def _evidence_findings(entry: KnowledgeEntry) -> list[KnowledgeValidationFinding]:
    if not entry.evidence_kinds:
        return [_finding("evidence_kinds_empty", "evidence_kinds", "empty", entry.id)]
    allowed = allowlist_for(entry.mode)
    distinct = dict.fromkeys(entry.evidence_kinds)
    return [
        _finding("evidence_kind_not_allowlisted", "evidence_kinds", kind, entry.id)
        for kind in distinct
        if kind not in allowed
    ]


def _id_findings(entry: KnowledgeEntry) -> list[KnowledgeValidationFinding]:
    prefix = f"{entry.mode}."
    if entry.id.startswith(prefix) or entry.id.startswith("all."):
        return []
    return [_finding("id_mode_mismatch", "id", entry.mode, entry.id)]


def _unobservable_findings(
    entry: KnowledgeEntry,
) -> list[KnowledgeValidationFinding]:
    findings: list[KnowledgeValidationFinding] = []
    for name in _PROSE_FIELDS:
        text = getattr(entry, name)
        if not isinstance(text, str):
            continue
        for pattern, label in _UNOBSERVABLE:
            if pattern.search(text):
                findings.append(
                    _finding("unobservable_claim_in_entry", name, label, entry.id)
                )
    return findings


def _is_placeholder(field: str, value: str) -> bool:
    normalized = value.strip().casefold()
    if not normalized:
        return True
    allowed = _FIELD_ALLOWED_VALUES.get(field, frozenset())
    return normalized in _PLACEHOLDERS - allowed


def _finding(
    code: KnowledgeValidationCode,
    field: str,
    detail: str,
    entry_id: str,
) -> KnowledgeValidationFinding:
    return KnowledgeValidationFinding(
        code=code,
        field=field,
        detail=detail,
        entry_id=entry_id,
    )
