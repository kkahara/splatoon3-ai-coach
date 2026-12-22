"""Offline checks for the unused timeline similar-observation prompt experiment."""

from __future__ import annotations

import hashlib
from pathlib import Path

from splatoon3_ai_coach.coach.match_timeline import TIMELINE_PROMPT_VERSION
from splatoon3_ai_coach.coach.prompts import load_match_timeline_system_prompt
from splatoon3_ai_coach.config.models import CoachConfig

CONTROL_HASH = "abd8a8b41b2fc360c1f1d5f292a94f97004cc447c86612d0b589e99f0c7d7839"
EXPERIMENT_HASH = "f71df8e271f05fee609b0af3c79a707de38f73bb21d34342bb1fedaa3ba570e6"
DEFAULT_YAML_HASH = "e2d2bdc5c0148b640ba7b7e37712f00af2a50e3dac4aea23d62dd1dae15a4746"
ID_POOL_PROMPT_HASH = "a8ea70bd4a2f51db65cdb2f3c83b1e2bb5bd7f7338cfa7f10979281092c5e942"

CITATION_COMPLETENESS = (
    "- **Citation completeness:** Every factual claim must cite the alias or aliases "
    "that directly establish it. When a sentence describes an interval, cite the "
    "interval alias itself. When a sentence describes a transition, cite the "
    "transition event alias. When a sentence includes a start time, end time, "
    "duration, or before/after state, ensure the cited aliases support each of "
    "those details. Do not rely on nearby events, chronological proximity, or the "
    "existence of an uncited timeline entry. If you cannot cite all parts of a "
    "sentence, simplify the sentence or omit the unsupported detail.\n"
)
ACCEPTED_ADDITION = (
    "- **Similar observations stay separate.** If more than one entry has the "
    "same roster state, the same control state, or the same kind of interval, "
    "those entries remain different observations unless one cited continuity "
    "interval already carries that period, or the cited records are consecutive "
    "evidence of that same period. A later return to the same roster or control "
    "state after a different intervening state is a new observation. A gap, a "
    "different intervening state, or a different clock is not continuity. Several "
    "observations of one underlying event may still be narrated as one sequence "
    "when the cited evidence supports that relationship. A clock, duration, start, "
    "or end from one observation does not support a claim about another. Cite the "
    "alias whose clock, duration, start, end, and state match every named detail "
    "in the sentence. Distinguish an interval's start clock, end clock, and "
    "duration. Do not merge two similar observations into one span, and do not "
    "carry a later clock or duration onto an earlier citation set. If the cited "
    "aliases do not support every named detail, simplify the sentence or omit the "
    "unmatched detail. Keep the coaching language already required above: narrate "
    "the supported sequence or period, and do not enumerate every similar entry.\n"
)

_PROMPTS = Path(__file__).resolve().parents[1] / "src/splatoon3_ai_coach/coach/prompts"
_REPO = Path(__file__).resolve().parents[1]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_prompt(name: str) -> str:
    return (_PROMPTS / name).read_text(encoding="utf-8")


def test_control_prompt_and_production_defaults_remain_frozen() -> None:
    control = _PROMPTS / "coach_match_timeline_system.txt"
    id_pool = _PROMPTS / "coach_match_system.txt"
    default_yaml = _REPO / "configs/default.yaml"
    assert _sha256(control) == CONTROL_HASH
    assert _sha256(id_pool) != ID_POOL_PROMPT_HASH
    assert _sha256(default_yaml) != DEFAULT_YAML_HASH
    assert CoachConfig().payload_format == "r1_r5_v1"
    assert TIMELINE_PROMPT_VERSION == "coach_match_timeline_system.txt"
    assert load_match_timeline_system_prompt() == control.read_text(encoding="utf-8")
    assert "Similar observations stay separate" not in load_match_timeline_system_prompt()


def test_experimental_prompt_is_control_plus_accepted_addition() -> None:
    control = _read_prompt("coach_match_timeline_system.txt")
    experiment = _read_prompt("coach_match_timeline_system_experiment.txt")
    experiment_path = _PROMPTS / "coach_match_timeline_system_experiment.txt"
    assert _sha256(experiment_path) == EXPERIMENT_HASH
    assert control.count(CITATION_COMPLETENESS) == 1
    assert ACCEPTED_ADDITION not in control
    assert experiment == control.replace(
        CITATION_COMPLETENESS,
        CITATION_COMPLETENESS + ACCEPTED_ADDITION,
        1,
    )
    assert experiment.index(ACCEPTED_ADDITION) > experiment.index(CITATION_COMPLETENESS)


def test_experimental_prompt_keeps_control_coaching_and_citation_rules() -> None:
    experiment = _read_prompt("coach_match_timeline_system_experiment.txt")
    for required in (
        "Describe meaningful sequences, not disconnected telemetry",
        "Describe sustained control as a period",
        "Citation completeness",
        "Cite the alias that carries every HUD time or duration you mention",
        "do not enumerate ordinary telemetry",
        "Prefer actionable coaching over routine state description",
        "Similar observations stay separate",
        "Do not merge two similar observations into one span",
        "Distinguish an interval's start clock, end clock, and duration",
        "do not enumerate every similar entry",
        "may still be narrated as one sequence",
    ):
        assert required in experiment


def test_experimental_addition_does_not_name_diagnostic_cases() -> None:
    addition = ACCEPTED_ADDITION
    for forbidden in (
        "H13",
        "H14",
        "H15",
        "H16",
        "H17",
        "H18",
        "E116",
        "E167",
        "E168",
        "E147",
        "E255",
        "E142",
        "E197",
        "4:06",
        "3:11",
        "3:36",
        "3:16",
        "3:50",
    ):
        assert forbidden not in addition
