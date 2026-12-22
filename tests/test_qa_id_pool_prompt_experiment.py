"""Offline checks for the unused Ryzen QA id_pool prompt experiment."""

from __future__ import annotations

import hashlib
from pathlib import Path

from splatoon3_ai_coach.coach.match_context import PROMPT_VERSION
from splatoon3_ai_coach.coach.prompts import (
    load_match_system_prompt,
    load_match_timeline_system_prompt,
)
from splatoon3_ai_coach.config.models import CoachConfig
from tools.public_site.settings import DEFAULT_COACH_PIPELINE

MAC_ID_POOL_PROMPT_HASH = (
    "a8ea70bd4a2f51db65cdb2f3c83b1e2bb5bd7f7338cfa7f10979281092c5e942"
)
QA_ID_POOL_PROMPT_HASH = (
    "edb910bbf82074a07d4b46dcba7da3f10041c2ad0dae27a16b4b671038a96642"
)
QA_EXPERIMENT_PROMPT_HASH = (
    "17d91974d98b0115e4da61b9d8a2ae88154a9cc522c81152ec51bacf917ff49c"
)
TIMELINE_CONTROL_HASH = (
    "abd8a8b41b2fc360c1f1d5f292a94f97004cc447c86612d0b589e99f0c7d7839"
)
TIMELINE_EXPERIMENT_HASH = (
    "f71df8e271f05fee609b0af3c79a707de38f73bb21d34342bb1fedaa3ba570e6"
)
DEFAULT_YAML_HASH = "e2d2bdc5c0148b640ba7b7e37712f00af2a50e3dac4aea23d62dd1dae15a4746"
MATCH_REPORT_HASH = "ff6c924f49bb3330347545ccb80cb958bf7b4a35f693019f5c04f086187562f9"
MATCH_REPORT_TIME_HASH = (
    "a56e3ab9110782076c98adce97834a021d1a09d929e7f7b2734761bffbe82e21"
)

SECTION5_ANCHOR = "- Never assume a fixed match length to invent a clock value."
SECTION5_ADDITION = (
    "- Never assume a fixed match length to invent a clock value.\n"
    "- Every player-facing remaining-time value must be directly supported by a "
    "cited evidence alias. A remaining-time value must exist in the match context, "
    "belong to an evidence alias, and that specific alias must be cited by the "
    "statement. Satisfying the first two requirements does not satisfy the third. "
    "If a statement names multiple remaining-time values, every value must be "
    "supported by at least one of its cited aliases. Never use a clock from an "
    "uncited alias, even if that clock exists elsewhere in the match context.\n"
    "- When a cited reference has a HUD clock, write player-facing time as "
    "remaining-clock language such as `4:49 remaining` or `3:45 remaining`. Do not "
    "write unlabeled video spans such as `29.0 to 40.0`. Do not write "
    "`video time 36.5 seconds`.\n"
    "- Write a recovery duration as a separate duration, such as `8.5 seconds` and "
    "`10.5 seconds`. Do not join two recovery durations into a range. Write "
    "remaining time as `0:43 remaining`. Do not write remaining time as "
    "`final 43 seconds`."
)
SECTION6_ANCHOR = "Include each relevant alias only once in `supporting_evidence`."
SECTION6_ADDITION = (
    "Include each relevant alias only once in `supporting_evidence`.\n\n"
    "`supporting_evidence` contains evidence aliases only. Limitation codes belong "
    "in `limitations`. Never place a limitation code in `supporting_evidence`."
)
SECTION9_ANCHOR = "Do not invent evidence aliases, limitation codes, or knowledge IDs."
SECTION9_ADDITION = (
    "Do not invent evidence aliases, limitation codes, or knowledge IDs.\n\n"
    "Limitation codes belong in `limitations`. Evidence aliases belong in "
    "`evidence_aliases` and `supporting_evidence`. Never substitute one for the other."
)
SCHEMA_ANCHOR = (
    "- `supporting_evidence` must contain the unique aliases supporting the "
    "complete assessment."
)
SCHEMA_ADDITION = (
    "- `supporting_evidence` must contain the unique aliases supporting the "
    "complete assessment.\n"
    "- `supporting_evidence` contains evidence aliases only.\n"
    "- `limitations` contains limitation codes and explanatory limitations. Never "
    "place a limitation code in `supporting_evidence` or `evidence_aliases`."
)

_REPO = Path(__file__).resolve().parents[1]
_PROMPTS = _REPO / "src/splatoon3_ai_coach/coach/prompts"
_QA_SNAPSHOT = (
    _REPO
    / "evaluations/ryzen_qa_id_pool_validation_20261220/qa_coach_match_system.txt"
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _experimental_from_qa_snapshot() -> str:
    text = _read(_QA_SNAPSHOT)
    replacements = (
        (SECTION5_ANCHOR, SECTION5_ADDITION),
        (SECTION6_ANCHOR, SECTION6_ADDITION),
        (SECTION9_ANCHOR, SECTION9_ADDITION),
        (SCHEMA_ANCHOR, SCHEMA_ADDITION),
    )
    for old, new in replacements:
        assert text.count(old) == 1
        text = text.replace(old, new, 1)
    return text + "\n"


def test_production_and_qa_prompt_hashes_remain_frozen() -> None:
    """QA snapshots stay frozen. Current production prompt/config may change."""
    assert _sha256(_QA_SNAPSHOT) == QA_ID_POOL_PROMPT_HASH
    assert _sha256(_PROMPTS / "coach_match_timeline_system.txt") == TIMELINE_CONTROL_HASH
    assert (
        _sha256(_PROMPTS / "coach_match_timeline_system_experiment.txt")
        == TIMELINE_EXPERIMENT_HASH
    )
    assert CoachConfig().payload_format == "r1_r5_v1"
    assert DEFAULT_COACH_PIPELINE == "unit_v1"
    assert PROMPT_VERSION == "coach_match_system.txt"
    assert MAC_ID_POOL_PROMPT_HASH != _sha256(_PROMPTS / "coach_match_system.txt")
    assert DEFAULT_YAML_HASH != _sha256(_REPO / "configs/default.yaml")


def test_production_loader_still_reads_control_prompt() -> None:
    control = _read(_PROMPTS / "coach_match_system.txt")
    experiment = _read(_PROMPTS / "coach_match_system_qa_experiment.txt")
    loaded = load_match_system_prompt()

    assert loaded == control
    assert loaded != experiment
    assert "Every player-facing remaining-time value must be directly supported" not in (
        loaded
    )
    assert load_match_timeline_system_prompt() == _read(
        _PROMPTS / "coach_match_timeline_system.txt"
    )


def test_experimental_prompt_is_qa_snapshot_plus_four_insertions() -> None:
    experiment_path = _PROMPTS / "coach_match_system_qa_experiment.txt"
    experiment = _read(experiment_path)
    snapshot = _read(_QA_SNAPSHOT)

    assert _sha256(experiment_path) == QA_EXPERIMENT_PROMPT_HASH
    assert experiment == _experimental_from_qa_snapshot()
    assert "## 3a." not in experiment
    assert "## 3a." not in snapshot
    for addition in (
        SECTION5_ADDITION,
        SECTION6_ADDITION,
        SECTION9_ADDITION,
        SCHEMA_ADDITION,
    ):
        assert addition not in snapshot
        assert experiment.count(addition) == 1


def test_experimental_prompt_states_the_four_output_rules() -> None:
    experiment = _read(_PROMPTS / "coach_match_system_qa_experiment.txt")
    for required in (
        "must exist in the match context, belong to an evidence alias, and that "
        "specific alias must be cited by the statement",
        "Never use a clock from an uncited alias",
        "`4:49 remaining`",
        "Do not write unlabeled video spans such as `29.0 to 40.0`",
        "Do not write `video time 36.5 seconds`",
        "`supporting_evidence` contains evidence aliases only",
        "Limitation codes belong in `limitations`",
        "`8.5 seconds` and `10.5 seconds`",
        "`0:43 remaining`",
        "Do not write remaining time as `final 43 seconds`",
        '"supporting_evidence": ["exact alias from the context"]',
        '"limitations": ["string"]',
    ):
        assert required in experiment
