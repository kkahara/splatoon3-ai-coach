"""Local review server for inspection-only player-marker proposals."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlparse

import cv2
import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[3]
STATIC = Path(__file__).resolve().parent / "review.html"
EVALUATION_STATIC = Path(__file__).resolve().parent / "evaluation.html"
STRUCTURE_EVALUATION_STATIC = (
    Path(__file__).resolve().parent / "structure_evaluation.html"
)
TEXT_ROSTER_INVESTIGATION_STATIC = (
    Path(__file__).resolve().parent / "text_roster_investigation.html"
)
NAMEPLATE_REVIEW_STATIC = Path(__file__).resolve().parent / "nameplate_review.html"
HOLDOUT_REVIEW_STATIC = Path(__file__).resolve().parent / "holdout_review.html"
CLEAN_WEAPON_REVIEW_STATIC = Path(__file__).resolve().parent / "clean_weapon_review.html"
CLEAN_WEAPON_REFERENCE_REVIEW_STATIC = (
    Path(__file__).resolve().parent / "clean_weapon_reference_review.html"
)
CLEAN_WEAPON_MATCH_REVIEW_STATIC = (
    Path(__file__).resolve().parent / "clean_weapon_match_review.html"
)
CLEAN_WEAPON_DIAGNOSIS_STATIC = (
    Path(__file__).resolve().parent / "clean_weapon_diagnosis.html"
)
CLEAN_WEAPON_MAP_COLLECTION_STATIC = (
    Path(__file__).resolve().parent / "clean_weapon_map_collection.html"
)
CLEAN_WEAPON_MAP_TEMPLATE_REVIEW_STATIC = (
    Path(__file__).resolve().parent / "clean_weapon_map_template_review.html"
)
CLEAN_WEAPON_STUDY = ROOT / "analysis" / "battlefront_clean_weapon_templates_v1"
LOCALIZATION_TOLERANCE_PX = 24.0
NAMEPLATE_IOU_THRESHOLD = 0.3
NAMEPLATE_FRAME_IDS = {"m08_f07200", "m08_f07800", "m08_f08700"}
HOLDOUT_FRAME_IDS = {"m08_f09000", "m08_f09600"}


def latest_review(directory: Path, frame_id: str) -> dict | None:
    """Load the latest versioned reviewer record for one frame."""
    paths = sorted(directory.glob(f"{frame_id}.r[0-9][0-9][0-9][0-9].json"))
    return json.loads(paths[-1].read_text(encoding="utf-8")) if paths else None


def file_sha256(path: Path) -> str:
    """Hash source bytes before trusting provenance-bound geometry."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def latest_json_revision(directory: Path, pattern: str) -> dict | None:
    """Return the latest append-only annotation record matching a filename pattern."""
    paths = sorted(directory.glob(pattern))
    return json.loads(paths[-1].read_text(encoding="utf-8")) if paths else None


def _append_revision(directory: Path, name: str, payload: dict) -> Path:
    """Atomically append one JSON revision without replacing earlier records."""
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / name
    with NamedTemporaryFile("w", encoding="utf-8", dir=directory, delete=False) as stream:
        stream.write(json.dumps(payload, indent=2) + "\n")
        temporary = Path(stream.name)
    temporary.replace(destination)
    return destination


def rectangle_iou(first: list[float], second: list[float]) -> float:
    """Calculate intersection-over-union for [left, top, right, bottom] boxes."""
    left = max(first[0], second[0])
    top = max(first[1], second[1])
    right = min(first[2], second[2])
    bottom = min(first[3], second[3])
    intersection = max(0.0, right - left) * max(0.0, bottom - top)
    area_first = max(0.0, first[2] - first[0]) * max(0.0, first[3] - first[1])
    area_second = max(0.0, second[2] - second[0]) * max(0.0, second[3] - second[1])
    union = area_first + area_second - intersection
    return intersection / union if union else 0.0


def compare_nameplate_regions(humans: list[dict], proposals: list[dict]) -> dict:
    """Compare rectangles with greedy one-to-one IoU matching; never transcribe text."""
    pairs = []
    for model_index, proposal in enumerate(proposals):
        for human_index, annotation in enumerate(humans):
            iou = rectangle_iou(proposal["bbox_px"], annotation["bbox_px"])
            if iou >= NAMEPLATE_IOU_THRESHOLD:
                pairs.append((iou, model_index, human_index))
    pairs.sort(reverse=True)
    used_model: set[int] = set()
    used_human: set[int] = set()
    matched = []
    for iou, model_index, human_index in pairs:
        if model_index in used_model or human_index in used_human:
            continue
        used_model.add(model_index)
        used_human.add(human_index)
        matched.append(
            {
                "human_id": humans[human_index]["id"],
                "proposal_index": model_index,
                "iou": iou,
            }
        )
    misses = [
        {
            "human_id": item["id"],
            "bbox_px": item["bbox_px"],
            "name_style": item["name_style"],
        }
        for index, item in enumerate(humans)
        if index not in used_human
    ]
    unmatched = [
        {"proposal_index": index, **proposal}
        for index, proposal in enumerate(proposals)
        if index not in used_model
    ]
    return {
        "iou_threshold": NAMEPLATE_IOU_THRESHOLD,
        "human_nameplates": len(humans),
        "matched": len(matched),
        "missed_nameplates": len(misses),
        "unmatched_proposals": len(unmatched),
        "recall": len(matched) / len(humans) if humans else None,
        "matched_pairs": matched,
        "misses": misses,
        "unmatched": unmatched,
    }


def _polygon_bounds(points: list[list[float]]) -> list[float]:
    """Convert a model quadrilateral to a visible axis-aligned rectangle."""
    xs = [float(point[0]) for point in points]
    ys = [float(point[1]) for point in points]
    return [min(xs), min(ys), max(xs), max(ys)]


def metrics(raw_outputs: list[dict], reviews_dir: Path) -> dict:
    """Compute only reviewed-frame classification metrics; never infer labels."""
    result = {}
    for split in ("development", "held_out"):
        totals = {
            "frames_total": 0,
            "frames_complete": 0,
            "tp": 0,
            "fp": 0,
            "fn": 0,
            "team_truth_cases": 0,
            "team_prediction_known": 0,
            "team_prediction_correct": 0,
            "team_prediction_unknown": 0,
            "team_truth_unknown": 0,
            "color_side_compared": 0,
            "color_side_correct": 0,
        }
        for frame in raw_outputs:
            if frame["split"] != split:
                continue
            totals["frames_total"] += 1
            review = latest_review(reviews_dir, frame["frame_id"])
            if not review or not review.get("review_complete"):
                continue
            decisions = {
                item["candidate_id"]: item
                for item in review.get("candidate_decisions", [])
            }
            if set(decisions) != {item["candidate_id"] for item in frame["candidates"]}:
                continue
            totals["frames_complete"] += 1
            totals["fn"] += len(review.get("missed_markers", []))
            for candidate in frame["candidates"]:
                decision = decisions[candidate["candidate_id"]]
                if decision.get("decision") in {"accept", "correct"}:
                    totals["tp"] += 1
                    truth = decision.get("reviewer_team", "unknown")
                    if truth == "unknown":
                        totals["team_truth_unknown"] += 1
                    else:
                        totals["team_truth_cases"] += 1
                        expected = "ally_color" if truth == "ally" else "opponent_color"
                        totals["color_side_compared"] += 1
                        totals["color_side_correct"] += int(
                            candidate.get("observed_color_side") == expected
                        )
                        association = candidate.get("team_association", "unknown")
                        if association in {"ally", "opponent"}:
                            totals["team_prediction_known"] += 1
                            totals["team_prediction_correct"] += int(association == truth)
                        else:
                            totals["team_prediction_unknown"] += 1
                elif decision.get("decision") == "reject":
                    totals["fp"] += 1
        valid = totals["frames_complete"] > 0
        precision_denom = totals["tp"] + totals["fp"]
        recall_denom = totals["tp"] + totals["fn"]
        totals["precision"] = totals["tp"] / precision_denom if precision_denom else None
        totals["recall"] = totals["tp"] / recall_denom if recall_denom else None
        totals["f1"] = (
            2
            * totals["precision"]
            * totals["recall"]
            / (totals["precision"] + totals["recall"])
            if totals["precision"] is not None
            and totals["recall"] is not None
            and totals["precision"] + totals["recall"] > 0
            else None
        )
        totals["color_side_accuracy"] = (
            totals["color_side_correct"] / totals["color_side_compared"]
            if totals["color_side_compared"]
            else None
        )
        totals["team_association_accuracy"] = (
            totals["team_prediction_correct"] / totals["team_prediction_known"]
            if totals["team_prediction_known"]
            else None
        )
        totals["team_association_coverage"] = (
            totals["team_prediction_known"] / totals["team_truth_cases"]
            if totals["team_truth_cases"]
            else None
        )
        totals["status"] = "measured" if valid else "awaiting_complete_human_labels"
        result[split] = totals
    return result


def compare_annotations(frame: dict, annotation: dict) -> dict:
    """Compare proposals to clear human points using one-to-one distance matches."""
    if not annotation.get("frame_complete"):
        return {"status": "frame_not_complete"}
    proposals = frame["candidates"]
    human = annotation["annotations"]
    certain = [item for item in human if not item["identity_uncertain"]]
    uncertain = [item for item in human if item["identity_uncertain"]]
    pairs = []
    for proposal_index, proposal in enumerate(proposals):
        px, py = proposal["center_px"]
        for human_index, item in enumerate(certain):
            hx = item["image_xy"][0] * 1920
            hy = item["image_xy"][1] * 1080
            distance = float(np.hypot(px - hx, py - hy))
            if distance <= LOCALIZATION_TOLERANCE_PX:
                pairs.append((distance, proposal_index, human_index))
    pairs.sort()
    matched_proposals: set[int] = set()
    matched_humans: set[int] = set()
    errors: list[float] = []
    matched_pairs: list[dict] = []
    color_checked = 0
    color_correct = 0
    for distance, proposal_index, human_index in pairs:
        if proposal_index in matched_proposals or human_index in matched_humans:
            continue
        matched_proposals.add(proposal_index)
        matched_humans.add(human_index)
        errors.append(distance)
        observed_side = proposals[proposal_index]["observed_color_side"]
        human_marker = certain[human_index]
        expected_side = {
            "orange": "ally_color",
            "purple": "opponent_color",
        }.get(human_marker["team"])
        color_match = observed_side == expected_side if expected_side else None
        if expected_side:
            color_checked += 1
            color_correct += int(color_match)
        matched_pairs.append(
            {
                "candidate": _candidate_details(proposals[proposal_index]),
                "human": _human_details(human_marker),
                "distance_pixels": distance,
                "color_side_matches_human_team": color_match,
                "team_association": proposals[proposal_index].get(
                    "team_association", "unknown"
                ),
            }
        )
    ambiguous = 0
    false_positive = 0
    ambiguous_proposals: list[dict] = []
    unmatched_proposals: list[dict] = []
    for proposal_index, proposal in enumerate(proposals):
        if proposal_index in matched_proposals:
            continue
        px, py = proposal["center_px"]
        uncertain_distances = [
            float(
                np.hypot(
                    px - item["image_xy"][0] * 1920,
                    py - item["image_xy"][1] * 1080,
                )
            )
            for item in uncertain
        ]
        if uncertain_distances and min(uncertain_distances) <= LOCALIZATION_TOLERANCE_PX:
            ambiguous += 1
            ambiguous_proposals.append(_candidate_details(proposal))
        else:
            false_positive += 1
            unmatched_proposals.append(_candidate_details(proposal))
    missed = len(certain) - len(matched_humans)
    missed_markers = [
        _missed_human_details(item, proposals)
        for index, item in enumerate(certain)
        if index not in matched_humans
    ]
    precision_denominator = len(matched_proposals) + false_positive
    recall_denominator = len(matched_humans) + missed
    return {
        "status": "measured",
        "human_markers": len(human),
        "clear_human_markers": len(certain),
        "uncertain_identity_markers": len(uncertain),
        "computer_proposals": len(proposals),
        "matched_markers": len(matched_humans),
        "false_positives": false_positive,
        "missed_markers": missed,
        "ambiguous_proposals_near_uncertain_markers": ambiguous,
        "localization_tolerance_pixels": LOCALIZATION_TOLERANCE_PX,
        "localization_errors_pixels": {
            "count": len(errors),
            "mean": sum(errors) / len(errors) if errors else None,
            "median": float(np.median(errors)) if errors else None,
            "max": max(errors) if errors else None,
        },
        "color_side_accuracy": color_correct / color_checked if color_checked else None,
        "color_side_cases": color_checked,
        "color_side_correct": color_correct,
        "matched_pairs": matched_pairs,
        "unmatched_proposals": unmatched_proposals,
        "ambiguous_proposals": ambiguous_proposals,
        "missed_markers_detail": missed_markers,
        "identity_uncertain_markers": [_human_details(item) for item in uncertain],
        "precision": len(matched_proposals) / precision_denominator
        if precision_denominator
        else None,
        "recall": len(matched_humans) / recall_denominator
        if recall_denominator
        else None,
    }


def _candidate_details(candidate: dict) -> dict:
    """Return the candidate fields needed by the inspection comparison view."""
    return {
        "candidate_id": candidate.get("candidate_id"),
        "center_px": candidate["center_px"],
        "image_xy": candidate.get("image_xy"),
        "bbox_px": candidate.get("bbox_px"),
        "observed_color_side": candidate.get("observed_color_side", "unknown"),
        "team_association": candidate.get("team_association", "unknown"),
        "heuristic_score": candidate.get("detection_score_heuristic"),
    }


def _human_details(marker: dict) -> dict:
    """Return a human mark in source-image pixels and normalized coordinates."""
    x, y = marker["image_xy"]
    return {
        "id": marker.get("id"),
        "image_xy": marker["image_xy"],
        "center_px": [x * 1920, y * 1080],
        "team": marker.get("team", "unknown"),
        "identity_uncertain": marker.get("identity_uncertain", False),
    }


def _missed_human_details(marker: dict, proposals: list[dict]) -> dict:
    """Add the nearest proposal distance without converting it into a match."""
    detail = _human_details(marker)
    hx, hy = detail["center_px"]
    distances = [
        float(np.hypot(candidate["center_px"][0] - hx, candidate["center_px"][1] - hy))
        for candidate in proposals
    ]
    nearest = min(distances) if distances else None
    detail["nearest_proposal_distance_pixels"] = nearest
    detail["nearest_proposal_within_48_pixels"] = nearest is not None and nearest <= 48
    return detail


def build_development_evaluation(study_dir: Path) -> dict:
    """Evaluate only completed development frames explicitly listed in the queue."""
    manifest_path = study_dir / "manifest.json"
    raw_path = study_dir / "raw_detector_outputs.json"
    queue_path = study_dir / "review_queue_v2.json"
    annotations_dir = study_dir / "annotations"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    outputs = json.loads(raw_path.read_text(encoding="utf-8"))
    queue = json.loads(queue_path.read_text(encoding="utf-8"))
    output_by_id = {frame["frame_id"]: frame for frame in outputs}
    rows = _development_rows(queue, output_by_id, annotations_dir)
    return _aggregate_evaluation(rows, manifest, manifest_path, raw_path, queue_path)


def _load_development_outputs(
    study_dir: Path, development_frame_ids: set[str]
) -> list[dict]:
    """Load only raw proposal records selected for development review."""
    raw_path = study_dir / "raw_detector_outputs.json"
    outputs = json.loads(raw_path.read_text(encoding="utf-8"))
    return [frame for frame in outputs if frame["frame_id"] in development_frame_ids]


def _public_development_queue(queue: dict, frames: list[dict]) -> dict:
    """Return queue metadata without temporal holdout identities or details."""
    allowed_fields = (
        "schema_version",
        "queue_id",
        "purpose",
        "selection_basis",
        "source_manifest",
    )
    return {
        **{key: queue[key] for key in allowed_fields if key in queue},
        "frames": frames,
    }


def _development_rows(
    queue: dict, output_by_id: dict[str, dict], annotations_dir: Path
) -> list[dict]:
    """Join queue frames to unchanged outputs and hash-validated annotations."""
    rows = []
    for selected in queue.get("frames", []):
        frame_id = selected["frame_id"]
        if selected.get("split") != "development":
            continue
        frame = output_by_id.get(frame_id)
        annotation = latest_annotation(annotations_dir, frame_id)
        if not frame or frame.get("split") != "development" or not annotation:
            continue
        if not annotation.get("frame_complete"):
            continue
        if not _annotation_matches_source(annotation, frame, selected):
            continue
        rows.append(
            {
                "frame_id": frame_id,
                "video_time_seconds": frame["video_time_seconds"],
                "image_path": frame["image_path"],
                "image_sha256": frame["image_sha256"],
                "selection_note": selected.get("selection_note", ""),
                "annotation_version": annotation["annotation_version"],
                "comparison": compare_annotations(frame, annotation),
            }
        )
    return rows


def _annotation_matches_source(annotation: dict, frame: dict, selected: dict) -> bool:
    """Reject annotations whose saved frame provenance differs from the queue."""
    return (
        annotation.get("frame_id") == frame["frame_id"]
        and annotation.get("source_frame_sha256") == frame["image_sha256"]
        and annotation.get("source_frame_sha256") == selected["source_frame_sha256"]
        and annotation.get("source_recording_sha256") == selected["recording_sha256"]
        and frame.get("image_sha256") == selected["source_frame_sha256"]
    )


def _aggregate_evaluation(
    rows: list[dict],
    manifest: dict,
    manifest_path: Path,
    raw_path: Path,
    queue_path: Path,
) -> dict:
    """Build aggregate counts and provenance for the development-only view."""
    fields = (
        "human_markers",
        "clear_human_markers",
        "uncertain_identity_markers",
        "computer_proposals",
        "matched_markers",
        "false_positives",
        "missed_markers",
        "ambiguous_proposals_near_uncertain_markers",
        "color_side_cases",
        "color_side_correct",
    )
    totals = {field: sum(row["comparison"][field] for row in rows) for field in fields}
    totals["frames_evaluated"] = len(rows)
    totals["localization_errors_pixels"] = _aggregate_localization(rows)
    totals["precision"] = _ratio(
        totals["matched_markers"],
        totals["matched_markers"] + totals["false_positives"],
    )
    totals["recall"] = _ratio(
        totals["matched_markers"],
        totals["matched_markers"] + totals["missed_markers"],
    )
    totals["f1"] = _f1(totals["precision"], totals["recall"])
    totals["color_side_accuracy"] = _ratio(
        totals["color_side_correct"], totals["color_side_cases"]
    )
    totals["team_association_known_matches"] = sum(
        pair["team_association"] != "unknown"
        for row in rows
        for pair in row["comparison"]["matched_pairs"]
    )
    color_reference = manifest.get("color_reference", {})
    return {
        "schema_version": 1,
        "evaluation_id": "b1_player_marker_development_eval_v1",
        "scope": "completed development frames listed in review_queue_v2 only",
        "matching_rule": {
            "method": (
                "Candidate-human pairs sorted by Euclidean distance and greedily "
                "accepted one-to-one."
            ),
            "coordinate_space": "1920x1080 source-image pixels",
            "maximum_distance_pixels_inclusive": LOCALIZATION_TOLERANCE_PX,
            "uncertain_rule": (
                "Identity-uncertain marks are excluded from TP/FN; nearby "
                "unmatched proposals are reported separately."
            ),
        },
        "team_rule": {
            "human_to_color_side": {"orange": "ally_color", "purple": "opponent_color"},
            "basis": color_reference.get("source"),
            "calibration_reviewed_same_match": color_reference.get("reviewed_same_match"),
            "meaning": (
                "Color-side agreement only; detector team_association remains "
                "an independent field."
            ),
        },
        "totals": totals,
        "holdout_details_included": False,
        "provenance": {
            "recording_sha256": manifest["source_recording"]["sha256"],
            "stage_id": manifest["stage"]["stage_id"],
            "stage_polygon_sha256": manifest["stage"]["polygon_sha256"],
            "registration_status": manifest["stage"]["registration_status"],
            "manifest_sha256": file_sha256(manifest_path),
            "raw_detector_outputs_sha256": file_sha256(raw_path),
            "review_queue_sha256": file_sha256(queue_path),
        },
        "frames": rows,
        "failure_pattern_notes": _failure_pattern_notes(),
        "limitations": [
            (
                "Unmatched means no human center within the fixed radius. "
                "Proposals in visually obscured regions cannot be confirmed "
                "as non-players from point labels alone."
            ),
            (
                "The annotation schema records per-marker identity uncertainty "
                "but has no per-pixel occlusion mask; visually covered map "
                "areas remain unscored by the human labels."
            ),
            (
                "All frames are from one recording and this is development-only; "
                "these metrics are not recording-independent generalization "
                "estimates."
            ),
            (
                "The detector reports color-side cues but no player identity "
                "or team association; color agreement is not player tracking."
            ),
        ],
    }


def _aggregate_localization(rows: list[dict]) -> dict:
    """Summarize all matched center offsets, not averages of frame averages."""
    errors = [
        pair["distance_pixels"]
        for row in rows
        for pair in row["comparison"]["matched_pairs"]
    ]
    return {
        "count": len(errors),
        "mean": float(np.mean(errors)) if errors else None,
        "median": float(np.median(errors)) if errors else None,
        "p90": float(np.percentile(errors, 90)) if errors else None,
        "max": max(errors) if errors else None,
    }


def _ratio(numerator: int, denominator: int) -> float | None:
    """Return a metric ratio when its denominator is nonzero."""
    return numerator / denominator if denominator else None


def _f1(precision: float | None, recall: float | None) -> float | None:
    """Calculate F1 only when both component metrics are defined."""
    if precision is None or recall is None:
        return None
    if precision + recall == 0:
        return 0.0
    return 2 * precision * recall / (precision + recall)


def _failure_pattern_notes() -> list[dict]:
    """Keep qualitative visual hypotheses separate from counted outcomes."""
    return [
        {
            "pattern": "paint-colored components",
            "status": "supported_by_detector_design_and_unmatched_count",
            "interpretation": (
                "The proposal builder segments compact hue-matched components "
                "inside the stage polygon. Its 1,317 unmatched proposals are "
                "consistent with paint texture and other colored components, "
                "but the point labels do not identify each object."
            ),
            "possible_response": (
                "Conservative component-shape or local-context filters may "
                "reduce these, but require development-only paired tests and "
                "a miss-rate guard."
            ),
        },
        {
            "pattern": "large notification or visual effect",
            "status": "present_in_selected_frames",
            "interpretation": (
                "The 120-second notification and 140-second bright effect "
                "obscure map portions. Point annotations provide no occlusion "
                "mask, so proposals in covered regions are not definitive "
                "false positives."
            ),
            "possible_response": (
                "Add explicit visibility/occlusion review metadata or abstain "
                "over known overlays; never treat the obscured area as empty."
            ),
        },
        {
            "pattern": "overlapping labels and effects",
            "status": "qualitative_review_required",
            "interpretation": (
                "Queue notes identify overlapping labels/effects in several "
                "frames. These could shift or merge color components and make "
                "center localization ambiguous; the current labels do not "
                "measure this cause per marker."
            ),
            "possible_response": (
                "Additional shape/context evidence or a human uncertainty "
                "label may be needed; a stricter color threshold alone may "
                "suppress real markers."
            ),
        },
        {
            "pattern": "marker appearance and color variation",
            "status": "supported_by_misses_and_color_disagreement",
            "interpretation": (
                "65 marked centers have no proposal within 24 px. Among 35 "
                "matched centers, the observed color side agrees with the "
                "human Orange/Purple label in 18 cases. This is color-side "
                "agreement, not team identity accuracy."
            ),
            "possible_response": (
                "Investigate marker-specific visual features and per-frame "
                "palette/contrast after reviewing missed marks; the current "
                "single color band is not enough evidence for player identity."
            ),
        },
    ]


def annotation_summary(raw_outputs: list[dict], annotations_dir: Path) -> dict:
    """Summarize completed annotation comparisons by split."""
    result = {}
    for split in ("development", "held_out"):
        frames = [item for item in raw_outputs if item["split"] == split]
        compared = []
        for frame in frames:
            annotation = latest_annotation(annotations_dir, frame["frame_id"])
            if annotation and annotation.get("frame_complete"):
                compared.append(compare_annotations(frame, annotation))
        result[split] = {
            "completed_frames": len(compared),
            "available_frames": len(frames),
            "comparisons": compared,
            "status": "measured" if compared else "awaiting_human_annotations",
        }
    return result


def latest_annotation(directory: Path, frame_id: str) -> dict | None:
    """Load the latest human-first annotation revision for one frame."""
    paths = sorted(directory.glob(f"{frame_id}.annotation.r[0-9][0-9][0-9][0-9].json"))
    return json.loads(paths[-1].read_text(encoding="utf-8")) if paths else None


def image_to_map_point(manifest: dict, image_xy: list[float]) -> list[float] | None:
    """Transform an image point with the reviewed registration when in-stage."""
    stage = manifest["stage"]
    if stage["registration_status"] != "reviewed_same_recording":
        return None
    registration = stage["registration"]
    source = np.asarray(
        [[point["x"], point["y"]] for point in registration["screenshot_points"]],
        dtype=np.float32,
    )
    target = np.asarray(
        [[point["x"], point["y"]] for point in registration["overlay_points"]],
        dtype=np.float32,
    )
    homography = cv2.getPerspectiveTransform(source, target)
    point = np.asarray([[image_xy]], dtype=np.float32)
    mapped = cv2.perspectiveTransform(point, homography)[0, 0]
    polygon_path = ROOT / stage["polygon_path"]
    if file_sha256(polygon_path) != stage["polygon_sha256"]:
        return None
    polygon_data = yaml.safe_load(polygon_path.read_text(encoding="utf-8"))
    contour = np.asarray(polygon_data["polygon"], dtype=np.float32).reshape((-1, 1, 2))
    if cv2.pointPolygonTest(contour, (float(mapped[0]), float(mapped[1])), False) < 0:
        return None
    return [round(float(mapped[0]), 7), round(float(mapped[1]), 7)]


def make_handler(study_dir: Path):
    marker_study_dir = study_dir
    """Create a handler bound to a study directory."""
    reviews_dir = study_dir / "reviews"
    annotations_dir = study_dir / "annotations"
    queue = json.loads((study_dir / "review_queue_v2.json").read_text(encoding="utf-8"))
    development_frames = [
        frame for frame in queue.get("frames", []) if frame.get("split") == "development"
    ]
    development_frame_ids = {frame["frame_id"] for frame in development_frames}
    raw_outputs = json.loads(
        (study_dir / "raw_detector_outputs.json").read_text(encoding="utf-8")
    )
    development_outputs = [
        frame for frame in raw_outputs if frame["frame_id"] in development_frame_ids
    ]
    development_image_names = {
        Path(frame["image_path"]).name for frame in development_outputs
    }
    manifest = json.loads((study_dir / "manifest.json").read_text(encoding="utf-8"))
    manifest_by_id = {frame["frame_id"]: frame for frame in manifest["frames"]}
    nameplate_dir = study_dir / "nameplate_annotations"
    holdout_dir = study_dir / "holdout_annotations"
    dbnet_path = study_dir / "text_roster_investigation" / "dbnet_text_regions.json"
    craft_path = study_dir / "text_roster_investigation" / "craft_nameplate_regions.json"
    holdout_proposals_path = study_dir / "structure_v1" / "holdout_proposals.json"

    class Handler(BaseHTTPRequestHandler):
        """Serve study inputs and append-only human review JSON."""

        def _json(self, value: object, status: int = 200) -> None:
            body = json.dumps(value).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            path = urlparse(self.path).path
            if path == "/":
                # Open the task the user is currently expected to annotate.
                body = NAMEPLATE_REVIEW_STATIC.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif path == "/player-center-review":
                self._serve_static(STATIC)
            elif path == "/evaluation":
                body = EVALUATION_STATIC.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif path == "/structure-evaluation":
                body = STRUCTURE_EVALUATION_STATIC.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif path == "/text-roster-investigation":
                body = TEXT_ROSTER_INVESTIGATION_STATIC.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif path == "/nameplate-review":
                self._serve_static(NAMEPLATE_REVIEW_STATIC)
            elif path == "/holdout-review":
                self._serve_static(HOLDOUT_REVIEW_STATIC)
            elif path == "/clean-weapon-review":
                self._serve_static(CLEAN_WEAPON_REVIEW_STATIC)
            elif path == "/clean-weapon-reference-review":
                self._serve_static(CLEAN_WEAPON_REFERENCE_REVIEW_STATIC)
            elif path == "/clean-weapon-match-review":
                self._serve_static(CLEAN_WEAPON_MATCH_REVIEW_STATIC)
            elif path == "/clean-weapon-map-template-review":
                self._serve_static(CLEAN_WEAPON_MAP_TEMPLATE_REVIEW_STATIC)
            elif path == "/clean-weapon-diagnosis":
                self._serve_static(CLEAN_WEAPON_DIAGNOSIS_STATIC)
            elif path == "/clean-weapon-map-collection":
                self._serve_static(CLEAN_WEAPON_MAP_COLLECTION_STATIC)
            elif path == "/api/clean-weapon-diagnosis":
                self._clean_weapon_diagnosis()
            elif path == "/api/clean-weapon-map-collection":
                self._clean_weapon_map_collection()
            elif path.startswith("/clean-weapon-diagnosis-crops/"):
                self._clean_weapon_diagnosis_crop(
                    path.removeprefix("/clean-weapon-diagnosis-crops/")
                )
            elif path == "/api/clean-weapon-step1":
                self._clean_weapon_step1()
            elif path == "/api/clean-weapon-reference-review":
                self._clean_weapon_reference_review()
            elif path == "/api/clean-weapon-matching":
                self._clean_weapon_matching()
            elif path == "/api/map-weapon-template-matching":
                self._map_weapon_template_matching()
            elif path == "/api/study":
                manifest = json.loads((study_dir / "manifest.json").read_text())
                all_outputs = json.loads(
                    (study_dir / "raw_detector_outputs.json").read_text(encoding="utf-8")
                )
                outputs = [
                    frame
                    for frame in all_outputs
                    if frame["frame_id"] in development_frame_ids
                ]
                self._json(
                    {
                        "manifest": manifest,
                        "outputs": outputs,
                        "review_queue": _public_development_queue(
                            queue, development_frames
                        ),
                    }
                )
            elif path == "/api/summary":
                outputs = _load_development_outputs(study_dir, development_frame_ids)
                self._json(annotation_summary(outputs, annotations_dir))
            elif path == "/api/evaluation":
                self._json(build_development_evaluation(study_dir))
            elif path == "/api/structure-evaluation":
                result_path = study_dir / "structure_v1" / "proposals.json"
                if not result_path.is_file():
                    self.send_error(404, "structure proposal artifact unavailable")
                    return
                self._json(json.loads(result_path.read_text(encoding="utf-8")))
            elif path == "/api/text-roster-investigation":
                result_path = (
                    study_dir / "text_roster_investigation" / "dbnet_text_regions.json"
                )
                if not result_path.is_file():
                    self.send_error(404, "DBNet investigation artifact unavailable")
                    return
                artifact = json.loads(result_path.read_text(encoding="utf-8"))
                manifest = json.loads(
                    (study_dir / "manifest.json").read_text(encoding="utf-8")
                )
                development_ids = {
                    frame["frame_id"]
                    for frame in manifest.get("frames", [])
                    if frame.get("split") == "development"
                }
                if any(
                    frame["frame_id"] not in development_ids
                    for frame in artifact.get("frames", [])
                ):
                    self.send_error(409, "investigation contains a non-development frame")
                    return
                self._json(artifact)
            elif path == "/api/text-roster-study":
                manifest = json.loads(
                    (study_dir / "manifest.json").read_text(encoding="utf-8")
                )
                queue_doc = json.loads(
                    (study_dir / "review_queue_v2.json").read_text(encoding="utf-8")
                )
                notes = {
                    frame["frame_id"]: frame.get("selection_note", "")
                    for frame in queue_doc.get("frames", [])
                    if frame.get("split") == "development"
                }
                frames = [
                    {
                        **frame,
                        "selection_note": notes.get(frame["frame_id"], ""),
                    }
                    for frame in manifest.get("frames", [])
                    if frame.get("split") == "development"
                ]
                self._json({"frames": frames})
            elif path == "/api/nameplate-study":
                self._nameplate_study()
            elif path == "/api/nameplate-evaluation":
                self._nameplate_evaluation()
            elif path == "/api/holdout-study":
                self._holdout_study()
            elif path == "/api/metrics":
                outputs = _load_development_outputs(study_dir, development_frame_ids)
                self._json(metrics(outputs, reviews_dir))
            elif path.startswith("/frames/"):
                relative = Path(path.removeprefix("/frames/"))
                if relative.name not in development_image_names:
                    self.send_error(404)
                    return
                candidate = (study_dir / "source_frames" / relative.name).resolve()
                if (
                    candidate.parent != (study_dir / "source_frames").resolve()
                    or not candidate.is_file()
                ):
                    self.send_error(404)
                    return
                body = candidate.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif path.startswith("/holdout-frames/"):
                relative = Path(path.removeprefix("/holdout-frames/"))
                allowed = {
                    Path(manifest_by_id[frame_id]["image_path"]).name
                    for frame_id in HOLDOUT_FRAME_IDS
                }
                if relative.name not in allowed:
                    self.send_error(404)
                    return
                candidate = (study_dir / "source_frames" / relative.name).resolve()
                if (
                    candidate.parent != (study_dir / "source_frames").resolve()
                    or not candidate.is_file()
                ):
                    self.send_error(404)
                    return
                body = candidate.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif path.startswith("/clean-weapon-assets/"):
                self._clean_weapon_asset(path.removeprefix("/clean-weapon-assets/"))
            elif path.startswith("/clean-weapon-reference-assets/"):
                self._clean_weapon_reference_asset(
                    path.removeprefix("/clean-weapon-reference-assets/")
                )
            elif path.startswith("/map-weapon-template-assets/"):
                self._map_weapon_template_asset(
                    path.removeprefix("/map-weapon-template-assets/")
                )
            elif path == "/source-video":
                self._video()
            elif path.startswith("/api/reviews/"):
                frame_id = path.rsplit("/", 1)[-1]
                if (
                    not re.fullmatch(r"m08_f\d{5}", frame_id)
                    or frame_id not in development_frame_ids
                ):
                    self.send_error(400)
                    return
                self._json(latest_review(reviews_dir, frame_id) or {})
            elif path.startswith("/api/annotations/"):
                frame_id = path.rsplit("/", 1)[-1]
                if (
                    not re.fullmatch(r"m08_f\d{5}", frame_id)
                    or frame_id not in development_frame_ids
                ):
                    self.send_error(400)
                    return
                self._json(latest_annotation(annotations_dir, frame_id) or {})
            elif path.startswith("/api/nameplate-annotations/"):
                frame_id = path.rsplit("/", 1)[-1]
                if frame_id not in NAMEPLATE_FRAME_IDS:
                    self.send_error(400)
                    return
                self._json(
                    latest_json_revision(
                        nameplate_dir, f"{frame_id}.nameplates.r[0-9][0-9][0-9][0-9].json"
                    )
                    or {}
                )
            elif path.startswith("/api/holdout-annotations/"):
                frame_id = path.rsplit("/", 1)[-1]
                if frame_id not in HOLDOUT_FRAME_IDS:
                    self.send_error(400)
                    return
                self._json(
                    latest_json_revision(
                        holdout_dir, f"{frame_id}.markers.r[0-9][0-9][0-9][0-9].json"
                    )
                    or {}
                )
            elif path.startswith("/api/holdout-comparison/"):
                self._holdout_comparison(path.rsplit("/", 1)[-1])
            elif path.startswith("/api/comparison/"):
                frame_id = path.rsplit("/", 1)[-1]
                if (
                    not re.fullmatch(r"m08_f\d{5}", frame_id)
                    or frame_id not in development_frame_ids
                ):
                    self.send_error(400)
                    return
                annotation = latest_annotation(annotations_dir, frame_id)
                outputs = json.loads(
                    (study_dir / "raw_detector_outputs.json").read_text()
                )
                frame = next(
                    (item for item in outputs if item["frame_id"] == frame_id), None
                )
                if not frame or not annotation:
                    self._json({"status": "not_available"})
                    return
                self._json(compare_annotations(frame, annotation))
            else:
                self.send_error(404)

        def _serve_static(self, path: Path) -> None:
            """Serve a local review page."""
            body = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store, max-age=0")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _nameplate_study(self) -> None:
            """Expose only the three pinned development frames and model boxes."""
            try:
                self._json(self._nameplate_payload())
            except (KeyError, ValueError, OSError, json.JSONDecodeError) as error:
                self.send_error(409, str(error))

        def _nameplate_evaluation(self) -> None:
            """Compare completed rectangle annotations independently per model."""
            study = self._nameplate_payload()
            rows = []
            for frame in study["frames"]:
                annotation = frame["nameplate_annotation"]
                if not annotation.get("frame_complete"):
                    continue
                human = annotation.get("nameplates", [])
                rows.append(
                    {
                        "frame_id": frame["frame_id"],
                        "video_time_seconds": frame["video_time_seconds"],
                        "dbnet": compare_nameplate_regions(human, frame["dbnet_regions"]),
                        "craft": compare_nameplate_regions(human, frame["craft_regions"]),
                        "human_nameplates": human,
                    }
                )
            self._json(
                {
                    "scope": "completed selected development frames only",
                    "frames_evaluated": len(rows),
                    "iou_threshold": NAMEPLATE_IOU_THRESHOLD,
                    "frames": rows,
                    "status": "measured" if rows else "awaiting_nameplate_annotations",
                }
            )

        def _nameplate_payload(self) -> dict:
            """Build the pinned nameplate study payload for GET and evaluation."""
            dbnet = json.loads(dbnet_path.read_text(encoding="utf-8"))
            craft = json.loads(craft_path.read_text(encoding="utf-8"))
            manifest_hash = file_sha256(study_dir / "manifest.json")
            if (
                dbnet.get("split") != "development_only"
                or craft.get("split") != "development_only"
                or dbnet.get("source_manifest_sha256") != manifest_hash
                or craft.get("source_manifest_sha256") != manifest_hash
            ):
                raise ValueError("nameplate model provenance does not match study")
            dbnet_frames = {frame["frame_id"]: frame for frame in dbnet["frames"]}
            craft_frames = {frame["frame_id"]: frame for frame in craft["frames"]}
            output = []
            for frame_id in sorted(
                NAMEPLATE_FRAME_IDS,
                key=lambda key: manifest_by_id[key]["video_time_seconds"],
            ):
                source = manifest_by_id[frame_id]
                if source["split"] != "development":
                    raise ValueError("nameplate frame is not development")
                if (
                    file_sha256(study_dir / source["image_path"])
                    != source["image_sha256"]
                ):
                    raise ValueError("pinned nameplate frame hash mismatch")
                dbnet_frame = dbnet_frames[frame_id]
                craft_frame = craft_frames[frame_id]
                if (
                    dbnet_frame["source_frame_sha256"] != source["image_sha256"]
                    or craft_frame["source_frame_sha256"] != source["image_sha256"]
                ):
                    raise ValueError("nameplate prediction source hash mismatch")
                db_regions = dbnet_frame["detections"]
                output.append(
                    {
                        **source,
                        "center_annotations": latest_annotation(annotations_dir, frame_id)
                        or {},
                        "nameplate_annotation": latest_json_revision(
                            nameplate_dir,
                            f"{frame_id}.nameplates.r[0-9][0-9][0-9][0-9].json",
                        )
                        or {},
                        "dbnet_regions": [
                            {
                                "bbox_px": _polygon_bounds(item["polygon_px"]),
                                "confidence": item["confidence"],
                            }
                            for item in db_regions
                        ],
                        "craft_regions": craft_frame["regions"],
                    }
                )
            return {
                "schema_version": 1,
                "frame_count": len(output),
                "matching": {
                    "method": "greedy one-to-one maximum IoU",
                    "minimum_iou": NAMEPLATE_IOU_THRESHOLD,
                },
                "dbnet_model_sha256": dbnet["model"]["weights_sha256"],
                "craft_model_sha256": craft["model_sha256"],
                "frames": output,
            }

        def _holdout_study(self) -> None:
            """Serve only the two hash-pinned temporal holdout images and raw outputs."""
            artifact = json.loads(holdout_proposals_path.read_text(encoding="utf-8"))
            if (
                artifact.get("split") != "held_out_only"
                or artifact.get("source_recording_sha256")
                != manifest["source_recording"]["sha256"]
                or artifact.get("manifest_sha256")
                != file_sha256(study_dir / "manifest.json")
                or artifact.get("detector_source_sha256")
                != file_sha256(Path(__file__).with_name("structure_detector.py"))
            ):
                self.send_error(409, "holdout proposal provenance mismatch")
                return
            rows = []
            for frame in artifact["frames"]:
                frame_id = frame["frame_id"]
                source = manifest_by_id.get(frame_id)
                if (
                    frame_id not in HOLDOUT_FRAME_IDS
                    or not source
                    or source["split"] != "held_out"
                ):
                    self.send_error(409, "unexpected frame in holdout artifact")
                    return
                if (
                    source["image_sha256"] != frame["image_sha256"]
                    or file_sha256(study_dir / source["image_path"])
                    != source["image_sha256"]
                ):
                    self.send_error(409, "holdout frame hash mismatch")
                    return
                rows.append(
                    {
                        **frame,
                        "annotation": latest_json_revision(
                            holdout_dir, f"{frame_id}.markers.r[0-9][0-9][0-9][0-9].json"
                        )
                        or {},
                    }
                )
            if {item["frame_id"] for item in rows} != HOLDOUT_FRAME_IDS:
                self.send_error(
                    409, "holdout artifact does not contain both pinned frames"
                )
                return
            self._json(
                {
                    "schema_version": 1,
                    "split": "held_out_only",
                    "detector_id": artifact["detector_id"],
                    "frames": rows,
                }
            )

        def _holdout_comparison(self, frame_id: str) -> None:
            """Compare a completed held-out center annotation with frozen proposals."""
            if frame_id not in HOLDOUT_FRAME_IDS:
                self.send_error(400)
                return
            annotation = latest_json_revision(
                holdout_dir, f"{frame_id}.markers.r[0-9][0-9][0-9][0-9].json"
            )
            if not annotation or not annotation.get("frame_complete"):
                self._json({"status": "awaiting_frame_complete"})
                return
            artifact = json.loads(holdout_proposals_path.read_text(encoding="utf-8"))
            frame = next(
                (item for item in artifact["frames"] if item["frame_id"] == frame_id),
                None,
            )
            if not frame:
                self.send_error(409, "holdout proposal missing")
                return
            candidates = [
                {
                    "candidate_id": item["proposal_id"],
                    "center_px": item["center_px"],
                    "image_xy": item["image_xy"],
                    "bbox_px": item["bbox_px"],
                    "observed_color_side": {
                        "orange": "ally_color",
                        "purple": "opponent_color",
                    }.get(item["team_color"], "unknown"),
                    "team_association": "unknown",
                }
                for item in frame["proposals"]
            ]
            self._json(compare_annotations({"candidates": candidates}, annotation))

        def _clean_weapon_step1(self) -> None:
            """Serve only hash-verified Step 1 HUD crops and latest decisions."""
            try:
                manifest_path = CLEAN_WEAPON_STUDY / "step1_manifest.json"
                payload = json.loads(manifest_path.read_text(encoding="utf-8"))
                source_frame = (
                    CLEAN_WEAPON_STUDY / payload["source_frame"]["derived_frame_path"]
                )
                if not source_frame.is_file() or (
                    file_sha256(source_frame)
                    != payload["source_frame"]["derived_frame_sha256"]
                ):
                    raise ValueError("clean-weapon source-frame hash mismatch")
                for slot in payload["slots"]:
                    crop = CLEAN_WEAPON_STUDY / slot["crop_path"]
                    if not crop.is_file() or file_sha256(crop) != slot["crop_sha256"]:
                        raise ValueError(
                            f"clean-weapon crop hash mismatch: {slot['slot_id']}"
                        )
                reviews = CLEAN_WEAPON_STUDY / "human_reviews"
                payload["latest_review"] = (
                    latest_json_revision(
                        reviews, "hud_weapon_decisions.r[0-9][0-9][0-9][0-9].json"
                    )
                    or {}
                )
                self._json(payload)
            except (KeyError, ValueError, OSError, json.JSONDecodeError) as error:
                self.send_error(409, str(error))

        def _clean_weapon_asset(self, relative_path: str) -> None:
            """Serve only declared source-derived HUD crops for the Step 1 page."""
            candidate = (CLEAN_WEAPON_STUDY / relative_path).resolve()
            root = CLEAN_WEAPON_STUDY.resolve()
            if (
                candidate.parent != (root / "hud_crops").resolve()
                or candidate.suffix != ".png"
                or not candidate.is_file()
            ):
                self.send_error(404)
                return
            body = candidate.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _clean_weapon_reference_review(self) -> None:
            """Serve the pinned clean assets alongside their reviewed HUD crops."""
            try:
                step1_path = CLEAN_WEAPON_STUDY / "step1_manifest.json"
                catalog_path = CLEAN_WEAPON_STUDY / "reference_catalog.json"
                step1 = json.loads(step1_path.read_text(encoding="utf-8"))
                catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
                crop_slots = {slot["slot_id"]: slot for slot in step1["slots"]}
                assets = catalog["assets"]
                if len(assets) != 8 or len(crop_slots) != 8:
                    raise ValueError(
                        "reference review requires exactly eight assets and crops"
                    )
                for asset in assets:
                    crop = CLEAN_WEAPON_STUDY / crop_slots[asset["slot_id"]]["crop_path"]
                    image = CLEAN_WEAPON_STUDY / asset["local_path"]
                    if (
                        not crop.is_file()
                        or file_sha256(crop)
                        != crop_slots[asset["slot_id"]]["crop_sha256"]
                        or not image.is_file()
                        or file_sha256(image) != asset["sha256"]
                    ):
                        raise ValueError(
                            f"weapon asset or HUD crop hash mismatch: {asset['slot_id']}"
                        )
                review_dir = CLEAN_WEAPON_STUDY / "reference_reviews"
                latest = (
                    latest_json_revision(
                        review_dir, "clean_weapon_assets.r[0-9][0-9][0-9][0-9].json"
                    )
                    or {}
                )
                self._json(
                    {
                        "catalog": catalog,
                        "slots": step1["slots"],
                        "source_frame": step1["source_frame"],
                        "source_recording_sha256": step1["source_recording"]["sha256"],
                        "latest_review": latest,
                    }
                )
            except (KeyError, ValueError, OSError, json.JSONDecodeError) as error:
                self.send_error(409, str(error))

        def _clean_weapon_reference_asset(self, relative_path: str) -> None:
            """Serve only cataloged clean PNGs or source-pinned HUD crops."""
            candidate = (CLEAN_WEAPON_STUDY / relative_path).resolve()
            root = CLEAN_WEAPON_STUDY.resolve()
            allowed = {
                (root / "hud_crops").resolve(),
                (root / "reference_assets" / "leanny_weapon_flat").resolve(),
            }
            if candidate.parent not in allowed or candidate.suffix.lower() != ".png":
                self.send_error(404)
                return
            catalog_path = CLEAN_WEAPON_STUDY / "reference_catalog.json"
            catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
            catalog_files = {
                (CLEAN_WEAPON_STUDY / asset["local_path"]).resolve()
                for asset in catalog["assets"]
            }
            crop_files = {
                (
                    CLEAN_WEAPON_STUDY
                    / "hud_crops"
                    / f"{index:02d}_{slot['slot_id']}.png"
                ).resolve()
                for index, slot in enumerate(
                    json.loads(
                        (CLEAN_WEAPON_STUDY / "step1_manifest.json").read_text(
                            encoding="utf-8"
                        )
                    )["slots"],
                    start=1,
                )
            }
            if candidate not in catalog_files | crop_files or not candidate.is_file():
                self.send_error(404)
                return
            body = candidate.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _clean_weapon_matching(self) -> None:
            """Serve provenance-checked proposals with separate visual context layers."""
            try:
                artifact_path = (
                    CLEAN_WEAPON_STUDY / "matching_runs" / "run_0001" / "proposals.json"
                )
                artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
                catalog_path = CLEAN_WEAPON_STUDY / "reference_catalog.json"
                approval_paths = sorted(
                    (CLEAN_WEAPON_STUDY / "reference_reviews").glob(
                        "clean_weapon_assets.r[0-9][0-9][0-9][0-9].json"
                    )
                )
                approval_path = approval_paths[-1]
                approval = json.loads(approval_path.read_text(encoding="utf-8"))
                manifest_path = marker_study_dir / "manifest.json"
                source_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                if (
                    artifact["source_manifest_sha256"] != file_sha256(manifest_path)
                    or artifact["asset_catalog_sha256"] != file_sha256(catalog_path)
                    or artifact["asset_approval_sha256"] != file_sha256(approval_path)
                    or any(
                        item["decision"] != "approve"
                        for item in approval["decisions"].values()
                    )
                ):
                    raise ValueError(
                        "weapon proposal provenance or visual approval changed"
                    )
                source_by_id = {
                    frame["frame_id"]: frame for frame in source_manifest["frames"]
                }
                craft_path = (
                    CLEAN_WEAPON_STUDY.parent
                    / "battlefront_player_markers_b1"
                    / "text_roster_investigation"
                    / "craft_nameplate_regions.json"
                )
                craft = json.loads(craft_path.read_text(encoding="utf-8"))
                craft_by_id = {frame["frame_id"]: frame for frame in craft["frames"]}
                structure_path = marker_study_dir / "structure_v1" / "proposals.json"
                structure = json.loads(structure_path.read_text(encoding="utf-8"))
                structure_by_id = {
                    frame["frame_id"]: frame for frame in structure["frames"]
                }
                annotations_path = marker_study_dir / "annotations"
                review_dir = CLEAN_WEAPON_STUDY / "matching_reviews"
                frames = []
                for frame in artifact["frames"]:
                    source = source_by_id.get(frame["frame_id"])
                    if not source or source["split"] != "development":
                        raise ValueError(
                            "matching review contains a non-development frame"
                        )
                    image_path = marker_study_dir / source["image_path"]
                    if file_sha256(image_path) != frame["image_sha256"]:
                        raise ValueError("matching source frame hash mismatch")
                    review = (
                        latest_json_revision(
                            review_dir,
                            f"{frame['frame_id']}.weapon_matches.r[0-9][0-9][0-9][0-9].json",
                        )
                        or {}
                    )
                    craft_frame = craft_by_id[frame["frame_id"]]
                    structure_frame = structure_by_id[frame["frame_id"]]
                    frame["image_path"] = source["image_path"]
                    frame["review"] = review
                    frame["player_centers"] = (
                        latest_annotation(annotations_path, frame["frame_id"]) or {}
                    )
                    frame["craft_regions"] = [
                        {
                            "bbox_px": region["bbox_px"],
                            "confidence": region.get("confidence"),
                        }
                        for region in craft_frame["regions"]
                    ]
                    frame["triangle_proposals"] = [
                        {
                            "proposal_id": proposal["proposal_id"],
                            "bbox_px": proposal["bbox_px"],
                            "center_px": proposal["center_px"],
                            "score": proposal.get("triangle_shape_score"),
                        }
                        for proposal in structure_frame["proposals"]
                    ]
                    frames.append(frame)
                self._json(
                    {
                        "artifact": artifact,
                        "assets": json.loads(catalog_path.read_text(encoding="utf-8"))[
                            "assets"
                        ],
                        "frames": frames,
                        "summary": self._clean_weapon_matching_summary(frames),
                    }
                )
            except (
                KeyError,
                ValueError,
                OSError,
                json.JSONDecodeError,
                IndexError,
            ) as error:
                self.send_error(409, str(error))

        def _map_weapon_template_asset(self, relative_path: str) -> None:
            """Serve only pinned original crops or generated run templates."""
            run_root = (CLEAN_WEAPON_STUDY / "map_derived_runs" / "run_0001").resolve()
            study_root = CLEAN_WEAPON_STUDY.resolve()
            relative = Path(relative_path)
            base = run_root if relative.parts[:1] == ("templates",) else study_root
            candidate = (base / relative).resolve()
            crop_root = (study_root / "map_weapon_examples").resolve()
            template_root = (run_root / "templates").resolve()
            if (
                candidate.suffix.lower() != ".png"
                or not candidate.is_file()
                or not (
                    candidate.is_relative_to(crop_root)
                    or candidate.is_relative_to(template_root)
                )
            ):
                self.send_error(404)
                return
            body = candidate.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _map_weapon_template_matching(self) -> None:
            """Serve Step 3 proposals after validating all pinned source hashes."""
            try:
                run_root = CLEAN_WEAPON_STUDY / "map_derived_runs" / "run_0001"
                artifact_path = run_root / "proposals.json"
                artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
                manifest_path = marker_study_dir / "manifest.json"
                baseline_path = (
                    CLEAN_WEAPON_STUDY / "matching_runs" / "run_0001" / "proposals.json"
                )
                catalog_path = CLEAN_WEAPON_STUDY / "reference_catalog.json"
                approval_paths = sorted(
                    (CLEAN_WEAPON_STUDY / "reference_reviews").glob(
                        "clean_weapon_assets.r[0-9][0-9][0-9][0-9].json"
                    )
                )
                approval_path = approval_paths[-1]
                if (
                    artifact["source_manifest_sha256"] != file_sha256(manifest_path)
                    or artifact["baseline_proposal_sha256"] != file_sha256(baseline_path)
                    or artifact["asset_catalog_sha256"] != file_sha256(catalog_path)
                    or artifact["artwork_approval_sha256"] != file_sha256(approval_path)
                ):
                    raise ValueError("Step 3 source provenance changed")
                approval = json.loads(approval_path.read_text(encoding="utf-8"))
                if any(
                    item["decision"] != "approve"
                    for item in approval["decisions"].values()
                ):
                    raise ValueError("clean weapon artwork approval changed")
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                source_by_id = {item["frame_id"]: item for item in manifest["frames"]}
                reviews_dir = run_root / "reviews"
                baseline_review_dir = CLEAN_WEAPON_STUDY / "matching_reviews"
                frames = []
                for frame in artifact["frames"]:
                    source = source_by_id.get(frame["frame_id"])
                    if (
                        not source
                        or source["split"] != "development"
                        or source.get("stage_id") != "scorch_gorge"
                        or not source.get("map_registration_verified")
                    ):
                        raise ValueError("Step 3 contains an ineligible target frame")
                    image_path = marker_study_dir / source["image_path"]
                    if file_sha256(image_path) != frame["image_sha256"]:
                        raise ValueError("Step 3 target image hash mismatch")
                    review = (
                        latest_json_revision(
                            reviews_dir,
                            f"{frame['frame_id']}.r[0-9][0-9][0-9][0-9].json",
                        )
                        or {}
                    )
                    review_history = [
                        json.loads(path.read_text(encoding="utf-8"))
                        for path in sorted(
                            reviews_dir.glob(
                                f"{frame['frame_id']}.r[0-9][0-9][0-9][0-9].json"
                            )
                        )
                    ]
                    baseline_review = (
                        latest_json_revision(
                            baseline_review_dir,
                            f"{frame['frame_id']}.weapon_matches.r[0-9][0-9][0-9][0-9].json",
                        )
                        or {}
                    )
                    frames.append(
                        {
                            **frame,
                            "image_path": source["image_path"],
                            "review": review,
                            "review_history": review_history,
                            "baseline_review": baseline_review,
                        }
                    )
                catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
                step1 = json.loads(
                    (CLEAN_WEAPON_STUDY / "step1_manifest.json").read_text(
                        encoding="utf-8"
                    )
                )
                slots = {item["slot_id"]: item for item in step1["slots"]}
                assets = [
                    {
                        **asset,
                        "hud_crop_path": slots[asset["slot_id"]]["crop_path"],
                    }
                    for asset in catalog["assets"]
                ]
                for template in artifact["templates"]:
                    for variant in template["variants"].values():
                        if variant["status"] != "available":
                            continue
                        candidate = (
                            CLEAN_WEAPON_STUDY / variant["path"]
                            if not variant["derived"]
                            else run_root / variant["path"]
                        )
                        if file_sha256(candidate) != variant["sha256"]:
                            raise ValueError("Step 3 template hash mismatch")
                self._json(
                    {
                        "artifact": artifact,
                        "artifact_sha256": file_sha256(artifact_path),
                        "frames": frames,
                        "assets": assets,
                        "automatic_metrics": json.loads(
                            (run_root / "automatic_spatial_metrics.json").read_text(
                                encoding="utf-8"
                            )
                        ),
                        "template_status": {
                            name: sum(
                                item["variants"][name]["status"] == "available"
                                for item in artifact["templates"]
                            )
                            for name in (
                                "map_original",
                                "map_background_reduced",
                                "map_edges",
                            )
                        },
                    }
                )
            except (
                KeyError,
                ValueError,
                OSError,
                json.JSONDecodeError,
                IndexError,
            ) as error:
                self.send_error(409, str(error))

        def _clean_weapon_diagnosis(self) -> None:
            """Serve visual examples only while their source hashes still match."""
            try:
                directory = (
                    CLEAN_WEAPON_STUDY
                    / "matching_runs"
                    / "run_0001"
                    / "visual_failure_examples"
                )
                manifest_path = directory / "manifest.json"
                payload = json.loads(manifest_path.read_text(encoding="utf-8"))
                proposal_path = (
                    CLEAN_WEAPON_STUDY / "matching_runs" / "run_0001" / "proposals.json"
                )
                source_manifest_path = marker_study_dir / "manifest.json"
                if payload["source_proposals_sha256"] != file_sha256(
                    proposal_path
                ) or payload["source_manifest_sha256"] != file_sha256(
                    source_manifest_path
                ):
                    raise ValueError("visual example source hashes changed")
                catalog = json.loads(
                    (CLEAN_WEAPON_STUDY / "reference_catalog.json").read_text(
                        encoding="utf-8"
                    )
                )
                assets = {item["stable_id"]: item for item in catalog["assets"]}
                slots = json.loads(
                    (CLEAN_WEAPON_STUDY / "step1_manifest.json").read_text(
                        encoding="utf-8"
                    )
                )["slots"]
                slots_by_id = {item["slot_id"]: item for item in slots}
                for item in payload["records"]:
                    source = marker_study_dir / item["source_frame_path"]
                    map_crop = (directory / Path(item["map_crop_path"]).name).resolve()
                    if file_sha256(source) != item["image_sha256"]:
                        raise ValueError(f"source frame hash changed: {item['frame_id']}")
                    if file_sha256(map_crop) != item["map_crop_sha256"]:
                        raise ValueError(f"map crop hash changed: {item['example_id']}")
                    asset = assets[item["weapon_id"]]
                    if (
                        file_sha256(CLEAN_WEAPON_STUDY / asset["local_path"])
                        != item["clean_image_sha256"]
                    ):
                        raise ValueError("clean weapon asset hash changed")
                    slot = slots_by_id[item["slot_id"]]
                    if (
                        file_sha256(CLEAN_WEAPON_STUDY / slot["crop_path"])
                        != item["hud_crop_sha256"]
                    ):
                        raise ValueError("HUD crop hash changed")
                    item["map_crop_url"] = (
                        f"/clean-weapon-diagnosis-crops/{map_crop.name}"
                    )
                    item["clean_image_url"] = (
                        "/clean-weapon-reference-assets/" + asset["local_path"]
                    )
                    item["hud_crop_url"] = "/clean-weapon-assets/" + slot["crop_path"]
                self._json(payload)
            except (KeyError, ValueError, OSError, json.JSONDecodeError) as error:
                self.send_error(409, str(error))

        def _clean_weapon_diagnosis_crop(self, filename: str) -> None:
            """Serve a generated crop only when listed and hash-verified."""
            try:
                directory = (
                    CLEAN_WEAPON_STUDY
                    / "matching_runs"
                    / "run_0001"
                    / "visual_failure_examples"
                )
                manifest = json.loads(
                    (directory / "manifest.json").read_text(encoding="utf-8")
                )
                item = next(
                    record
                    for record in manifest["records"]
                    if Path(record["map_crop_path"]).name == filename
                )
                candidate = (directory / filename).resolve()
                if (
                    candidate.parent != directory.resolve()
                    or not candidate.is_file()
                    or file_sha256(candidate) != item["map_crop_sha256"]
                ):
                    raise ValueError("map crop is missing or changed")
                body = candidate.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except (KeyError, ValueError, StopIteration, OSError, json.JSONDecodeError):
                self.send_error(404)

        def _clean_weapon_map_collection(self) -> None:
            """Serve only approved weapon identities and verified development frames."""
            try:
                step1_path = CLEAN_WEAPON_STUDY / "step1_manifest.json"
                catalog_path = CLEAN_WEAPON_STUDY / "reference_catalog.json"
                step1 = json.loads(step1_path.read_text(encoding="utf-8"))
                catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
                identity_reviews = sorted(
                    (CLEAN_WEAPON_STUDY / "human_reviews").glob(
                        "hud_weapon_decisions.r[0-9][0-9][0-9][0-9].json"
                    )
                )
                artwork_reviews = sorted(
                    (CLEAN_WEAPON_STUDY / "reference_reviews").glob(
                        "clean_weapon_assets.r[0-9][0-9][0-9][0-9].json"
                    )
                )
                identity_review = json.loads(
                    identity_reviews[-1].read_text(encoding="utf-8")
                )
                artwork_review = json.loads(
                    artwork_reviews[-1].read_text(encoding="utf-8")
                )
                manifest_path = marker_study_dir / "manifest.json"
                source_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                recording_sha = source_manifest["source_recording"]["sha256"]
                if (
                    step1["source_recording"]["sha256"] != recording_sha
                    or step1["source_recording"]["source_marker_manifest_sha256"]
                    != file_sha256(manifest_path)
                    or identity_review["source_recording_sha256"] != recording_sha
                    or artwork_review["catalog_sha256"] != file_sha256(catalog_path)
                    or any(
                        item.get("decision") != "approve"
                        for item in artwork_review["decisions"].values()
                    )
                ):
                    raise ValueError("weapon identity or artwork provenance changed")
                slots = {item["slot_id"]: item for item in step1["slots"]}
                assets = {item["slot_id"]: item for item in catalog["assets"]}
                weapons = []
                for slot_id, label in identity_review["decisions"].items():
                    slot = slots[slot_id]
                    asset = assets[slot_id]
                    if (
                        label.get("decision") != "confirm"
                        or label.get("candidate_label") != asset["weapon_name"]
                    ):
                        raise ValueError(f"weapon identity is not confirmed: {slot_id}")
                    asset_path = CLEAN_WEAPON_STUDY / asset["local_path"]
                    hud_path = CLEAN_WEAPON_STUDY / slot["crop_path"]
                    if (
                        file_sha256(asset_path) != asset["sha256"]
                        or file_sha256(hud_path) != slot["crop_sha256"]
                    ):
                        raise ValueError(f"weapon reference hash mismatch: {slot_id}")
                    weapons.append(
                        {
                            **asset,
                            "hud_crop_path": slot["crop_path"],
                            "hud_crop_sha256": slot["crop_sha256"],
                            "identity_review_version": identity_review["review_version"],
                        }
                    )
                frames = []
                for item in source_manifest["frames"]:
                    if (
                        item.get("split") != "development"
                        or item.get("stage_id") != "scorch_gorge"
                        or not item.get("map_registration_verified")
                    ):
                        continue
                    image_path = marker_study_dir / item["image_path"]
                    if file_sha256(image_path) != item["image_sha256"]:
                        raise ValueError(
                            f"source frame hash mismatch: {item['frame_id']}"
                        )
                    frames.append(item)
                frames.sort(key=lambda item: item["video_time_seconds"])
                example_dir = CLEAN_WEAPON_STUDY / "map_weapon_examples"
                examples = self._all_map_weapon_example_revisions(example_dir)
                self._json(
                    {
                        "schema_version": 1,
                        "recording_sha256": recording_sha,
                        "recording_filename": source_manifest["source_recording"][
                            "filename"
                        ],
                        "study_manifest_sha256": file_sha256(manifest_path),
                        "frames": frames,
                        "weapons": weapons,
                        "examples": examples,
                    }
                )
            except (
                KeyError,
                ValueError,
                OSError,
                json.JSONDecodeError,
                IndexError,
            ) as error:
                self.send_error(409, str(error))

        @staticmethod
        def _all_map_weapon_example_revisions(directory: Path) -> list[dict]:
            """Return every immutable saved crop revision for human review."""
            if not directory.is_dir():
                return []
            revisions = []
            for path in directory.glob("map_weapon_example_*.r[0-9][0-9][0-9][0-9].json"):
                match = re.fullmatch(
                    r"(map_weapon_example_\d+)\.r(\d{4})\.json", path.name
                )
                if not match:
                    continue
                record = json.loads(path.read_text(encoding="utf-8"))
                crop_path = (CLEAN_WEAPON_STUDY / record["crop_path"]).resolve()
                if (
                    crop_path.parent != directory.resolve()
                    or not crop_path.is_file()
                    or file_sha256(crop_path) != record["crop_sha256"]
                ):
                    raise ValueError(f"saved example crop hash mismatch: {path.name}")
                revisions.append(record)
            return sorted(
                revisions,
                key=lambda item: (item["example_id"], item["annotation_revision"]),
            )

        def _save_clean_weapon_map_example(self) -> None:
            """Save a lossless source-pixel crop and append-only review revision."""
            try:
                payload = self._read_payload()
                frame_id = payload["frame_id"]
                frame = manifest_by_id.get(frame_id)
                if (
                    not frame
                    or frame.get("split") != "development"
                    or frame.get("stage_id") != "scorch_gorge"
                    or not frame.get("map_registration_verified")
                ):
                    raise ValueError("select a pinned Scorch Gorge development frame")
                weapon_id = payload["weapon_id"]
                if not re.fullmatch(r"Path_[A-Za-z0-9_]+", weapon_id):
                    raise ValueError("select one of the confirmed weapon identities")
                step1 = json.loads(
                    (CLEAN_WEAPON_STUDY / "step1_manifest.json").read_text(
                        encoding="utf-8"
                    )
                )
                source_manifest_path = marker_study_dir / "manifest.json"
                identity_reviews = sorted(
                    (CLEAN_WEAPON_STUDY / "human_reviews").glob(
                        "hud_weapon_decisions.r[0-9][0-9][0-9][0-9].json"
                    )
                )
                identity_review = json.loads(
                    identity_reviews[-1].read_text(encoding="utf-8")
                )
                catalog = json.loads(
                    (CLEAN_WEAPON_STUDY / "reference_catalog.json").read_text(
                        encoding="utf-8"
                    )
                )
                assets = {item["stable_id"]: item for item in catalog["assets"]}
                asset = assets.get(weapon_id)
                if not asset:
                    raise ValueError(
                        "weapon identity is not in the confirmed reference set"
                    )
                confirmed_identity = identity_review["decisions"].get(
                    asset["slot_id"], {}
                )
                if (
                    step1["source_recording"]["sha256"]
                    != identity_review["source_recording_sha256"]
                    or step1["source_recording"]["source_marker_manifest_sha256"]
                    != file_sha256(source_manifest_path)
                    or confirmed_identity.get("decision") != "confirm"
                    or confirmed_identity.get("candidate_label") != asset["weapon_name"]
                ):
                    raise ValueError("selected weapon identity is no longer confirmed")
                approval_paths = sorted(
                    (CLEAN_WEAPON_STUDY / "reference_reviews").glob(
                        "clean_weapon_assets.r[0-9][0-9][0-9][0-9].json"
                    )
                )
                approval = json.loads(approval_paths[-1].read_text(encoding="utf-8"))
                if (
                    approval["catalog_sha256"]
                    != file_sha256(CLEAN_WEAPON_STUDY / "reference_catalog.json")
                    or approval["decisions"].get(asset["slot_id"], {}).get("decision")
                    != "approve"
                ):
                    raise ValueError("weapon artwork is not currently approved")
                crop = payload.get("crop_xywh")
                image_path = study_dir / frame["image_path"]
                if file_sha256(image_path) != frame["image_sha256"]:
                    raise ValueError("selected source frame hash changed")
                image = cv2.imread(str(image_path), cv2.IMREAD_UNCHANGED)
                if image is None or len(image.shape) < 2:
                    raise ValueError("selected source frame cannot be decoded")
                height, width = image.shape[:2]
                if (
                    not isinstance(crop, list)
                    or len(crop) != 4
                    or any(not isinstance(value, int) for value in crop)
                ):
                    raise ValueError("crop must be integer x, y, width, height")
                x, y, crop_width, crop_height = crop
                if (
                    x < 0
                    or y < 0
                    or crop_width < 8
                    or crop_height < 8
                    or x + crop_width > width
                    or y + crop_height > height
                ):
                    raise ValueError("crop rectangle is outside the source frame")
                decision = payload.get("decision")
                if decision not in {"confirmed", "corrected", "unsure"}:
                    raise ValueError("choose confirm, correction, or unsure")
                example_dir = CLEAN_WEAPON_STUDY / "map_weapon_examples"
                example_id = payload.get("example_id")
                if example_id:
                    if not re.fullmatch(r"map_weapon_example_\d{4,}", example_id):
                        raise ValueError("invalid example id")
                    previous_path = latest_json_revision(
                        example_dir,
                        f"{example_id}.r[0-9][0-9][0-9][0-9].json",
                    )
                    if not previous_path:
                        raise ValueError("saved example to revise was not found")
                    existing = previous_path
                    if existing["frame_id"] != frame_id:
                        raise ValueError(
                            "a saved example revision must keep its source frame"
                        )
                    if existing["weapon_id"] != weapon_id and decision != "corrected":
                        raise ValueError(
                            "changing a saved weapon identity requires Correct identity; "
                            "use New crop for another sample"
                        )
                    version = int(existing["annotation_revision"]) + 1
                else:
                    numbers = (
                        [
                            int(match.group(1))
                            for path in example_dir.glob("map_weapon_example_*.r*.json")
                            if (
                                match := re.fullmatch(
                                    r"map_weapon_example_(\d+)\.r\d{4}\.json",
                                    path.name,
                                )
                            )
                        ]
                        if example_dir.is_dir()
                        else []
                    )
                    example_id = f"map_weapon_example_{max(numbers, default=0) + 1:04d}"
                    version = 1
                crop_path = example_dir / f"{example_id}.r{version:04d}.png"
                crop_path.parent.mkdir(parents=True, exist_ok=True)
                pixels = image[y : y + crop_height, x : x + crop_width]
                temporary = NamedTemporaryFile(
                    suffix=".png", dir=crop_path.parent, delete=False
                )
                temporary_path = Path(temporary.name)
                temporary.close()
                if not cv2.imwrite(str(temporary_path), pixels):
                    raise OSError("could not write source crop")
                temporary_path.replace(crop_path)
                weapon_slot = next(
                    item for item in step1["slots"] if item["slot_id"] == asset["slot_id"]
                )
                record = {
                    "schema_version": 1,
                    "annotation_revision": version,
                    "example_id": example_id,
                    "decision": decision,
                    "reviewer": payload.get("reviewer") or "unspecified",
                    "note": str(payload.get("note") or "")[:240],
                    "weapon_id": asset["stable_id"],
                    "weapon_name": asset["weapon_name"],
                    "hud_slot_id": asset["slot_id"],
                    "frame_id": frame_id,
                    "video_time_seconds": frame["video_time_seconds"],
                    "stage_id": frame["stage_id"],
                    "source_recording_sha256": step1["source_recording"]["sha256"],
                    "source_frame_path": frame["image_path"],
                    "source_frame_sha256": frame["image_sha256"],
                    "source_frame_index": frame.get("frame_index"),
                    "source_pts": frame.get("source_pts"),
                    "source_time_base": frame.get("source_time_base"),
                    "source_dimensions_px": [width, height],
                    "crop_xywh": crop,
                    "crop_path": crop_path.relative_to(CLEAN_WEAPON_STUDY).as_posix(),
                    "crop_sha256": file_sha256(crop_path),
                    "weapon_reference_sha256": asset["sha256"],
                    "hud_reference_sha256": weapon_slot["crop_sha256"],
                    "weapon_catalog_sha256": file_sha256(
                        CLEAN_WEAPON_STUDY / "reference_catalog.json"
                    ),
                    "weapon_identity_review_sha256": file_sha256(identity_reviews[-1]),
                    "artwork_approval_sha256": file_sha256(approval_paths[-1]),
                    "hud_reference_manifest_sha256": file_sha256(
                        CLEAN_WEAPON_STUDY / "step1_manifest.json"
                    ),
                    "study_manifest_sha256": file_sha256(
                        marker_study_dir / "manifest.json"
                    ),
                    "annotation_kind": "human_map_weapon_crop",
                }
                destination = _append_revision(
                    example_dir,
                    f"{example_id}.r{version:04d}.json",
                    record,
                )
                self._json(
                    {
                        "saved": True,
                        "example_id": example_id,
                        "annotation_revision": version,
                        "path": destination.name,
                        "crop_path": record["crop_path"],
                    }
                )
            except (
                KeyError,
                ValueError,
                OSError,
                json.JSONDecodeError,
                StopIteration,
            ) as error:
                self._json({"error": str(error)}, 400)

        @staticmethod
        def _clean_weapon_matching_summary(frames: list[dict]) -> dict:
            """Count only explicit human labels; uncertain cases stay separate."""
            result = {}
            for arm in ("clean_templates", "raw_hud_crops"):
                counts = {
                    "correct_proposals": 0,
                    "incorrect_proposals": 0,
                    "uncertain_proposals": 0,
                    "missed_graphics": 0,
                    "frames_complete": 0,
                }
                for frame in frames:
                    review = frame.get("review", {})
                    arm_review = review.get("arms", {}).get(arm, {})
                    decisions = arm_review.get("decisions", {})
                    counts["correct_proposals"] += sum(
                        item.get("decision") == "correct" for item in decisions.values()
                    )
                    counts["incorrect_proposals"] += sum(
                        item.get("decision") == "incorrect" for item in decisions.values()
                    )
                    counts["uncertain_proposals"] += sum(
                        item.get("decision") == "unsure" for item in decisions.values()
                    )
                    counts["missed_graphics"] += (
                        len(review.get("missed_visible_graphics", []))
                        if review.get("frame_complete")
                        else 0
                    )
                    counts["frames_complete"] += bool(review.get("frame_complete"))
                result[arm] = counts
            return result

        def _save_clean_weapon_match_decisions(self) -> None:
            """Append frame-level human match labels without changing raw proposals."""
            try:
                payload = self._read_payload()
                frame_id = payload.get("frame_id")
                artifact_path = (
                    CLEAN_WEAPON_STUDY / "matching_runs" / "run_0001" / "proposals.json"
                )
                artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
                frame = next(
                    item for item in artifact["frames"] if item["frame_id"] == frame_id
                )
                if frame.get("split") != "development":
                    raise ValueError("only the pinned development frames can be reviewed")
                if not isinstance(payload.get("frame_complete"), bool):
                    raise ValueError("frame_complete must be explicit")
                arms = payload.get("arms")
                if not isinstance(arms, dict) or set(arms) != {
                    "clean_templates",
                    "raw_hud_crops",
                }:
                    raise ValueError("both matching arms must be included")
                normalized_arms = {}
                for arm, arm_review in arms.items():
                    proposal_ids = {item["proposal_id"] for item in frame["arms"][arm]}
                    decisions = arm_review.get("decisions")
                    if not isinstance(decisions, dict) or set(decisions) != proposal_ids:
                        raise ValueError(
                            "every proposal must be represented in both arms"
                        )
                    valid_decisions = {"correct", "incorrect", "unsure"}
                    if any(not isinstance(item, dict) for item in decisions.values()):
                        raise ValueError("proposal decisions must be objects")
                    if payload["frame_complete"] and any(
                        item.get("decision") not in valid_decisions
                        for item in decisions.values()
                    ):
                        raise ValueError(
                            "complete review requires a decision for every proposal"
                        )
                    if any(
                        item.get("decision") not in valid_decisions | {"", None}
                        for item in decisions.values()
                    ):
                        raise ValueError("invalid proposal decision")
                    normalized_arms[arm] = {"decisions": decisions}
                misses = payload.get("missed_visible_graphics", [])
                for item in misses:
                    center = item.get("center_px")
                    if (
                        not isinstance(center, list)
                        or len(center) != 2
                        or not all(isinstance(value, (int, float)) for value in center)
                        or not (0 <= center[0] < 1920 and 0 <= center[1] < 1080)
                    ):
                        raise ValueError("invalid manually marked missed-graphic point")
                review_dir = CLEAN_WEAPON_STUDY / "matching_reviews"
                existing = (
                    sorted(
                        review_dir.glob(
                            f"{frame_id}.weapon_matches.r[0-9][0-9][0-9][0-9].json"
                        )
                    )
                    if review_dir.is_dir()
                    else []
                )
                version = len(existing) + 1
                record = {
                    "schema_version": 1,
                    "review_version": version,
                    "reviewer": payload.get("reviewer") or "unspecified",
                    "frame_id": frame_id,
                    "frame_complete": payload["frame_complete"],
                    "source_frame_sha256": frame["image_sha256"],
                    "source_recording_sha256": artifact["source_recording_sha256"],
                    "proposal_artifact_sha256": file_sha256(artifact_path),
                    "arms": normalized_arms,
                    "missed_visible_graphics": misses,
                    "annotation_kind": "human_weapon_graphic_match_review",
                }
                destination = _append_revision(
                    review_dir,
                    f"{frame_id}.weapon_matches.r{version:04d}.json",
                    record,
                )
                self._json(
                    {
                        "saved": True,
                        "path": destination.name,
                        "version": version,
                        "frame_complete": record["frame_complete"],
                    }
                )
            except (
                KeyError,
                ValueError,
                StopIteration,
                OSError,
                json.JSONDecodeError,
            ) as error:
                self._json({"error": str(error)}, 400)

        def _save_map_weapon_template_decisions(self) -> None:
            """Append human proposal decisions for the isolated Step 3 run."""
            try:
                payload = self._read_payload()
                frame_id = payload.get("frame_id")
                run_root = CLEAN_WEAPON_STUDY / "map_derived_runs" / "run_0001"
                artifact_path = run_root / "proposals.json"
                artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
                if payload.get("artifact_sha256") != file_sha256(artifact_path):
                    raise ValueError("proposal artifact changed; reload the review page")
                frame = next(
                    item for item in artifact["frames"] if item["frame_id"] == frame_id
                )
                if frame.get("split") != "development":
                    raise ValueError("only the pinned development frames can be reviewed")
                decisions = payload.get("decisions")
                expected_methods = {
                    "map_original",
                    "map_background_reduced",
                    "map_edges",
                }
                if not isinstance(decisions, dict) or set(decisions) != expected_methods:
                    raise ValueError("all three map-derived methods must be included")
                valid_decisions = {"accept", "reject", "correct", "unsure", "skip", ""}
                catalog = json.loads(
                    (CLEAN_WEAPON_STUDY / "reference_catalog.json").read_text(
                        encoding="utf-8"
                    )
                )
                valid_weapon_ids = {item["stable_id"] for item in catalog["assets"]}
                for method in expected_methods:
                    proposals = frame["arms"][method]
                    method_decisions = decisions.get(method)
                    expected_ids = {item["proposal_id"] for item in proposals}
                    if (
                        not isinstance(method_decisions, dict)
                        or set(method_decisions) != expected_ids
                    ):
                        raise ValueError(f"proposal list mismatch for {method}")
                    for item in method_decisions.values():
                        if not isinstance(item, dict):
                            raise ValueError("proposal decisions must be objects")
                        if item.get("decision") not in valid_decisions:
                            raise ValueError("invalid review decision")
                        if (
                            item.get("weapon_id") not in {None, ""}
                            and item["weapon_id"] not in valid_weapon_ids
                        ):
                            raise ValueError("invalid corrected weapon identity")
                        if item.get("decision") == "correct" and not item.get(
                            "weapon_id"
                        ):
                            raise ValueError(
                                "a corrected proposal needs a weapon identity"
                            )
                        bbox = item.get("bbox_px")
                        if bbox is not None and (
                            not isinstance(bbox, list)
                            or len(bbox) != 4
                            or any(not isinstance(value, (int, float)) for value in bbox)
                            or bbox[0] < 0
                            or bbox[1] < 0
                            or bbox[2] <= 0
                            or bbox[3] <= 0
                            or bbox[0] + bbox[2] > 1920
                            or bbox[1] + bbox[3] > 1080
                        ):
                            raise ValueError(
                                "corrected crop must fit inside the source frame"
                            )
                reviews_dir = run_root / "reviews"
                existing = (
                    sorted(reviews_dir.glob(f"{frame_id}.r[0-9][0-9][0-9][0-9].json"))
                    if reviews_dir.is_dir()
                    else []
                )
                version = len(existing) + 1
                previous_revision = existing[-1].name if existing else None
                record = {
                    "schema_version": 1,
                    "review_version": version,
                    "reviewer": payload.get("reviewer") or "unspecified",
                    "frame_id": frame_id,
                    "source_frame_sha256": frame["image_sha256"],
                    "proposal_artifact_sha256": file_sha256(artifact_path),
                    "saved_at_utc": datetime.now(UTC).isoformat(),
                    "previous_revision_ref": previous_revision,
                    "decisions": decisions,
                    "annotation_kind": "map_derived_weapon_template_review",
                }
                destination = _append_revision(
                    reviews_dir, f"{frame_id}.r{version:04d}.json", record
                )
                self._json(
                    {
                        "saved": True,
                        "path": destination.name,
                        "version": version,
                        "saved_at_utc": record["saved_at_utc"],
                        "previous_revision_ref": previous_revision,
                    }
                )
            except (
                KeyError,
                ValueError,
                StopIteration,
                OSError,
                json.JSONDecodeError,
            ) as error:
                self._json({"error": str(error)}, 400)

        def _video(self) -> None:
            """Stream the pinned source recording with HTTP byte-range support."""
            manifest = json.loads((study_dir / "manifest.json").read_text())
            source = Path(manifest["source_recording"]["path"])
            if not source.is_file():
                self.send_error(404, "source recording unavailable")
                return
            size = source.stat().st_size
            header = self.headers.get("Range")
            start, end, status = 0, size - 1, 200
            if header:
                match = re.fullmatch(r"bytes=(\d*)-(\d*)", header.strip())
                if not match:
                    self.send_error(416)
                    return
                first, last = match.groups()
                if first:
                    start = int(first)
                    end = min(int(last), size - 1) if last else size - 1
                elif last:
                    start = max(0, size - int(last))
                if start > end or start >= size:
                    self.send_error(416)
                    return
                status = 206
            length = end - start + 1
            self.send_response(status)
            self.send_header("Content-Type", "video/quicktime")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            with source.open("rb") as stream:
                stream.seek(start)
                remaining = length
                while remaining:
                    chunk = stream.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)

        def do_POST(self) -> None:
            request_path = urlparse(self.path).path
            if request_path == "/api/annotations":
                self._save_annotation()
                return
            if request_path == "/api/nameplate-annotations":
                self._save_nameplate_annotation()
                return
            if request_path == "/api/holdout-annotations":
                self._save_holdout_annotation()
                return
            if request_path == "/api/clean-weapon-decisions":
                self._save_clean_weapon_decisions()
                return
            if request_path == "/api/clean-weapon-reference-decisions":
                self._save_clean_weapon_reference_decisions()
                return
            if request_path == "/api/clean-weapon-match-decisions":
                self._save_clean_weapon_match_decisions()
                return
            if request_path == "/api/clean-weapon-map-examples":
                self._save_clean_weapon_map_example()
                return
            if request_path == "/api/map-weapon-template-decisions":
                self._save_map_weapon_template_decisions()
                return
            if request_path != "/api/reviews":
                self.send_error(404)
                return
            try:
                payload = json.loads(
                    self.rfile.read(int(self.headers.get("Content-Length", "0")))
                )
                frame_id = payload["frame_id"]
                if (
                    not re.fullmatch(r"m08_f\d{5}", frame_id)
                    or frame_id not in development_frame_ids
                ):
                    raise ValueError("invalid frame id")
                outputs = json.loads(
                    (study_dir / "raw_detector_outputs.json").read_text()
                )
                manifest = json.loads((study_dir / "manifest.json").read_text())
                frame = next(item for item in outputs if item["frame_id"] == frame_id)
                expected = {item["candidate_id"] for item in frame["candidates"]}
                got = {
                    item["candidate_id"]
                    for item in payload.get("candidate_decisions", [])
                }
                if got - expected:
                    raise ValueError("review contains unknown detector candidate ids")
                reviews_dir.mkdir(parents=True, exist_ok=True)
                previous = sorted(
                    reviews_dir.glob(f"{frame_id}.r[0-9][0-9][0-9][0-9].json")
                )
                version = len(previous) + 1
                payload["schema_version"] = 1
                payload["review_version"] = version
                payload["source_frame_sha256"] = frame["image_sha256"]
                payload["source_recording_sha256"] = manifest["source_recording"][
                    "sha256"
                ]
                payload["map_coordinate_basis"] = (
                    "reviewed same-recording registration; outside-polygon points omitted"
                )
                for decision in payload.get("candidate_decisions", []):
                    corrected = decision.get("corrected_image_xy")
                    if corrected is not None:
                        decision["corrected_map_xy"] = image_to_map_point(
                            manifest, corrected
                        )
                for marker in payload.get("missed_markers", []):
                    image_xy = marker.get("image_xy")
                    if image_xy is not None:
                        marker["map_xy"] = image_to_map_point(manifest, image_xy)
                payload["reviewer"] = payload.get("reviewer") or "unspecified"
                destination = reviews_dir / f"{frame_id}.r{version:04d}.json"
                with NamedTemporaryFile(
                    "w", encoding="utf-8", dir=reviews_dir, delete=False
                ) as stream:
                    stream.write(json.dumps(payload, indent=2) + "\n")
                    temporary = Path(stream.name)
                temporary.replace(destination)
                self._json({"saved": True, "path": destination.name, "version": version})
            except (KeyError, ValueError, StopIteration, json.JSONDecodeError) as error:
                self._json({"error": str(error)}, 400)

        def _save_nameplate_annotation(self) -> None:
            """Append a separate versioned text-region annotation for a dev frame."""
            try:
                payload = self._read_payload()
                frame_id = payload["frame_id"]
                if frame_id not in NAMEPLATE_FRAME_IDS:
                    raise ValueError(
                        "nameplate annotation frame must be 120s, 130s, or 145s"
                    )
                source = manifest_by_id[frame_id]
                if source["split"] != "development":
                    raise ValueError("nameplate annotation requires a development frame")
                names = payload.get("nameplates", [])
                if not isinstance(payload.get("frame_complete"), bool):
                    raise ValueError("frame_complete must be explicitly true or false")
                valid_styles = {
                    "english",
                    "japanese",
                    "mixed",
                    "single_character",
                    "symbol_only",
                    "unknown",
                }
                ids = [item.get("id") for item in names]
                if len(ids) != len(set(ids)):
                    raise ValueError("nameplate IDs must be unique")
                for item in names:
                    box = item.get("bbox_px")
                    if (
                        not re.fullmatch(r"name-\d+", str(item.get("id", "")))
                        or item.get("name_style") not in valid_styles
                        or not isinstance(box, list)
                        or len(box) != 4
                        or any(not isinstance(value, (int, float)) for value in box)
                        or not (
                            0 <= box[0] < box[2] <= 1920 and 0 <= box[1] < box[3] <= 1080
                        )
                    ):
                        raise ValueError("invalid nameplate rectangle or name style")
                previous = sorted(
                    nameplate_dir.glob(
                        f"{frame_id}.nameplates.r[0-9][0-9][0-9][0-9].json"
                    )
                )
                version = len(previous) + 1
                payload.update(
                    {
                        "schema_version": 1,
                        "annotation_version": version,
                        "source_recording_sha256": manifest["source_recording"]["sha256"],
                        "source_frame_sha256": source["image_sha256"],
                        "source_frame_index": source["frame_index"],
                        "source_pts": source["source_pts"],
                        "source_time_base": source["source_time_base"],
                        "reviewer": payload.get("reviewer") or "unspecified",
                        "annotation_kind": "nameplate_rectangles_no_ocr",
                    }
                )
                destination = _append_revision(
                    nameplate_dir, f"{frame_id}.nameplates.r{version:04d}.json", payload
                )
                self._json({"saved": True, "path": destination.name, "version": version})
            except (KeyError, ValueError, json.JSONDecodeError) as error:
                self._json({"error": str(error)}, 400)

        def _save_holdout_annotation(self) -> None:
            """Append human center marks separately from development annotations."""
            try:
                payload = self._read_payload()
                frame_id = payload["frame_id"]
                if frame_id not in HOLDOUT_FRAME_IDS:
                    raise ValueError("only the pinned 150s and 160s holdouts are allowed")
                source = manifest_by_id[frame_id]
                if source["split"] != "held_out":
                    raise ValueError(
                        "frame is not marked held_out in the source manifest"
                    )
                marks = payload.get("annotations", [])
                if not isinstance(payload.get("frame_complete"), bool):
                    raise ValueError("frame_complete must be explicitly true or false")
                valid_teams = {"orange", "purple", "unknown"}
                ids = [item.get("id") for item in marks]
                if len(ids) != len(set(ids)):
                    raise ValueError("marker IDs must be unique")
                for item in marks:
                    xy = item.get("image_xy")
                    if (
                        not re.fullmatch(r"human-\d+", str(item.get("id", "")))
                        or item.get("team") not in valid_teams
                        or not isinstance(item.get("identity_uncertain"), bool)
                        or not isinstance(xy, list)
                        or len(xy) != 2
                        or any(not isinstance(value, (int, float)) for value in xy)
                        or any(value < 0 or value > 1 for value in xy)
                    ):
                        raise ValueError("invalid center mark or team")
                previous = sorted(
                    holdout_dir.glob(f"{frame_id}.markers.r[0-9][0-9][0-9][0-9].json")
                )
                version = len(previous) + 1
                payload.update(
                    {
                        "schema_version": 1,
                        "annotation_version": version,
                        "split": "held_out",
                        "source_recording_sha256": manifest["source_recording"]["sha256"],
                        "source_frame_sha256": source["image_sha256"],
                        "source_frame_index": source["frame_index"],
                        "source_pts": source["source_pts"],
                        "source_time_base": source["source_time_base"],
                        "reviewer": payload.get("reviewer") or "unspecified",
                        "annotation_kind": "player_centers",
                    }
                )
                destination = _append_revision(
                    holdout_dir, f"{frame_id}.markers.r{version:04d}.json", payload
                )
                self._json(
                    {
                        "saved": True,
                        "path": destination.name,
                        "version": version,
                        "frame_complete": payload["frame_complete"],
                    }
                )
            except (KeyError, ValueError, json.JSONDecodeError) as error:
                self._json({"error": str(error)}, 400)

        def _save_clean_weapon_decisions(self) -> None:
            """Append a human-guided weapon decision without changing raw crops."""
            try:
                payload = self._read_payload()
                manifest_path = CLEAN_WEAPON_STUDY / "step1_manifest.json"
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                decisions = payload.get("decisions")
                if not isinstance(decisions, dict):
                    raise ValueError("decisions must be an object keyed by slot id")
                slot_ids = {slot["slot_id"] for slot in manifest["slots"]}
                if set(decisions) != slot_ids:
                    raise ValueError(
                        "one decision is required for each declared HUD slot"
                    )
                allowed = {"confirm", "correct", "unsure"}
                normalized: dict[str, dict[str, str]] = {}
                for slot_id, value in decisions.items():
                    if (
                        not isinstance(value, dict)
                        or value.get("decision") not in allowed
                    ):
                        raise ValueError(f"invalid decision for {slot_id}")
                    normalized[slot_id] = {
                        "decision": value["decision"],
                        "candidate_label": str(value.get("candidate_label", "")).strip(),
                        "note": str(value.get("note", "")).strip(),
                    }
                review_dir = CLEAN_WEAPON_STUDY / "human_reviews"
                previous = (
                    sorted(
                        review_dir.glob("hud_weapon_decisions.r[0-9][0-9][0-9][0-9].json")
                    )
                    if review_dir.is_dir()
                    else []
                )
                version = len(previous) + 1
                record = {
                    "schema_version": 1,
                    "review_version": version,
                    "annotation_kind": "human_guided_hud_weapon_reference_confirmation",
                    "reviewer": payload.get("reviewer") or "unspecified",
                    "source_recording_sha256": manifest["source_recording"]["sha256"],
                    "source_frame_sha256": manifest["source_frame"][
                        "derived_frame_sha256"
                    ],
                    "source_frame_index": manifest["source_frame"]["frame_index"],
                    "source_pts": manifest["source_frame"]["source_pts"],
                    "source_time_base": manifest["source_frame"]["source_time_base"],
                    "step2_map_matching_authorized": False,
                    "decisions": normalized,
                }
                destination = _append_revision(
                    review_dir, f"hud_weapon_decisions.r{version:04d}.json", record
                )
                self._json({"saved": True, "path": destination.name, "version": version})
            except (KeyError, ValueError, OSError, json.JSONDecodeError) as error:
                self._json({"error": str(error)}, 400)

        def _save_clean_weapon_reference_decisions(self) -> None:
            """Append artwork approval separately from weapon-name confirmation."""
            try:
                payload = self._read_payload()
                catalog_path = CLEAN_WEAPON_STUDY / "reference_catalog.json"
                catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
                decisions = payload.get("decisions")
                slot_ids = {asset["slot_id"] for asset in catalog["assets"]}
                if not isinstance(decisions, dict) or set(decisions) != slot_ids:
                    raise ValueError(
                        "one visual artwork decision is required for each of eight slots"
                    )
                allowed = {"approve", "correct", "unsure"}
                normalized: dict[str, dict[str, str]] = {}
                for slot_id, value in decisions.items():
                    if (
                        not isinstance(value, dict)
                        or value.get("decision") not in allowed
                    ):
                        raise ValueError(f"invalid artwork decision for {slot_id}")
                    normalized[slot_id] = {
                        "decision": value["decision"],
                        "correction": str(value.get("correction", "")).strip(),
                        "note": str(value.get("note", "")).strip(),
                    }
                review_dir = CLEAN_WEAPON_STUDY / "reference_reviews"
                previous = (
                    sorted(
                        review_dir.glob("clean_weapon_assets.r[0-9][0-9][0-9][0-9].json")
                    )
                    if review_dir.is_dir()
                    else []
                )
                version = len(previous) + 1
                record = {
                    "schema_version": 1,
                    "review_version": version,
                    "reviewer": payload.get("reviewer") or "unspecified",
                    "annotation_kind": "human_visual_clean_weapon_asset_approval",
                    "catalog_sha256": file_sha256(catalog_path),
                    "source_recording_sha256": json.loads(
                        (CLEAN_WEAPON_STUDY / "step1_manifest.json").read_text(
                            encoding="utf-8"
                        )
                    )["source_recording"]["sha256"],
                    "decisions": normalized,
                    "map_matching_authorized": False,
                }
                destination = _append_revision(
                    review_dir,
                    f"clean_weapon_assets.r{version:04d}.json",
                    record,
                )
                self._json(
                    {
                        "saved": True,
                        "path": destination.name,
                        "version": version,
                        "map_matching_ready": all(
                            value["decision"] == "approve"
                            for value in normalized.values()
                        ),
                    }
                )
            except (KeyError, ValueError, OSError, json.JSONDecodeError) as error:
                self._json({"error": str(error)}, 400)

        def _read_payload(self) -> dict:
            """Read one JSON object from a bounded local review request."""
            payload = json.loads(
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
            )
            if not isinstance(payload, dict):
                raise ValueError("request body must be a JSON object")
            return payload

        def _save_annotation(self) -> None:
            """Append one validated human annotation revision."""
            try:
                payload = json.loads(
                    self.rfile.read(int(self.headers.get("Content-Length", "0")))
                )
                frame_id = payload["frame_id"]
                if (
                    not re.fullmatch(r"m08_f\d{5}", frame_id)
                    or frame_id not in development_frame_ids
                ):
                    raise ValueError("invalid frame id")
                outputs = json.loads(
                    (study_dir / "raw_detector_outputs.json").read_text()
                )
                manifest = json.loads((study_dir / "manifest.json").read_text())
                frame = next(item for item in outputs if item["frame_id"] == frame_id)
                valid_teams = {"orange", "purple", "unknown"}
                annotations = payload.get("annotations", [])
                ids = [item.get("id") for item in annotations]
                if len(ids) != len(set(ids)):
                    raise ValueError("annotation IDs must be unique")
                if not isinstance(payload.get("frame_complete"), bool):
                    raise ValueError("frame_complete must be explicitly true or false")
                for item in annotations:
                    xy = item.get("image_xy")
                    if (
                        not re.fullmatch(r"human-\d+", str(item.get("id", "")))
                        or item.get("team") not in valid_teams
                        or not isinstance(xy, list)
                        or len(xy) != 2
                        or not isinstance(item.get("identity_uncertain"), bool)
                        or any(not isinstance(value, (int, float)) for value in xy)
                        or any(value < 0 or value > 1 for value in xy)
                    ):
                        raise ValueError("invalid annotation point or team")
                    item["map_xy"] = image_to_map_point(manifest, xy)
                annotations_dir.mkdir(parents=True, exist_ok=True)
                previous = sorted(
                    annotations_dir.glob(
                        f"{frame_id}.annotation.r[0-9][0-9][0-9][0-9].json"
                    )
                )
                payload["schema_version"] = 1
                payload["annotation_version"] = len(previous) + 1
                payload["source_recording_sha256"] = manifest["source_recording"][
                    "sha256"
                ]
                payload["source_frame_sha256"] = frame["image_sha256"]
                payload["source_frame_index"] = frame["frame_index"]
                payload["source_pts"] = frame["source_pts"]
                payload["source_time_base"] = frame["source_time_base"]
                payload["registration_status"] = manifest["stage"]["registration_status"]
                destination = annotations_dir / (
                    f"{frame_id}.annotation.r{len(previous) + 1:04d}.json"
                )
                with NamedTemporaryFile(
                    "w", encoding="utf-8", dir=annotations_dir, delete=False
                ) as stream:
                    stream.write(json.dumps(payload, indent=2) + "\n")
                    temporary = Path(stream.name)
                temporary.replace(destination)
                self._json(
                    {
                        "saved": True,
                        "revision": len(previous) + 1,
                        "frame_complete": payload.get("frame_complete", False),
                    }
                )
            except (KeyError, ValueError, StopIteration, json.JSONDecodeError) as error:
                self._json({"error": str(error)}, 400)

        def log_message(self, format: str, *args) -> None:
            """Keep routine local review requests quiet."""

    return Handler


def main() -> None:
    """Serve one isolated study on localhost."""
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--study-dir", type=Path, default=ROOT / "analysis/battlefront_player_markers_b1"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8776)
    args = parser.parse_args()
    server = ThreadingHTTPServer(
        (args.host, args.port), make_handler(args.study_dir.resolve())
    )
    print(f"Player-marker review: http://{args.host}:{args.port}/", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
