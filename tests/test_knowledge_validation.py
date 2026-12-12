"""M6 knowledge validation. Eligibility is not acceptance."""

from __future__ import annotations

from pathlib import Path

import yaml

from splatoon3_ai_coach.coach import match_shadow
from splatoon3_ai_coach.coach.knowledge_pack import KnowledgeEntry, select_knowledge
from splatoon3_ai_coach.coach.knowledge_validation import (
    entry_is_eligible,
    validate_knowledge_entry,
)
from splatoon3_ai_coach.coach.match_audit import audit_match_report
from splatoon3_ai_coach.coach.match_context import (
    ContextLimitation,
    EvidenceRef,
    MatchCoachingContext,
)
from splatoon3_ai_coach.coach.match_report import MatchCoachingReport, MatchReportItem


def _entry(**overrides: object) -> KnowledgeEntry:
    payload: dict[str, object] = {
        "id": "rainmaker.regroup",
        "title": "Regroup after death",
        "mode": "rainmaker",
        "status": "draft",
        "principle": "Reset after a death before the next push.",
        "situation": "The local player has just died.",
        "sequence_or_transition": "death_recovery",
        "evidence_kinds": ["player_lifecycle"],
        "evidence_needed_to_apply": "A death sequence with a return to play.",
        "cannot_be_concluded": "The death was caused by a bad fight choice.",
    }
    payload.update(overrides)
    return KnowledgeEntry.model_validate(payload)


def _codes(entry: KnowledgeEntry) -> set[str]:
    return {item.code for item in validate_knowledge_entry(entry)}


def test_eligible_baseline_is_unchanged_and_eligible() -> None:
    entry = _entry()
    before = entry.model_dump()

    findings = validate_knowledge_entry(entry)

    assert findings == []
    assert entry_is_eligible(findings) is True
    assert entry.model_dump() == before
    assert entry.status == "draft"


def test_empty_evidence_kinds_is_flagged() -> None:
    entry = _entry(evidence_kinds=[])

    findings = validate_knowledge_entry(entry)

    assert {item.code for item in findings} == {"evidence_kinds_empty"}
    assert entry_is_eligible(findings) is False


def test_disallowed_kind_is_flagged() -> None:
    for kind in ("map_ink", "rainmaker_possession"):
        findings = validate_knowledge_entry(_entry(evidence_kinds=[kind]))
        assert {item.code for item in findings} == {"evidence_kind_not_allowlisted"}
        assert any(item.detail == kind for item in findings)


def test_sz_kind_on_rainmaker_is_flagged() -> None:
    findings = validate_knowledge_entry(_entry(evidence_kinds=["zone_control"]))

    assert {item.code for item in findings} == {"evidence_kind_not_allowlisted"}
    assert any(item.detail == "zone_control" for item in findings)


def test_sz_kind_on_splat_zones_is_eligible() -> None:
    entry = _entry(
        id="splat_zones.retake",
        mode="splat_zones",
        evidence_kinds=["zone_control"],
    )

    findings = validate_knowledge_entry(entry)

    assert findings == []
    assert entry_is_eligible(findings) is True


def test_all_mode_rejects_sz_only_kind() -> None:
    entry = _entry(
        id="all.numbers",
        mode="all",
        evidence_kinds=["zone_control"],
    )

    assert _codes(entry) == {"evidence_kind_not_allowlisted"}


def test_placeholder_cannot_be_concluded_is_flagged() -> None:
    for value in ("   ", "n/a", "TODO", "fill later"):
        findings = validate_knowledge_entry(_entry(cannot_be_concluded=value))
        assert "missing_required_text" in {item.code for item in findings}
        assert any(item.field == "cannot_be_concluded" for item in findings)
    blank = _entry().model_copy(update={"cannot_be_concluded": ""})
    findings = validate_knowledge_entry(blank)
    assert "missing_required_text" in {item.code for item in findings}


def test_repeated_invalid_kinds_yield_one_finding_each_in_first_seen_order() -> None:
    entry = _entry(
        evidence_kinds=[
            "map_ink",
            "player_lifecycle",
            "map_ink",
            "rainmaker_possession",
            "map_ink",
            "rainmaker_possession",
        ]
    )

    findings = validate_knowledge_entry(entry)

    assert [item.detail for item in findings] == ["map_ink", "rainmaker_possession"]
    assert {item.code for item in findings} == {"evidence_kind_not_allowlisted"}
    assert len({(item.code, item.field, item.detail) for item in findings}) == 2


def test_repeated_valid_kinds_stay_eligible() -> None:
    entry = _entry(evidence_kinds=["roster", "roster", "player_lifecycle"])

    assert validate_knowledge_entry(entry) == []


def test_none_is_a_valid_sequence_or_transition() -> None:
    for value in ("none", "None", "NONE", "  none  "):
        findings = validate_knowledge_entry(_entry(sequence_or_transition=value))
        assert findings == []
        assert entry_is_eligible(findings) is True


def test_other_placeholders_remain_invalid_for_sequence_or_transition() -> None:
    for value in ("n/a", "na", "TODO", "tbd", "placeholder", "fill later", "   "):
        findings = validate_knowledge_entry(_entry(sequence_or_transition=value))
        assert [(item.code, item.field) for item in findings] == [
            ("missing_required_text", "sequence_or_transition")
        ]


def test_none_remains_a_placeholder_in_every_other_text_field() -> None:
    for field in (
        "title",
        "principle",
        "situation",
        "evidence_needed_to_apply",
        "cannot_be_concluded",
    ):
        for value in ("none", "None", " NONE "):
            findings = validate_knowledge_entry(_entry(**{field: value}))
            assert [(item.code, item.field) for item in findings] == [
                ("missing_required_text", field)
            ]


def test_placeholder_principle_is_flagged() -> None:
    findings = validate_knowledge_entry(_entry(principle="placeholder"))

    assert "missing_required_text" in {item.code for item in findings}
    assert any(item.field == "principle" for item in findings)
    assert entry_is_eligible(findings) is False


def test_id_mode_mismatch_is_flagged() -> None:
    findings = validate_knowledge_entry(_entry(id="sz.foo", mode="rainmaker"))

    assert {item.code for item in findings} == {"id_mode_mismatch"}


def test_unobservable_prose_is_flagged() -> None:
    for text, label in (
        ("We won after the push.", "winner"),
        ("The player was out of position.", "position"),
    ):
        findings = validate_knowledge_entry(_entry(principle=text))
        assert any(item.code == "unobservable_claim_in_entry" for item in findings)
        assert any(item.detail == label for item in findings)


def test_validator_does_not_write_a_planted_pack(tmp_path: Path) -> None:
    pack_path = tmp_path / "rainmaker.yaml"
    planted = b"entries: []\n"
    pack_path.write_bytes(planted)
    inode = pack_path.stat().st_ino
    entry = _entry(principle="We won the match.")
    before = entry.model_dump()

    findings = validate_knowledge_entry(entry)

    assert any(item.code == "unobservable_claim_in_entry" for item in findings)
    assert entry.model_dump() == before
    assert pack_path.stat().st_ino == inode
    assert pack_path.read_bytes() == planted


def test_eligible_draft_is_not_injected(tmp_path: Path) -> None:
    entry = _entry(status="draft")
    findings = validate_knowledge_entry(entry)
    pack_path = tmp_path / "rainmaker.yaml"
    pack_path.write_text(
        yaml.safe_dump({"entries": [entry.model_dump(mode="json")]}),
        encoding="utf-8",
    )

    selected, pack_hash = select_knowledge("rainmaker", pack_path=pack_path)

    assert findings == []
    assert entry_is_eligible(findings) is True
    assert entry.status == "draft"
    assert selected == []
    assert pack_hash is not None


def test_m5_report_audit_does_not_import_knowledge_validation() -> None:
    assert not hasattr(match_shadow, "validate_knowledge_entry")
    assert "knowledge_validation" not in match_shadow.__dict__
    context = MatchCoachingContext(
        analysis_id="m6-guard",
        battle_mode_id="rainmaker",
        stage_id="stage-a",
        game_flow_sha256="abc",
        match={
            "domain_start": 1.0,
            "domain_end": 100.0,
            "domain_end_reason": "clock_zero",
            "battle_mode_id": "rainmaker",
            "stage_id": "stage-a",
        },
        evidence=[
            EvidenceRef(
                alias="E1",
                source="segment",
                track="player_lifecycle",
                state="alive",
                start_earliest=4.0,
                end_latest=8.0,
                snapshot_times=[4.0],
                evidence_ids=["life-4"],
            )
        ],
        limitations=[
            ContextLimitation(
                code="match_result_unavailable",
                note="No match result was observed.",
            )
        ],
    )
    report = MatchCoachingReport(
        report_schema_version="m4d-1",
        match_summary="The evidence is thin.",
        key_moments=[
            MatchReportItem(
                text="The state was alive at 4.",
                role="interpretation",
                evidence_aliases=["E1"],
            )
        ],
        strengths=[],
        improvement_opportunity=None,
        supporting_evidence=["E1"],
        next_match_advice=[],
        knowledge_ids=[],
        knowledge_grounding="none",
        limitations=["The match result is not available."],
        lens="holistic",
    )

    assert audit_match_report(report, context) == []
