"""Regression tests for independent-evidence investigation helpers."""

from __future__ import annotations

import numpy as np

from tools.diagnostics.battlefront_player_markers_b1.craft_geometric_detector import (
    PlayerObservation,
)
from tools.diagnostics.battlefront_player_markers_b1.independent_evidence_investigation import (
    nms_observations,
    tips_as_observations,
)


def test_tips_as_observations_respects_layout_gate() -> None:
    """Layout threshold drops weak glyph-context tips."""
    tips = [
        {
            "tip": [100.0, 200.0],
            "bbox_px": [90, 180, 20, 20],
            "shape_score": 0.8,
            "inside_stage_polygon": True,
            "nameplate_layout_score": 0.05,
            "team_color": "unknown",
            "team_confidence": 0.0,
            "width": 20,
            "height": 20,
            "aspect": 1.0,
        },
        {
            "tip": [140.0, 220.0],
            "bbox_px": [130, 200, 20, 20],
            "shape_score": 0.8,
            "inside_stage_polygon": True,
            "nameplate_layout_score": 0.4,
            "team_color": "orange",
            "team_confidence": 0.5,
            "width": 20,
            "height": 20,
            "aspect": 1.0,
        },
    ]
    kept = tips_as_observations(
        tips,
        "frame",
        1.0,
        require_polygon=True,
        min_layout=0.12,
        min_shape=0.3,
        evidence_tag="direct_triangle",
    )
    assert len(kept) == 1
    assert kept[0].position == (140.0, 220.0)


def test_nms_keeps_highest_confidence() -> None:
    """Nearby duplicates collapse to the stronger observation."""
    observations = [
        PlayerObservation(
            position=(10.0, 10.0),
            confidence=0.4,
            evidence=["a"],
            frame_timestamp=0.0,
            frame_id="f",
        ),
        PlayerObservation(
            position=(12.0, 11.0),
            confidence=0.9,
            evidence=["b"],
            frame_timestamp=0.0,
            frame_id="f",
        ),
        PlayerObservation(
            position=(200.0, 200.0),
            confidence=0.5,
            evidence=["c"],
            frame_timestamp=0.0,
            frame_id="f",
        ),
    ]
    kept = nms_observations(observations, radius=24.0)
    assert len(kept) == 2
    assert kept[0].confidence == 0.9
    assert {tuple(np.round(item.position)) for item in kept} == {(12.0, 11.0), (200.0, 200.0)}
