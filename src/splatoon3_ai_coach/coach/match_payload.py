"""Alternative compact serialization for whole-match coaching contexts."""

from __future__ import annotations

import copy
import json
from collections.abc import Iterator, Mapping
from typing import Any, Literal

from pydantic import ValidationError

from splatoon3_ai_coach.coach.match_context import MatchCoachingContext
from splatoon3_ai_coach.coach.match_context_build import (
    canonical_json_bytes,
    serialize_match_coaching_context,
)
from splatoon3_ai_coach.coach.match_payload_compact import apply_r1_r5_view

PayloadFormat = Literal["original_v1", "id_pool_v1", "r1_r5_v1", "timeline_v1"]

ID_POOL_ENCODING = "evidence_id_pool_v1"
_EXPERIMENT_META = {
    "claim": "structurally_lossless_only",
    "encoding": ID_POOL_ENCODING,
    "experiment": 1,
    "notes": (
        "evidence_ids fields hold pool indexes (ints). evidence_id_pool holds "
        "the ordered distinct strings. Not claimed as LLM-semantic equivalence."
    ),
}
_OWNER_COLLECTIONS = {
    "segments": "provenance",
    "situations": "provenance",
    "sequences": "provenance",
    "evidence": None,
}


class IdPoolPayloadError(ValueError):
    """An ID-pool payload cannot be encoded or reconstructed safely."""


def encode_id_pool_payload(context: MatchCoachingContext) -> dict[str, Any]:
    """Encode provenance IDs as stable references into one first-seen pool.

    The traversal order is fixed by ``_OWNER_COLLECTIONS`` and each source
    array's order. Reference order and duplicates within each owner are kept.
    """
    payload = context.model_dump(mode="json", exclude_none=False)
    owners = list(_owners(payload))
    _require_known_evidence_id_fields(payload, owners)
    pool: list[str] = []
    pool_index: dict[str, int] = {}
    for _path, owner in owners:
        source_ids = owner.get("evidence_ids")
        if not isinstance(source_ids, list) or any(
            not isinstance(value, str) for value in source_ids
        ):
            raise IdPoolPayloadError("original evidence_ids must be string lists")
        references: list[int] = []
        for evidence_id in source_ids:
            if evidence_id not in pool_index:
                pool_index[evidence_id] = len(pool)
                pool.append(evidence_id)
            references.append(pool_index[evidence_id])
        owner["evidence_ids"] = references
        owner["evidence_id_refs"] = True
    payload["evidence_id_pool"] = pool
    payload["experiment_meta"] = copy.deepcopy(_EXPERIMENT_META)
    return payload


def serialize_id_pool_context(context: MatchCoachingContext) -> str:
    """Serialize the ID-pool payload as canonical UTF-8 JSON text."""
    return canonical_json_bytes(encode_id_pool_payload(context)).decode("utf-8")


def encode_r1_r5_payload(context: MatchCoachingContext) -> dict[str, Any]:
    """Encode the ID-pool payload, then apply the frozen R1+R5 LLM view.

    The result is not a decoder input. Validation uses the original context.
    """
    return apply_r1_r5_view(encode_id_pool_payload(context))


def serialize_r1_r5_context(context: MatchCoachingContext) -> str:
    """Serialize the R1+R5 LLM view as canonical UTF-8 JSON text."""
    return canonical_json_bytes(encode_r1_r5_payload(context)).decode("utf-8")


def serialize_coach_payload(
    context: MatchCoachingContext, payload_format: str
) -> str:
    """Serialize one supported match payload format, failing on unknown names."""
    if payload_format == "original_v1":
        return serialize_match_coaching_context(context)
    if payload_format == "id_pool_v1":
        return serialize_id_pool_context(context)
    if payload_format == "r1_r5_v1":
        return serialize_r1_r5_context(context)
    if payload_format == "timeline_v1":
        raise IdPoolPayloadError(
            "timeline_v1 requires a compiled MatchTimeline via "
            "coach.match_timeline.build_match_timeline_with_context"
        )
    raise IdPoolPayloadError(f"unsupported coach payload format: {payload_format!r}")


def decode_id_pool_payload(
    payload: Mapping[str, Any] | bytes | str,
) -> MatchCoachingContext:
    """Reconstruct and validate an ID-pool payload as the original context."""
    decoded = _load_payload(payload)
    pool = _validate_pool(decoded)
    owners = list(_owners(decoded))
    _require_known_evidence_id_fields(decoded, owners, compact=True)
    used_indexes: set[int] = set()
    for path, owner in owners:
        _decode_owner(path, owner, pool, used_indexes)
    if used_indexes != set(range(len(pool))):
        raise IdPoolPayloadError("evidence_id_pool contains unreferenced entries")
    decoded.pop("evidence_id_pool")
    decoded.pop("experiment_meta")
    try:
        return MatchCoachingContext.model_validate(decoded)
    except ValidationError as exc:
        raise IdPoolPayloadError(
            "decoded payload is not a valid match context"
        ) from exc


def _load_payload(payload: Mapping[str, Any] | bytes | str) -> dict[str, Any]:
    if isinstance(payload, Mapping):
        value: Any = copy.deepcopy(dict(payload))
    else:
        try:
            raw = payload.decode("utf-8") if isinstance(payload, bytes) else payload
            value = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError) as exc:
            raise IdPoolPayloadError("ID-pool payload must be UTF-8 JSON") from exc
    if not isinstance(value, dict):
        raise IdPoolPayloadError("ID-pool payload root must be an object")
    if value.get("experiment_meta") != _EXPERIMENT_META:
        raise IdPoolPayloadError("ID-pool encoding metadata is missing or invalid")
    return value


def _validate_pool(payload: dict[str, Any]) -> list[str]:
    pool = payload.get("evidence_id_pool")
    if not isinstance(pool, list) or any(not isinstance(item, str) for item in pool):
        raise IdPoolPayloadError("evidence_id_pool must be a string list")
    if len(pool) != len(set(pool)):
        raise IdPoolPayloadError("evidence_id_pool contains duplicate strings")
    return pool


def _owners(payload: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield all provenance owners in deterministic contract order."""
    for collection, provenance_key in _OWNER_COLLECTIONS.items():
        rows = payload.get(collection)
        if not isinstance(rows, list):
            raise IdPoolPayloadError(f"{collection} must be a list")
        for index, row in enumerate(rows):
            if not isinstance(row, dict):
                raise IdPoolPayloadError(f"{collection}[{index}] must be an object")
            if provenance_key is None:
                owner = row
                path = f"$.{collection}[{index}]"
            else:
                owner = row.get(provenance_key)
                path = f"$.{collection}[{index}].{provenance_key}"
                if not isinstance(owner, dict):
                    raise IdPoolPayloadError(f"{path} must be an object")
            yield path, owner


def _require_known_evidence_id_fields(
    payload: dict[str, Any],
    owners: list[tuple[str, dict[str, Any]]],
    *,
    compact: bool = False,
) -> None:
    allowed: set[str] = set()
    for path, owner in owners:
        if "evidence_ids" not in owner:
            raise IdPoolPayloadError(f"{path}.evidence_ids is missing")
        allowed.add(f"{path}.evidence_ids")
        if compact:
            if owner.get("evidence_id_refs") is not True:
                raise IdPoolPayloadError(f"{path}.evidence_id_refs must be true")
            allowed.add(f"{path}.evidence_id_refs")
        elif "evidence_id_refs" in owner:
            raise IdPoolPayloadError(f"{path} is already ID-pool encoded")
    seen: set[str] = set()
    for path, key, _value in _walk_fields(payload):
        if key in {"evidence_ids", "evidence_id_refs"}:
            field_path = f"{path}.{key}"
            if field_path not in allowed:
                raise IdPoolPayloadError(f"unsupported provenance owner: {field_path}")
            seen.add(field_path)
    if seen != allowed:
        raise IdPoolPayloadError("provenance owner fields are incomplete")


def _walk_fields(value: Any, path: str = "$") -> Iterator[tuple[str, str, Any]]:
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}"
            yield path, key, child
            yield from _walk_fields(child, child_path)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk_fields(child, f"{path}[{index}]")


def _decode_owner(
    path: str,
    owner: dict[str, Any],
    pool: list[str],
    used_indexes: set[int],
) -> None:
    references = owner.get("evidence_ids")
    if not isinstance(references, list):
        raise IdPoolPayloadError(f"{path}.evidence_ids must be an integer list")
    restored: list[str] = []
    for reference in references:
        if isinstance(reference, bool) or not isinstance(reference, int):
            raise IdPoolPayloadError(f"{path}.evidence_ids has a non-integer index")
        if reference < 0 or reference >= len(pool):
            raise IdPoolPayloadError(f"{path}.evidence_ids index is out of range")
        used_indexes.add(reference)
        restored.append(pool[reference])
    owner["evidence_ids"] = restored
    owner.pop("evidence_id_refs")
