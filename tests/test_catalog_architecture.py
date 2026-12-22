"""Architecture guards for the catalog package."""

from __future__ import annotations

import ast
from pathlib import Path

from catalog_fixtures import H_CASES

from splatoon3_ai_coach.analysis.catalog.adapters import load_catalog_sources
from splatoon3_ai_coach.analysis.catalog.build import build_catalog_from_sources

CATALOG_ROOT = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "splatoon3_ai_coach"
    / "analysis"
    / "catalog"
)


def test_catalog_package_does_not_import_coach() -> None:
    for path in CATALOG_ROOT.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(
                        "splatoon3_ai_coach.coach"
                    ), path
            if isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(
                    "splatoon3_ai_coach.coach"
                ), path
                assert node.module != "coach", path


def test_catalog_build_does_not_change_scenario_event_ids() -> None:
    analysis_dir = H_CASES["H12"]
    if not analysis_dir.is_dir():
        return
    sources = load_catalog_sources(analysis_dir)
    before = {
        scenario.scenario_id: list(scenario.event_ids)
        for scenario in sources.scenarios
    }
    build_catalog_from_sources(sources)
    after = {
        scenario.scenario_id: list(scenario.event_ids)
        for scenario in sources.scenarios
    }
    assert after == before
