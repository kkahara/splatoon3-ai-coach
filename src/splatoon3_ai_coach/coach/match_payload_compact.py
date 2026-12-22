"""LLM-only R1+R5 presentation view of an ID-pool match payload.

Semantics: evaluations/payload_usefulness_20261221/offline_r1_r5/SEMANTICS.md.
This view is not a decoder input. Validation stays on the stored
``MatchCoachingContext``.
"""

from __future__ import annotations

import copy
from typing import Any

R1_REMOVE_KEYS = {
    "evidence_id_pool",
    "evidence_ids",
    "evidence_id_refs",
    "snapshot_times",
    "event_keys",
    "experiment_meta",
}


def strip_r1(value: Any) -> Any:
    """Return an LLM view with provenance identifiers removed."""
    if isinstance(value, dict):
        return {
            key: strip_r1(child)
            for key, child in value.items()
            if key not in R1_REMOVE_KEYS
        }
    if isinstance(value, list):
        return [strip_r1(item) for item in value]
    return value


def strip_r5(value: Any) -> Any:
    """Omit null, empty-list, and empty-object fields. Keep 0 and false."""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, child in value.items():
            stripped = strip_r5(child)
            if stripped is None or stripped == [] or stripped == {}:
                continue
            out[key] = stripped
        return out
    if isinstance(value, list):
        return [strip_r5(item) for item in value]
    return value


def apply_r1_r5_view(payload: dict[str, Any]) -> dict[str, Any]:
    """Apply R1 removals, then R5 omissions, to one ID-pool payload."""
    return strip_r5(strip_r1(copy.deepcopy(payload)))
