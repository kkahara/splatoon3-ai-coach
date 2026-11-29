#!/usr/bin/env python3
"""Stage 2: nametag-anchored spatial validation (diagnostic only).

Preserves Strategy A as the full candidate baseline. Every candidate is traced
with icon/triangle/combined scores and accept/reject reasons. Development set
only; sealed holdout is never opened. Does not modify frozen D1 artifacts.
"""

from __future__ import annotations

import argparse
import json
import math
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from loguru import logger

from tools.diagnostics.battlefront_player_markers_b1.craft_d1_mapcrop import (
    craft_regions_map_cropped,
)
from tools.diagnostics.battlefront_player_markers_b1.craft_geometric_detector import (
    STUDY_DEFAULT,
    PlayerObservation,
    _aggregate,
    _development_sources,
    _filter_map_nameplates,
    _observations_as_candidates,
    nameplate_position_estimate,
)
from tools.diagnostics.battlefront_player_markers_b1.review_server import (
    LOCALIZATION_TOLERANCE_PX,
    compare_annotations,
    file_sha256,
)
from tools.diagnostics.battlefront_player_markers_b1.structure_detector import (
    _load_stage_polygon,
    _triangle_geometry,
    _triangle_mask,
)

ROOT = Path(__file__).resolve().parents[3]
ARTIFACT = (
    ROOT
    / "analysis"
    / "battlefront_player_markers_b1"
    / "nametag_spatial_validation_v1"
)
STAGE1_STATS = ARTIFACT / "geometry_stats.json"


@dataclass
class SearchWindow:
    """Axis-aligned search window relative to a name-tag center."""

    expected_dx: float
    expected_dy: float
    half_w: float
    half_h: float

    def roi(self, name_center: tuple[float, float], shape: tuple[int, ...]) -> tuple[int, int, int, int]:
        """Return clipped integer ROI (x1,y1,x2,y2) for the window."""
        cx = name_center[0] + self.expected_dx
        cy = name_center[1] + self.expected_dy
        x1 = int(round(cx - self.half_w))
        y1 = int(round(cy - self.half_h))
        x2 = int(round(cx + self.half_w))
        y2 = int(round(cy + self.half_h))
        height, width = shape[:2]
        return max(0, x1), max(0, y1), min(width, x2), min(height, y2)


def load_stage1_windows(path: Path = STAGE1_STATS) -> tuple[SearchWindow, SearchWindow]:
    """Load preliminary icon/triangle windows from Stage 1 geometry stats."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    icon = doc["recommended_search_windows_preliminary"]["icon"]
    tri = doc["recommended_search_windows_preliminary"]["triangle"]
    return (
        SearchWindow(icon["expected_dx"], icon["expected_dy"], icon["half_w"], icon["half_h"]),
        SearchWindow(tri["expected_dx"], tri["expected_dy"], tri["half_w"], tri["half_h"]),
    )


def name_center(bbox: list[float]) -> tuple[float, float]:
    """Return center of a nameplate bbox."""
    x1, y1, x2, y2 = (float(v) for v in bbox)
    return ((x1 + x2) / 2.0, (y1 + y2) / 2.0)


def score_icon_in_window(image: np.ndarray, bbox: list[float], window: SearchWindow) -> dict[str, Any]:
    """Score a plausible player/weapon icon inside the Stage-1 icon window.

    Returns a 0..1 score from local contrast + circular blob structure.
    Does not use template matching as a hard requirement.
    """
    x1, y1, x2, y2 = window.roi(name_center(bbox), image.shape)
    if x2 - x1 < 8 or y2 - y1 < 8:
        return {"score": 0.0, "reason": "icon_roi_too_small", "peak_xy": None}
    roi = image[y1:y2, x1:x2]
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 60, 140)
    edge_density = float(edges.mean()) / 255.0
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    local = cv2.absdiff(gray, blur)
    contrast = float(np.percentile(local, 90)) / 255.0
    # Circular-ish blobs via Hough (small icons ~12–40 px).
    circles = cv2.HoughCircles(
        blur,
        cv2.HOUGH_GRADIENT,
        dp=1.2,
        minDist=10,
        param1=80,
        param2=12,
        minRadius=6,
        maxRadius=min(28, min(roi.shape[:2]) // 2),
    )
    circle_score = 0.0
    peak = None
    if circles is not None:
        circle = circles[0][0]
        circle_score = 0.85
        peak = [float(circle[0] + x1), float(circle[1] + y1)]
    else:
        # Fallback: strongest Laplacian peak near window center.
        lap = cv2.Laplacian(blur, cv2.CV_32F)
        yy, xx = np.unravel_index(int(np.argmax(np.abs(lap))), lap.shape)
        peak = [float(xx + x1), float(yy + y1)]
        circle_score = min(0.55, 0.2 + contrast)
    score = float(np.clip(0.35 * edge_density + 0.35 * contrast + 0.45 * circle_score, 0.0, 1.0))
    return {
        "score": score,
        "reason": "icon_scored",
        "peak_xy": peak,
        "edge_density": edge_density,
        "contrast": contrast,
        "circle_score": circle_score,
        "roi": [x1, y1, x2, y2],
    }


def score_triangle_in_window(
    image: np.ndarray,
    bbox: list[float],
    window: SearchWindow,
) -> dict[str, Any]:
    """Score a downward triangle inside the Stage-1 triangle window."""
    x1, y1, x2, y2 = window.roi(name_center(bbox), image.shape)
    if x2 - x1 < 8 or y2 - y1 < 8:
        return {"score": 0.0, "reason": "triangle_roi_too_small", "tip_xy": None}
    mask = _triangle_mask(image)
    roi_mask = mask[y1:y2, x1:x2]
    contours, _ = cv2.findContours(roi_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best: tuple[float, tuple[float, float], float] | None = None
    nx, _ny = name_center(bbox)
    name_bottom = float(bbox[3])
    for contour in contours:
        shifted = contour + np.array([[[x1, y1]]], dtype=contour.dtype)
        geometry = _triangle_geometry(shifted)
        if geometry is None:
            continue
        tip, _tbbox, shape_score = geometry
        if tip[1] < name_bottom - 2:
            continue
        distance = abs(tip[0] - nx) + abs(tip[1] - name_bottom)
        if best is None or distance < best[0]:
            best = (distance, (float(tip[0]), float(tip[1])), float(shape_score))
    if best is None:
        return {
            "score": 0.0,
            "reason": "no_triangle_geometry",
            "tip_xy": None,
            "roi": [x1, y1, x2, y2],
        }
    _distance, tip, shape_score = best
    return {
        "score": float(np.clip(shape_score, 0.0, 1.0)),
        "reason": "triangle_scored",
        "tip_xy": [tip[0], tip[1]],
        "shape_score": shape_score,
        "roi": [x1, y1, x2, y2],
    }


def combined_score(
    name_conf: float,
    icon_score: float,
    triangle_score: float,
    weights: tuple[float, float, float],
) -> float:
    """Weighted evidence score in 0..1 (weights need not sum to 1)."""
    wn, wi, wt = weights
    total = wn + wi + wt
    if total <= 0:
        return 0.0
    return float((wn * name_conf + wi * icon_score + wt * triangle_score) / total)


def build_candidates_for_frame(
    *,
    frame_id: str,
    timestamp: float,
    image: np.ndarray,
    regions: list[dict],
    icon_window: SearchWindow,
    triangle_window: SearchWindow,
    weights: tuple[float, float, float],
) -> list[dict[str, Any]]:
    """Build traced candidate records for every permissive name-tag region."""
    rows: list[dict[str, Any]] = []
    for index, region in enumerate(regions):
        bbox = [float(v) for v in region["bbox_px"]]
        name_conf = float(region["confidence"])
        icon = score_icon_in_window(image, bbox, icon_window)
        triangle = score_triangle_in_window(image, bbox, triangle_window)
        tip = triangle.get("tip_xy")
        if tip is not None:
            position = (float(tip[0]), float(tip[1]))
            position_source = "triangle_tip"
        else:
            position = nameplate_position_estimate(bbox)
            position_source = "nameplate_estimate"
        cand_id = f"{frame_id}::c{index:03d}"
        combo = combined_score(name_conf, icon["score"], triangle["score"], weights)
        rows.append(
            {
                "candidate_id": cand_id,
                "frame_id": frame_id,
                "video_time_seconds": timestamp,
                "nameplate_bbox": bbox,
                "name_confidence": name_conf,
                "icon_score": icon["score"],
                "icon_detail": icon,
                "triangle_score": triangle["score"],
                "triangle_detail": triangle,
                "combined_score": combo,
                "position": [position[0], position[1]],
                "position_source": position_source,
            }
        )
    return rows


def observation_from_candidate(candidate: dict[str, Any]) -> PlayerObservation:
    """Convert a surviving candidate into a PlayerObservation for 24px eval."""
    evidence = ["nameplate"]
    if candidate["icon_score"] > 0:
        evidence.append("icon")
    if candidate["triangle_score"] > 0:
        evidence.append("triangle")
    return PlayerObservation(
        position=(candidate["position"][0], candidate["position"][1]),
        confidence=float(candidate["combined_score"]),
        evidence=evidence,
        frame_timestamp=float(candidate["video_time_seconds"]),
        frame_id=candidate["frame_id"],
        nameplate_bbox=list(candidate["nameplate_bbox"]),
        triangle_tip=(
            tuple(candidate["triangle_detail"]["tip_xy"])
            if candidate["triangle_detail"].get("tip_xy")
            else None
        ),
    )


def strategy_accept(
    candidate: dict[str, Any],
    strategy: str,
    *,
    icon_threshold: float,
    triangle_threshold: float,
    weighted_threshold: float,
) -> tuple[bool, str]:
    """Return (accepted, reason) for one strategy."""
    if strategy == "A":
        return True, "strategy_a_baseline_accept_all"
    if strategy == "B":
        if candidate["icon_score"] >= icon_threshold:
            return True, f"icon_score>={icon_threshold:.3f}"
        return False, f"icon_score<{icon_threshold:.3f}"
    if strategy == "C":
        if candidate["triangle_score"] >= triangle_threshold:
            return True, f"triangle_score>={triangle_threshold:.3f}"
        return False, f"triangle_score<{triangle_threshold:.3f}"
    if strategy == "D":
        if (
            candidate["icon_score"] >= icon_threshold
            and candidate["triangle_score"] >= triangle_threshold
        ):
            return True, "icon_and_triangle_pass"
        missing = []
        if candidate["icon_score"] < icon_threshold:
            missing.append("icon")
        if candidate["triangle_score"] < triangle_threshold:
            missing.append("triangle")
        return False, "missing_" + "_and_".join(missing)
    if strategy == "E":
        if candidate["combined_score"] >= weighted_threshold:
            return True, f"combined_score>={weighted_threshold:.3f}"
        return False, f"combined_score<{weighted_threshold:.3f}"
    raise ValueError(f"unknown strategy {strategy}")


def annotate_baseline_roles(
    candidates: list[dict[str, Any]],
    annotation: dict[str, Any],
) -> dict[str, Any]:
    """Run Strategy A matching and label each candidate TP/FP/ambiguous/unmatched."""
    observations = [observation_from_candidate(c) for c in candidates]
    comparison = compare_annotations(
        _observations_as_candidates(observations),
        annotation,
    )
    # Rebuild greedy assignment the same way compare_annotations does: nearest within 24px.
    humans = [
        ann
        for ann in annotation.get("annotations", [])
        if not ann.get("identity_uncertain", False)
    ]
    human_pts = [
        (float(ann["image_xy"][0]) * 1920.0, float(ann["image_xy"][1]) * 1080.0, ann.get("id"))
        for ann in humans
    ]
    pairs: list[tuple[float, int, int]] = []
    for ci, cand in enumerate(candidates):
        cx, cy = cand["position"]
        for hi, (hx, hy, _hid) in enumerate(human_pts):
            dist = math.hypot(cx - hx, cy - hy)
            if dist <= LOCALIZATION_TOLERANCE_PX:
                pairs.append((dist, ci, hi))
    pairs.sort()
    used_c: set[int] = set()
    used_h: set[int] = set()
    matched_c: dict[int, int] = {}
    for dist, ci, hi in pairs:
        if ci in used_c or hi in used_h:
            continue
        used_c.add(ci)
        used_h.add(hi)
        matched_c[ci] = hi

    uncertain = [
        ann
        for ann in annotation.get("annotations", [])
        if ann.get("identity_uncertain", False)
    ]
    uncertain_pts = [
        (float(ann["image_xy"][0]) * 1920.0, float(ann["image_xy"][1]) * 1080.0)
        for ann in uncertain
    ]

    roles = {}
    for ci, cand in enumerate(candidates):
        if ci in matched_c:
            role = "true_player_candidate"
            human_id = human_pts[matched_c[ci]][2]
            dist = math.hypot(
                cand["position"][0] - human_pts[matched_c[ci]][0],
                cand["position"][1] - human_pts[matched_c[ci]][1],
            )
        else:
            near_uncertain = any(
                math.hypot(cand["position"][0] - ux, cand["position"][1] - uy)
                <= LOCALIZATION_TOLERANCE_PX
                for ux, uy in uncertain_pts
            )
            if near_uncertain:
                role = "ambiguous_near_uncertain"
                human_id = None
                dist = None
            else:
                role = "false_positive_candidate"
                human_id = None
                dist = None
        roles[cand["candidate_id"]] = {
            "baseline_role": role,
            "matched_human_id": human_id,
            "match_distance_px": dist,
        }
        cand["baseline_role"] = role
        cand["matched_human_id"] = human_id
        cand["match_distance_px"] = dist

    generation_fn_human_ids = [
        human_pts[hi][2] for hi in range(len(human_pts)) if hi not in used_h
    ]
    return {
        "comparison": comparison,
        "roles": roles,
        "matched_human_count": len(used_h),
        "generation_missed_human_ids": generation_fn_human_ids,
        "generation_missed_count": len(generation_fn_human_ids),
        "clear_human_count": len(human_pts),
    }


def rejection_rates(
    candidates: list[dict[str, Any]],
    decisions: dict[str, tuple[bool, str]],
) -> dict[str, Any]:
    """Compute FP and true-player rejection vs Strategy A baseline pools."""
    tp_pool = [c for c in candidates if c.get("baseline_role") == "true_player_candidate"]
    fp_pool = [c for c in candidates if c.get("baseline_role") == "false_positive_candidate"]
    rejected_tp = [c for c in tp_pool if not decisions[c["candidate_id"]][0]]
    rejected_fp = [c for c in fp_pool if not decisions[c["candidate_id"]][0]]
    accepted = [c for c in candidates if decisions[c["candidate_id"]][0]]
    return {
        "baseline_true_player_candidates": len(tp_pool),
        "baseline_false_positive_candidates": len(fp_pool),
        "accepted_candidates": len(accepted),
        "rejected_candidates": len(candidates) - len(accepted),
        "rejected_true_player_candidates": len(rejected_tp),
        "rejected_false_positive_candidates": len(rejected_fp),
        "true_player_rejection_rate": (
            len(rejected_tp) / len(tp_pool) if tp_pool else None
        ),
        "false_positive_rejection_rate": (
            len(rejected_fp) / len(fp_pool) if fp_pool else None
        ),
    }


def evaluate_strategy(
    *,
    strategy: str,
    frame_candidates: dict[str, list[dict[str, Any]]],
    sources_by_id: dict[str, dict[str, Any]],
    icon_threshold: float,
    triangle_threshold: float,
    weighted_threshold: float,
) -> dict[str, Any]:
    """Evaluate one strategy with rematched metrics + rejection rates + traces."""
    comparisons = []
    all_candidates: list[dict[str, Any]] = []
    decision_map: dict[str, tuple[bool, str]] = {}
    traces: list[dict[str, Any]] = []

    for frame_id, candidates in frame_candidates.items():
        decisions: dict[str, tuple[bool, str]] = {}
        kept: list[dict[str, Any]] = []
        for cand in candidates:
            ok, reason = strategy_accept(
                cand,
                strategy,
                icon_threshold=icon_threshold,
                triangle_threshold=triangle_threshold,
                weighted_threshold=weighted_threshold,
            )
            decisions[cand["candidate_id"]] = (ok, reason)
            decision_map[cand["candidate_id"]] = (ok, reason)
            traces.append(
                {
                    "candidate_id": cand["candidate_id"],
                    "frame_id": frame_id,
                    "strategy": strategy,
                    "accepted": ok,
                    "reason": reason,
                    "name_confidence": cand["name_confidence"],
                    "icon_score": cand["icon_score"],
                    "triangle_score": cand["triangle_score"],
                    "combined_score": cand["combined_score"],
                    "baseline_role": cand.get("baseline_role"),
                    "matched_human_id": cand.get("matched_human_id"),
                    "position": cand["position"],
                    "nameplate_bbox": cand["nameplate_bbox"],
                }
            )
            if ok:
                kept.append(cand)
        observations = [observation_from_candidate(c) for c in kept]
        comparison = compare_annotations(
            _observations_as_candidates(observations),
            sources_by_id[frame_id]["annotation"],
        )
        comparisons.append(comparison)
        all_candidates.extend(candidates)

    aggregate = _aggregate(comparisons)
    rates = rejection_rates(all_candidates, decision_map)
    return {
        "strategy": strategy,
        "thresholds": {
            "icon_threshold": icon_threshold,
            "triangle_threshold": triangle_threshold,
            "weighted_threshold": weighted_threshold,
        },
        "aggregate": aggregate,
        "rejection": rates,
        "f1": _f1(aggregate.get("precision"), aggregate.get("recall")),
        "traces": traces,
        "per_frame": comparisons,
    }


def _f1(precision: float | None, recall: float | None) -> float | None:
    if precision is None or recall is None:
        return None
    if precision + recall == 0:
        return 0.0
    return 2.0 * precision * recall / (precision + recall)


def choose_weighted_threshold(
    frame_candidates: dict[str, list[dict[str, Any]]],
    sources_by_id: dict[str, dict[str, Any]],
    *,
    icon_threshold: float,
    triangle_threshold: float,
    max_true_player_rejection: float = 0.10,
) -> tuple[float, list[dict[str, Any]]]:
    """Pick weighted threshold on development set (never holdout)."""
    scores = sorted(
        {round(c["combined_score"], 3) for cands in frame_candidates.values() for c in cands},
        reverse=True,
    )
    if not scores:
        return 0.0, []
    # Also probe a dense grid.
    grid = sorted(set(scores) | {round(x, 3) for x in np.linspace(0.05, 0.95, 19)})
    rows = []
    for thr in grid:
        result = evaluate_strategy(
            strategy="E",
            frame_candidates=frame_candidates,
            sources_by_id=sources_by_id,
            icon_threshold=icon_threshold,
            triangle_threshold=triangle_threshold,
            weighted_threshold=float(thr),
        )
        rows.append(
            {
                "weighted_threshold": float(thr),
                "precision": result["aggregate"]["precision"],
                "recall": result["aggregate"]["recall"],
                "f1": result["f1"],
                "true_player_rejection_rate": result["rejection"]["true_player_rejection_rate"],
                "false_positive_rejection_rate": result["rejection"][
                    "false_positive_rejection_rate"
                ],
            }
        )
    # Prefer true-player rejection <= 10%, maximize FP rejection then F1.
    eligible = [
        r
        for r in rows
        if r["true_player_rejection_rate"] is not None
        and r["true_player_rejection_rate"] <= max_true_player_rejection
    ]
    pool = eligible if eligible else rows
    pool.sort(
        key=lambda r: (
            r["false_positive_rejection_rate"] or -1.0,
            r["f1"] or -1.0,
            -(r["true_player_rejection_rate"] or 0.0),
        ),
        reverse=True,
    )
    best = pool[0]
    return float(best["weighted_threshold"]), rows


def run_stage2(
    *,
    study_dir: Path,
    model_path: Path,
    out_dir: Path,
    text_threshold: float = 0.4,
    low_text_threshold: float = 0.25,
    link_threshold: float = 0.25,
    icon_threshold: float = 0.35,
    triangle_threshold: float = 0.35,
    weights: tuple[float, float, float] = (0.2, 0.4, 0.4),
) -> dict[str, Any]:
    """Run Stage 2 end-to-end on the development set."""
    results_path = out_dir / "stage2_results.json"
    if results_path.exists():
        raise SystemExit(f"refusing to overwrite existing results: {results_path}")

    if not STAGE1_STATS.exists():
        raise SystemExit(f"missing Stage 1 stats: {STAGE1_STATS}")

    icon_window, triangle_window = load_stage1_windows()
    manifest = json.loads((study_dir / "manifest.json").read_text(encoding="utf-8"))
    polygon = _load_stage_polygon(manifest)
    sources = _development_sources(study_dir)
    if not sources:
        raise SystemExit("no development sources found")
    network = cv2.dnn.readNetFromONNX(str(model_path))
    started = time.perf_counter()

    frame_candidates: dict[str, list[dict[str, Any]]] = {}
    sources_by_id: dict[str, dict[str, Any]] = {}
    generation_misses: list[dict[str, Any]] = []
    baseline_comparisons = []

    for source in sources:
        frame_id = source["frame_id"]
        image_path = study_dir / source["image_path"]
        if file_sha256(image_path) != source["image_sha256"]:
            raise SystemExit(f"image sha mismatch for {frame_id}")
        image = cv2.imread(str(image_path))
        if image is None:
            raise SystemExit(f"failed to read {image_path}")
        regions, crop_bounds = craft_regions_map_cropped(
            image,
            network,
            manifest,
            mask_outside_quad=False,
            text_threshold=text_threshold,
            low_text_threshold=low_text_threshold,
            link_threshold=link_threshold,
            max_side=1280,
        )
        regions = _filter_map_nameplates(regions, manifest, polygon)
        candidates = build_candidates_for_frame(
            frame_id=frame_id,
            timestamp=float(source["video_time_seconds"]),
            image=image,
            regions=regions,
            icon_window=icon_window,
            triangle_window=triangle_window,
            weights=weights,
        )
        baseline = annotate_baseline_roles(candidates, source["annotation"])
        frame_candidates[frame_id] = candidates
        sources_by_id[frame_id] = source
        baseline_comparisons.append(baseline["comparison"])
        generation_misses.append(
            {
                "frame_id": frame_id,
                "video_time_seconds": source["video_time_seconds"],
                "clear_human_count": baseline["clear_human_count"],
                "matched_human_count": baseline["matched_human_count"],
                "generation_missed_count": baseline["generation_missed_count"],
                "generation_missed_human_ids": baseline["generation_missed_human_ids"],
                "raw_regions": len(regions),
                "crop_bounds": list(crop_bounds),
            }
        )
        logger.info(
            "{} candidates={} matched_humans={}/{} gen_miss={}",
            frame_id,
            len(candidates),
            baseline["matched_human_count"],
            baseline["clear_human_count"],
            baseline["generation_missed_count"],
        )

    weighted_threshold, weighted_sweep = choose_weighted_threshold(
        frame_candidates,
        sources_by_id,
        icon_threshold=icon_threshold,
        triangle_threshold=triangle_threshold,
    )

    strategy_results = {}
    for strategy in ["A", "B", "C", "D", "E"]:
        strategy_results[strategy] = evaluate_strategy(
            strategy=strategy,
            frame_candidates=frame_candidates,
            sources_by_id=sources_by_id,
            icon_threshold=icon_threshold,
            triangle_threshold=triangle_threshold,
            weighted_threshold=weighted_threshold if strategy == "E" else 0.0,
        )
        # Drop bulky per-frame compare blobs from summary copy; keep in traces file.
        logger.info(
            "strategy {} P={:.3f} R={:.3f} F1={} TP_rej={} FP_rej={}",
            strategy,
            strategy_results[strategy]["aggregate"]["precision"] or -1,
            strategy_results[strategy]["aggregate"]["recall"] or -1,
            strategy_results[strategy]["f1"],
            strategy_results[strategy]["rejection"]["true_player_rejection_rate"],
            strategy_results[strategy]["rejection"]["false_positive_rejection_rate"],
        )

    diagnostics_dir = out_dir / "diagnostics"
    diagnostics_dir.mkdir(parents=True, exist_ok=True)
    # Persist every candidate once (with baseline role) and per-strategy decisions.
    flat_candidates = [c for cands in frame_candidates.values() for c in cands]
    (diagnostics_dir / "candidates.json").write_text(
        json.dumps(flat_candidates, indent=2) + "\n",
        encoding="utf-8",
    )
    for strategy, result in strategy_results.items():
        (diagnostics_dir / f"strategy_{strategy}_traces.json").write_text(
            json.dumps(result["traces"], indent=2) + "\n",
            encoding="utf-8",
        )

    summary_table = []
    for strategy in ["A", "B", "C", "D", "E"]:
        agg = strategy_results[strategy]["aggregate"]
        rej = strategy_results[strategy]["rejection"]
        summary_table.append(
            {
                "strategy": strategy,
                "TP": agg["matched"],
                "FP": agg["false_positives"],
                "FN": agg["missed"],
                "precision": agg["precision"],
                "recall": agg["recall"],
                "f1": strategy_results[strategy]["f1"],
                "true_player_rejection_rate": rej["true_player_rejection_rate"],
                "false_positive_rejection_rate": rej["false_positive_rejection_rate"],
                "accepted_candidates": rej["accepted_candidates"],
                "baseline_true_player_candidates": rej["baseline_true_player_candidates"],
                "baseline_false_positive_candidates": rej[
                    "baseline_false_positive_candidates"
                ],
            }
        )

    total_clear = sum(row["clear_human_count"] for row in generation_misses)
    total_gen_miss = sum(row["generation_missed_count"] for row in generation_misses)
    payload = {
        "schema": "nametag_spatial_validation_stage2_v1",
        "diagnostic_only": True,
        "frozen_d1_untouched": True,
        "holdout_used": False,
        "study_dir": str(study_dir),
        "elapsed_seconds": time.perf_counter() - started,
        "candidate_generator": {
            "path": "craft_regions_map_cropped",
            "mask_outside_quad": False,
            "text_threshold": text_threshold,
            "low_text_threshold": low_text_threshold,
            "link_threshold": link_threshold,
            "max_side": 1280,
            "note": "Permissive map-cropped CRAFT. Strategy A accepts every surviving map-filtered region.",
        },
        "search_windows": {
            "icon": asdict(icon_window),
            "triangle": asdict(triangle_window),
            "source": str(STAGE1_STATS),
        },
        "thresholds": {
            "icon_threshold": icon_threshold,
            "triangle_threshold": triangle_threshold,
            "weighted_threshold": weighted_threshold,
            "weights_name_icon_triangle": list(weights),
        },
        "weighted_sweep": weighted_sweep,
        "development_frames": len(sources),
        "candidate_count_total": len(flat_candidates),
        "baseline_A_aggregate": _aggregate(baseline_comparisons),
        "generation_limitations": {
            "clear_human_markers": total_clear,
            "generation_missed_humans": total_gen_miss,
            "generation_miss_rate": (total_gen_miss / total_clear) if total_clear else None,
            "note": (
                "Spatial validation cannot recover players for whom Strategy A "
                "produced no matching name-tag candidate within 24px."
            ),
            "per_frame": generation_misses,
        },
        "summary_table": summary_table,
        "strategies": {
            key: {
                "strategy": value["strategy"],
                "thresholds": value["thresholds"],
                "aggregate": value["aggregate"],
                "rejection": value["rejection"],
                "f1": value["f1"],
            }
            for key, value in strategy_results.items()
        },
    }
    configs = {
        "git_note": "record commit externally; experiment writes configs beside results",
        "model_path": str(model_path),
        "parameters": payload["candidate_generator"] | payload["thresholds"],
        "acceptance_criteria": [
            "Preserve Strategy A as candidate baseline; record every candidate",
            "No silent discard; every candidate traced with scores and reason",
            "Measure true-player rejection as carefully as FP rejection",
            "Evaluate A–E independently",
            "Development set only; sealed holdout unused",
            "Report candidate-generation limitations",
            "Diagnostic only; no frozen-detector integration",
        ],
    }
    (out_dir / "stage2_configs.json").write_text(json.dumps(configs, indent=2) + "\n")
    results_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload


def write_stage2_report(payload: dict[str, Any], out_path: Path) -> None:
    """Write human-readable Stage 2 report."""
    lines = [
        "# Stage 2 — Nametag spatial validation (diagnostic)",
        "",
        "**Status:** Stage 2 complete. Frozen D1 untouched. Holdout unused. No production integration.",
        "",
        "## Acceptance criteria coverage",
        "",
        "1. Strategy A is the candidate baseline; every permissive name-tag candidate is recorded in `diagnostics/candidates.json`.",
        "2. Every candidate has per-strategy traces (`diagnostics/strategy_*_traces.json`) with icon/triangle/combined scores and accept/reject reasons.",
        "3. True-player rejection and false-positive rejection are both reported vs Strategy A pools.",
        "4. Strategies A–E evaluated independently.",
        "5. Development set only (`holdout_used: false`).",
        "6. Generation misses reported: validators cannot invent players CRAFT never proposed.",
        "7. Diagnostic only.",
        "",
        "## Candidate generation",
        "",
        f"- Generator: `{payload['candidate_generator']['path']}` "
        f"(text={payload['candidate_generator']['text_threshold']}, "
        f"low_text={payload['candidate_generator']['low_text_threshold']}, "
        f"link={payload['candidate_generator']['link_threshold']})",
        f"- Frames: {payload['development_frames']}",
        f"- Total candidates: {payload['candidate_count_total']}",
        f"- Clear GT humans: {payload['generation_limitations']['clear_human_markers']}",
        f"- Generation misses (no A candidate within 24px): "
        f"{payload['generation_limitations']['generation_missed_humans']} "
        f"({payload['generation_limitations']['generation_miss_rate']})",
        "",
        "## Strategy comparison",
        "",
        "| Strategy | TP | FP | FN | Precision | Recall | F1 | FP rejection | True-player rejection |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    labels = {
        "A": "Name tag only",
        "B": "Name + icon",
        "C": "Name + triangle",
        "D": "Name + icon + triangle",
        "E": "Weighted evidence",
    }
    for row in payload["summary_table"]:
        lines.append(
            "| {label} | {TP} | {FP} | {FN} | {precision} | {recall} | {f1} | {fp_rej} | {tp_rej} |".format(
                label=labels[row["strategy"]],
                TP=row["TP"],
                FP=row["FP"],
                FN=row["FN"],
                precision=_fmt(row["precision"]),
                recall=_fmt(row["recall"]),
                f1=_fmt(row["f1"]),
                fp_rej=_fmt(row["false_positive_rejection_rate"]),
                tp_rej=_fmt(row["true_player_rejection_rate"]),
            )
        )
    lines.extend(
        [
            "",
            f"Weighted threshold chosen on development sweep: "
            f"**{payload['thresholds']['weighted_threshold']}** "
            f"(weights name/icon/triangle={payload['thresholds']['weights_name_icon_triangle']})",
            "",
            "## Interpretation notes",
            "",
            "- FP/true-player rejection rates are computed on Strategy A candidate pools "
            "(filter view), while TP/FP/FN rematch under each strategy (standard 24px protocol).",
            "- A high FP rejection with high true-player rejection is not treated as success.",
            "- Spatial validation cannot recover generation misses.",
            "",
            "## Recommendation",
            "",
        ]
    )
    # Auto brief recommendation from numbers
    a = next(r for r in payload["summary_table"] if r["strategy"] == "A")
    best = None
    for row in payload["summary_table"]:
        if row["strategy"] == "A":
            continue
        tp_rej = row["true_player_rejection_rate"]
        fp_rej = row["false_positive_rejection_rate"]
        if tp_rej is None or fp_rej is None:
            continue
        if tp_rej > 0.15:
            continue
        if best is None or fp_rej > best["false_positive_rejection_rate"]:
            best = row
    if best is None:
        lines.append(
            "No validator achieved FP rejection with true-player rejection ≤ 15% "
            "on this development run. Approach remains experimental; do not integrate."
        )
    else:
        lines.append(
            f"Most useful under the ≤15% true-player-rejection preference: "
            f"**{labels[best['strategy']]}** "
            f"(FP rejection={_fmt(best['false_positive_rejection_rate'])}, "
            f"true-player rejection={_fmt(best['true_player_rejection_rate'])}, "
            f"P={_fmt(best['precision'])}, R={_fmt(best['recall'])}). "
            "Still diagnostic — not integrated into frozen D1."
        )
    lines.extend(
        [
            "",
            f"Baseline A: P={_fmt(a['precision'])} R={_fmt(a['recall'])} "
            f"TP={a['TP']} FP={a['FP']} FN={a['FN']}",
            "",
            "## Artifacts",
            "",
            "- `stage2_results.json`",
            "- `stage2_configs.json`",
            "- `diagnostics/candidates.json`",
            "- `diagnostics/strategy_{A-E}_traces.json`",
            "",
        ]
    )
    out_path.write_text("\n".join(lines), encoding="utf-8")


def _fmt(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:.3f}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study-dir", type=Path, default=STUDY_DEFAULT)
    parser.add_argument("--model", type=Path, default=ROOT / "models" / "craft.onnx")
    parser.add_argument("--out-dir", type=Path, default=ARTIFACT)
    parser.add_argument("--text-threshold", type=float, default=0.4)
    parser.add_argument("--low-text-threshold", type=float, default=0.25)
    parser.add_argument("--link-threshold", type=float, default=0.25)
    parser.add_argument("--icon-threshold", type=float, default=0.35)
    parser.add_argument("--triangle-threshold", type=float, default=0.35)
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    payload = run_stage2(
        study_dir=args.study_dir,
        model_path=args.model,
        out_dir=args.out_dir,
        text_threshold=args.text_threshold,
        low_text_threshold=args.low_text_threshold,
        link_threshold=args.link_threshold,
        icon_threshold=args.icon_threshold,
        triangle_threshold=args.triangle_threshold,
    )
    report_path = args.out_dir / "STAGE2_VALIDATION_REPORT.md"
    write_stage2_report(payload, report_path)
    # Also publish a root-level pointer report without touching frozen D1 reports.
    root_report = ROOT / "PLAYER_DETECTION_NAMETAG_SPATIAL_VALIDATION_REPORT.md"
    if not root_report.exists():
        root_report.write_text(
            "# Nametag spatial validation\n\n"
            "Stage 1 + Stage 2 live under "
            "`analysis/battlefront_player_markers_b1/nametag_spatial_validation_v1/`.\n\n"
            f"- Stage 1: `STAGE1_GEOMETRY_REPORT.md`\n"
            f"- Stage 2: `STAGE2_VALIDATION_REPORT.md`\n",
            encoding="utf-8",
        )
    logger.info("wrote {}", report_path)


if __name__ == "__main__":
    main()
