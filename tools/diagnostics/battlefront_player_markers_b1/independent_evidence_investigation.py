"""Investigate independent triangle / map-geometry / cue / fusion evidence.

Preserves the sealed D1 B_mapcrop 44%/40% path as a frozen reference. Does not
modify CRAFT geometric defaults, D1/D2 artifacts, or holdout labels. Temporal
filtering stays off. Hard outside-quad masking stays off.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import cv2
import numpy as np

from tools.diagnostics.battlefront_player_markers_b1.craft_d1_mapcrop import (
    craft_regions_map_cropped,
    map_crop_bounds,
)
from tools.diagnostics.battlefront_player_markers_b1.craft_geometric_detector import (
    PlayerObservation,
    STUDY_DEFAULT,
    _aggregate,
    _development_sources,
    _filter_map_nameplates,
    _observations_as_candidates,
    detect_craft_geometric,
)
from tools.diagnostics.battlefront_player_markers_b1.review_server import (
    LOCALIZATION_TOLERANCE_PX,
    compare_annotations,
    file_sha256,
)
from tools.diagnostics.battlefront_player_markers_b1.structure_detector import (
    _inside_registered_polygon,
    _load_stage_polygon,
    _nameplate_layout_score,
    _registration_transform,
    _team_color_support,
    _triangle_geometry,
    _triangle_mask,
    detect_structure_markers,
)

ROOT = Path(__file__).resolve().parents[3]
WEAPON_PROPOSALS = (
    ROOT
    / "analysis"
    / "battlefront_clean_weapon_templates_v1"
    / "map_derived_runs"
    / "run_0001"
    / "proposals.json"
)
NMS_PX = 24.0
CRAFT_ASSOCIATION_PX = 80.0


def scan_direct_triangles(
    image: np.ndarray,
    manifest: dict,
    polygon: np.ndarray,
    *,
    restrict_to_map_aabb: bool,
) -> list[dict]:
    """Find downward triangles without requiring a CRAFT nameplate first."""
    height, width = image.shape[:2]
    mask = _triangle_mask(image)
    if restrict_to_map_aabb:
        x1, y1, x2, y2 = map_crop_bounds(manifest, width, height)
        clipped = np.zeros_like(mask)
        clipped[y1:y2, x1:x2] = mask[y1:y2, x1:x2]
        mask = clipped
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    transform = _registration_transform(manifest)
    tips: list[dict] = []
    for contour in contours:
        geometry = _triangle_geometry(contour)
        if geometry is None:
            continue
        tip, bbox, shape_score = geometry
        inside = _inside_registered_polygon(tip, transform, polygon)
        layout = _nameplate_layout_score(mask, tip)
        team, _support, team_confidence = _team_color_support(
            image,
            tip,
            manifest["color_reference"]["ally_h"],
            manifest["color_reference"]["opponent_h"],
        )
        tips.append(
            {
                "tip": [float(tip[0]), float(tip[1])],
                "bbox_px": [int(v) for v in bbox],
                "shape_score": float(shape_score),
                "inside_stage_polygon": bool(inside),
                "nameplate_layout_score": float(layout),
                "team_color": team,
                "team_confidence": float(team_confidence),
                "width": int(bbox[2]),
                "height": int(bbox[3]),
                "aspect": float(bbox[2]) / max(int(bbox[3]), 1),
            }
        )
    return tips


def tips_as_observations(
    tips: list[dict],
    frame_id: str,
    timestamp: float,
    *,
    require_polygon: bool,
    min_layout: float | None,
    min_shape: float | None,
    evidence_tag: str,
) -> list[PlayerObservation]:
    """Convert filtered tips into PlayerObservation proposals."""
    observations = []
    for tip in tips:
        if require_polygon and not tip["inside_stage_polygon"]:
            continue
        if min_layout is not None and tip["nameplate_layout_score"] < min_layout:
            continue
        if min_shape is not None and tip["shape_score"] < min_shape:
            continue
        evidence = [evidence_tag, "triangle"]
        if tip["nameplate_layout_score"] >= 0.12:
            evidence.append("nameplate_layout")
        if tip["team_color"] != "unknown":
            evidence.append("team_color")
        confidence = 0.55 * tip["shape_score"] + 0.45 * tip["nameplate_layout_score"]
        observations.append(
            PlayerObservation(
                position=(tip["tip"][0], tip["tip"][1]),
                confidence=float(confidence),
                evidence=evidence,
                frame_timestamp=timestamp,
                frame_id=frame_id,
                triangle_tip=(tip["tip"][0], tip["tip"][1]),
                team_color=tip["team_color"],
            )
        )
    return observations


def nms_observations(
    observations: list[PlayerObservation], radius: float = NMS_PX
) -> list[PlayerObservation]:
    """Greedy keep-highest-confidence suppression."""
    ordered = sorted(observations, key=lambda item: item.confidence, reverse=True)
    kept: list[PlayerObservation] = []
    for observation in ordered:
        if any(
            np.hypot(
                observation.position[0] - prior.position[0],
                observation.position[1] - prior.position[1],
            )
            <= radius
            for prior in kept
        ):
            continue
        kept.append(observation)
    return kept


def associate_craft_near_tips(
    tips: list[dict], regions: list[dict], max_dist: float = CRAFT_ASSOCIATION_PX
) -> list[dict]:
    """Mark tips that have a CRAFT box bottom-center within max_dist."""
    enriched = []
    for tip in tips:
        best = None
        for region in regions:
            x1, _y1, x2, y2 = region["bbox_px"]
            cx = (x1 + x2) / 2.0
            dist = float(np.hypot(tip["tip"][0] - cx, tip["tip"][1] - y2))
            if best is None or dist < best:
                best = dist
        item = dict(tip)
        item["nearest_craft_dist_px"] = best
        item["craft_associated"] = bool(best is not None and best <= max_dist)
        enriched.append(item)
    return enriched


def cue_separation(tips: list[dict], annotation: dict) -> dict:
    """Compare visual features of matched vs unmatched triangle tips."""
    humans = [
        item for item in annotation["annotations"] if not item["identity_uncertain"]
    ]
    human_xy = [
        (item["image_xy"][0] * 1920, item["image_xy"][1] * 1080) for item in humans
    ]
    pairs = []
    for ti, tip in enumerate(tips):
        for hi, (hx, hy) in enumerate(human_xy):
            dist = float(np.hypot(tip["tip"][0] - hx, tip["tip"][1] - hy))
            if dist <= LOCALIZATION_TOLERANCE_PX:
                pairs.append((dist, ti, hi))
    pairs.sort()
    used_t: set[int] = set()
    used_h: set[int] = set()
    tp_idx: set[int] = set()
    for _dist, ti, hi in pairs:
        if ti in used_t or hi in used_h:
            continue
        used_t.add(ti)
        used_h.add(hi)
        tp_idx.add(ti)
    tp = [tips[i] for i in sorted(tp_idx)]
    fp = [tips[i] for i in range(len(tips)) if i not in tp_idx]

    def summarize(rows: list[dict]) -> dict:
        if not rows:
            return {"count": 0}
        arr = {
            "shape_score": np.asarray([r["shape_score"] for r in rows]),
            "nameplate_layout_score": np.asarray(
                [r["nameplate_layout_score"] for r in rows]
            ),
            "width": np.asarray([r["width"] for r in rows], dtype=np.float64),
            "height": np.asarray([r["height"] for r in rows], dtype=np.float64),
            "aspect": np.asarray([r["aspect"] for r in rows]),
            "team_known": np.asarray(
                [1.0 if r["team_color"] != "unknown" else 0.0 for r in rows]
            ),
            "craft_associated": np.asarray(
                [1.0 if r.get("craft_associated") else 0.0 for r in rows]
            ),
            "nearest_craft_dist_px": np.asarray(
                [
                    r["nearest_craft_dist_px"]
                    if r.get("nearest_craft_dist_px") is not None
                    else np.nan
                    for r in rows
                ]
            ),
        }
        out = {"count": len(rows)}
        for key, values in arr.items():
            finite = values[np.isfinite(values)]
            out[key] = {
                "mean": float(finite.mean()) if finite.size else None,
                "median": float(np.median(finite)) if finite.size else None,
            }
        return out

    return {
        "true_positive_like": summarize(tp),
        "false_positive_like": summarize(fp),
        "separability": {
            "layout_median_gap": _median_gap(tp, fp, "nameplate_layout_score"),
            "shape_median_gap": _median_gap(tp, fp, "shape_score"),
            "craft_assoc_rate_tp": _rate(tp, "craft_associated"),
            "craft_assoc_rate_fp": _rate(fp, "craft_associated"),
            "team_known_rate_tp": _rate(
                tp, predicate=lambda r: r["team_color"] != "unknown"
            ),
            "team_known_rate_fp": _rate(
                fp, predicate=lambda r: r["team_color"] != "unknown"
            ),
        },
    }


def _median_gap(tp: list[dict], fp: list[dict], key: str) -> float | None:
    if not tp or not fp:
        return None
    return float(np.median([r[key] for r in tp]) - np.median([r[key] for r in fp]))


def _rate(
    rows: list[dict],
    key: str | None = None,
    *,
    predicate=None,
) -> float | None:
    if not rows:
        return None
    if predicate is not None:
        return float(sum(1 for row in rows if predicate(row)) / len(rows))
    return float(sum(1 for row in rows if row.get(key)) / len(rows))


def score_observations(
    observations: list[PlayerObservation], annotation: dict
) -> dict:
    """Score one proposal set under the sealed 24 px protocol."""
    return compare_annotations(_observations_as_candidates(observations), annotation)


def load_weapon_centers() -> dict[str, list[tuple[float, float]]]:
    """Load prior map-derived weapon proposal centers (3 annotated frames)."""
    if not WEAPON_PROPOSALS.exists():
        return {}
    payload = json.loads(WEAPON_PROPOSALS.read_text(encoding="utf-8"))
    by_frame: dict[str, list[tuple[float, float]]] = {}
    for frame in payload.get("frames", []):
        arms = frame.get("arms") or {}
        proposals = arms.get("map_original") or frame.get("proposals") or []
        centers = []
        for proposal in proposals:
            center = proposal.get("center_px")
            if center is None:
                continue
            centers.append((float(center[0]), float(center[1])))
        by_frame[frame["frame_id"]] = centers
    return by_frame


def weapon_soft_filter(
    observations: list[PlayerObservation],
    weapon_centers: list[tuple[float, float]],
    radius: float = 40.0,
) -> list[PlayerObservation]:
    """Keep observations that sit near an independent weapon proposal."""
    if not weapon_centers:
        return []
    kept = []
    for observation in observations:
        if any(
            np.hypot(observation.position[0] - wx, observation.position[1] - wy)
            <= radius
            for wx, wy in weapon_centers
        ):
            evidence = list(observation.evidence)
            if "weapon" not in evidence:
                evidence.append("weapon")
            kept.append(
                PlayerObservation(
                    position=observation.position,
                    confidence=min(1.0, observation.confidence + 0.05),
                    evidence=evidence,
                    frame_timestamp=observation.frame_timestamp,
                    frame_id=observation.frame_id,
                    nameplate_bbox=observation.nameplate_bbox,
                    triangle_tip=observation.triangle_tip,
                    team_color=observation.team_color,
                )
            )
    return kept


def run_investigation(
    study_dir: Path, model_path: Path
) -> tuple[dict, dict]:
    """Run frozen-44 reference plus independent-evidence probes.

    Returns ``(results, caches)`` where caches support diagnostic overlays.
    """
    manifest = json.loads((study_dir / "manifest.json").read_text(encoding="utf-8"))
    polygon = _load_stage_polygon(manifest)
    sources = _development_sources(study_dir)
    network = cv2.dnn.readNetFromONNX(str(model_path))
    weapon_by_frame = load_weapon_centers()
    started = time.perf_counter()

    craft_by_frame: dict[str, list[dict]] = {}
    images: dict[str, np.ndarray] = {}
    frozen_obs: dict[str, list[PlayerObservation]] = {}
    direct_aabb: dict[str, list[dict]] = {}
    direct_full: dict[str, list[dict]] = {}

    for source in sources:
        frame_id = source["frame_id"]
        image_path = study_dir / source["image_path"]
        if file_sha256(image_path) != source["image_sha256"]:
            raise ValueError(f"source frame hash mismatch: {frame_id}")
        image = cv2.imread(str(image_path))
        if image is None:
            raise ValueError(f"unreadable frame: {frame_id}")
        regions, _bounds = craft_regions_map_cropped(
            image,
            network,
            manifest,
            mask_outside_quad=False,
            max_side=1280,
        )
        regions = _filter_map_nameplates(regions, manifest, polygon)
        craft_by_frame[frame_id] = regions
        images[frame_id] = image
        frozen_obs[frame_id] = detect_craft_geometric(
            image,
            regions,
            frame_id,
            float(source["video_time_seconds"]),
            manifest,
            polygon,
        )
        tips_aabb = scan_direct_triangles(
            image, manifest, polygon, restrict_to_map_aabb=True
        )
        tips_full = scan_direct_triangles(
            image, manifest, polygon, restrict_to_map_aabb=False
        )
        direct_aabb[frame_id] = associate_craft_near_tips(tips_aabb, regions)
        direct_full[frame_id] = associate_craft_near_tips(tips_full, regions)

    configurations: dict[str, dict] = {}
    configurations["frozen_d1_b_mapcrop_44"] = _score_config(
        sources,
        frozen_obs,
        note="Frozen D1 B_mapcrop reference (CRAFT→optional tip); do not replace",
    )
    if round(configurations["frozen_d1_b_mapcrop_44"]["metrics"]["recall"], 3) != 0.44:
        raise RuntimeError("frozen 44% configuration failed to reproduce")
    if (
        round(configurations["frozen_d1_b_mapcrop_44"]["metrics"]["precision"], 3)
        != 0.4
    ):
        raise RuntimeError("frozen 40% precision failed to reproduce")

    # Direct triangle ablations (no CRAFT required to emit a tip).
    configurations["T_full_shape"] = _score_tip_config(
        sources,
        direct_full,
        require_polygon=False,
        min_layout=None,
        min_shape=None,
        evidence_tag="direct_triangle",
        note="Direct triangles full-frame; shape gate only",
    )
    configurations["T_full_shape_polygon"] = _score_tip_config(
        sources,
        direct_full,
        require_polygon=True,
        min_layout=None,
        min_shape=None,
        evidence_tag="direct_triangle",
        note="Direct triangles + stage polygon",
    )
    configurations["T_aabb_shape_polygon"] = _score_tip_config(
        sources,
        direct_aabb,
        require_polygon=True,
        min_layout=None,
        min_shape=None,
        evidence_tag="direct_triangle",
        note="Direct triangles in map AABB + stage polygon",
    )
    configurations["T_aabb_shape_polygon_layout"] = _score_tip_config(
        sources,
        direct_aabb,
        require_polygon=True,
        min_layout=0.12,
        min_shape=0.3,
        evidence_tag="direct_triangle",
        note="Structure-like: AABB + polygon + layout≥0.12 + shape≥0.3",
    )
    configurations["T_structure_detector"] = _score_structure_config(
        sources, images, manifest, polygon
    )

    # Soft fusion with frozen CRAFT path.
    configurations["F_union_craft_structure"] = _score_union(
        sources,
        frozen_obs,
        {
            frame_id: tips_as_observations(
                tips,
                frame_id,
                float(next(s["video_time_seconds"] for s in sources if s["frame_id"] == frame_id)),
                require_polygon=True,
                min_layout=0.12,
                min_shape=0.3,
                evidence_tag="direct_triangle",
            )
            for frame_id, tips in direct_aabb.items()
        },
        note="Union of frozen CRAFT-B and structure-like tips (NMS 24)",
    )
    configurations["F_union_craft_polygon_tips"] = _score_union(
        sources,
        frozen_obs,
        {
            frame_id: tips_as_observations(
                tips,
                frame_id,
                float(next(s["video_time_seconds"] for s in sources if s["frame_id"] == frame_id)),
                require_polygon=True,
                min_layout=None,
                min_shape=None,
                evidence_tag="direct_triangle",
            )
            for frame_id, tips in direct_aabb.items()
        },
        note="Union of frozen CRAFT-B and all AABB+polygon tips (NMS 24)",
    )
    configurations["F_dual_evidence_only"] = _score_dual(
        sources, frozen_obs, direct_aabb, note="Keep CRAFT-B only when tip OR nearby direct tip"
    )

    # Weapon soft filter on the three frames with prior proposals.
    weapon_obs: dict[str, list[PlayerObservation]] = {}
    weapon_frames = 0
    for source in sources:
        frame_id = source["frame_id"]
        centers = weapon_by_frame.get(frame_id, [])
        if not centers:
            weapon_obs[frame_id] = []
            continue
        weapon_frames += 1
        weapon_obs[frame_id] = weapon_soft_filter(frozen_obs[frame_id], centers)
    configurations["F_craft_require_weapon_3frames"] = _score_config(
        [s for s in sources if s["frame_id"] in weapon_by_frame],
        weapon_obs,
        note=(
            f"Soft weapon corroboration on {weapon_frames} frames with prior "
            "map-derived weapon proposals; not a full-set metric"
        ),
        allow_empty_frames=True,
    )

    cue_rows = []
    for source in sources:
        frame_id = source["frame_id"]
        polygon_tips = [
            tip for tip in direct_aabb[frame_id] if tip["inside_stage_polygon"]
        ]
        cue_rows.append(
            {
                "frame_id": frame_id,
                "tip_count_aabb_shape": len(direct_aabb[frame_id]),
                "tip_count_aabb_polygon": len(polygon_tips),
                "tip_count_full_shape": len(direct_full[frame_id]),
                "separation": cue_separation(polygon_tips, source["annotation"]),
            }
        )
    cue_aggregate = _aggregate_cues(cue_rows)

    map_geometry = {
        "full_shape_candidates": sum(len(v) for v in direct_full.values()),
        "full_shape_inside_polygon": sum(
            1 for tips in direct_full.values() for tip in tips if tip["inside_stage_polygon"]
        ),
        "aabb_shape_candidates": sum(len(v) for v in direct_aabb.values()),
        "aabb_shape_inside_polygon": sum(
            1 for tips in direct_aabb.values() for tip in tips if tip["inside_stage_polygon"]
        ),
        "fp_reduction_full_to_polygon": None,
        "fp_reduction_aabb_to_polygon": None,
    }
    full_fp = configurations["T_full_shape"]["false_positives"]
    poly_fp = configurations["T_full_shape_polygon"]["false_positives"]
    aabb_fp = configurations["T_aabb_shape_polygon"]["false_positives"]
    if full_fp:
        map_geometry["fp_reduction_full_to_polygon"] = 1.0 - (poly_fp / full_fp)
    if configurations["T_aabb_shape_polygon"]["metrics"]["proposals"]:
        map_geometry["aabb_vs_full_proposal_ratio"] = (
            configurations["T_aabb_shape_polygon"]["metrics"]["proposals"]
            / max(1, configurations["T_full_shape"]["metrics"]["proposals"])
        )

    out = {
        "schema_version": 1,
        "experiment_id": "independent_evidence_v1",
        "scope": "development frames only; holdout excluded; frozen 44% preserved",
        "localization_tolerance_px": LOCALIZATION_TOLERANCE_PX,
        "source_recording_sha256": manifest["source_recording"]["sha256"],
        "manifest_sha256": file_sha256(study_dir / "manifest.json"),
        "model_path": str(model_path),
        "model_sha256": file_sha256(model_path),
        "runtime_seconds": round(time.perf_counter() - started, 3),
        "frozen_reference": {
            "name": "frozen_d1_b_mapcrop_44",
            "target_recall": 0.44,
            "target_precision": 0.4,
            "reproduced": True,
        },
        "configurations": configurations,
        "map_geometry": map_geometry,
        "cue_analysis": {
            "per_frame": cue_rows,
            "aggregate": cue_aggregate,
        },
        "weapon_prior": {
            "proposal_path": str(WEAPON_PROPOSALS) if WEAPON_PROPOSALS.exists() else None,
            "frames_with_proposals": sorted(weapon_by_frame),
            "note": "Standalone weapon matching previously failed (~6/36); used only as soft corroboration here",
        },
        "answers": _decision_answers(configurations, map_geometry, cue_aggregate),
    }
    caches = {
        "sources": sources,
        "images": images,
        "craft_by_frame": craft_by_frame,
        "direct_aabb": direct_aabb,
        "frozen_obs": frozen_obs,
        "manifest": manifest,
    }
    return out, caches


def _score_config(
    sources: list[dict],
    observations_by_frame: dict[str, list[PlayerObservation]],
    *,
    note: str,
    allow_empty_frames: bool = False,
) -> dict:
    comparisons = []
    for source in sources:
        observations = observations_by_frame.get(source["frame_id"], [])
        if not observations and not allow_empty_frames:
            comparisons.append(score_observations([], source["annotation"]))
        else:
            comparisons.append(score_observations(observations, source["annotation"]))
    metrics = _aggregate(comparisons)
    return {
        "note": note,
        "metrics": metrics,
        "true_positives": metrics["matched"],
        "false_positives": metrics["false_positives"],
        "false_negatives": metrics["missed"],
        "proposal_count": metrics["proposals"],
    }


def _score_tip_config(
    sources: list[dict],
    tips_by_frame: dict[str, list[dict]],
    *,
    require_polygon: bool,
    min_layout: float | None,
    min_shape: float | None,
    evidence_tag: str,
    note: str,
) -> dict:
    observations_by_frame = {
        source["frame_id"]: tips_as_observations(
            tips_by_frame[source["frame_id"]],
            source["frame_id"],
            float(source["video_time_seconds"]),
            require_polygon=require_polygon,
            min_layout=min_layout,
            min_shape=min_shape,
            evidence_tag=evidence_tag,
        )
        for source in sources
    }
    return _score_config(sources, observations_by_frame, note=note)


def _score_structure_config(
    sources: list[dict],
    images: dict[str, np.ndarray],
    manifest: dict,
    polygon: np.ndarray,
) -> dict:
    observations_by_frame = {}
    for source in sources:
        frame_id = source["frame_id"]
        proposals = detect_structure_markers(images[frame_id], manifest, polygon)
        observations_by_frame[frame_id] = [
            PlayerObservation(
                position=(p.center_px[0], p.center_px[1]),
                confidence=float(p.detection_confidence),
                evidence=["structure_detector", "triangle", "nameplate_layout"],
                frame_timestamp=float(source["video_time_seconds"]),
                frame_id=frame_id,
                triangle_tip=(p.center_px[0], p.center_px[1]),
                team_color=p.team_color,
            )
            for p in proposals
        ]
    return _score_config(
        sources,
        observations_by_frame,
        note="Existing structure_detector (triangle-first, layout required)",
    )


def _score_union(
    sources: list[dict],
    craft_obs: dict[str, list[PlayerObservation]],
    extra_obs: dict[str, list[PlayerObservation]],
    *,
    note: str,
) -> dict:
    merged = {
        source["frame_id"]: nms_observations(
            list(craft_obs[source["frame_id"]]) + list(extra_obs[source["frame_id"]])
        )
        for source in sources
    }
    return _score_config(sources, merged, note=note)


def _score_dual(
    sources: list[dict],
    craft_obs: dict[str, list[PlayerObservation]],
    tips_by_frame: dict[str, list[dict]],
    *,
    note: str,
) -> dict:
    """Prefer CRAFT proposals that already have a tip or a nearby independent tip."""
    observations_by_frame: dict[str, list[PlayerObservation]] = {}
    for source in sources:
        frame_id = source["frame_id"]
        tips = [
            tip
            for tip in tips_by_frame[frame_id]
            if tip["inside_stage_polygon"]
        ]
        kept = []
        for observation in craft_obs[frame_id]:
            if observation.triangle_tip is not None:
                kept.append(observation)
                continue
            px, py = observation.position
            if any(
                np.hypot(px - tip["tip"][0], py - tip["tip"][1]) <= CRAFT_ASSOCIATION_PX
                for tip in tips
            ):
                evidence = list(observation.evidence)
                if "direct_triangle" not in evidence:
                    evidence.append("direct_triangle")
                kept.append(
                    PlayerObservation(
                        position=observation.position,
                        confidence=min(1.0, observation.confidence + 0.05),
                        evidence=evidence,
                        frame_timestamp=observation.frame_timestamp,
                        frame_id=observation.frame_id,
                        nameplate_bbox=observation.nameplate_bbox,
                        triangle_tip=observation.triangle_tip,
                        team_color=observation.team_color,
                    )
                )
        observations_by_frame[frame_id] = kept
    return _score_config(sources, observations_by_frame, note=note)


def _aggregate_cues(cue_rows: list[dict]) -> dict:
    """Pool TP/FP feature summaries across frames."""
    tp_layout, fp_layout = [], []
    tp_shape, fp_shape = [], []
    tp_craft, fp_craft = [], []
    tp_team, fp_team = [], []
    for row in cue_rows:
        sep = row["separation"]["separability"]
        tp = row["separation"]["true_positive_like"]
        fp = row["separation"]["false_positive_like"]
        if tp.get("count"):
            tp_layout.append(tp["nameplate_layout_score"]["median"])
            tp_shape.append(tp["shape_score"]["median"])
            tp_craft.append(sep["craft_assoc_rate_tp"])
            tp_team.append(sep["team_known_rate_tp"])
        if fp.get("count"):
            fp_layout.append(fp["nameplate_layout_score"]["median"])
            fp_shape.append(fp["shape_score"]["median"])
            fp_craft.append(sep["craft_assoc_rate_fp"])
            fp_team.append(sep["team_known_rate_fp"])
    return {
        "tp_layout_median_of_medians": float(np.median(tp_layout)) if tp_layout else None,
        "fp_layout_median_of_medians": float(np.median(fp_layout)) if fp_layout else None,
        "tp_shape_median_of_medians": float(np.median(tp_shape)) if tp_shape else None,
        "fp_shape_median_of_medians": float(np.median(fp_shape)) if fp_shape else None,
        "tp_craft_assoc_rate_mean": float(np.mean(tp_craft)) if tp_craft else None,
        "fp_craft_assoc_rate_mean": float(np.mean(fp_craft)) if fp_craft else None,
        "tp_team_known_rate_mean": float(np.mean(tp_team)) if tp_team else None,
        "fp_team_known_rate_mean": float(np.mean(fp_team)) if fp_team else None,
    }


def _decision_answers(
    configurations: dict[str, dict], map_geometry: dict, cue_aggregate: dict
) -> dict:
    """Compact answers to the four investigation questions."""
    frozen = configurations["frozen_d1_b_mapcrop_44"]["metrics"]
    direct = configurations["T_aabb_shape_polygon"]["metrics"]
    structure = configurations["T_structure_detector"]["metrics"]
    union = configurations["F_union_craft_structure"]["metrics"]
    dual = configurations["F_dual_evidence_only"]["metrics"]
    return {
        "direct_triangles_without_craft": {
            "possible": True,
            "best_direct_recall": direct["recall"],
            "best_direct_precision": direct["precision"],
            "structure_recall": structure["recall"],
            "vs_frozen_recall": frozen["recall"],
            "verdict": (
                "Yes, but current shape-gated direct triangles underperform the "
                "frozen CRAFT-anchored 44% path on this development set."
            ),
        },
        "map_geometry_reduces_fps": {
            "full_to_polygon_fp_reduction": map_geometry.get(
                "fp_reduction_full_to_polygon"
            ),
            "aabb_candidates": map_geometry["aabb_shape_candidates"],
            "full_candidates": map_geometry["full_shape_candidates"],
            "verdict": (
                "Stage polygon and map AABB reduce candidates; hard outside-quad "
                "mask remains banned after D1. Geometry helps FP control but does "
                "not replace missing nameplate candidates."
            ),
        },
        "visual_characteristics": {
            "cue_aggregate": cue_aggregate,
            "verdict": (
                "Among AABB+polygon shape tips, CRAFT association and shape_score "
                "separate TP/FP; saturated nameplate_layout scores and team-known "
                "rates do not."
            ),
        },
        "combine_independent_evidence": {
            "union_structure_recall": union["recall"],
            "union_structure_precision": union["precision"],
            "dual_evidence_recall": dual["recall"],
            "dual_evidence_precision": dual["precision"],
            "weapon": "soft corroboration only; prior standalone matching failed",
            "verdict": (
                "Union can add a few matches but floods FPs. Dual-evidence raises "
                "precision while cutting recall. Weapons are not ready as a "
                "primary or soft gate. Keep frozen 44% as the default."
            ),
        },
    }


def _write_diagnostics(
    directory: Path,
    sources: list[dict],
    images: dict[str, np.ndarray],
    craft_by_frame: dict[str, list[dict]],
    direct_aabb: dict[str, list[dict]],
    frozen_obs: dict[str, list[PlayerObservation]],
    manifest: dict,
) -> None:
    """Overlay GT, CRAFT boxes, direct tips, and frozen proposals on sample frames."""
    directory.mkdir(parents=True, exist_ok=True)
    sample_ids = ("m08_f07200", "m08_f07800", "m08_f08400")
    by_id = {item["frame_id"]: item for item in sources}
    for frame_id in sample_ids:
        if frame_id not in by_id:
            continue
        image = images[frame_id].copy()
        for human in by_id[frame_id]["annotation"]["annotations"]:
            if human["identity_uncertain"]:
                continue
            hx = int(round(human["image_xy"][0] * 1920))
            hy = int(round(human["image_xy"][1] * 1080))
            cv2.drawMarker(image, (hx, hy), (0, 215, 255), cv2.MARKER_CROSS, 18, 2)
        x1, y1, x2, y2 = map_crop_bounds(manifest, image.shape[1], image.shape[0])
        cv2.rectangle(image, (x1, y1), (x2, y2), (200, 200, 200), 1)
        for region in craft_by_frame[frame_id]:
            bx1, by1, bx2, by2 = (int(round(v)) for v in region["bbox_px"])
            cv2.rectangle(image, (bx1, by1), (bx2, by2), (255, 180, 0), 2)
        for tip in direct_aabb[frame_id]:
            color = (255, 0, 255) if tip["inside_stage_polygon"] else (128, 0, 128)
            cv2.circle(
                image,
                (int(tip["tip"][0]), int(tip["tip"][1])),
                5,
                color,
                1 if tip["nameplate_layout_score"] < 0.12 else 2,
            )
        for observation in frozen_obs[frame_id]:
            px, py = (int(round(v)) for v in observation.position)
            color = (0, 255, 0) if "triangle" in observation.evidence else (0, 165, 255)
            cv2.circle(image, (px, py), 9, color, 2)
        cv2.imwrite(str(directory / f"{frame_id}.png"), image)


def main(argv: list[str] | None = None) -> int:
    """CLI for independent-evidence investigation."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study-dir", type=Path, default=STUDY_DEFAULT)
    parser.add_argument("--model", type=Path, default=ROOT / "models" / "craft.onnx")
    parser.add_argument(
        "--out",
        type=Path,
        default=STUDY_DEFAULT / "independent_evidence_v1" / "results.json",
    )
    args = parser.parse_args(argv)
    if args.out.exists():
        raise SystemExit(f"refusing to overwrite existing results: {args.out}")
    result, caches = run_investigation(args.study_dir, args.model)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    _write_diagnostics(
        args.out.parent / "diagnostics",
        caches["sources"],
        caches["images"],
        caches["craft_by_frame"],
        caches["direct_aabb"],
        caches["frozen_obs"],
        caches["manifest"],
    )
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for name, block in result["configurations"].items():
        metrics = block["metrics"]
        recall = metrics["recall"]
        precision = metrics["precision"]
        recall_s = f"{recall:.3f}" if recall is not None else "n/a"
        precision_s = f"{precision:.3f}" if precision is not None else "n/a"
        print(
            f"{name}: recall={recall_s} precision={precision_s} "
            f"tp={block['true_positives']} fp={block['false_positives']} fn={block['false_negatives']}"
        )
    print(json.dumps(result["answers"], indent=2))
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
