"""Checks for the inspection-only triangle recovery cascade."""

import numpy as np

from tools.diagnostics.battlefront_player_markers_b1.triangle_recovery_experiment import (
    STAGES,
    raw_candidates,
    score_stage,
    score_teams,
)


def test_coverage_is_distinct_from_unique_matching_and_duplicates() -> None:
    """Two marks can have a nearby candidate while competing for one point."""
    humans = [
        {"id": "h1", "center_px": [100.0, 100.0], "team": "orange"},
        {"id": "h2", "center_px": [110.0, 100.0], "team": "purple"},
    ]
    candidates = [
        {"candidate_id": "a", "center_px": [105.0, 100.0], "raw": True},
        {"candidate_id": "b", "center_px": [500.0, 500.0], "raw": True},
    ]
    result = score_stage(humans, candidates, "raw")
    assert result["covered"] == 2
    assert result["one_to_one_matches"] == 1
    assert result["geometric_nonmatches"] == 1


def test_shape_filter_preserves_raw_candidate_position() -> None:
    """Threshold stages select candidates without relocating their raw points."""
    image = np.zeros((100, 100, 3), dtype=np.uint8)
    image[20:28, 20:28] = 255
    candidates = raw_candidates(image)
    assert candidates
    for candidate in candidates:
        original = candidate["center_px"][:]
        candidate["stage_polygon"] = candidate["shape_scale"]
        candidate["nameplate_context"] = candidate["stage_polygon"]
        assert candidate["center_px"] == original
        assert all(not candidate[stage] or candidate["raw"] for stage in STAGES[1:])


def test_team_counts_distinguish_wrong_and_unknown() -> None:
    """Unknown predictions remain abstentions and cannot be counted correct."""
    pairs = [
        {"human_team": "orange", "predicted_team": "orange", "identity_uncertain": False},
        {"human_team": "purple", "predicted_team": "orange", "identity_uncertain": False},
        {
            "human_team": "orange",
            "predicted_team": "unknown",
            "identity_uncertain": False,
        },
        {
            "human_team": "unknown",
            "predicted_team": "purple",
            "identity_uncertain": False,
        },
    ]
    frames = [{"scores": {"nameplate_context": {"matches": pairs}}}]
    assert score_teams(frames) == {
        "correct": 1,
        "wrong": 1,
        "unknown": 1,
        "not_scorable": 1,
    }
