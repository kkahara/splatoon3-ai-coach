"""Experimental, inspection-only detector for map player-marker structure."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
import yaml
from pydantic import BaseModel, ConfigDict

from tools.diagnostics.battlefront_player_markers_b1.review_server import (
    LOCALIZATION_TOLERANCE_PX,
    _annotation_matches_source,
    compare_annotations,
    file_sha256,
    latest_annotation,
)

ROOT = Path(__file__).resolve().parents[3]
DETECTOR_ID = "down_pointer_nameplate_layout_v1"


class StructureProposal(BaseModel):
    """One structural marker proposal with separated evidence scores."""

    model_config = ConfigDict(extra="forbid")

    proposal_id: str
    center_px: list[float]
    image_xy: list[float]
    bbox_px: list[int]
    visible_class: str
    identity: str
    team_color: str
    team_color_support: dict[str, float]
    team_color_confidence: float
    detection_confidence: float
    localization_confidence: float
    nameplate_layout_score: float
    triangle_shape_score: float
    uncertainty: list[str]


class StructureFrameResult(BaseModel):
    """Versioned detector result tied to one source frame and its hashes."""

    model_config = ConfigDict(extra="forbid")

    frame_id: str
    video_time_seconds: float
    image_path: str
    image_sha256: str
    source_frame_sha256: str
    source_frame_index: int
    source_pts: int
    source_time_base: str
    source_recording_sha256: str
    detector_id: str
    detector_parameters_sha256: str
    proposals: list[StructureProposal]
    selection_note: str
    visual_condition: str
    annotation_version: int
    annotation_sha256: str
    human_annotations: list[dict]
    comparison: dict


class StructureStudyResult(BaseModel):
    """Persisted inspection-only study output with explicit source identity."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int
    detector_id: str
    scope: str
    configuration: dict
    configuration_sha256: str
    proposal_generator_sha256: str
    manifest_sha256: str
    source_recording_sha256: str
    stage_id: str
    stage_polygon_sha256: str
    frame_count: int
    metrics: dict
    visual_condition_metrics: dict
    frames: list[StructureFrameResult]


def _triangle_mask(image: np.ndarray) -> np.ndarray:
    """Find bright, low-chroma UI strokes without using ink proposals."""
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    return cv2.inRange(hsv, np.array([0, 0, 190]), np.array([179, 150, 255]))


def _triangle_geometry(
    contour: np.ndarray,
) -> tuple[list[float], list[int], float] | None:
    """Return a downward-pointing triangle tip if contour geometry supports it."""
    x, y, width, height = cv2.boundingRect(contour)
    if not (7 <= width <= 38 and 7 <= height <= 30):
        return None
    polygon = cv2.approxPolyDP(contour, 0.08 * cv2.arcLength(contour, True), True)
    vertices = polygon.reshape(-1, 2)
    if len(vertices) != 3:
        return None
    bottom_y = int(vertices[:, 1].max())
    bottom_vertices = vertices[vertices[:, 1] == bottom_y]
    if len(bottom_vertices) != 1:
        return None
    tip = bottom_vertices[0]
    top_vertices = vertices[vertices[:, 1] != bottom_y]
    if len(top_vertices) != 2:
        return None
    top_width = float(abs(top_vertices[1, 0] - top_vertices[0, 0]))
    if not 0.65 <= top_width / height <= 1.7:
        return None
    if bottom_y - int(top_vertices[:, 1].max()) < 0.45 * height:
        return None
    contour_area = cv2.contourArea(contour)
    triangle_area = max(1.0, top_width * height / 2)
    fill_ratio = contour_area / triangle_area
    shape_score = float(np.clip(1.0 - abs(fill_ratio - 1.0), 0.0, 1.0))
    return [float(tip[0]), float(tip[1])], [x, y, width, height], shape_score


def _nameplate_layout_score(mask: np.ndarray, center: list[float]) -> float:
    """Score horizontal high-contrast glyph layout above the pointer."""
    x, y = (int(round(value)) for value in center)
    left, right = max(0, x - 90), min(mask.shape[1], x + 91)
    top, bottom = max(0, y - 58), max(0, min(mask.shape[0], y - 11))
    roi = mask[top:bottom, left:right]
    if roi.size == 0:
        return 0.0
    count, labels, stats, centroids = cv2.connectedComponentsWithStats(roi, 8)
    glyphs = [
        stats[index]
        for index in range(1, count)
        if 3 <= stats[index, cv2.CC_STAT_WIDTH] <= 90
        and 4 <= stats[index, cv2.CC_STAT_HEIGHT] <= 24
        and 3 <= stats[index, cv2.CC_STAT_AREA] <= 360
    ]
    if len(glyphs) < 2:
        return 0.0
    leftmost = min(item[cv2.CC_STAT_LEFT] for item in glyphs)
    rightmost = max(item[cv2.CC_STAT_LEFT] + item[cv2.CC_STAT_WIDTH] for item in glyphs)
    span_score = min(1.0, (rightmost - leftmost) / 38.0)
    count_score = min(1.0, len(glyphs) / 5.0)
    _ = labels, centroids
    return float(span_score * count_score)


def _team_color_support(
    image: np.ndarray, center: list[float], ally_hue: float, opponent_hue: float
) -> tuple[str, dict[str, float], float]:
    """Classify nearby calibrated team hue separately from marker detection."""
    x, y = (int(round(value)) for value in center)
    roi = image[max(0, y - 58) : max(0, y - 10), max(0, x - 90) : x + 91]
    if roi.size == 0:
        return "unknown", {"orange": 0.0, "purple": 0.0}, 0.0
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    hue, saturation, value = cv2.split(hsv)
    eligible = (saturation >= 85) & (value >= 70)
    ally = eligible & (_hue_distance(hue, ally_hue) <= 16)
    opponent = eligible & (_hue_distance(hue, opponent_hue) <= 16)
    denominator = max(1, int(eligible.sum()))
    ally_ratio = float(ally.sum()) / denominator
    opponent_ratio = float(opponent.sum()) / denominator
    total = ally_ratio + opponent_ratio
    if total < 0.12 or min(ally_ratio, opponent_ratio) > 0.65 * max(
        ally_ratio, opponent_ratio
    ):
        return "unknown", {"orange": ally_ratio, "purple": opponent_ratio}, 0.0
    team = "orange" if ally_ratio > opponent_ratio else "purple"
    confidence = abs(ally_ratio - opponent_ratio) / max(total, 1e-6)
    return team, {"orange": ally_ratio, "purple": opponent_ratio}, confidence


def _hue_distance(hue: np.ndarray, target: float) -> np.ndarray:
    """Return circular OpenCV hue distance from a calibrated hue value."""
    direct = np.abs(hue.astype(np.float32) - target)
    return np.minimum(direct, 180.0 - direct)


def detect_structure_markers(
    image: np.ndarray,
    manifest: dict,
    polygon: np.ndarray,
) -> list[StructureProposal]:
    """Propose downward-pointer/nameplate structures in one map screenshot."""
    mask = _triangle_mask(image)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    source_to_map = _registration_transform(manifest)
    proposals = [
        proposal
        for contour in contours
        if (
            proposal := _proposal_from_contour(
                contour, image, mask, manifest, polygon, source_to_map
            )
        )
        is not None
    ]
    proposals.sort(key=lambda item: (item.center_px[1], item.center_px[0]))
    for index, proposal in enumerate(proposals, start=1):
        proposal.proposal_id = f"s{index:03d}"
    return proposals


def _proposal_from_contour(
    contour: np.ndarray,
    image: np.ndarray,
    mask: np.ndarray,
    manifest: dict,
    polygon: np.ndarray,
    source_to_map: np.ndarray,
) -> StructureProposal | None:
    """Convert a supported triangle/layout contour into a proposal."""
    geometry = _triangle_geometry(contour)
    if geometry is None:
        return None
    tip, bbox, shape_score = geometry
    if not _inside_registered_polygon(tip, source_to_map, polygon):
        return None
    layout_score = _nameplate_layout_score(mask, tip)
    if layout_score < 0.12 or shape_score < 0.3:
        return None
    color_ref = manifest["color_reference"]
    team, support, team_confidence = _team_color_support(
        image, tip, color_ref["ally_h"], color_ref["opponent_h"]
    )
    return _make_proposal(
        tip, bbox, shape_score, layout_score, team, support, team_confidence, image
    )


def _make_proposal(
    tip: list[float],
    bbox: list[int],
    shape_score: float,
    layout_score: float,
    team: str,
    support: dict[str, float],
    team_confidence: float,
    image: np.ndarray,
) -> StructureProposal:
    """Build a proposal with independent localization/team evidence fields."""
    uncertainty = []
    if layout_score < 0.35:
        uncertainty.append("weak_nameplate_layout")
    if team == "unknown":
        uncertainty.append("team_color_unknown")
    if team_confidence < 0.25:
        uncertainty.append("low_team_color_margin")
    return StructureProposal(
        proposal_id="pending",
        center_px=tip,
        image_xy=[tip[0] / image.shape[1], tip[1] / image.shape[0]],
        bbox_px=bbox,
        visible_class="downward_pointer_with_nameplate_layout",
        identity="player_identity_deferred",
        team_color=team,
        team_color_support=support,
        team_color_confidence=team_confidence,
        detection_confidence=0.65 * shape_score + 0.35 * layout_score,
        localization_confidence=shape_score,
        nameplate_layout_score=layout_score,
        triangle_shape_score=shape_score,
        uncertainty=uncertainty,
    )


def _registration_transform(manifest: dict) -> np.ndarray:
    """Build the reviewed source-image to registered map transform."""
    registration = manifest["stage"]["registration"]
    source = np.asarray(
        [[p["x"], p["y"]] for p in registration["screenshot_points"]],
        dtype=np.float32,
    )
    target = np.asarray(
        [[p["x"], p["y"]] for p in registration["overlay_points"]],
        dtype=np.float32,
    )
    return cv2.getPerspectiveTransform(source, target)


def _inside_registered_polygon(
    image_point: list[float], transform: np.ndarray, polygon: np.ndarray
) -> bool:
    """Require the point to map inside the hash-pinned stage polygon."""
    point = np.asarray([[[image_point[0] / 1920, image_point[1] / 1080]]], np.float32)
    mapped = cv2.perspectiveTransform(point, transform)[0, 0]
    return (
        cv2.pointPolygonTest(
            polygon.astype(np.float32).reshape((-1, 1, 2)),
            (float(mapped[0]), float(mapped[1])),
            False,
        )
        >= 0
    )


def _load_stage_polygon(manifest: dict) -> np.ndarray:
    """Load only the exact stage mask pinned in the study manifest."""
    path = ROOT / manifest["stage"]["polygon_path"]
    if file_sha256(path) != manifest["stage"]["polygon_sha256"]:
        raise ValueError("pinned stage polygon hash does not match the study")
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    return np.asarray(payload["polygon"], dtype=np.float32)


def evaluate_structure_study(study_dir: Path) -> dict:
    """Generate independent structure proposals and compare completed dev labels."""
    manifest_path = study_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    queue = json.loads((study_dir / "review_queue_v2.json").read_text(encoding="utf-8"))
    polygon = _load_stage_polygon(manifest)
    annotation_dir = study_dir / "annotations"
    frame_index = _source_frame_index(study_dir)
    configuration = _configuration()
    configuration_hash = _configuration_hash(configuration)
    rows = []
    for selected in queue.get("frames", []):
        if selected.get("split") != "development":
            continue
        row = _evaluate_selected_frame(
            selected,
            frame_index,
            study_dir,
            annotation_dir,
            manifest,
            polygon,
            configuration_hash,
        )
        if row is not None:
            rows.append(row)
    metrics = _aggregate_metrics(rows)
    return {
        "schema_version": 1,
        "detector_id": DETECTOR_ID,
        "scope": "completed development frames only",
        "configuration": configuration,
        "configuration_sha256": configuration_hash,
        "source_recording_sha256": manifest["source_recording"]["sha256"],
        "manifest_sha256": file_sha256(manifest_path),
        "stage_id": manifest["stage"]["stage_id"],
        "stage_polygon_sha256": manifest["stage"]["polygon_sha256"],
        "proposal_generator_sha256": file_sha256(Path(__file__).resolve()),
        "frame_count": len(rows),
        "metrics": metrics,
        "visual_condition_metrics": _condition_metrics(rows),
        "frames": rows,
    }


def _source_frame_index(study_dir: Path) -> dict[str, dict]:
    """Index source metadata for development records without reading candidates."""
    path = study_dir / "raw_detector_outputs.json"
    raw_frames = json.loads(path.read_text(encoding="utf-8"))
    return {
        frame["frame_id"]: {
            key: frame[key]
            for key in (
                "image_path",
                "image_sha256",
                "video_time_seconds",
                "frame_index",
                "source_pts",
                "source_time_base",
            )
        }
        for frame in raw_frames
        if frame.get("split") == "development"
    }


def _configuration() -> dict:
    """Return fixed v1 parameters for reproducible structural proposals."""
    return {
        "brightness_min": 190,
        "saturation_max": 150,
        "triangle_width_px": [7, 38],
        "triangle_height_px": [7, 30],
        "triangle_top_width_over_height": [0.65, 1.7],
        "triangle_tip_min_vertical_fraction": 0.45,
        "triangle_shape_score_min": 0.3,
        "nameplate_roi_px": [90, 58, 11],
        "nameplate_glyph_width_px": [3, 90],
        "nameplate_glyph_height_px": [4, 24],
        "nameplate_glyph_area_px": [3, 360],
        "nameplate_min_glyph_components": 2,
        "nameplate_layout_span_normalizer_px": 38,
        "nameplate_layout_component_normalizer": 5,
        "nameplate_layout_score_min": 0.12,
        "nameplate_weak_score_threshold": 0.35,
        "detection_score_shape_weight": 0.65,
        "detection_score_layout_weight": 0.35,
        "max_match_distance_px": LOCALIZATION_TOLERANCE_PX,
        "team_color_hue_tolerance": 16,
        "team_color_min_saturation": 85,
        "team_color_min_value": 70,
        "team_color_min_support": 0.12,
        "team_color_ambiguity_ratio": 0.65,
        "team_color_weak_margin_threshold": 0.25,
    }


def _configuration_hash(configuration: dict) -> str:
    """Hash canonical parameter JSON for provenance."""
    payload = json.dumps(configuration, sort_keys=True).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _evaluate_selected_frame(
    selected: dict,
    frame_index: dict[str, dict],
    study_dir: Path,
    annotation_dir: Path,
    manifest: dict,
    polygon: np.ndarray,
    configuration_hash: str,
) -> dict | None:
    """Validate one selected source, run detector, and compare its labels."""
    frame_id = selected["frame_id"]
    source = frame_index.get(frame_id)
    if source is None:
        return None
    image_path = study_dir / source["image_path"]
    if file_sha256(image_path) != selected["source_frame_sha256"]:
        raise ValueError(f"source frame hash mismatch for {frame_id}")
    annotation = latest_annotation(annotation_dir, frame_id)
    if not annotation or not _annotation_matches_source(
        annotation,
        {"frame_id": frame_id, "image_sha256": source["image_sha256"]},
        selected,
    ):
        return None
    image = cv2.imread(str(image_path))
    proposals = detect_structure_markers(image, manifest, polygon)
    comparison = compare_annotations(_frame_for_matching(proposals), annotation)
    return _structure_frame_row(
        selected,
        source,
        annotation,
        proposals,
        comparison,
        annotation_dir,
        manifest["source_recording"]["sha256"],
        configuration_hash,
    )


def _frame_for_matching(proposals: list[StructureProposal]) -> dict:
    """Adapt structural points to the shared fixed spatial-matching contract."""
    return {
        "candidates": [
            {
                "candidate_id": item.proposal_id,
                "center_px": item.center_px,
                "image_xy": item.image_xy,
                "bbox_px": item.bbox_px,
                "observed_color_side": {
                    "orange": "ally_color",
                    "purple": "opponent_color",
                }.get(item.team_color, "unknown"),
                "team_association": "unknown",
            }
            for item in proposals
        ]
    }


def _structure_frame_row(
    selected: dict,
    source: dict,
    annotation: dict,
    proposals: list[StructureProposal],
    comparison: dict,
    annotation_dir: Path,
    recording_sha256: str,
    configuration_hash: str,
) -> dict:
    """Assemble provenance-bound frame output without rewriting inputs."""
    frame_id = selected["frame_id"]
    return {
        "frame_id": frame_id,
        "video_time_seconds": source["video_time_seconds"],
        "image_path": source["image_path"],
        "image_sha256": source["image_sha256"],
        "source_frame_sha256": source["image_sha256"],
        "source_frame_index": source["frame_index"],
        "source_pts": source["source_pts"],
        "source_time_base": source["source_time_base"],
        "source_recording_sha256": recording_sha256,
        "detector_id": DETECTOR_ID,
        "detector_parameters_sha256": configuration_hash,
        "selection_note": selected.get("selection_note", ""),
        "visual_condition": _visual_condition(selected.get("selection_note", "")),
        "annotation_version": annotation["annotation_version"],
        "annotation_sha256": _annotation_sha256(annotation_dir, frame_id, annotation),
        "human_annotations": [
            {
                "id": item["id"],
                "image_xy": item["image_xy"],
                "team": item["team"],
                "identity_uncertain": item["identity_uncertain"],
            }
            for item in annotation["annotations"]
        ],
        "proposals": [item.model_dump(mode="json") for item in proposals],
        "comparison": comparison,
    }


def _annotation_sha256(directory: Path, frame_id: str, annotation: dict) -> str:
    """Hash the exact annotation revision selected for the comparison."""
    path = directory / (
        f"{frame_id}.annotation.r{annotation['annotation_version']:04d}.json"
    )
    return file_sha256(path)


def _visual_condition(selection_note: str) -> str:
    """Use only queue notes to label known interference versus unflagged frames."""
    note = selection_note.lower()
    if any(
        phrase in note
        for phrase in (
            "no large central notification",
            "no central notification",
            "without a central notification",
            "without a large central notification",
            "unobscured by a central notification",
        )
    ):
        if "overlap" in note or "close together" in note or "crowded" in note:
            return "overlap_or_clutter"
        return "clear_or_unflagged"
    if any(
        phrase in note
        for phrase in (
            "notification covers",
            "notification obscures",
            "effect covers",
            "overlay touches",
        )
    ):
        return "visual_interference"
    if "overlap" in note or "close together" in note or "crowded" in note:
        return "overlap_or_clutter"
    return "clear_or_unflagged"


def _aggregate_metrics(rows: list[dict]) -> dict:
    """Aggregate proposal counts and matched localization on development rows."""
    counts = _evaluation_counts(rows)
    precision, recall, f1 = _classification_metrics(counts)
    return {
        "frames": len(rows),
        **counts,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "localization_px": _localization_metrics(rows),
        "team_color": _team_color_metrics(rows),
        "identity_recognition": "deferred",
        "uncertain_annotations": sum(
            row["comparison"]["uncertain_identity_markers"] for row in rows
        ),
    }


def _evaluation_counts(rows: list[dict]) -> dict:
    """Count proposals, one-to-one matches, unmatched proposals, and misses."""
    return {
        "human_centers": sum(row["comparison"]["clear_human_markers"] for row in rows),
        "proposals": sum(len(row["proposals"]) for row in rows),
        "matched": sum(row["comparison"]["matched_markers"] for row in rows),
        "unmatched_proposals": sum(row["comparison"]["false_positives"] for row in rows),
        "missed_human_centers": sum(row["comparison"]["missed_markers"] for row in rows),
    }


def _classification_metrics(
    counts: dict,
) -> tuple[float | None, float | None, float | None]:
    """Calculate precision, recall, and F1 from aggregate match counts."""
    matched = counts["matched"]
    precision_denominator = matched + counts["unmatched_proposals"]
    recall_denominator = matched + counts["missed_human_centers"]
    precision = matched / precision_denominator if precision_denominator else None
    recall = matched / recall_denominator if recall_denominator else None
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision is not None and recall is not None and precision + recall > 0
        else None
    )
    return precision, recall, f1


def _localization_metrics(rows: list[dict]) -> dict:
    """Summarize center errors for matched pairs only."""
    errors = [
        pair["distance_pixels"]
        for row in rows
        for pair in row["comparison"]["matched_pairs"]
    ]
    return {
        "n": len(errors),
        "mean": float(np.mean(errors)) if errors else None,
        "median": float(np.median(errors)) if errors else None,
        "p90": float(np.percentile(errors, 90)) if errors else None,
    }


def _team_color_metrics(rows: list[dict]) -> dict:
    """Measure color classification accuracy only where a class was emitted."""
    matches = [pair for row in rows for pair in row["comparison"]["matched_pairs"]]
    known = [
        pair for pair in matches if pair["candidate"]["observed_color_side"] != "unknown"
    ]
    correct = sum(pair["color_side_matches_human_team"] is True for pair in known)
    return {
        "matched_cases": len(matches),
        "known_predictions": len(known),
        "correct_known_predictions": correct,
        "known_prediction_accuracy": correct / len(known) if known else None,
        "coverage_on_matched": len(known) / len(matches) if matches else None,
        "unknown_on_matched": len(matches) - len(known),
    }


def _condition_metrics(rows: list[dict]) -> dict:
    """Report metrics separately by queue-noted frame visual condition."""
    groups = {}
    for condition in ("clear_or_unflagged", "overlap_or_clutter", "visual_interference"):
        group_rows = [row for row in rows if row["visual_condition"] == condition]
        groups[condition] = _aggregate_metrics(group_rows)
    return groups


def write_structure_study(study_dir: Path, output_path: Path) -> dict:
    """Write a new versioned research result without altering B1 artifacts."""
    result = StructureStudyResult.model_validate(evaluate_structure_study(study_dir))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(result.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return result.model_dump(mode="json")


def main() -> None:
    """Generate the separate inspection-only structure proposal artifact."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--study-dir", type=Path, default=ROOT / "analysis/battlefront_player_markers_b1"
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT
        / "analysis/battlefront_player_markers_b1/structure_v1/proposals.json",
    )
    args = parser.parse_args()
    result = write_structure_study(args.study_dir, args.out)
    print(f"Wrote {result['frame_count']} development frames to {args.out}")


if __name__ == "__main__":
    main()
