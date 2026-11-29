"""Regression tests for CRAFT-miss recovery helpers."""

from __future__ import annotations

from tools.diagnostics.battlefront_player_markers_b1.craft_geometric_detector import (
    PlayerObservation,
)
from tools.diagnostics.battlefront_player_markers_b1.craft_miss_recovery import (
    additive_proposals,
    match_indices,
    score_recovery_against_misses,
)


def test_match_indices_one_to_one() -> None:
    """Nearest proposal claims a human; second nearby proposal stays unmatched."""
    humans = [
        {"human_index": 0, "center_px": [100.0, 100.0]},
        {"human_index": 1, "center_px": [300.0, 300.0]},
    ]
    proposals = [(105.0, 102.0), (110.0, 108.0), (500.0, 500.0)]
    matched_p, matched_h, matches = match_indices(proposals, humans, radius=24.0)
    assert matched_h == {0}
    assert matched_p == {0}
    assert len(matches) == 1


def test_additive_proposals_suppress_baseline_duplicates() -> None:
    """Recovery tips near baseline proposals are not counted as additive."""
    baseline = [
        PlayerObservation(
            position=(50.0, 50.0),
            confidence=0.8,
            evidence=["nameplate"],
            frame_timestamp=0.0,
            frame_id="f",
        )
    ]
    recovery = [
        PlayerObservation(
            position=(55.0, 52.0),
            confidence=0.9,
            evidence=["recovery_triangle"],
            frame_timestamp=0.0,
            frame_id="f",
        ),
        PlayerObservation(
            position=(200.0, 200.0),
            confidence=0.7,
            evidence=["recovery_triangle"],
            frame_timestamp=0.0,
            frame_id="f",
        ),
    ]
    added = additive_proposals(baseline, recovery, suppress_radius=24.0)
    assert len(added) == 1
    assert added[0].position == (200.0, 200.0)


def test_score_recovery_counts_new_false_positives() -> None:
    """Unmatched additive tips count as new false positives."""
    added = [
        PlayerObservation(
            position=(10.0, 10.0),
            confidence=0.9,
            evidence=["recovery_triangle"],
            frame_timestamp=0.0,
            frame_id="f",
        ),
        PlayerObservation(
            position=(400.0, 400.0),
            confidence=0.8,
            evidence=["recovery_triangle"],
            frame_timestamp=0.0,
            frame_id="f",
        ),
    ]
    missed = [{"human_index": 7, "center_px": [12.0, 11.0]}]
    all_humans = missed + [{"human_index": 1, "center_px": [900.0, 900.0]}]
    score = score_recovery_against_misses(added, missed, all_humans)
    assert score["missed_recovered"] == 1
    assert score["new_false_positives"] == 1
    assert score["recovered_human_indices"] == [7]
