"""Canonical catalog artifact serialization."""

from __future__ import annotations

import json
from pathlib import Path

from splatoon3_ai_coach.analysis.catalog.models import MatchCatalog

CATALOG_FILENAME = "match_catalog.json"


def serialize_catalog(catalog: MatchCatalog) -> str:
    """Return canonical JSON bytes as text. Same catalog, same bytes."""
    payload = catalog.model_dump(mode="json")
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def write_catalog(catalog: MatchCatalog, out_dir: Path) -> Path:
    """Write ``match_catalog.json`` under ``out_dir``. Does not rewrite inputs."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / CATALOG_FILENAME
    path.write_text(serialize_catalog(catalog) + "\n", encoding="utf-8")
    return path
