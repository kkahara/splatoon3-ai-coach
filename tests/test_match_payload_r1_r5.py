"""Production r1_r5_v1 serialization against the frozen R1+R5 views."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from splatoon3_ai_coach.coach.match_context import MatchCoachingContext
from splatoon3_ai_coach.coach.match_payload import (
    encode_id_pool_payload,
    encode_r1_r5_payload,
    serialize_coach_payload,
    serialize_r1_r5_context,
)
from splatoon3_ai_coach.config.models import CoachConfig

_REPO = Path(__file__).resolve().parents[1]
_CLOSEOUT = _REPO / "evaluations" / "current_path_qa_complete_20261221"
_FROZEN = _REPO / "evaluations" / "payload_usefulness_20261221" / "offline_r1_r5"

FROZEN_MATCHES: dict[str, dict[str, str]] = {
    "match_D": {
        "context_sha256": (
            "af583107723f207e0a4fba118fee0b05fc64f50acc701f6d206beea2be7e09ba"
        ),
        "candidate_sha256": (
            "b03dfaf793f1a4e9ad5f1efb5a62353a4bd20277d0cbb9f9deed77d75fc56fb7"
        ),
    },
    "match_G": {
        "context_sha256": (
            "d8f13e1ad82a06a5f47caafec54abf2d28739c6d8a2a6f242c5f7af8f3c55309"
        ),
        "candidate_sha256": (
            "83b360623f08715b785028ba91cf40836e3b2cc8803fc0af79702b5b7ca6a898"
        ),
    },
    "match_I": {
        "context_sha256": (
            "b59c67c3175d3402cbb7e7778ba4277fae590281aa1a10fefe76229e21e05ad7"
        ),
        "candidate_sha256": (
            "bee2071142403445a20b825c02e7b3a931cf19d4f009ded1c6d8d8bc733034e6"
        ),
    },
    "match_1": {
        "context_sha256": (
            "c89f22d1655d93721fc4c650f1f9d89889c48fcc66ba42a310c832095c9725d5"
        ),
        "candidate_sha256": (
            "2e52c7093964692deadf983009ff909c99f670466885c16bc4b46ecdaadb1bec"
        ),
    },
}

_R1_KEYS = {
    "evidence_id_pool",
    "evidence_ids",
    "evidence_id_refs",
    "snapshot_times",
    "event_keys",
    "experiment_meta",
}


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _load_context(match_id: str) -> MatchCoachingContext:
    path = _CLOSEOUT / match_id / "coach_match" / "context.json"
    data = path.read_bytes()
    expected = FROZEN_MATCHES[match_id]["context_sha256"]
    assert _sha256_bytes(data) == expected
    return MatchCoachingContext.model_validate_json(data)


def _walk_keys(value: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(value, dict):
        found.update(value)
        for child in value.values():
            found.update(_walk_keys(child))
    elif isinstance(value, list):
        for child in value:
            found.update(_walk_keys(child))
    return found


def _aliases(payload: dict[str, Any]) -> list[str]:
    return [row["alias"] for row in payload.get("evidence", [])]


def _death_counts(payload: dict[str, Any]) -> dict[str, int]:
    scenarios = [
        row for row in payload.get("scenarios", []) if row.get("death_episode")
    ]
    dead_segments = [
        row
        for row in payload.get("segments", [])
        if row.get("track") == "player_lifecycle" and row.get("state") == "dead"
    ]
    alive_segments = [
        row
        for row in payload.get("segments", [])
        if row.get("track") == "player_lifecycle" and row.get("state") == "alive"
    ]
    dead_situations = [
        row
        for row in payload.get("situations", [])
        if (row.get("facets") or {}).get("lifecycle") == "dead"
    ]
    death_sequences = [
        row
        for row in payload.get("sequences", [])
        if row.get("kind") == "death_recovery"
    ]
    return {
        "scenario_deaths": len(scenarios),
        "dead_lifecycle_segments": len(dead_segments),
        "alive_lifecycle_segments": len(alive_segments),
        "dead_situations": len(dead_situations),
        "death_recovery_sequences": len(death_sequences),
    }


def _restore_missing(original: Any, candidate: Any) -> Any:
    """Fill R5 omissions so coaching-facing fields can be compared."""
    if isinstance(original, dict):
        restored: dict[str, Any] = {}
        candidate_map = candidate if isinstance(candidate, dict) else {}
        for key, original_value in original.items():
            if key in _R1_KEYS:
                restored[key] = original_value
                continue
            if key not in candidate_map:
                restored[key] = original_value
                continue
            restored[key] = _restore_missing(original_value, candidate_map[key])
        return restored
    if isinstance(original, list) and isinstance(candidate, list):
        return [
            _restore_missing(left, right)
            for left, right in zip(original, candidate, strict=True)
        ]
    return candidate


def test_default_payload_format_is_r1_r5() -> None:
    assert CoachConfig().payload_format == "r1_r5_v1"
    assert CoachConfig(payload_format="id_pool_v1").payload_format == "id_pool_v1"


@pytest.mark.parametrize("match_id", sorted(FROZEN_MATCHES))
def test_r1_r5_bytes_match_frozen_candidate(match_id: str) -> None:
    context = _load_context(match_id)
    produced = serialize_r1_r5_context(context).encode("utf-8")
    frozen_path = _FROZEN / match_id / "r1_r5.json"
    frozen = frozen_path.read_bytes()
    expected = FROZEN_MATCHES[match_id]["candidate_sha256"]
    assert _sha256_bytes(frozen) == expected
    assert produced == frozen
    assert _sha256_bytes(produced) == expected
    assert serialize_coach_payload(context, "r1_r5_v1").encode("utf-8") == frozen


@pytest.mark.parametrize("match_id", sorted(FROZEN_MATCHES))
def test_r1_r5_preserves_coaching_facing_facts(match_id: str) -> None:
    context = _load_context(match_id)
    id_pool = encode_id_pool_payload(context)
    compact = encode_r1_r5_payload(context)
    assert _aliases(id_pool) == _aliases(compact)
    assert _death_counts(id_pool) == _death_counts(compact)
    assert [
        (row.get("scenario_id"), (row.get("death_episode") or {}).get("death_time"))
        for row in id_pool.get("scenarios", [])
        if row.get("death_episode")
    ] == [
        (row.get("scenario_id"), (row.get("death_episode") or {}).get("death_time"))
        for row in compact.get("scenarios", [])
        if row.get("death_episode")
    ]
    assert id_pool.get("limitations") == compact.get("limitations")
    keys = _walk_keys(compact)
    assert not (keys & _R1_KEYS)
    restored = _restore_missing(id_pool, compact)
    for field in (
        "limitations",
        "scenarios",
        "situations",
        "segments",
        "sequences",
        "evidence",
        "match",
        "battle_mode_id",
        "stage_id",
    ):
        assert restored.get(field) == id_pool.get(field)
    clocks_left = [row.get("game_clock") for row in id_pool["evidence"]]
    clocks_right = [row.get("game_clock") for row in compact["evidence"]]
    for left, right in zip(clocks_left, clocks_right, strict=True):
        if left is None:
            assert right is None
        else:
            assert right == left
    assert json.loads(serialize_r1_r5_context(context)) == compact
