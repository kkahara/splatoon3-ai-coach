"""Regression tests for D2 expanded geometric triangle search."""

from __future__ import annotations

import numpy as np

from tools.diagnostics.battlefront_player_markers_b1.craft_d2_geometry import (
    BASELINE_SEARCH,
    BASELINE_SHAPE,
    TriangleSearchConfig,
    TriangleShapeConfig,
    d2_configurations,
    search_roi,
    triangle_geometry_with_config,
)
from tools.diagnostics.battlefront_player_markers_b1.structure_detector import (
    _triangle_geometry,
)


def test_baseline_search_matches_d1_window() -> None:
    """D2 baseline window must match the sealed D1 triangle ROI."""
    assert BASELINE_SEARCH == TriangleSearchConfig(x_pad=48, y_above=4, y_below=72)


def test_search_roi_is_relative_to_nameplate_bottom() -> None:
    """Search window is centered on the box and extends below it."""
    left, top, right, bottom = search_roi(
        [100.0, 50.0, 160.0, 80.0],
        TriangleSearchConfig(x_pad=40, y_above=4, y_below=100),
        (200, 400, 3),
    )
    assert left == 90
    assert right == 170
    assert top == 76
    assert bottom == 180


def test_baseline_shape_matches_structure_detector() -> None:
    """Configured baseline geometry agrees with structure_detector on a tip."""
    contour = np.array(
        [[[10, 10]], [[30, 10]], [[20, 28]]],
        dtype=np.int32,
    )
    legacy = _triangle_geometry(contour)
    configured = triangle_geometry_with_config(contour, BASELINE_SHAPE)
    assert legacy is not None
    assert configured is not None
    assert legacy[0] == configured[0]
    assert legacy[1] == configured[1]


def test_relaxed_shape_accepts_wider_box() -> None:
    """Relaxed width/height bounds accept contours the baseline rejects."""
    contour = np.array(
        [[[5, 5]], [[48, 5]], [[26, 42]]],
        dtype=np.int32,
    )
    assert triangle_geometry_with_config(contour, BASELINE_SHAPE) is None
    relaxed = TriangleShapeConfig(
        width_min=5,
        width_max=48,
        height_min=5,
        height_max=40,
        approx_eps=0.12,
        top_width_over_height=(0.45, 2.2),
        tip_min_vertical_fraction=0.30,
        allow_quad_approx=True,
    )
    assert triangle_geometry_with_config(contour, relaxed) is not None


def test_d2_configuration_names_cover_ablations() -> None:
    """Named ablations A–E are present and parameterized."""
    configs = d2_configurations()
    assert "A_d1_baseline" in configs
    assert "B_expand_vertical" in configs
    assert "C_expand_vertical_horizontal" in configs
    assert "D_expand_relaxed_shape" in configs
    assert "E_best_with_team" in configs
    assert "E_best_without_team" in configs
    assert configs["A_d1_baseline"]["use_legacy_search"] is True
    assert configs["B_expand_vertical"]["search"].y_below > BASELINE_SEARCH.y_below
    assert (
        configs["C_expand_vertical_horizontal"]["search"].x_pad
        > configs["B_expand_vertical"]["search"].x_pad
    )
