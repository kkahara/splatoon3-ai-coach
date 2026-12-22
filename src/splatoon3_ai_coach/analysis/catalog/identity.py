"""Deterministic catalog occurrence identity."""

from __future__ import annotations

import hashlib


def make_catalog_id(analysis_id: str, catalog_type: str, occurrence_key: str) -> str:
    """Return a stable id for one occurrence. Aliases are not inputs."""
    key = f"{analysis_id}|{catalog_type}|{occurrence_key}"
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
    return f"cat_{digest}"
