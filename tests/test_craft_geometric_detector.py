"""Regression tests for CRAFT-anchored geometric map player detection."""

from __future__ import annotations

import numpy as np

from tools.diagnostics.battlefront_player_markers_b1.craft_geometric_detector import (
    FrameDetections,
    PlayerObservation,
    associate_temporal,
    detect_craft_alone,
    nameplate_position_estimate,
)
from tools.diagnostics.battlefront_player_markers_b1.review_server import (
    _annotation_matches_source,
)


def test_nameplate_position_is_below_box_center() -> None:
    """Configuration A anchors below the nameplate, not at its center."""
    x, y = nameplate_position_estimate([100.0, 200.0, 180.0, 230.0])
    assert x == 140.0
    assert y > 230.0


def test_craft_alone_emits_nameplate_evidence() -> None:
    """CRAFT-only detections keep nameplate provenance and no invented identity."""
    observations = detect_craft_alone(
        [{"bbox_px": [10, 20, 40, 35], "confidence": 0.9}],
        "frame",
        120.0,
    )
    assert len(observations) == 1
    assert observations[0].evidence == ["nameplate"]
    assert observations[0].triangle_tip is None


def test_temporal_association_keeps_linked_observations() -> None:
    """Nearest-neighbor temporal links preserve associated detections only."""
    frames = [
        FrameDetections(
            "a",
            120.0,
            "B",
            [PlayerObservation((100.0, 100.0), 0.8, ["nameplate"], 120.0, "a")],
        ),
        FrameDetections(
            "b",
            130.0,
            "B",
            [
                PlayerObservation((110.0, 105.0), 0.7, ["nameplate", "triangle"], 130.0, "b"),
                PlayerObservation((800.0, 800.0), 0.6, ["nameplate"], 130.0, "b"),
            ],
        ),
    ]
    result = associate_temporal(frames, max_speed_px_s=5.0, max_gap_s=15.0)
    assert len(result[0].observations) == 1
    assert len(result[1].observations) == 1
    assert "temporal" in result[1].observations[0].evidence
    assert result[1].observations[0].position[0] == 110.0


def test_annotation_source_helper_requires_hash_match() -> None:
    """Structure evaluation refuses annotations bound to a different frame hash."""
    annotation = {
        "frame_complete": True,
        "frame_id": "m08_f07800",
        "source_frame_sha256": "abc",
        "source_recording_sha256": "rec",
    }
    assert _annotation_matches_source(
        annotation, {"frame_id": "m08_f07800", "image_sha256": "abc"}
    )
    assert not _annotation_matches_source(
        annotation, {"frame_id": "m08_f07800", "image_sha256": "other"}
    )


def test_player_observation_is_plain_evidence() -> None:
    """Observations stay factual: position, confidence, evidence, timestamp."""
    observation = PlayerObservation(
        position=(1.0, 2.0),
        confidence=0.5,
        evidence=["nameplate"],
        frame_timestamp=1.0,
        frame_id="f",
    )
    assert observation.status == "detected"
    assert np.isclose(observation.position[1], 2.0)
