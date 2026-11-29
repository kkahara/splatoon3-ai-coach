"""Tests for D1 map-cropped CRAFT candidate generation."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from tools.diagnostics.battlefront_player_markers_b1.craft_d1_mapcrop import (
    map_crop_bounds,
    map_screenshot_quad_px,
)

ROOT = Path(__file__).resolve().parents[1]
STUDY = ROOT / "analysis" / "battlefront_player_markers_b1"


def test_map_crop_excludes_top_hud_band() -> None:
    """Registered map quad crop should cut the top roster/HUD band."""
    manifest = json.loads((STUDY / "manifest.json").read_text(encoding="utf-8"))
    x1, y1, x2, y2 = map_crop_bounds(manifest, 1920, 1080, pad_px=0)
    assert y1 >= int(0.20 * 1080)
    assert y2 <= int(0.85 * 1080)
    assert x2 - x1 > 1000
    assert y2 - y1 > 400


def test_map_quad_matches_registration_corners() -> None:
    """Screenshot quad uses reviewed registration corners only."""
    manifest = json.loads((STUDY / "manifest.json").read_text(encoding="utf-8"))
    quad = map_screenshot_quad_px(manifest, 1920, 1080)
    assert quad.shape == (4, 2)
    expected = manifest["stage"]["registration"]["screenshot_points"][0]
    assert np.isclose(quad[0, 0], expected["x"] * 1920)
    assert np.isclose(quad[0, 1], expected["y"] * 1080)
