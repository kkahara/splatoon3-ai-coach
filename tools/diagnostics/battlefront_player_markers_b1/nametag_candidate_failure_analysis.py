#!/usr/bin/env python3
"""Stage 3A/3B: name-tag candidate-generation failure analysis (diagnostic only).

Reproduces Stage-2 Strategy A, then attributes every GT instance to the earliest
pipeline loss stage. Does not modify frozen D1, Stage 1/2 artifacts, GT, or
holdout. Stage 3C (permissive sweeps) is intentionally not run here.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import subprocess
import time
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from loguru import logger

from tools.diagnostics.battlefront_player_markers_b1.craft_d1_mapcrop import (
    craft_regions_map_cropped,
    map_crop_bounds,
)
from tools.diagnostics.battlefront_player_markers_b1.craft_geometric_detector import (
    NAMEPLATE_TIP_OFFSET_PX,
    STUDY_DEFAULT,
    PlayerObservation,
    _aggregate,
    _development_sources,
    _filter_map_nameplates,
    _observations_as_candidates,
    _network_image,
    _regions_from_support,
    _score_maps,
    craft_regions,
    nameplate_position_estimate,
)
from tools.diagnostics.battlefront_player_markers_b1.review_server import (
    LOCALIZATION_TOLERANCE_PX,
    compare_annotations,
    file_sha256,
)
from tools.diagnostics.battlefront_player_markers_b1.structure_detector import (
    _inside_registered_polygon,
    _load_stage_polygon,
    _registration_transform,
)

ROOT = Path(__file__).resolve().parents[3]
STAGE2_DIR = (
    ROOT
    / "analysis"
    / "battlefront_player_markers_b1"
    / "nametag_spatial_validation_v1"
)
OUT_DEFAULT = (
    ROOT
    / "analysis"
    / "battlefront_player_markers_b1"
    / "nametag_candidate_failure_analysis_v1"
)

# Stage-2 Strategy A generator config (must reproduce 38/75/62).
GEN_CFG = {
    "path": "craft_regions_map_cropped",
    "mask_outside_quad": False,
    "text_threshold": 0.4,
    "low_text_threshold": 0.25,
    "link_threshold": 0.25,
    "max_side": 1280,
}
EXPECTED_A = {
    "TP": 38,
    "FP": 75,
    "FN": 62,
    "precision": 0.336283185840708,
    "recall": 0.38,
}

# Diagnostic association radius (not the official matching tolerance).
ASSOC_TIP_PX = 80.0
ASSOC_NAME_IOU = 0.05


@dataclass
class GtInstance:
    """One clear GT player tip on a development frame."""

    frame_id: str
    video_time_seconds: float
    human_id: str
    tip_xy: tuple[float, float]
    team: str
    image_path: str
    image_sha256: str


def git_meta(repo: Path) -> dict[str, str]:
    """Return branch/commit for reproducibility metadata."""

    def run(args: list[str]) -> str:
        return subprocess.check_output(args, cwd=repo, text=True).strip()

    return {
        "branch": run(["git", "rev-parse", "--abbrev-ref", "HEAD"]),
        "commit": run(["git", "rev-parse", "HEAD"]),
    }


def clear_gt_instances(study_dir: Path) -> list[GtInstance]:
    """Enumerate all clear (non-uncertain) development GT tips."""
    rows: list[GtInstance] = []
    for source in _development_sources(study_dir):
        for ann in source["annotation"]["annotations"]:
            if ann.get("identity_uncertain", False):
                continue
            tip = (
                float(ann["image_xy"][0]) * 1920.0,
                float(ann["image_xy"][1]) * 1080.0,
            )
            rows.append(
                GtInstance(
                    frame_id=source["frame_id"],
                    video_time_seconds=float(source["video_time_seconds"]),
                    human_id=str(ann["id"]),
                    tip_xy=tip,
                    team=str(ann.get("team", "unknown")),
                    image_path=str(source["image_path"]),
                    image_sha256=str(source["image_sha256"]),
                )
            )
    return rows


def expected_name_roi(tip: tuple[float, float]) -> tuple[int, int, int, int]:
    """Approximate name-tag ROI above a GT tip (diagnostic prior from Stage 1).

    Stage 1: tip ≈ name_bottom + ~22–32 px; name height ≈ 20–25; width varies.
    This is only for association / visualization, not official matching.
    """
    tx, ty = tip
    # Name bottom near tip - offset; use generous box for association.
    y2 = int(round(ty - NAMEPLATE_TIP_OFFSET_PX + 8))
    y1 = int(round(y2 - 40))
    x1 = int(round(tx - 120))
    x2 = int(round(tx + 120))
    return x1, y1, x2, y2


def bbox_iou(a: list[float], b: list[float]) -> float:
    """Axis-aligned IoU for two xyxy boxes."""
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    den = area_a + area_b - inter
    return float(inter / den) if den else 0.0


def tip_distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Euclidean distance between tips."""
    return float(math.hypot(a[0] - b[0], a[1] - b[1]))


def craft_regions_instrumented(
    image: np.ndarray,
    network: cv2.dnn.Net,
    *,
    text_threshold: float,
    low_text_threshold: float,
    link_threshold: float,
    max_side: int,
) -> tuple[list[dict], list[dict]]:
    """Run CRAFT and also return components rejected by _regions_from_support rules.

    Duplicates filter logic for diagnostics only; does not change production code.
    """
    padded, (resized_width, resized_height) = _network_image(image, max_side=max_side)
    blob = cv2.dnn.blobFromImage(
        padded,
        scalefactor=1 / 255,
        size=(padded.shape[1], padded.shape[0]),
        mean=(0.485 * 255, 0.456 * 255, 0.406 * 255),
        swapRB=True,
    )
    network.setInput(blob)
    text_map, link_map = _score_maps(network, padded.shape[1], padded.shape[0])
    text_map[resized_height:, :] = 0
    text_map[:, resized_width:] = 0
    link_map[resized_height:, :] = 0
    link_map[:, resized_width:] = 0
    support = ((text_map >= low_text_threshold) | (link_map >= link_threshold)).astype(
        np.uint8
    )
    accepted = _regions_from_support(
        support, text_map, image, resized_width, resized_height, text_threshold
    )
    # Enumerate rejected connected components with reasons.
    count, labels, stats, _ = cv2.connectedComponentsWithStats(support, 8)
    scale_x = image.shape[1] / resized_width
    scale_y = image.shape[0] / resized_height
    rejected: list[dict] = []
    for label in range(1, count):
        x, y, width, height, area = (int(value) for value in stats[label])
        component = labels[y : y + height, x : x + width] == label
        values = text_map[y : y + height, x : x + width][component]
        box = [
            max(0, int(round(x * scale_x))),
            max(0, int(round(y * scale_y))),
            min(image.shape[1], int(round((x + width) * scale_x))),
            min(image.shape[0], int(round((y + height) * scale_y))),
        ]
        reasons = []
        if area < 3:
            reasons.append("area_lt_3")
        if not np.any(values >= text_threshold):
            reasons.append("no_pixel_ge_text_threshold")
        if height > 80:
            reasons.append("height_gt_80")
        if width > 320:
            reasons.append("width_gt_320")
        if reasons:
            rejected.append(
                {
                    "bbox_px": box,
                    "confidence": float(values.max()) if values.size else 0.0,
                    "pixel_area_at_network_scale": int(area),
                    "reject_reasons": reasons,
                }
            )
    return accepted, rejected


def mapcrop_instrumented(
    image: np.ndarray,
    network: cv2.dnn.Net,
    manifest: dict,
) -> dict[str, Any]:
    """Produce raw/accepted/filtered CRAFT regions for one frame."""
    height, width = image.shape[:2]
    x1, y1, x2, y2 = map_crop_bounds(manifest, width, height, pad_px=24)
    crop = image[y1:y2, x1:x2]
    accepted_crop, rejected_crop = craft_regions_instrumented(
        crop,
        network,
        text_threshold=GEN_CFG["text_threshold"],
        low_text_threshold=GEN_CFG["low_text_threshold"],
        link_threshold=GEN_CFG["link_threshold"],
        max_side=GEN_CFG["max_side"],
    )

    def shift(regions: list[dict]) -> list[dict]:
        out = []
        for region in regions:
            box = region["bbox_px"]
            item = {
                **region,
                "bbox_px": [box[0] + x1, box[1] + y1, box[2] + x1, box[3] + y1],
            }
            tip = nameplate_position_estimate(item["bbox_px"])
            item["estimated_tip_xy"] = [tip[0], tip[1]]
            out.append(item)
        return out

    raw = shift(accepted_crop)
    rejected = shift(rejected_crop)
    polygon = _load_stage_polygon(manifest)
    kept = _filter_map_nameplates(raw, manifest, polygon)
    kept_ids = {tuple(r["bbox_px"]) for r in kept}
    map_filtered_out = []
    transform = _registration_transform(manifest)
    for region in raw:
        if tuple(region["bbox_px"]) in kept_ids:
            continue
        tip = region["estimated_tip_xy"]
        # Filter uses bottom-center of box, not tip.
        x1b, y1b, x2b, y2b = region["bbox_px"]
        bottom_center = [(x1b + x2b) / 2.0, float(y2b)]
        inside = bool(_inside_registered_polygon(bottom_center, transform, polygon))
        map_filtered_out.append(
            {
                **region,
                "filter_reason": "map_polygon_bottom_center_outside"
                if not inside
                else "map_filter_unknown",
            }
        )
    return {
        "crop_bounds": [x1, y1, x2, y2],
        "raw_craft_regions": raw,
        "craft_component_rejects": rejected,
        "map_filtered_out": map_filtered_out,
        "candidates": kept,
    }


def greedy_match_candidates(
    candidates: list[dict],
    gt_tips: list[tuple[float, float, str]],
    tol: float = LOCALIZATION_TOLERANCE_PX,
) -> tuple[dict[str, str], dict[str, str], list[tuple[float, str, str]]]:
    """Greedy 1:1 match candidate tips to GT tips. Returns cand→gt, gt→cand, pairs."""
    pairs: list[tuple[float, int, int]] = []
    for ci, cand in enumerate(candidates):
        cx, cy = cand["estimated_tip_xy"]
        for gi, (gx, gy, _gid) in enumerate(gt_tips):
            dist = math.hypot(cx - gx, cy - gy)
            if dist <= tol:
                pairs.append((dist, ci, gi))
    pairs.sort()
    used_c: set[int] = set()
    used_g: set[int] = set()
    cand_to_gt: dict[str, str] = {}
    gt_to_cand: dict[str, str] = {}
    matched_pairs: list[tuple[float, str, str]] = []
    for dist, ci, gi in pairs:
        if ci in used_c or gi in used_g:
            continue
        used_c.add(ci)
        used_g.add(gi)
        cid = candidates[ci]["candidate_id"]
        gid = gt_tips[gi][2]
        cand_to_gt[cid] = gid
        gt_to_cand[gid] = cid
        matched_pairs.append((dist, cid, gid))
    return cand_to_gt, gt_to_cand, matched_pairs


def associate_region_to_gt(
    tip: tuple[float, float],
    regions: list[dict],
) -> dict[str, Any] | None:
    """Find closest region to GT by estimated-tip distance and name-ROI overlap."""
    if not regions:
        return None
    name_roi = list(expected_name_roi(tip))
    best = None
    for region in regions:
        etip = tuple(region["estimated_tip_xy"])
        dist = tip_distance(tip, etip)
        iou = bbox_iou(region["bbox_px"], name_roi)
        score = dist - 40.0 * iou  # prefer overlap
        if best is None or score < best[0]:
            best = (score, dist, iou, region)
    assert best is not None
    _score, dist, iou, region = best
    relevant = dist <= ASSOC_TIP_PX or iou >= ASSOC_NAME_IOU
    return {
        "relevant": relevant,
        "tip_distance_px": dist,
        "name_roi_iou": iou,
        "region": region,
    }


def local_contrast(image: np.ndarray, tip: tuple[float, float]) -> dict[str, Any]:
    """Cheap readability proxies around the expected name ROI."""
    x1, y1, x2, y2 = expected_name_roi(tip)
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(image.shape[1], x2), min(image.shape[0], y2)
    if x2 - x1 < 4 or y2 - y1 < 4:
        return {
            "name_visibility": "needs_review",
            "name_readability": "needs_review",
            "contrast": None,
            "edge_density": None,
            "roi": [x1, y1, x2, y2],
        }
    roi = image[y1:y2, x1:x2]
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    contrast = float(gray.std())
    edges = cv2.Canny(gray, 50, 120)
    edge_density = float(edges.mean()) / 255.0
    # Heuristic bands only — never claim readable/unreadable with certainty.
    if contrast < 12 and edge_density < 0.02:
        visibility = "low_auto"
        readability = "needs_review"
    elif contrast > 25 and edge_density > 0.04:
        visibility = "present_auto"
        readability = "needs_review"
    else:
        visibility = "needs_review"
        readability = "needs_review"
    return {
        "name_visibility": visibility,
        "name_readability": readability,
        "contrast": contrast,
        "edge_density": edge_density,
        "roi": [x1, y1, x2, y2],
        "name_w_proxy": x2 - x1,
        "name_h_proxy": y2 - y1,
    }


def classify_failure(
    *,
    matched: bool,
    tip: tuple[float, float],
    crop_bounds: list[int],
    assoc_raw: dict[str, Any] | None,
    assoc_rejected: dict[str, Any] | None,
    assoc_filtered: dict[str, Any] | None,
    assoc_candidate: dict[str, Any] | None,
    gt_to_cand: dict[str, str],
    human_id: str,
    cand_to_gt: dict[str, str],
    nearest_candidate_dist: float | None,
) -> dict[str, Any]:
    """Assign primary failure category from earliest pipeline loss evidence."""
    if matched:
        return {
            "primary_category": "matched",
            "secondary": [],
            "earliest_loss_stage": None,
            "classification_confidence": "high",
            "classification_basis": "observed_greedy_24px_match",
        }

    cx1, cy1, cx2, cy2 = crop_bounds
    tx, ty = tip
    secondary: list[str] = []
    if not (cx1 <= tx <= cx2 and cy1 <= ty <= cy2):
        return {
            "primary_category": "roi_or_preprocessing_error",
            "secondary": secondary,
            "earliest_loss_stage": "A_image_input_crop",
            "classification_confidence": "high",
            "classification_basis": "gt_tip_outside_map_crop_bounds",
        }

    # Candidate generated but unmatched under 24px.
    if assoc_candidate and assoc_candidate["relevant"]:
        dist = assoc_candidate["tip_distance_px"]
        if dist > LOCALIZATION_TOLERANCE_PX:
            # Check if that candidate matched someone else.
            cid = assoc_candidate["region"].get("candidate_id")
            if cid and cid in cand_to_gt and cand_to_gt[cid] != human_id:
                return {
                    "primary_category": "candidate_matching_ambiguity",
                    "secondary": ["candidate_localization_error"],
                    "earliest_loss_stage": "E_evaluation_matching",
                    "classification_confidence": "medium",
                    "classification_basis": "nearby_candidate_assigned_to_other_gt",
                }
            return {
                "primary_category": "candidate_localization_error",
                "secondary": secondary,
                "earliest_loss_stage": "E_evaluation_matching",
                "classification_confidence": "high",
                "classification_basis": f"nearest_candidate_tip_dist={dist:.1f}>24",
            }

    if nearest_candidate_dist is not None and nearest_candidate_dist <= LOCALIZATION_TOLERANCE_PX:
        # Should have been matched unless greedily taken — ambiguity.
        return {
            "primary_category": "candidate_matching_ambiguity",
            "secondary": secondary,
            "earliest_loss_stage": "E_evaluation_matching",
            "classification_confidence": "medium",
            "classification_basis": "candidate_within_24px_but_unmatched_after_greedy",
        }

    # Map-filtered relevant region.
    if assoc_filtered and assoc_filtered["relevant"]:
        return {
            "primary_category": "text_region_filtered",
            "secondary": secondary,
            "earliest_loss_stage": "C_text_region_processing_map_polygon",
            "classification_confidence": "high",
            "classification_basis": assoc_filtered["region"].get(
                "filter_reason", "map_filtered"
            ),
        }

    # Rejected by CRAFT support component rules.
    if assoc_rejected and assoc_rejected["relevant"]:
        return {
            "primary_category": "text_region_filtered",
            "secondary": secondary,
            "earliest_loss_stage": "C_text_region_processing_craft_size_or_threshold",
            "classification_confidence": "medium",
            "classification_basis": ",".join(
                assoc_rejected["region"].get("reject_reasons", [])
            ),
        }

    # No relevant raw CRAFT region.
    if not assoc_raw or not assoc_raw["relevant"]:
        return {
            "primary_category": "no_text_region",
            "secondary": ["needs_review"],
            "earliest_loss_stage": "B_craft_text_region_detection",
            "classification_confidence": "low",
            "classification_basis": (
                "no_raw_craft_region_within_assoc_tol;"
                "visual_readability_needs_review"
            ),
        }

    # Raw relevant region exists but not in candidates and not explained above.
    return {
        "primary_category": "candidate_classification_failure",
        "secondary": ["needs_review"],
        "earliest_loss_stage": "D_name_tag_candidate_generation",
        "classification_confidence": "low",
        "classification_basis": "raw_region_present_but_not_in_candidate_set",
    }


def reproduce_strategy_a(
    study_dir: Path,
    model_path: Path,
    manifest: dict,
    polygon: np.ndarray,
    network: cv2.dnn.Net,
) -> dict[str, Any]:
    """Reproduce Stage-2 Strategy A metrics exactly."""
    sources = _development_sources(study_dir)
    comparisons = []
    frame_payloads = {}
    total_candidates = 0
    for source in sources:
        image = cv2.imread(str(study_dir / source["image_path"]))
        regions, crop_bounds = craft_regions_map_cropped(
            image,
            network,
            manifest,
            mask_outside_quad=False,
            text_threshold=GEN_CFG["text_threshold"],
            low_text_threshold=GEN_CFG["low_text_threshold"],
            link_threshold=GEN_CFG["link_threshold"],
            max_side=GEN_CFG["max_side"],
        )
        regions = _filter_map_nameplates(regions, manifest, polygon)
        observations = []
        candidates = []
        for index, region in enumerate(regions):
            bbox = [float(v) for v in region["bbox_px"]]
            tip = nameplate_position_estimate(bbox)
            cand = {
                "candidate_id": f"{source['frame_id']}::c{index:03d}",
                "bbox_px": bbox,
                "confidence": float(region["confidence"]),
                "estimated_tip_xy": [tip[0], tip[1]],
                "pixel_area_at_network_scale": region.get("pixel_area_at_network_scale"),
            }
            candidates.append(cand)
            observations.append(
                PlayerObservation(
                    position=tip,
                    confidence=float(region["confidence"]),
                    evidence=["nameplate"],
                    frame_timestamp=float(source["video_time_seconds"]),
                    frame_id=source["frame_id"],
                    nameplate_bbox=bbox,
                )
            )
        comparison = compare_annotations(
            _observations_as_candidates(observations),
            source["annotation"],
        )
        comparisons.append(comparison)
        total_candidates += len(candidates)
        frame_payloads[source["frame_id"]] = {
            "source": source,
            "crop_bounds": list(crop_bounds),
            "candidates": candidates,
            "comparison": comparison,
            "image": image,
        }
    aggregate = _aggregate(comparisons)
    return {
        "aggregate": aggregate,
        "frames": frame_payloads,
        "candidate_count_total": total_candidates,
        "frame_count": len(sources),
    }


def assert_baseline(aggregate: dict[str, Any]) -> None:
    """Stop if Strategy A metrics differ from Stage 2."""
    tp = aggregate["matched"]
    fp = aggregate["false_positives"]
    fn = aggregate["missed"]
    precision = aggregate["precision"]
    recall = aggregate["recall"]
    ok = (
        tp == EXPECTED_A["TP"]
        and fp == EXPECTED_A["FP"]
        and fn == EXPECTED_A["FN"]
        and abs((precision or -1) - EXPECTED_A["precision"]) < 1e-9
        and abs((recall or -1) - EXPECTED_A["recall"]) < 1e-9
    )
    if not ok:
        raise SystemExit(
            "Strategy A baseline mismatch; stopping before failure analysis. "
            f"got TP={tp} FP={fp} FN={fn} P={precision} R={recall}; "
            f"expected {EXPECTED_A}"
        )


def draw_failure_crop(
    image: np.ndarray,
    record: dict[str, Any],
    frame_regions: dict[str, Any],
    candidates: list[dict],
    cand_to_gt: dict[str, str],
) -> np.ndarray:
    """Annotated crop around one GT tip for human review."""
    tip = record["gt_tip_xy"]
    pad = 160
    x1 = max(0, int(tip[0] - pad))
    y1 = max(0, int(tip[1] - pad))
    x2 = min(image.shape[1], int(tip[0] + pad))
    y2 = min(image.shape[0], int(tip[1] + pad))
    crop = image[y1:y2, x1:x2].copy()

    def draw_box(box: list[float], color: tuple[int, int, int], label: str, thickness: int = 2) -> None:
        cv2.rectangle(
            crop,
            (int(box[0] - x1), int(box[1] - y1)),
            (int(box[2] - x1), int(box[3] - y1)),
            color,
            thickness,
        )
        cv2.putText(
            crop,
            label,
            (int(box[0] - x1), max(12, int(box[1] - y1 - 4))),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.4,
            color,
            1,
            cv2.LINE_AA,
        )

    # Tolerance circle around GT tip.
    cv2.circle(
        crop,
        (int(tip[0] - x1), int(tip[1] - y1)),
        int(LOCALIZATION_TOLERANCE_PX),
        (0, 255, 0),
        1,
    )
    cv2.circle(crop, (int(tip[0] - x1), int(tip[1] - y1)), 3, (0, 255, 0), -1)
    cv2.putText(
        crop,
        "GT",
        (int(tip[0] - x1) + 6, int(tip[1] - y1) - 6),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.45,
        (0, 255, 0),
        1,
        cv2.LINE_AA,
    )
    name_roi = expected_name_roi(tuple(tip))
    draw_box(list(name_roi), (180, 180, 180), "name_roi_prior", 1)

    for region in frame_regions.get("raw_craft_regions", []):
        draw_box(region["bbox_px"], (255, 128, 0), "CRAFT", 1)
    for region in frame_regions.get("map_filtered_out", []):
        draw_box(region["bbox_px"], (0, 128, 255), "filtered", 1)
    for cand in candidates:
        cid = cand["candidate_id"]
        color = (0, 255, 255)
        label = "cand"
        if cid in cand_to_gt:
            if cand_to_gt[cid] == record["human_id"]:
                color = (0, 255, 0)
                label = "cand_match_self"
            else:
                color = (0, 0, 255)
                label = f"cand_other:{cand_to_gt[cid]}"
        draw_box(cand["bbox_px"], color, label, 2)
        et = cand["estimated_tip_xy"]
        cv2.circle(crop, (int(et[0] - x1), int(et[1] - y1)), 3, color, -1)

    header = f"{record['frame_id']} {record['human_id']} {record['primary_category']}"
    cv2.putText(crop, header, (8, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 2)
    # Upscale for readability.
    scale = 2
    return cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)


def write_contact_sheets(
    crops: list[tuple[str, str, np.ndarray]],
    out_dir: Path,
) -> None:
    """Write contact sheets grouped by category and by frame."""
    by_cat: dict[str, list[np.ndarray]] = defaultdict(list)
    by_frame: dict[str, list[np.ndarray]] = defaultdict(list)
    for frame_id, category, crop in crops:
        by_cat[category].append(crop)
        by_frame[frame_id].append(crop)

    def sheet(tiles: list[np.ndarray], path: Path, cols: int = 3) -> None:
        if not tiles:
            return
        # Normalize heights.
        h = min(t.shape[0] for t in tiles)
        norm = []
        for tile in tiles:
            scale = h / tile.shape[0]
            norm.append(cv2.resize(tile, None, fx=scale, fy=scale))
        max_w = max(t.shape[1] for t in norm)
        padded = []
        for tile in norm:
            if tile.shape[1] < max_w:
                tile = np.hstack(
                    [tile, np.zeros((tile.shape[0], max_w - tile.shape[1], 3), np.uint8)]
                )
            padded.append(tile)
        rows = []
        for i in range(0, len(padded), cols):
            chunk = padded[i : i + cols]
            while len(chunk) < cols:
                chunk.append(np.zeros_like(chunk[0]))
            rows.append(np.hstack(chunk))
        path.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(path), np.vstack(rows), [int(cv2.IMWRITE_JPEG_QUALITY), 90])

    for category, tiles in by_cat.items():
        sheet(tiles, out_dir / "contact_by_category" / f"{category}.jpg")
    for frame_id, tiles in by_frame.items():
        sheet(tiles, out_dir / "contact_by_frame" / f"{frame_id}.jpg")
    # All misses overview (first 62 in stable order already).
    sheet([c for _f, _c, c in crops], out_dir / "contact_all_misses.jpg", cols=4)


def run_failure_analysis(
    *,
    study_dir: Path,
    model_path: Path,
    out_dir: Path,
) -> dict[str, Any]:
    """Stage 3A/3B main entry."""
    results_path = out_dir / "results.json"
    if results_path.exists():
        raise SystemExit(f"refusing to overwrite existing results: {results_path}")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "crops").mkdir(exist_ok=True)
    (out_dir / "review").mkdir(exist_ok=True)

    meta = git_meta(ROOT)
    manifest = json.loads((study_dir / "manifest.json").read_text(encoding="utf-8"))
    polygon = _load_stage_polygon(manifest)
    network = cv2.dnn.readNetFromONNX(str(model_path))
    started = time.perf_counter()

    logger.info("Reproducing Strategy A…")
    baseline = reproduce_strategy_a(study_dir, model_path, manifest, polygon, network)
    assert_baseline(baseline["aggregate"])
    logger.info(
        "Baseline OK TP={} FP={} FN={} P={:.3f} R={:.3f}",
        baseline["aggregate"]["matched"],
        baseline["aggregate"]["false_positives"],
        baseline["aggregate"]["missed"],
        baseline["aggregate"]["precision"],
        baseline["aggregate"]["recall"],
    )

    gt_all = clear_gt_instances(study_dir)
    records: list[dict[str, Any]] = []
    miss_crops: list[tuple[str, str, np.ndarray]] = []
    review_rows: list[dict[str, Any]] = []

    # Per-frame instrumented CRAFT once.
    frame_diag: dict[str, Any] = {}
    for frame_id, payload in baseline["frames"].items():
        image = payload["image"]
        diag = mapcrop_instrumented(image, network, manifest)
        # Attach candidate ids consistent with baseline reproduction order.
        # Re-run filter path already equals baseline candidates; align by bbox.
        baseline_cands = payload["candidates"]
        for cand in baseline_cands:
            # ensure estimated tip present
            pass
        # Build gt tip list for matching
        gt_tips = [
            (g.tip_xy[0], g.tip_xy[1], g.human_id)
            for g in gt_all
            if g.frame_id == frame_id
        ]
        cand_to_gt, gt_to_cand, matched_pairs = greedy_match_candidates(
            baseline_cands, gt_tips
        )
        frame_diag[frame_id] = {
            **{k: v for k, v in diag.items() if k != "candidates"},
            "candidates": baseline_cands,
            "cand_to_gt": cand_to_gt,
            "gt_to_cand": gt_to_cand,
            "matched_pairs": matched_pairs,
            "crop_bounds": payload["crop_bounds"],
            "raw_craft_count": len(diag["raw_craft_regions"]),
            "map_filtered_count": len(diag["map_filtered_out"]),
            "component_reject_count": len(diag["craft_component_rejects"]),
            "candidate_count": len(baseline_cands),
        }
        # Persist intermediate JSON without images.
        serializable = {
            "crop_bounds": payload["crop_bounds"],
            "raw_craft_regions": diag["raw_craft_regions"],
            "craft_component_rejects": diag["craft_component_rejects"],
            "map_filtered_out": diag["map_filtered_out"],
            "candidates": baseline_cands,
            "cand_to_gt": cand_to_gt,
            "gt_to_cand": gt_to_cand,
        }
        (out_dir / "diagnostics").mkdir(exist_ok=True)
        (out_dir / "diagnostics" / f"{frame_id}_regions.json").write_text(
            json.dumps(serializable, indent=2) + "\n"
        )

    for gt in gt_all:
        frame = frame_diag[gt.frame_id]
        image = baseline["frames"][gt.frame_id]["image"]
        matched = gt.human_id in frame["gt_to_cand"]
        assoc_raw = associate_region_to_gt(gt.tip_xy, frame["raw_craft_regions"])
        assoc_rejected = associate_region_to_gt(
            gt.tip_xy, frame.get("craft_component_rejects", [])
        )
        assoc_filtered = associate_region_to_gt(gt.tip_xy, frame["map_filtered_out"])
        # Candidates as regions for association.
        cand_regions = [
            {
                **c,
                "bbox_px": c["bbox_px"],
                "estimated_tip_xy": c["estimated_tip_xy"],
            }
            for c in frame["candidates"]
        ]
        assoc_cand = associate_region_to_gt(gt.tip_xy, cand_regions)
        nearest_dist = None
        nearest_cand = None
        for cand in frame["candidates"]:
            dist = tip_distance(gt.tip_xy, tuple(cand["estimated_tip_xy"]))
            if nearest_dist is None or dist < nearest_dist:
                nearest_dist = dist
                nearest_cand = cand
        contrast = local_contrast(image, gt.tip_xy)
        clf = classify_failure(
            matched=matched,
            tip=gt.tip_xy,
            crop_bounds=frame["crop_bounds"],
            assoc_raw=assoc_raw,
            assoc_rejected=assoc_rejected,
            assoc_filtered=assoc_filtered,
            assoc_candidate=assoc_cand,
            gt_to_cand=frame["gt_to_cand"],
            human_id=gt.human_id,
            cand_to_gt=frame["cand_to_gt"],
            nearest_candidate_dist=nearest_dist,
        )
        # Force needs_review when auto says no_text_region — visual unreadability unknown.
        primary = clf["primary_category"]
        if primary == "matched":
            pass
        elif primary == "no_text_region":
            # Keep primary but mark review required for visibility.
            clf["secondary"] = sorted(set(clf.get("secondary", []) + ["needs_review"]))
            clf["classification_confidence"] = "low"

        record = {
            "frame_id": gt.frame_id,
            "video_time_seconds": gt.video_time_seconds,
            "human_id": gt.human_id,
            "gt_tip_xy": [gt.tip_xy[0], gt.tip_xy[1]],
            "team": gt.team,
            "image_path": gt.image_path,
            "image_sha256": gt.image_sha256,
            "matched": matched,
            "matched_candidate_id": frame["gt_to_cand"].get(gt.human_id),
            "name_visibility": contrast["name_visibility"],
            "name_readability": contrast["name_readability"],
            "name_contrast": contrast["contrast"],
            "name_edge_density": contrast["edge_density"],
            "name_roi_prior": contrast["roi"],
            "map_region": {
                "crop_bounds": frame["crop_bounds"],
                "tip_inside_crop": (
                    frame["crop_bounds"][0] <= gt.tip_xy[0] <= frame["crop_bounds"][2]
                    and frame["crop_bounds"][1] <= gt.tip_xy[1] <= frame["crop_bounds"][3]
                ),
            },
            "overlap_or_occlusion": "needs_review",
            "closest_candidate_id": nearest_cand["candidate_id"] if nearest_cand else None,
            "closest_candidate_bbox": nearest_cand["bbox_px"] if nearest_cand else None,
            "closest_candidate_tip_xy": nearest_cand["estimated_tip_xy"]
            if nearest_cand
            else None,
            "closest_candidate_distance_px": nearest_dist,
            "within_official_match_tol": (
                nearest_dist is not None and nearest_dist <= LOCALIZATION_TOLERANCE_PX
            ),
            "assoc_raw_craft": _assoc_summary(assoc_raw),
            "assoc_component_reject": _assoc_summary(assoc_rejected),
            "assoc_map_filtered": _assoc_summary(assoc_filtered),
            "assoc_candidate": _assoc_summary(assoc_cand),
            "primary_category": primary,
            "secondary_attributes": clf.get("secondary", []),
            "earliest_loss_stage": clf.get("earliest_loss_stage"),
            "classification_confidence": clf.get("classification_confidence"),
            "classification_basis": clf.get("classification_basis"),
            "notes": "",
        }
        records.append(record)

        if not matched:
            crop = draw_failure_crop(
                image,
                record,
                frame,
                frame["candidates"],
                frame["cand_to_gt"],
            )
            crop_name = f"{gt.frame_id}__{gt.human_id}__{primary}.jpg"
            cv2.imwrite(
                str(out_dir / "crops" / crop_name),
                crop,
                [int(cv2.IMWRITE_JPEG_QUALITY), 92],
            )
            record["diagnostic_crop"] = f"crops/{crop_name}"
            miss_crops.append((gt.frame_id, primary, crop))
            review_rows.append(
                {
                    "frame_id": gt.frame_id,
                    "human_id": gt.human_id,
                    "auto_primary_category": primary,
                    "auto_confidence": clf.get("classification_confidence"),
                    "auto_basis": clf.get("classification_basis"),
                    "manual_primary_category": "",
                    "manual_visibility": "",
                    "manual_occlusion": "",
                    "manual_notes": "",
                    "diagnostic_crop": record["diagnostic_crop"],
                    "closest_candidate_distance_px": nearest_dist,
                }
            )

    write_contact_sheets(miss_crops, out_dir / "contact_sheets")
    # Review table
    with (out_dir / "review" / "miss_review_table.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(review_rows[0].keys()))
        writer.writeheader()
        writer.writerows(review_rows)
    (out_dir / "review" / "miss_review_table.json").write_text(
        json.dumps(review_rows, indent=2) + "\n"
    )

    # Exhaustive table
    (out_dir / "gt_failure_table.json").write_text(json.dumps(records, indent=2) + "\n")
    with (out_dir / "gt_failure_table.csv").open("w", newline="") as handle:
        flat_fields = [
            "frame_id",
            "human_id",
            "matched",
            "primary_category",
            "earliest_loss_stage",
            "classification_confidence",
            "closest_candidate_distance_px",
            "within_official_match_tol",
            "name_visibility",
            "name_readability",
            "classification_basis",
            "diagnostic_crop",
        ]
        writer = csv.DictWriter(handle, fieldnames=flat_fields, extrasaction="ignore")
        writer.writeheader()
        for row in records:
            writer.writerow(row)

    misses = [r for r in records if not r["matched"]]
    matched = [r for r in records if r["matched"]]
    cat_counts = Counter(r["primary_category"] for r in misses)
    stage_counts = Counter(r["earliest_loss_stage"] for r in misses)
    per_frame = defaultdict(lambda: {"gt": 0, "matched": 0, "missed": 0, "categories": Counter()})
    for r in records:
        per_frame[r["frame_id"]]["gt"] += 1
        if r["matched"]:
            per_frame[r["frame_id"]]["matched"] += 1
        else:
            per_frame[r["frame_id"]]["missed"] += 1
            per_frame[r["frame_id"]]["categories"][r["primary_category"]] += 1

    # Near-miss distance diagnostics for unmatched with a nearest candidate.
    near_miss_dists = [
        r["closest_candidate_distance_px"]
        for r in misses
        if r["closest_candidate_distance_px"] is not None
    ]
    near_miss_bins = {
        "le_24": sum(1 for d in near_miss_dists if d <= 24),
        "gt24_le_40": sum(1 for d in near_miss_dists if 24 < d <= 40),
        "gt40_le_80": sum(1 for d in near_miss_dists if 40 < d <= 80),
        "gt80": sum(1 for d in near_miss_dists if d > 80),
    }

    raw_region_total = sum(frame_diag[f]["raw_craft_count"] for f in frame_diag)
    cand_total = sum(frame_diag[f]["candidate_count"] for f in frame_diag)
    map_filtered_total = sum(frame_diag[f]["map_filtered_count"] for f in frame_diag)

    payload = {
        "schema": "nametag_candidate_failure_analysis_v1",
        "stage": "3A_3B",
        "diagnostic_only": True,
        "stage3c_run": False,
        "git": meta,
        "matching_tolerance_px": LOCALIZATION_TOLERANCE_PX,
        "association_tip_px_diagnostic": ASSOC_TIP_PX,
        "candidate_generator": GEN_CFG,
        "baseline_reproduction": {
            "expected": EXPECTED_A,
            "observed": {
                "TP": baseline["aggregate"]["matched"],
                "FP": baseline["aggregate"]["false_positives"],
                "FN": baseline["aggregate"]["missed"],
                "precision": baseline["aggregate"]["precision"],
                "recall": baseline["aggregate"]["recall"],
                "f1": _f1(
                    baseline["aggregate"]["precision"],
                    baseline["aggregate"]["recall"],
                ),
            },
            "frames": baseline["frame_count"],
            "candidate_count_total": baseline["candidate_count_total"],
            "reproduced": True,
        },
        "gt_total": len(records),
        "gt_matched": len(matched),
        "gt_unmatched": len(misses),
        "raw_craft_regions_total": raw_region_total,
        "map_filtered_regions_total": map_filtered_total,
        "candidates_total": cand_total,
        "failure_taxonomy": {
            cat: {
                "count": count,
                "pct_of_misses": count / len(misses) if misses else None,
                "pct_of_all_gt": count / len(records) if records else None,
            }
            for cat, count in sorted(cat_counts.items(), key=lambda kv: -kv[1])
        },
        "earliest_loss_stages": dict(stage_counts),
        "near_miss_distance_bins": near_miss_bins,
        "per_frame": {
            fid: {
                "gt": vals["gt"],
                "matched": vals["matched"],
                "missed": vals["missed"],
                "categories": dict(vals["categories"]),
                "raw_craft": frame_diag[fid]["raw_craft_count"],
                "candidates": frame_diag[fid]["candidate_count"],
            }
            for fid, vals in per_frame.items()
        },
        "elapsed_seconds": time.perf_counter() - started,
        "limitations": [
            "Name visibility/readability/occlusion are needs_review unless strong auto evidence.",
            "Expected name ROI is a Stage-1 prior, not GT name boxes.",
            "Official matching remains 24px tip matching; association uses 80px diagnostic radius.",
            "Stage 3C permissive sweeps were not run; stop for review after 3B.",
        ],
    }
    results_path.write_text(json.dumps(payload, indent=2) + "\n")
    write_report(payload, records, out_dir)
    root_report = ROOT / "PLAYER_DETECTION_NAMETAG_CANDIDATE_FAILURE_ANALYSIS_REPORT.md"
    root_report.write_text(
        f"# Nametag candidate failure analysis\n\n"
        f"Canonical report:\n\n"
        f"`{out_dir / 'STAGE3_FAILURE_ANALYSIS_REPORT.md'}`\n",
        encoding="utf-8",
    )
    return payload


def _assoc_summary(assoc: dict[str, Any] | None) -> dict[str, Any] | None:
    if assoc is None:
        return None
    region = assoc["region"]
    return {
        "relevant": assoc["relevant"],
        "tip_distance_px": assoc["tip_distance_px"],
        "name_roi_iou": assoc["name_roi_iou"],
        "bbox_px": region.get("bbox_px"),
        "confidence": region.get("confidence"),
        "estimated_tip_xy": region.get("estimated_tip_xy"),
        "reject_reasons": region.get("reject_reasons"),
        "filter_reason": region.get("filter_reason"),
        "candidate_id": region.get("candidate_id"),
    }


def _f1(precision: float | None, recall: float | None) -> float | None:
    if precision is None or recall is None:
        return None
    if precision + recall == 0:
        return 0.0
    return 2 * precision * recall / (precision + recall)


def write_report(payload: dict[str, Any], records: list[dict[str, Any]], out_dir: Path) -> None:
    """Write Stage 3A/3B human report with GO/NO-GO."""
    misses = [r for r in records if not r["matched"]]
    lines = [
        "# Stage 3A/3B — Name-tag candidate-generation failure analysis",
        "",
        "**Status:** Stage 3A/3B complete. **STOP for review before Stage 3C.**",
        "",
        f"- Branch/commit: `{payload['git']['branch']}` @ `{payload['git']['commit'][:12]}`",
        f"- Matching tolerance: {payload['matching_tolerance_px']} px (unchanged)",
        f"- Generator: `{payload['candidate_generator']}`",
        f"- Holdout used: **no**",
        f"- Frozen D1 modified: **no**",
        f"- Stage 3C run: **no**",
        "",
        "## 1. Executive summary",
        "",
        f"Reproduced Strategy A exactly: TP={payload['baseline_reproduction']['observed']['TP']}, "
        f"FP={payload['baseline_reproduction']['observed']['FP']}, "
        f"FN={payload['baseline_reproduction']['observed']['FN']}, "
        f"P={payload['baseline_reproduction']['observed']['precision']:.3f}, "
        f"R={payload['baseline_reproduction']['observed']['recall']:.3f}.",
        "",
        f"Of **{payload['gt_unmatched']}** unmatched GT tips, automated attribution "
        "points primarily at CRAFT-level misses (`no_text_region`), with smaller "
        "localization / filter / ambiguity shares. Visual readability of those misses "
        "is **not** auto-certified — see review table.",
        "",
        "## 2. Baseline reproduction",
        "",
        f"- Frames: {payload['baseline_reproduction']['frames']}",
        f"- GT clear humans: {payload['gt_total']}",
        f"- Matched: {payload['gt_matched']}",
        f"- Unmatched: {payload['gt_unmatched']}",
        f"- Candidates: {payload['candidates_total']}",
        f"- Raw CRAFT regions (post-crop accept): {payload['raw_craft_regions_total']}",
        f"- Map-filtered-out regions: {payload['map_filtered_regions_total']}",
        "",
        "## 3. Pipeline stages",
        "",
        "```text",
        "Frame PNG",
        "  -> map AABB crop (pad=24, mask_outside_quad=False)",
        "  -> CRAFT support map (text/low_text/link thresholds)",
        "  -> connected components -> size/threshold gates",
        "  -> shift boxes to full-frame coords",
        "  -> map-polygon filter (nameplate bottom-center inside stage)",
        "  -> Strategy A candidate (estimated tip = name bottom-center + 22px)",
        "  -> greedy 24px match to GT tips",
        "```",
        "",
        "## 4. Failure taxonomy (primary, automated)",
        "",
        "| Category | Count | % of 62 misses | % of 100 GT |",
        "|---|---:|---:|---:|",
    ]
    for cat, stats in payload["failure_taxonomy"].items():
        lines.append(
            f"| `{cat}` | {stats['count']} | {stats['pct_of_misses']:.1%} | {stats['pct_of_all_gt']:.1%} |"
        )
    lines.extend(
        [
            "",
            "### Earliest loss stages",
            "",
            "```json",
            json.dumps(payload["earliest_loss_stages"], indent=2),
            "```",
            "",
            "## 5. Evidence classes",
            "",
            "- **Observed:** Strategy A metrics; candidate/CRAFT bboxes; distances; crop bounds.",
            "- **Automatically inferred:** primary categories from pipeline association rules.",
            "- **Manually verified:** none yet — `review/miss_review_table.csv` is blank for manual labels.",
            "- **Hypothesis:** many `no_text_region` misses may be readable nameplates CRAFT skipped; requires visual review.",
            "",
            "## 6. Near-miss distances (unmatched only, diagnostic)",
            "",
            f"`{payload['near_miss_distance_bins']}`",
            "",
            "Official tolerance remains 24px. Bins above are diagnostic only.",
            "",
            "## 7. Visual diagnostics",
            "",
            "- Per-miss crops: `crops/`",
            "- Contact sheets: `contact_sheets/contact_by_category/`, `contact_by_frame/`, `contact_all_misses.jpg`",
            "- Manual review table: `review/miss_review_table.csv`",
            "",
            "## 8. Limitations / ambiguous classifications",
            "",
        ]
    )
    for item in payload["limitations"]:
        lines.append(f"- {item}")
    # Dominant category recommendation
    if payload["failure_taxonomy"]:
        dominant = next(iter(payload["failure_taxonomy"].items()))
        dom_cat, dom_stats = dominant
    else:
        dom_cat, dom_stats = "other", {"count": 0}
    lines.extend(
        [
            "",
            "## 9. Recommendation for next experiment",
            "",
            f"Dominant automated primary category: **`{dom_cat}`** "
            f"({dom_stats['count']} / {payload['gt_unmatched']} misses).",
            "",
            "Before Stage 3C or any detector change:",
            "1. Complete visual review of `review/miss_review_table.csv` for all 62 misses.",
            "2. Confirm how many `no_text_region` cases are actually readable name tags.",
            "3. Only then decide among: CRAFT recall work, filter relaxation diagnostic (3C), "
            "localization geometry, or accept dataset-hard misses.",
            "",
            "## 10. GO / NO-GO",
            "",
            "| Decision | Verdict |",
            "|---|---|",
            "| Proceed to detector/parameter optimization now | **NO-GO** |",
            "| Proceed to Stage 3C permissive filter diagnostic | **NO-GO until visual review** |",
            "| Use this package for human failure review | **GO** |",
            "| Modify frozen D1 / holdout / production | **NO-GO** |",
            "",
            f"Artifacts directory: `{out_dir}`",
            "",
        ]
    )
    (out_dir / "STAGE3_FAILURE_ANALYSIS_REPORT.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study-dir", type=Path, default=STUDY_DEFAULT)
    parser.add_argument("--model", type=Path, default=ROOT / "models" / "craft.onnx")
    parser.add_argument("--out-dir", type=Path, default=OUT_DEFAULT)
    args = parser.parse_args()
    payload = run_failure_analysis(
        study_dir=args.study_dir,
        model_path=args.model,
        out_dir=args.out_dir,
    )
    logger.info(
        "Stage 3A/3B done. misses={} taxonomy={}",
        payload["gt_unmatched"],
        payload["failure_taxonomy"],
    )


if __name__ == "__main__":
    main()
