"""M4D report schema tests. No provider is called except a local stub."""

from __future__ import annotations

import json

import pytest

from splatoon3_ai_coach.coach.llm_client import LLMProvider
from splatoon3_ai_coach.coach.match_coaching import generate_match_coaching
from splatoon3_ai_coach.coach.match_context import (
    ContextLimitation,
    EvidenceRef,
    KnowledgeRef,
    MatchCoachingContext,
)
from splatoon3_ai_coach.coach.match_report import (
    REPORT_SCHEMA_VERSION,
    MatchReportValidationError,
    validate_match_coaching_report,
    validate_match_coaching_report_for_publication,
)


class _Stub(LLMProvider):
    """In-process provider. It does not open a network connection."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        self.calls.append((system_prompt, user_prompt))
        return "one assessment"


def _evidence(alias: str) -> EvidenceRef:
    return EvidenceRef(
        alias=alias,
        source="segment",
        track="player_lifecycle",
        event_keys=[f"event:{alias}"],
    )


def _knowledge(entry_id: str) -> KnowledgeRef:
    return KnowledgeRef(
        id=entry_id,
        title="Title",
        mode="rainmaker",
        principle="Principle",
        situation="Situation",
        sequence_or_transition="Sequence",
        evidence_kinds=["player_lifecycle"],
        evidence_needed_to_apply="A lifecycle record.",
        cannot_be_concluded="Who won.",
    )


def _context(
    *,
    knowledge: list[KnowledgeRef] | None = None,
    limitations: list[ContextLimitation] | None = None,
) -> MatchCoachingContext:
    return MatchCoachingContext(
        analysis_id="m4d-test",
        battle_mode_id="rainmaker",
        stage_id="stage-a",
        game_flow_sha256="abc",
        match={
            "domain_start": None,
            "domain_end": None,
            "domain_end_reason": None,
            "battle_mode_id": "rainmaker",
            "stage_id": "stage-a",
        },
        evidence=[_evidence("E1"), _evidence("E2")],
        knowledge=list(knowledge or []),
        limitations=list(limitations or []),
    )


def _item(
    role: str,
    aliases: list[str],
    text: str = "A supported moment.",
) -> dict[str, object]:
    return {"text": text, "role": role, "evidence_aliases": aliases}


def _payload() -> dict[str, object]:
    return {
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "match_summary": "The match moved from a stable open into one recovery.",
        "key_moments": [_item("observation", ["E1", "E2"])],
        "strengths": [_item("interpretation", ["E2"], "The recovery held.")],
        "improvement_opportunity": _item("observation", ["E1"], "One opening."),
        "supporting_evidence": ["E1", "E2"],
        "next_match_advice": ["Wait for the next life before re-entering."],
        "knowledge_ids": [],
        "knowledge_grounding": "none",
        "limitations": ["The match result is not available."],
        "lens": "holistic",
    }


def _validate(
    payload: dict[str, object],
    context: MatchCoachingContext | None = None,
) -> object:
    return validate_match_coaching_report(
        json.dumps(payload),
        context if context is not None else _context(),
    )


def test_complete_report_is_accepted() -> None:
    report = _validate(_payload())

    assert report.report_schema_version == "m4d-1"
    assert report.lens == "holistic"
    assert report.key_moments[0].evidence_aliases == ["E1", "E2"]
    assert report.strengths[0].role == "interpretation"
    assert report.knowledge_ids == []
    assert report.knowledge_grounding == "none"


def test_empty_strengths_and_advice_are_valid() -> None:
    payload = _payload()
    payload["strengths"] = []
    payload["next_match_advice"] = []
    payload["supporting_evidence"] = ["E1", "E2"]

    report = _validate(payload)

    assert report.strengths == []
    assert report.next_match_advice == []


def test_null_improvement_opportunity_is_valid() -> None:
    payload = _payload()
    payload["improvement_opportunity"] = None

    report = _validate(payload)

    assert report.improvement_opportunity is None


def test_interpretation_may_cite_no_alias() -> None:
    payload = _payload()
    payload["key_moments"] = [_item("interpretation", [])]
    payload["strengths"] = []
    payload["improvement_opportunity"] = None
    payload["supporting_evidence"] = []

    report = _validate(payload)

    assert report.key_moments[0].role == "interpretation"
    assert report.key_moments[0].evidence_aliases == []


def test_injected_knowledge_uses_accepted_grounding() -> None:
    context = _context(knowledge=[_knowledge("rainmaker.a"), _knowledge("rainmaker.b")])
    payload = _payload()
    payload["knowledge_ids"] = ["rainmaker.b", "rainmaker.a"]
    payload["knowledge_grounding"] = "accepted"

    report = _validate(payload, context)

    assert report.knowledge_ids == ["rainmaker.b", "rainmaker.a"]
    assert report.knowledge_grounding == "accepted"


def _invalid_payloads() -> list[dict[str, object]]:
    missing_summary = _payload()
    missing_summary.pop("match_summary")
    missing_opportunity = _payload()
    missing_opportunity.pop("improvement_opportunity")
    wrong_version = _payload()
    wrong_version["report_schema_version"] = "m4c-1"
    wrong_lens = _payload()
    wrong_lens["lens"] = "focused"
    wrong_role = _payload()
    wrong_role["key_moments"] = [_item("judgment", ["E1"])]
    bare_observation = _payload()
    bare_observation["key_moments"] = [_item("observation", [])]
    bad_item = _payload()
    bad_item["key_moments"] = ["not an item"]
    bad_opportunity = _payload()
    bad_opportunity["improvement_opportunity"] = ["E1"]
    bad_type = _payload()
    bad_type["match_summary"] = 12
    extra_field = _payload()
    extra_field["ranking"] = []
    bad_grounding = _payload()
    bad_grounding["knowledge_grounding"] = "partial"
    return [
        missing_summary,
        missing_opportunity,
        wrong_version,
        wrong_lens,
        wrong_role,
        bare_observation,
        bad_item,
        bad_opportunity,
        bad_type,
        extra_field,
        bad_grounding,
    ]


@pytest.mark.parametrize("payload", _invalid_payloads())
def test_schema_violations_are_rejected(payload: dict[str, object]) -> None:
    with pytest.raises(MatchReportValidationError, match="schema"):
        _validate(payload)


@pytest.mark.parametrize(
    "raw",
    ["not json", "", "[]", "null", '```json\n{"lens": "holistic"}\n```'],
)
def test_malformed_json_is_rejected(raw: str) -> None:
    with pytest.raises(MatchReportValidationError, match="JSON"):
        validate_match_coaching_report(raw, _context())


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("key_moments", [_item("observation", ["E9"])]),
        ("strengths", [_item("observation", ["E9"])]),
        (
            "improvement_opportunity",
            _item("observation", ["E9"]),
        ),
        ("supporting_evidence", ["E9"]),
    ],
)
def test_unknown_alias_is_rejected(field: str, value: object) -> None:
    payload = _payload()
    payload[field] = value

    with pytest.raises(MatchReportValidationError, match="unknown alias"):
        _validate(payload)


def test_unknown_item_alias_is_withheld_without_rejecting_supported_claims() -> None:
    payload = _payload()
    payload["strengths"] = [_item("observation", ["E9"], "Unsupported strength.")]

    result = validate_match_coaching_report_for_publication(
        json.dumps(payload), _context()
    )

    assert result.outcome == "report_partial"
    assert result.report is not None
    assert [item.text for item in result.report.key_moments] == ["A supported moment."]
    assert result.report.strengths == []
    assert len(result.rejections) == 1
    assert result.rejections[0].statement_site == "strengths[0]"


def test_all_unsupported_narrative_claims_remain_rejected() -> None:
    payload = _payload()
    payload["match_summary"] = "At 1:42, the match changed."
    payload["key_moments"] = [
        _item("observation", ["E1"], "At 1:42, the player lost control.")
    ]
    payload["strengths"] = []
    payload["improvement_opportunity"] = None
    payload["next_match_advice"] = []

    result = validate_match_coaching_report_for_publication(
        json.dumps(payload), _context()
    )

    assert result.outcome == "report_invalid"
    assert result.report is None
    assert result.fatal_error is not None
    assert "no supported player-facing claims" in str(result.fatal_error)


def test_unknown_knowledge_id_is_rejected() -> None:
    payload = _payload()
    payload["knowledge_ids"] = ["rainmaker.missing"]
    payload["knowledge_grounding"] = "accepted"

    with pytest.raises(MatchReportValidationError, match="knowledge id"):
        _validate(payload, _context(knowledge=[_knowledge("rainmaker.injected")]))


def test_source_pack_id_absent_from_context_is_rejected() -> None:
    """Membership uses the context list, not a knowledge-pack file."""
    context = _context(knowledge=[_knowledge("rainmaker.injected")])
    payload = _payload()
    payload["knowledge_ids"] = ["rainmaker.only_in_source_yaml"]
    payload["knowledge_grounding"] = "accepted"
    assert "rainmaker.only_in_source_yaml" not in {item.id for item in context.knowledge}

    with pytest.raises(MatchReportValidationError, match="knowledge id"):
        _validate(payload, context)


@pytest.mark.parametrize(
    ("ids", "grounding"),
    [
        ([], "accepted"),
        (["rainmaker.a"], "none"),
    ],
)
def test_knowledge_grounding_must_match_cited_ids(ids: list[str], grounding: str) -> None:
    context = _context(knowledge=[_knowledge("rainmaker.a")])
    payload = _payload()
    payload["knowledge_ids"] = ids
    payload["knowledge_grounding"] = grounding

    with pytest.raises(MatchReportValidationError, match="knowledge_grounding"):
        _validate(payload, context)


def test_thin_match_without_a_winner_is_accepted() -> None:
    context = _context(
        limitations=[
            ContextLimitation(
                code="match_result_unavailable",
                note="No match result was observed.",
            )
        ]
    )
    assert context.scenarios == []
    assert context.sequences == []
    assert any(item.code == "match_result_unavailable" for item in context.limitations)
    payload = _payload()
    payload["match_summary"] = "The evidence is thin. The match result is unavailable."
    payload["key_moments"] = []
    payload["strengths"] = []
    payload["improvement_opportunity"] = None
    payload["supporting_evidence"] = []
    payload["next_match_advice"] = []

    report = _validate(payload, context)

    assert report.improvement_opportunity is None
    assert "winner" not in report.match_summary.lower()


def test_m4c_text_is_unchanged_and_validation_does_not_call_again() -> None:
    provider = _Stub()
    context = _context()

    raw = generate_match_coaching(context, provider)

    assert raw == "one assessment"
    assert len(provider.calls) == 1
    with pytest.raises(MatchReportValidationError):
        validate_match_coaching_report(raw, context)
    assert len(provider.calls) == 1
