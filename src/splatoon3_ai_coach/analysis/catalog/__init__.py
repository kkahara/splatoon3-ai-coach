"""Deterministic match catalog. Contract: ``CATALOG_CONTRACT.md``."""

from splatoon3_ai_coach.analysis.catalog.adapters import (
    CatalogLoadError,
    CatalogSources,
    load_catalog_sources,
)
from splatoon3_ai_coach.analysis.catalog.build import (
    build_catalog,
    build_catalog_from_sources,
)
from splatoon3_ai_coach.analysis.catalog.models import MatchCatalog
from splatoon3_ai_coach.analysis.catalog.relationships import (
    CATALOG_TYPE_RELATIONS,
    payload_behavior_for,
    select_catalog_type,
)
from splatoon3_ai_coach.analysis.catalog.serialize import (
    CATALOG_FILENAME,
    serialize_catalog,
    write_catalog,
)

__all__ = [
    "CATALOG_FILENAME",
    "CATALOG_TYPE_RELATIONS",
    "CatalogLoadError",
    "CatalogSources",
    "MatchCatalog",
    "build_catalog",
    "build_catalog_from_sources",
    "load_catalog_sources",
    "payload_behavior_for",
    "select_catalog_type",
    "serialize_catalog",
    "write_catalog",
]
