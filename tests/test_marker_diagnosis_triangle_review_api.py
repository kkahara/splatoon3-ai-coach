"""Checks for append-only triangle decisions and candidate filter attribution."""

import pytest
from pydantic import ValidationError

from tools.diagnostics.battlefront_player_markers_b1.marker_diagnosis_server import (
    STUDY,
    ReviewPayload,
    build_queue,
    candidate_filter_trace,
    load_json,
    save_review,
)


def test_yes_review_saves_selected_candidate_and_derived_filter_trace(tmp_path) -> None:
    """A confirmed raw candidate is validated and its filter path is persisted."""
    artifact = load_json(STUDY / "triangle_recovery_v1/results.json")
    frame = next(row for row in artifact["frames"] if row["candidates"])
    candidate = next(row for row in frame["candidates"] if row["raw"])
    candidates_by_frame = {
        row["frame_id"]: {item["candidate_id"]: item for item in row["candidates"]}
        for row in artifact["frames"]
    }
    item = next(
        row
        for row in build_queue()
        if row["kind"] == "player" and row["frame_id"] == frame["frame_id"]
    )
    trace = candidate_filter_trace(
        candidates_by_frame, frame["frame_id"], candidate["candidate_id"]
    )
    payload = ReviewPayload(
        item_id=item["item_id"],
        expected_revision=0,
        cues={"nameplate": "", "triangle": "", "weapon": "", "team_color": ""},
        triangle_outcome="yes",
        triangle_candidate_id=candidate["candidate_id"],
        candidate_filter_trace=trace,
    )

    saved = save_review(tmp_path, item, payload)

    assert saved["review"]["triangle_candidate_id"] == candidate["candidate_id"]
    assert saved["review"]["candidate_filter_trace"] == trace
    assert trace == {
        stage: bool(candidate[stage])
        for stage in ("shape_scale", "stage_polygon", "nameplate_context")
    }
    revised = ReviewPayload(
        item_id=item["item_id"],
        expected_revision=1,
        cues=payload.cues,
        triangle_outcome="unsure",
    )
    second = save_review(tmp_path, item, revised)
    assert second["revision"] == 2


def test_candidate_trace_rejects_missing_candidate() -> None:
    """The API cannot attach a filter explanation to an unknown candidate."""
    with pytest.raises(ValueError, match="not in this source frame"):
        candidate_filter_trace({}, "frame", "missing")


def test_no_review_persists_corrected_tip_and_requires_it(tmp_path) -> None:
    """A No response must retain the human correction in source pixels."""
    item = next(row for row in build_queue() if row["kind"] == "player")
    payload = ReviewPayload(
        item_id=item["item_id"],
        expected_revision=0,
        cues={"nameplate": "", "triangle": "", "weapon": "", "team_color": ""},
        triangle_outcome="no",
        corrected_triangle_tip_px=[321.5, 456.0],
    )
    saved = save_review(tmp_path, item, payload)
    assert saved["review"]["corrected_triangle_tip_px"] == [321.5, 456.0]
    with pytest.raises(ValidationError, match="actual triangle tip"):
        ReviewPayload(
            item_id=item["item_id"],
            expected_revision=0,
            triangle_outcome="no",
        )
