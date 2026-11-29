"""Unit tests for TC1 cumulative coverage helpers."""

from __future__ import annotations

from tools.diagnostics.battlefront_player_markers_b1.evaluate_cumulative_coverage import (
    associate_trajectories,
    greedy_assign,
    instance_coverage,
    trajectory_coverage,
)
import numpy as np


def _inst(frame: int, human: str, x: float, y: float, detected: bool, team: str = "orange"):
    return {
        "instance_id": f"m08_f{7200 + frame * 6:05d}:{human}",
        "human_id": human,
        "frame_id": f"m08_f{7200 + frame * 6:05d}",
        "clip_index": frame,
        "video_time_seconds": 120.0 + 0.1 * frame,
        "center_px": [x, y],
        "team": team,
        "detected": detected,
        "match_distance_px": 3.0 if detected else None,
        "matched_proposal_index": 0 if detected else None,
    }


def test_greedy_assign_one_to_one() -> None:
    cost = np.array([[1.0, 5.0], [4.0, 1.5]], dtype=np.float64)
    pairs = greedy_assign(cost, max_cost=3.0)
    assert {(r, c) for r, c, _ in pairs} == {(0, 0), (1, 1)}


def test_instance_coverage_prefix_and_sliding() -> None:
    """Primary metric uses instance hits without trajectories."""
    rows = [
        [_inst(0, "human-1", 10, 10, True), _inst(0, "human-2", 50, 50, False)],
        [_inst(1, "human-1", 12, 11, True), _inst(1, "human-2", 52, 51, False)],
        [_inst(2, "human-1", 14, 12, True), _inst(2, "human-2", 54, 52, True)],
        [_inst(3, "human-1", 16, 13, True)],
        [_inst(4, "human-1", 18, 14, True)],
    ]
    # Pad to 20 empty-ish frames for horizon helpers that expect clip length via rows.
    while len(rows) < 20:
        idx = len(rows)
        rows.append([_inst(idx, "human-1", 20 + idx, 15, idx % 2 == 0)])
    result = instance_coverage(rows, horizons=(1, 2, 5))
    assert result["total_instances"] == sum(len(frame) for frame in rows)
    assert result["prefix"]["1"]["coverage"] == 0.5
    # K=2 prefix: frames 0–1 have 4 instances, 2 detected.
    assert result["prefix"]["2"]["detected"] == 2
    assert result["prefix"]["2"]["coverage"] == 0.5
    assert result["sliding"]["1"]["window_count"] == 20


def test_associate_trajectories_links_nearby_same_team() -> None:
    rows = [
        [_inst(0, "human-1", 100, 100, True)],
        [_inst(1, "human-1", 104, 101, True)],
        [_inst(2, "human-1", 108, 102, False)],
    ]
    tracks = associate_trajectories(rows)
    assert len(tracks) == 1
    assert tracks[0]["frames_observed"] == 3
    assert tracks[0]["frames_detected"] == 2
    assert tracks[0]["detected_any"] is True


def test_associate_trajectories_rejects_team_conflict() -> None:
    rows = [
        [_inst(0, "human-1", 100, 100, True, team="orange")],
        [_inst(1, "human-1", 104, 101, True, team="purple")],
    ]
    tracks = associate_trajectories(rows)
    assert len(tracks) == 2


def test_trajectory_coverage_union() -> None:
    tracks = [
        {
            "trajectory_id": "P01",
            "team": "orange",
            "observations": [
                _inst(0, "human-1", 1, 1, False),
                _inst(1, "human-1", 2, 2, True),
            ],
            "frames_observed": 2,
            "frames_detected": 1,
            "detected_any": True,
            "first_detection_index": 1,
            "hit_rate": 0.5,
        },
        {
            "trajectory_id": "P02",
            "team": "purple",
            "observations": [_inst(0, "human-2", 9, 9, False)],
            "frames_observed": 1,
            "frames_detected": 0,
            "detected_any": False,
            "first_detection_index": None,
            "hit_rate": 0.0,
        },
    ]
    result = trajectory_coverage(tracks, horizons=(1, 2))
    assert result["sequence"]["trajectories"] == 2
    assert result["sequence"]["detected_any"] == 1
    assert result["prefix"]["1"]["coverage"] == 0.0
    assert result["prefix"]["2"]["coverage"] == 0.5
