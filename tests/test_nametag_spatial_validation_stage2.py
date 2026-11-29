"""Unit tests for Stage-2 strategy accept / scoring helpers."""

from __future__ import annotations

from tools.diagnostics.battlefront_player_markers_b1.nametag_spatial_validation_stage2 import (
    SearchWindow,
    combined_score,
    strategy_accept,
)


def test_combined_score_weights() -> None:
    score = combined_score(1.0, 0.0, 0.0, (1.0, 1.0, 1.0))
    assert abs(score - 1.0 / 3.0) < 1e-6


def test_strategy_accept_reasons() -> None:
    candidate = {
        "name_confidence": 0.9,
        "icon_score": 0.5,
        "triangle_score": 0.1,
        "combined_score": 0.4,
    }
    ok, reason = strategy_accept(
        candidate,
        "A",
        icon_threshold=0.35,
        triangle_threshold=0.35,
        weighted_threshold=0.5,
    )
    assert ok and "baseline" in reason

    ok, reason = strategy_accept(
        candidate,
        "B",
        icon_threshold=0.35,
        triangle_threshold=0.35,
        weighted_threshold=0.5,
    )
    assert ok

    ok, reason = strategy_accept(
        candidate,
        "C",
        icon_threshold=0.35,
        triangle_threshold=0.35,
        weighted_threshold=0.5,
    )
    assert not ok and "triangle_score" in reason

    ok, reason = strategy_accept(
        candidate,
        "D",
        icon_threshold=0.35,
        triangle_threshold=0.35,
        weighted_threshold=0.5,
    )
    assert not ok and "triangle" in reason


def test_search_window_roi_clips() -> None:
    window = SearchWindow(0.0, -35.0, 20.0, 15.0)
    x1, y1, x2, y2 = window.roi((10.0, 20.0), (1080, 1920, 3))
    assert x1 >= 0 and y1 >= 0
    assert x2 <= 1920 and y2 <= 1080
