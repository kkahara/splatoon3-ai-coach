"""Unit tests for Stage-3 failure classification helpers."""

from __future__ import annotations

from tools.diagnostics.battlefront_player_markers_b1.nametag_candidate_failure_analysis import (
    EXPECTED_A,
    bbox_iou,
    classify_failure,
    expected_name_roi,
)


def test_expected_baseline_constants() -> None:
    assert EXPECTED_A["TP"] == 38
    assert EXPECTED_A["FN"] == 62


def test_bbox_iou_identity() -> None:
    box = [10.0, 10.0, 20.0, 30.0]
    assert abs(bbox_iou(box, box) - 1.0) < 1e-9


def test_classify_roi_miss() -> None:
    result = classify_failure(
        matched=False,
        tip=(10.0, 10.0),
        crop_bounds=[100, 100, 500, 500],
        assoc_raw=None,
        assoc_rejected=None,
        assoc_filtered=None,
        assoc_candidate=None,
        gt_to_cand={},
        human_id="human-1",
        cand_to_gt={},
        nearest_candidate_dist=999.0,
    )
    assert result["primary_category"] == "roi_or_preprocessing_error"


def test_expected_name_roi_above_tip() -> None:
    x1, y1, x2, y2 = expected_name_roi((960.0, 540.0))
    assert y2 < 540.0
    assert x1 < 960.0 < x2
