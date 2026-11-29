"""Recover CRAFT-missed players via independent triangle + map geometry.

Preserves frozen D1 B_mapcrop (44%/40%) as the baseline. Recovery candidates are
generated without requiring CRAFT; CRAFT proximity is optional supporting
evidence only. Holdout stays sealed. Hard map masking stays off.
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
from tools.diagnostics.battlefront_player_markers_b1.independent_evidence_investigation import (
    CRAFT_ASSOCIATION_PX,
    NMS_PX,
    associate_craft_near_tips,
    nms_observations,
    scan_direct_triangles,
)
from tools.diagnostics.battlefront_player_markers_b1.review_server import (
    LOCALIZATION_TOLERANCE_PX,
    compare_annotations,
    file_sha256,
)
from tools.diagnostics.battlefront_player_markers_b1.structure_detector import (
    _load_stage_polygon,
)

ROOT = Path(__file__).resolve().parents[3]
SHAPE_THRESHOLDS = (0.0, 0.50, 0.65, 0.75, 0.83)
CRAFT_MISS_RADIUS_PX = 80.0
DIAG_FRAME_IDS = ("m08_f07200", "m08_f07800", "m08_f08400")


def human_centers(annotation: dict) -> list[dict]:
    """Certain ground-truth centers in source pixels."""
    rows = []
    for index, item in enumerate(annotation["annotations"]):
        if item["identity_uncertain"]:
            continue
        rows.append(
            {
                "human_index": index,
                "team": item.get("team"),
                "center_px": [
                    float(item["image_xy"][0] * 1920),
                    float(item["image_xy"][1] * 1080),
                ],
            }
        )
    return rows


def match_indices(
    proposals: list[tuple[float, float]],
    humans: list[dict],
    radius: float = LOCALIZATION_TOLERANCE_PX,
) -> tuple[set[int], set[int], list[tuple[int, int, float]]]:
    """One-to-one nearest-first matches within radius."""
    pairs = []
    for pi, (px, py) in enumerate(proposals):
        for hi, human in enumerate(humans):
            hx, hy = human["center_px"]
            dist = float(np.hypot(px - hx, py - hy))
            if dist <= radius:
                pairs.append((dist, pi, hi))
    pairs.sort()
    used_p: set[int] = set()
    used_h: set[int] = set()
    matches: list[tuple[int, int, float]] = []
    for dist, pi, hi in pairs:
        if pi in used_p or hi in used_h:
            continue
        used_p.add(pi)
        used_h.add(hi)
        matches.append((pi, hi, dist))
    return used_p, used_h, matches


def craft_candidate_near(
    human: dict, regions: list[dict], radius: float = CRAFT_MISS_RADIUS_PX
) -> tuple[bool, float | None]:
    """Whether any CRAFT box bottom-center is near the human tip location."""
    hx, hy = human["center_px"]
    best = None
    for region in regions:
        x1, _y1, x2, y2 = region["bbox_px"]
        cx = (x1 + x2) / 2.0
        # Nameplate sits above tip; compare to estimated tip under box and to box bottom.
        dist_bottom = float(np.hypot(hx - cx, hy - y2))
        dist_est = float(np.hypot(hx - cx, hy - (y2 + 22.0)))
        dist = min(dist_bottom, dist_est)
        if best is None or dist < best:
            best = dist
    return bool(best is not None and best <= radius), best


def baseline_match_state(
    observations: list[PlayerObservation], humans: list[dict]
) -> dict:
    """Partition humans into matched vs missed under the frozen baseline."""
    props = [obs.position for obs in observations]
    matched_p, matched_h, matches = match_indices(props, humans)
    missed = [humans[i] for i in range(len(humans)) if i not in matched_h]
    return {
        "matched_proposal_indices": sorted(matched_p),
        "matched_human_indices": sorted(matched_h),
        "matches": [
            {
                "proposal_index": pi,
                "human_index": humans[hi]["human_index"],
                "distance_px": dist,
            }
            for pi, hi, dist in matches
        ],
        "missed_humans": missed,
    }


def recovery_candidates(
    tips: list[dict],
    *,
    min_shape: float,
    require_polygon: bool = True,
    craft_bonus: float = 0.08,
) -> list[PlayerObservation]:
    """Build independent recovery proposals from triangle + map geometry."""
    observations = []
    for tip in tips:
        if require_polygon and not tip["inside_stage_polygon"]:
            continue
        if tip["shape_score"] < min_shape:
            continue
        evidence = ["recovery_triangle", "triangle", "stage_polygon"]
        confidence = float(tip["shape_score"])
        if tip.get("craft_associated"):
            evidence.append("craft_proximity_soft")
            confidence = min(1.0, confidence + craft_bonus)
        observations.append(
            PlayerObservation(
                position=(tip["tip"][0], tip["tip"][1]),
                confidence=confidence,
                evidence=evidence,
                frame_timestamp=0.0,
                frame_id="",
                triangle_tip=(tip["tip"][0], tip["tip"][1]),
                team_color=tip.get("team_color", "unknown"),
            )
        )
    return observations


def additive_proposals(
    baseline: list[PlayerObservation],
    recovery: list[PlayerObservation],
    *,
    suppress_radius: float = NMS_PX,
) -> list[PlayerObservation]:
    """Keep recovery tips that are not duplicates of baseline proposals."""
    added = []
    for observation in sorted(recovery, key=lambda item: item.confidence, reverse=True):
        if any(
            np.hypot(
                observation.position[0] - prior.position[0],
                observation.position[1] - prior.position[1],
            )
            <= suppress_radius
            for prior in baseline
        ):
            continue
        if any(
            np.hypot(
                observation.position[0] - prior.position[0],
                observation.position[1] - prior.position[1],
            )
            <= suppress_radius
            for prior in added
        ):
            continue
        added.append(observation)
    return added


def score_recovery_against_misses(
    added: list[PlayerObservation],
    missed_humans: list[dict],
    all_humans: list[dict],
) -> dict:
    """Measure recoveries on the missed set and new FPs on the full set."""
    if not added:
        return {
            "recovery_proposals": 0,
            "missed_recovered": 0,
            "missed_total": len(missed_humans),
            "new_false_positives": 0,
            "recovered_human_indices": [],
            "localization_errors_px": [],
        }
    props = [obs.position for obs in added]
    _mp, matched_missed, matches = match_indices(props, missed_humans)
    # FP among additive proposals: unmatched to any certain human.
    _ap, matched_all, _ = match_indices(props, all_humans)
    new_fp = len(added) - len(matched_all)
    return {
        "recovery_proposals": len(added),
        "missed_recovered": len(matched_missed),
        "missed_total": len(missed_humans),
        "new_false_positives": new_fp,
        "recovered_human_indices": [
            missed_humans[hi]["human_index"] for _pi, hi, _d in matches
        ],
        "localization_errors_px": [dist for _pi, _hi, dist in matches],
    }


def run_recovery_experiment(study_dir: Path, model_path: Path) -> dict:
    """Enumerate CRAFT misses and score independent triangle recoveries."""
    manifest = json.loads((study_dir / "manifest.json").read_text(encoding="utf-8"))
    polygon = _load_stage_polygon(manifest)
    sources = _development_sources(study_dir)
    network = cv2.dnn.readNetFromONNX(str(model_path))
    started = time.perf_counter()

    frames = []
    baseline_comparisons = []
    for source in sources:
        frame_id = source["frame_id"]
        stamp = float(source["video_time_seconds"])
        image_path = study_dir / source["image_path"]
        if file_sha256(image_path) != source["image_sha256"]:
            raise ValueError(f"source frame hash mismatch: {frame_id}")
        image = cv2.imread(str(image_path))
        if image is None:
            raise ValueError(f"unreadable frame: {frame_id}")
        regions, _ = craft_regions_map_cropped(
            image, network, manifest, mask_outside_quad=False, max_side=1280
        )
        regions = _filter_map_nameplates(regions, manifest, polygon)
        baseline = detect_craft_geometric(
            image, regions, frame_id, stamp, manifest, polygon
        )
        for observation in baseline:
            observation.frame_id = frame_id
            observation.frame_timestamp = stamp
        comparison = compare_annotations(
            _observations_as_candidates(baseline), source["annotation"]
        )
        baseline_comparisons.append(comparison)
        humans = human_centers(source["annotation"])
        state = baseline_match_state(baseline, humans)
        craft_misses = []
        localization_misses = []
        for human in state["missed_humans"]:
            near, dist = craft_candidate_near(human, regions)
            row = {**human, "nearest_craft_dist_px": dist, "craft_candidate_near": near}
            if near:
                localization_misses.append(row)
            else:
                craft_misses.append(row)
        tips = scan_direct_triangles(
            image, manifest, polygon, restrict_to_map_aabb=True
        )
        tips = associate_craft_near_tips(tips, regions, max_dist=CRAFT_ASSOCIATION_PX)
        frames.append(
            {
                "frame_id": frame_id,
                "video_time_seconds": stamp,
                "image": image,
                "regions": regions,
                "baseline": baseline,
                "comparison": comparison,
                "humans": humans,
                "missed_humans": state["missed_humans"],
                "craft_generation_misses": craft_misses,
                "localization_or_competition_misses": localization_misses,
                "tips": tips,
                "annotation": source["annotation"],
            }
        )

    baseline_metrics = _aggregate(baseline_comparisons)
    if round(baseline_metrics["recall"], 3) != 0.44 or round(
        baseline_metrics["precision"], 3
    ) != 0.4:
        raise RuntimeError(
            f"baseline not reproduced: R={baseline_metrics['recall']} "
            f"P={baseline_metrics['precision']}"
        )

    miss_inventory = {
        "baseline_false_negatives": sum(len(f["missed_humans"]) for f in frames),
        "craft_generation_misses": sum(
            len(f["craft_generation_misses"]) for f in frames
        ),
        "localization_or_competition_misses": sum(
            len(f["localization_or_competition_misses"]) for f in frames
        ),
        "certain_humans": sum(len(f["humans"]) for f in frames),
        "per_frame": [
            {
                "frame_id": f["frame_id"],
                "missed": len(f["missed_humans"]),
                "craft_generation_misses": len(f["craft_generation_misses"]),
                "localization_or_competition_misses": len(
                    f["localization_or_competition_misses"]
                ),
                "craft_regions": len(f["regions"]),
                "triangle_aabb_polygon": sum(
                    1 for tip in f["tips"] if tip["inside_stage_polygon"]
                ),
            }
            for f in frames
        ],
    }

    configurations: dict[str, dict] = {
        "baseline_frozen_d1_b_mapcrop": {
            "note": "Frozen D1 B_mapcrop; not modified",
            "metrics": baseline_metrics,
            "true_positives": baseline_metrics["matched"],
            "false_positives": baseline_metrics["false_positives"],
            "false_negatives": baseline_metrics["missed"],
            "recovery": {
                "missed_recovered": 0,
                "new_false_positives": 0,
                "recovery_proposals": 0,
            },
        }
    }

    for min_shape in SHAPE_THRESHOLDS:
        for soft_craft_only in (False, True):
            name = f"R_shape_ge_{min_shape:.2f}" + (
                "_soft_craft" if soft_craft_only else ""
            )
            configurations[name] = _evaluate_recovery_config(
                frames,
                min_shape=min_shape,
                soft_craft_only=soft_craft_only,
                note=(
                    f"Additive AABB+polygon triangles with shape>={min_shape}"
                    + ("; require soft CRAFT proximity" if soft_craft_only else "")
                ),
            )

    # Best additive recovery by recovered misses, then by fused precision, then recall.
    recovery_names = [k for k in configurations if k.startswith("R_")]
    best_name = max(
        recovery_names,
        key=lambda key: (
            configurations[key]["recovery"]["missed_recovered"],
            configurations[key]["metrics"]["precision"] or 0.0,
            configurations[key]["metrics"]["recall"] or 0.0,
        ),
    )

    # Also pick best that does not destroy precision (precision >= baseline - 0.02).
    precision_safe = [
        name
        for name in recovery_names
        if (configurations[name]["metrics"]["precision"] or 0.0)
        >= baseline_metrics["precision"] - 0.02
        and configurations[name]["metrics"]["recall"] > baseline_metrics["recall"]
    ]
    best_precision_safe = (
        max(
            precision_safe,
            key=lambda key: (
                configurations[key]["metrics"]["recall"],
                configurations[key]["metrics"]["precision"] or 0.0,
            ),
        )
        if precision_safe
        else None
    )

    answers = {
        "how_many_missed_recovered": {
            "best_config": best_name,
            "missed_recovered": configurations[best_name]["recovery"]["missed_recovered"],
            "missed_total": miss_inventory["baseline_false_negatives"],
            "craft_generation_misses_recovered": configurations[best_name]["recovery"].get(
                "craft_generation_misses_recovered"
            ),
        },
        "how_many_new_false_detections": {
            "best_config": best_name,
            "new_false_positives_additive": configurations[best_name]["recovery"][
                "new_false_positives"
            ],
            "baseline_false_positives": baseline_metrics["false_positives"],
            "fused_false_positives": configurations[best_name]["false_positives"],
        },
        "improve_recall_without_destroying_precision": {
            "baseline_recall": baseline_metrics["recall"],
            "baseline_precision": baseline_metrics["precision"],
            "best_overall": {
                "config": best_name,
                "recall": configurations[best_name]["metrics"]["recall"],
                "precision": configurations[best_name]["metrics"]["precision"],
            },
            "best_precision_safe": (
                {
                    "config": best_precision_safe,
                    "recall": configurations[best_precision_safe]["metrics"]["recall"],
                    "precision": configurations[best_precision_safe]["metrics"][
                        "precision"
                    ],
                }
                if best_precision_safe
                else None
            ),
            "verdict": (
                f"Found precision-safe recall gain via {best_precision_safe}."
                if best_precision_safe
                else "No recovery config improves recall while keeping precision within 2 pp of baseline."
            ),
        },
    }

    result = {
        "schema_version": 1,
        "experiment_id": "craft_miss_recovery_v1",
        "scope": "development only; holdout excluded; baseline frozen",
        "localization_tolerance_px": LOCALIZATION_TOLERANCE_PX,
        "craft_miss_radius_px": CRAFT_MISS_RADIUS_PX,
        "craft_proximity_soft_px": CRAFT_ASSOCIATION_PX,
        "shape_thresholds": list(SHAPE_THRESHOLDS),
        "source_recording_sha256": manifest["source_recording"]["sha256"],
        "manifest_sha256": file_sha256(study_dir / "manifest.json"),
        "model_sha256": file_sha256(model_path),
        "runtime_seconds": round(time.perf_counter() - started, 3),
        "baseline_reproduced": True,
        "miss_inventory": miss_inventory,
        "configurations": {
            name: _strip_frame_images(block) for name, block in configurations.items()
        },
        "best_recovery_config": best_name,
        "best_precision_safe_config": best_precision_safe,
        "answers": answers,
    }
    return result, frames, manifest


def _evaluate_recovery_config(
    frames: list[dict],
    *,
    min_shape: float,
    soft_craft_only: bool,
    note: str,
) -> dict:
    """Score one additive recovery configuration and its fused detector."""
    fused_comparisons = []
    recovered_total = 0
    new_fp_total = 0
    recovery_props_total = 0
    craft_gen_recovered = 0
    craft_gen_total = 0
    per_frame = []
    loc_errors: list[float] = []
    for frame in frames:
        recovery = recovery_candidates(
            frame["tips"], min_shape=min_shape, require_polygon=True
        )
        if soft_craft_only:
            recovery = [
                obs for obs in recovery if "craft_proximity_soft" in obs.evidence
            ]
        for observation in recovery:
            observation.frame_id = frame["frame_id"]
            observation.frame_timestamp = frame["video_time_seconds"]
        added = additive_proposals(frame["baseline"], recovery)
        miss_score = score_recovery_against_misses(
            added, frame["missed_humans"], frame["humans"]
        )
        recovered_total += miss_score["missed_recovered"]
        new_fp_total += miss_score["new_false_positives"]
        recovery_props_total += miss_score["recovery_proposals"]
        loc_errors.extend(miss_score["localization_errors_px"])

        craft_gen_ids = {
            item["human_index"] for item in frame["craft_generation_misses"]
        }
        craft_gen_total += len(craft_gen_ids)
        craft_gen_recovered += sum(
            1
            for human_index in miss_score["recovered_human_indices"]
            if human_index in craft_gen_ids
        )

        fused = nms_observations(list(frame["baseline"]) + list(added), radius=NMS_PX)
        comparison = compare_annotations(
            _observations_as_candidates(fused), frame["annotation"]
        )
        fused_comparisons.append(comparison)
        per_frame.append(
            {
                "frame_id": frame["frame_id"],
                "recovery": miss_score,
                "fused": {
                    "matched": comparison["matched_markers"],
                    "false_positives": comparison["false_positives"],
                    "missed": comparison["missed_markers"],
                    "proposals": comparison["computer_proposals"],
                },
            }
        )
    metrics = _aggregate(fused_comparisons)
    err = np.asarray(loc_errors, dtype=np.float64) if loc_errors else np.asarray([])
    return {
        "note": note,
        "min_shape": min_shape,
        "soft_craft_only": soft_craft_only,
        "metrics": metrics,
        "true_positives": metrics["matched"],
        "false_positives": metrics["false_positives"],
        "false_negatives": metrics["missed"],
        "recovery": {
            "missed_recovered": recovered_total,
            "new_false_positives": new_fp_total,
            "recovery_proposals": recovery_props_total,
            "craft_generation_misses_recovered": craft_gen_recovered,
            "craft_generation_misses_total": craft_gen_total,
            "localization_error_px": {
                "count": int(err.size),
                "mean": float(err.mean()) if err.size else None,
                "median": float(np.median(err)) if err.size else None,
            },
        },
        "frames": per_frame,
    }


def _strip_frame_images(block: dict) -> dict:
    """Configurations are already image-free; identity helper for typing clarity."""
    return block


def _write_diagnostics(
    directory: Path,
    frames: list[dict],
    best_name: str,
    best_block: dict,
    manifest: dict,
) -> None:
    """Overlay missed GT, CRAFT boxes, recovery tips, and fused accepts."""
    directory.mkdir(parents=True, exist_ok=True)
    by_id = {frame["frame_id"]: frame for frame in frames}
    min_shape = best_block["min_shape"]
    soft_craft_only = best_block["soft_craft_only"]
    for frame_id in DIAG_FRAME_IDS:
        frame = by_id.get(frame_id)
        if frame is None:
            continue
        image = frame["image"].copy()
        for human in frame["humans"]:
            hx, hy = (int(round(v)) for v in human["center_px"])
            missed = any(
                item["human_index"] == human["human_index"]
                for item in frame["missed_humans"]
            )
            color = (0, 0, 255) if missed else (0, 215, 255)
            cv2.drawMarker(image, (hx, hy), color, cv2.MARKER_CROSS, 18, 2)
        for region in frame["regions"]:
            x1, y1, x2, y2 = (int(round(v)) for v in region["bbox_px"])
            cv2.rectangle(image, (x1, y1), (x2, y2), (255, 180, 0), 2)
        recovery = recovery_candidates(
            frame["tips"], min_shape=min_shape, require_polygon=True
        )
        if soft_craft_only:
            recovery = [
                obs for obs in recovery if "craft_proximity_soft" in obs.evidence
            ]
        added = additive_proposals(frame["baseline"], recovery)
        for tip in frame["tips"]:
            if not tip["inside_stage_polygon"]:
                continue
            color = (180, 0, 180)
            cv2.circle(
                image, (int(tip["tip"][0]), int(tip["tip"][1])), 4, color, 1
            )
        for observation in added:
            px, py = (int(round(v)) for v in observation.position)
            cv2.circle(image, (px, py), 8, (0, 255, 0), 2)
        for observation in frame["baseline"]:
            px, py = (int(round(v)) for v in observation.position)
            cv2.circle(image, (px, py), 6, (0, 165, 255), 1)
        cv2.imwrite(str(directory / f"{frame_id}_{best_name}.png"), image)
        meta = {
            "frame_id": frame_id,
            "configuration": best_name,
            "legend": {
                "gold_cross": "matched GT",
                "red_cross": "missed GT",
                "blue_box": "CRAFT nameplate",
                "magenta_dot": "polygon triangle tip",
                "orange_circle": "baseline proposal",
                "green_circle": "additive recovery proposal",
            },
            "missed_humans": frame["missed_humans"],
            "craft_generation_misses": frame["craft_generation_misses"],
        }
        (directory / f"{frame_id}_{best_name}.json").write_text(
            json.dumps(meta, indent=2) + "\n", encoding="utf-8"
        )


def main(argv: list[str] | None = None) -> int:
    """CLI for CRAFT-miss recovery."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study-dir", type=Path, default=STUDY_DEFAULT)
    parser.add_argument("--model", type=Path, default=ROOT / "models" / "craft.onnx")
    parser.add_argument(
        "--out",
        type=Path,
        default=STUDY_DEFAULT / "craft_miss_recovery_v1" / "results.json",
    )
    args = parser.parse_args(argv)
    if args.out.exists():
        raise SystemExit(f"refusing to overwrite existing results: {args.out}")
    result, frames, manifest = run_recovery_experiment(args.study_dir, args.model)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    best_name = result["best_recovery_config"]
    _write_diagnostics(
        args.out.parent / "diagnostics",
        frames,
        best_name,
        result["configurations"][best_name],
        manifest,
    )
    # Drop non-serializable image arrays before write (already not in result).
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(
        "baseline:",
        result["configurations"]["baseline_frozen_d1_b_mapcrop"]["metrics"]["recall"],
        result["configurations"]["baseline_frozen_d1_b_mapcrop"]["metrics"]["precision"],
    )
    print("miss_inventory:", json.dumps(result["miss_inventory"], indent=2)[:800])
    for name, block in result["configurations"].items():
        if name == "baseline_frozen_d1_b_mapcrop":
            continue
        metrics = block["metrics"]
        recovery = block["recovery"]
        print(
            f"{name}: fused R={metrics['recall']:.3f} P={metrics['precision']:.3f} "
            f"recovered={recovery['missed_recovered']}/{recovery.get('missed_total', result['miss_inventory']['baseline_false_negatives'])} "
            f"new_fp={recovery['new_false_positives']} props={recovery['recovery_proposals']}"
        )
    print("answers:", json.dumps(result["answers"], indent=2))
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
