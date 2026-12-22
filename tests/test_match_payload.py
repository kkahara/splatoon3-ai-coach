"""Offline structural tests for compact match-context payloads."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from splatoon3_ai_coach.coach.match_context import EvidenceRef, MatchCoachingContext
from splatoon3_ai_coach.coach.match_context_build import (
    serialize_match_coaching_context,
)
from splatoon3_ai_coach.coach.match_payload import (
    IdPoolPayloadError,
    decode_id_pool_payload,
    encode_id_pool_payload,
    serialize_coach_payload,
    serialize_id_pool_context,
)
from splatoon3_ai_coach.config import default_config_path, load_config
from splatoon3_ai_coach.config.models import CoachConfig


def _context() -> MatchCoachingContext:
    return MatchCoachingContext(
        analysis_id="id-pool-test",
        battle_mode_id="rainmaker",
        stage_id="stage-a",
        game_flow_sha256="a" * 64,
        match={"domain_start": 0.0, "domain_end": 100.0},
        segments=[
            {
                "track": "player_lifecycle",
                "state": "alive",
                "provenance": {
                    "event_keys": ["evt-1"],
                    "scenario_id": None,
                    "snapshot_times": [1.0],
                    "evidence_ids": ["id-a", "id-a", "id-b"],
                },
                "custom_fact": {"kept": True},
            }
        ],
        situations=[
            {
                "anchor_time": 1.0,
                "provenance": {
                    "event_keys": [],
                    "scenario_id": None,
                    "snapshot_times": [],
                    "evidence_ids": ["id-b", "id-c"],
                },
            }
        ],
        sequences=[
            {
                "kind": "death_recovery",
                "anchor_time": 2.0,
                "provenance": {
                    "event_keys": ["evt-2"],
                    "scenario_id": "death-1",
                    "snapshot_times": [],
                    "evidence_ids": [],
                },
            }
        ],
        scenarios=[
            {
                "scenario_id": "death-1",
                "relations": {"next_engagement_id": "engagement-1"},
            }
        ],
        evidence=[
            EvidenceRef(
                alias="E1",
                source="segment",
                track="player_lifecycle",
                evidence_ids=["id-c", "id-a", "id-c"],
                snapshot_times=[1.0],
            )
        ],
    )


def test_empty_evidence_id_list_round_trips() -> None:
    """An empty list is valid provenance. A blank ID string is not asserted."""
    context = _context()
    assert context.sequences[0]["provenance"]["evidence_ids"] == []
    restored = decode_id_pool_payload(encode_id_pool_payload(context))
    assert restored.sequences[0]["provenance"]["evidence_ids"] == []


def test_missing_evidence_ids_field_fails() -> None:
    compact = encode_id_pool_payload(_context())
    del compact["segments"][0]["provenance"]["evidence_ids"]
    with pytest.raises(IdPoolPayloadError, match="missing"):
        decode_id_pool_payload(compact)


def test_omitted_payload_format_resolves_to_r1_r5(tmp_path: Path) -> None:
    raw = yaml.safe_load(default_config_path().read_text(encoding="utf-8"))
    del raw["coach"]["payload_format"]
    path = tmp_path / "omitted-format.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    assert load_config(path).coach.payload_format == "r1_r5_v1"


def test_configuration_defaults_to_r1_r5_and_keeps_rollbacks() -> None:
    assert CoachConfig().payload_format == "r1_r5_v1"
    assert CoachConfig(payload_format="original_v1").payload_format == "original_v1"
    assert CoachConfig(payload_format="id_pool_v1").payload_format == "id_pool_v1"
    assert CoachConfig(payload_format="r1_r5_v1").payload_format == "r1_r5_v1"
    with pytest.raises(ValidationError):
        CoachConfig(payload_format="compressed")


def test_id_pool_round_trip_preserves_all_fields_and_duplicate_order() -> None:
    original = _context()
    compact = encode_id_pool_payload(original)

    assert compact["evidence_id_pool"] == ["id-a", "id-b", "id-c"]
    assert compact["segments"][0]["provenance"]["evidence_ids"] == [0, 0, 1]
    assert compact["evidence"][0]["evidence_ids"] == [2, 0, 2]
    assert compact["segments"][0]["custom_fact"] == {"kept": True}
    assert compact["scenarios"] == original.scenarios

    restored = decode_id_pool_payload(compact)
    assert restored.model_dump(mode="json") == original.model_dump(
        mode="json"
    )


def test_compact_json_and_mapping_order_are_deterministic() -> None:
    context = _context()
    first = serialize_id_pool_context(context)
    second = serialize_id_pool_context(context)
    assert first == second

    payload = encode_id_pool_payload(context)
    reordered = dict(reversed(list(payload.items())))
    assert serialize_id_pool_context(decode_id_pool_payload(reordered)) == first


def test_original_format_is_unchanged_and_is_the_default() -> None:
    context = _context()
    original = serialize_match_coaching_context(context)
    assert hashlib.sha256(original.encode("utf-8")).hexdigest() == (
        "7dee0b867a88b6e44746c38763396dc4a22fb4e9063d4553a64a675dd688e414"
    )
    assert serialize_coach_payload(context, "original_v1") == original
    assert serialize_coach_payload(context, "id_pool_v1") == serialize_id_pool_context(
        context
    )
    r1_r5 = serialize_coach_payload(context, "r1_r5_v1")
    parsed = json.loads(r1_r5)
    assert "evidence_id_pool" not in parsed
    assert "experiment_meta" not in parsed
    with pytest.raises(IdPoolPayloadError, match="unsupported"):
        serialize_coach_payload(context, "other")


def test_empty_context_has_empty_pool_and_round_trips() -> None:
    context = MatchCoachingContext(
        analysis_id="empty",
        battle_mode_id=None,
        stage_id=None,
        game_flow_sha256="b" * 64,
        match={},
    )
    compact = encode_id_pool_payload(context)
    assert compact["evidence_id_pool"] == []
    assert decode_id_pool_payload(compact).model_dump(
        mode="json"
    ) == context.model_dump(mode="json")


def test_decode_accepts_utf8_bytes_and_json_text() -> None:
    compact = serialize_id_pool_context(_context())
    expected = _context().model_dump(mode="json")
    assert decode_id_pool_payload(compact).model_dump(mode="json") == expected
    assert decode_id_pool_payload(compact.encode("utf-8")).model_dump(
        mode="json"
    ) == expected


@pytest.mark.parametrize(
    ("corruption", "message"),
    [
        ("missing_pool", "string list"),
        ("duplicate_pool", "duplicate strings"),
        ("too_large", "out of range"),
        ("boolean_index", "non-integer"),
        ("negative_index", "out of range"),
        ("false_marker", "must be true"),
        ("unknown_owner", "unsupported provenance owner"),
    ],
)
def test_malformed_references_fail_closed(corruption: str, message: str) -> None:
    compact = copy.deepcopy(encode_id_pool_payload(_context()))
    if corruption == "missing_pool":
        compact.pop("evidence_id_pool")
    elif corruption == "duplicate_pool":
        compact["evidence_id_pool"][1] = "id-a"
    elif corruption == "false_marker":
        compact["segments"][0]["provenance"]["evidence_id_refs"] = False
    elif corruption == "unknown_owner":
        compact["scenarios"][0]["evidence_ids"] = [0]
    else:
        index_by_corruption = {
            "too_large": 99,
            "boolean_index": True,
            "negative_index": -1,
        }
        compact["segments"][0]["provenance"]["evidence_ids"][0] = (
            index_by_corruption[corruption]
        )
    with pytest.raises(IdPoolPayloadError, match=message):
        decode_id_pool_payload(compact)


def test_unreferenced_pool_entry_fails() -> None:
    compact = encode_id_pool_payload(_context())
    compact["evidence_id_pool"].append("not-used")
    with pytest.raises(IdPoolPayloadError, match="unreferenced"):
        decode_id_pool_payload(compact)


@pytest.mark.parametrize("payload", [b"\xff", "{", "[]", 12])
def test_malformed_json_or_root_fails(payload) -> None:
    with pytest.raises(IdPoolPayloadError):
        decode_id_pool_payload(payload)


def test_context_with_duplicate_reference_remains_duplicate_after_decode() -> None:
    compact = encode_id_pool_payload(_context())
    refs = compact["evidence"][0]["evidence_ids"]
    assert refs == [2, 0, 2]
    assert decode_id_pool_payload(compact).evidence[0].evidence_ids == [
        "id-c",
        "id-a",
        "id-c",
    ]
