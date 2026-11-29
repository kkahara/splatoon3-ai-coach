"""D2: expanded geometric triangle search around map-cropped CRAFT candidates.

Ablations change one major geometric factor at a time. Temporal filtering and
hard map masking are intentionally excluded. Holdout frames are not used.
"""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import asdict, dataclass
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
    _team_color_support,
    _triangle_mask,
)

ROOT = Path(__file__).resolve().parents[3]
DIAG_FRAME_IDS = ("m08_f07200", "m08_f07800", "m08_f08400")


@dataclass(frozen=True)
class TriangleSearchConfig:
    """Coordinate-relative search window below a nameplate box."""

    x_pad: int = 48
    y_above: int = 4
    y_below: int = 72


@dataclass(frozen=True)
class TriangleShapeConfig:
    """Downward-triangle geometry tolerances."""

    width_min: int = 7
    width_max: int = 38
    height_min: int = 7
    height_max: int = 30
    approx_eps: float = 0.08
    top_width_over_height: tuple[float, float] = (0.65, 1.7)
    tip_min_vertical_fraction: float = 0.45
    shape_score_min: float = 0.0
    allow_quad_approx: bool = False


BASELINE_SEARCH = TriangleSearchConfig()
BASELINE_SHAPE = TriangleShapeConfig()


def triangle_geometry_with_config(
    contour: np.ndarray, shape: TriangleShapeConfig
) -> tuple[list[float], list[int], float] | None:
    """Score a downward triangle tip under explicit shape tolerances."""
    x, y, width, height = cv2.boundingRect(contour)
    if not (shape.width_min <= width <= shape.width_max):
        return None
    if not (shape.height_min <= height <= shape.height_max):
        return None
    polygon = cv2.approxPolyDP(
        contour, shape.approx_eps * cv2.arcLength(contour, True), True
    )
    vertices = polygon.reshape(-1, 2)
    if len(vertices) == 3:
        usable = vertices
    elif shape.allow_quad_approx and len(vertices) == 4:
        usable = _quad_to_triangle_vertices(vertices)
        if usable is None:
            return None
    else:
        return None
    bottom_y = int(usable[:, 1].max())
    bottom_vertices = usable[usable[:, 1] == bottom_y]
    if len(bottom_vertices) != 1:
        return None
    tip = bottom_vertices[0]
    top_vertices = usable[usable[:, 1] != bottom_y]
    if len(top_vertices) < 2:
        return None
    top_width = float(abs(top_vertices[:, 0].max() - top_vertices[:, 0].min()))
    lo, hi = shape.top_width_over_height
    if not lo <= top_width / max(height, 1) <= hi:
        return None
    if bottom_y - int(top_vertices[:, 1].max()) < shape.tip_min_vertical_fraction * height:
        return None
    contour_area = cv2.contourArea(contour)
    triangle_area = max(1.0, top_width * height / 2)
    fill_ratio = contour_area / triangle_area
    shape_score = float(np.clip(1.0 - abs(fill_ratio - 1.0), 0.0, 1.0))
    if shape_score < shape.shape_score_min:
        return None
    return [float(tip[0]), float(tip[1])], [x, y, width, height], shape_score


def _quad_to_triangle_vertices(vertices: np.ndarray) -> np.ndarray | None:
    """Collapse a near-triangle quad by dropping the shortest top edge vertex pair."""
    order = np.argsort(vertices[:, 1])
    top = vertices[order[:2]]
    bottom = vertices[order[2:]]
    if len(bottom) != 2:
        return None
    # Prefer the lower of the two bottom points as tip.
    tip = bottom[np.argmax(bottom[:, 1])]
    return np.vstack([top, tip])


def search_roi(
    bbox: list[float], search: TriangleSearchConfig, image_shape: tuple[int, ...]
) -> tuple[int, int, int, int]:
    """Return clipped ROI bounds relative to a nameplate box."""
    x1, _y1, x2, y2 = (int(round(value)) for value in bbox)
    center_x = (x1 + x2) // 2
    left = max(0, center_x - search.x_pad)
    right = min(image_shape[1], center_x + search.x_pad)
    top = max(0, y2 - search.y_above)
    bottom = min(image_shape[0], y2 + search.y_below)
    return left, top, right, bottom


def search_triangle_configured(
    image: np.ndarray,
    bbox: list[float],
    manifest: dict,
    polygon: np.ndarray,
    search: TriangleSearchConfig,
    shape: TriangleShapeConfig,
    *,
    require_team: bool = False,
) -> dict | None:
    """Search below a nameplate with explicit window and shape settings."""
    left, top, right, bottom = search_roi(bbox, search, image.shape)
    if right - left < 8 or bottom - top < 8:
        return None
    x1, y1, x2, y2 = (float(value) for value in bbox)
    center_x = (x1 + x2) / 2.0
    mask = _triangle_mask(image)
    roi_mask = mask[top:bottom, left:right]
    contours, _ = cv2.findContours(roi_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    transform = _registration_transform(manifest)
    candidates = []
    best = None
    for contour in contours:
        shifted = contour + np.array([[[left, top]]], dtype=contour.dtype)
        geometry = triangle_geometry_with_config(shifted, shape)
        if geometry is None:
            continue
        tip, tip_bbox, shape_score = geometry
        if tip[1] < y2 - 2:
            continue
        if not _inside_registered_polygon(tip, transform, polygon):
            continue
        distance = abs(tip[0] - center_x) + abs(tip[1] - y2)
        record = {
            "tip": [float(tip[0]), float(tip[1])],
            "bbox_px": [int(v) for v in tip_bbox],
            "shape_score": float(shape_score),
            "distance": float(distance),
        }
        candidates.append(record)
        if best is None or distance < best["distance"]:
            best = record
    if best is None:
        return None
    color_ref = manifest["color_reference"]
    team, _support, team_confidence = _team_color_support(
        image, best["tip"], color_ref["ally_h"], color_ref["opponent_h"]
    )
    if require_team and team == "unknown":
        return None
    return {
        "tip": (best["tip"][0], best["tip"][1]),
        "shape_score": best["shape_score"],
        "team": team,
        "team_confidence": float(team_confidence),
        "candidates": candidates,
        "search_roi": [left, top, right, bottom],
    }


def detect_with_geometry(
    image: np.ndarray,
    regions: list[dict],
    frame_id: str,
    timestamp: float,
    manifest: dict,
    polygon: np.ndarray,
    search: TriangleSearchConfig,
    shape: TriangleShapeConfig,
    *,
    require_team: bool = False,
    use_team_evidence: bool = True,
    use_legacy_search: bool = False,
) -> tuple[list[PlayerObservation], dict]:
    """Build observations and per-frame triangle diagnostics."""
    if use_legacy_search:
        observations = detect_craft_geometric(
            image, regions, frame_id, timestamp, manifest, polygon
        )
        confirmed = sum(1 for item in observations if "triangle" in item.evidence)
        return observations, {
            "craft_candidates": len(regions),
            "triangle_candidates": confirmed,
            "triangle_confirmations": confirmed,
            "triangle_confirmation_rate": confirmed / len(regions) if regions else None,
        }

    observations: list[PlayerObservation] = []
    triangle_candidate_count = 0
    confirmed = 0
    for region in regions:
        bbox = [float(v) for v in region["bbox_px"]]
        found = search_triangle_configured(
            image,
            bbox,
            manifest,
            polygon,
            search,
            shape,
            require_team=require_team,
        )
        evidence = ["nameplate"]
        team = "unknown"
        tip = None
        if found is None:
            position = nameplate_position_estimate(bbox)
            confidence = 0.55 * float(region["confidence"])
        else:
            triangle_candidate_count += len(found["candidates"])
            confirmed += 1
            tip = found["tip"]
            position = tip
            evidence.append("triangle")
            team = found["team"]
            confidence = 0.45 * float(region["confidence"]) + 0.55 * found["shape_score"]
            if use_team_evidence and team != "unknown":
                evidence.append("team_color")
            elif not use_team_evidence:
                team = "unknown"
        observations.append(
            PlayerObservation(
                position=position,
                confidence=float(confidence),
                evidence=evidence,
                frame_timestamp=timestamp,
                frame_id=frame_id,
                nameplate_bbox=bbox,
                triangle_tip=tip,
                team_color=team,
            )
        )
    stats = {
        "craft_candidates": len(regions),
        "triangle_candidates": triangle_candidate_count,
        "triangle_confirmations": confirmed,
        "triangle_confirmation_rate": confirmed / len(regions) if regions else None,
    }
    return observations, stats


def d2_configurations() -> dict[str, dict]:
    """Named ablations with one major geometric change each where possible."""
    return {
        "A_d1_baseline": {
            "search": BASELINE_SEARCH,
            "shape": BASELINE_SHAPE,
            "require_team": False,
            "use_team_evidence": True,
            "use_legacy_search": True,
            "note": "D1 B_mapcrop: map-crop CRAFT + existing geometry (exact path)",
        },
        "B_expand_vertical": {
            "search": TriangleSearchConfig(x_pad=48, y_above=4, y_below=120),
            "shape": BASELINE_SHAPE,
            "require_team": False,
            "use_team_evidence": True,
            "use_legacy_search": False,
            "note": "Same width; deeper vertical search (72 → 120)",
        },
        "C_expand_vertical_horizontal": {
            "search": TriangleSearchConfig(x_pad=80, y_above=6, y_below=120),
            "shape": BASELINE_SHAPE,
            "require_team": False,
            "use_team_evidence": True,
            "use_legacy_search": False,
            "note": "Wider and deeper search (x_pad 48→80, y_below 120)",
        },
        "D_expand_relaxed_shape": {
            "search": TriangleSearchConfig(x_pad=80, y_above=6, y_below=120),
            "shape": TriangleShapeConfig(
                width_min=5,
                width_max=48,
                height_min=5,
                height_max=40,
                approx_eps=0.12,
                top_width_over_height=(0.45, 2.2),
                tip_min_vertical_fraction=0.30,
                shape_score_min=0.0,
                allow_quad_approx=True,
            ),
            "require_team": False,
            "use_team_evidence": True,
            "use_legacy_search": False,
            "note": "C window + relaxed triangle shape / quad approx",
        },
        "E_best_with_team": {
            "search": None,  # filled after ranking
            "shape": None,
            "require_team": False,
            "use_team_evidence": True,
            "use_legacy_search": False,
            "note": "Best of A–D with team evidence recorded when known",
        },
        "E_best_without_team": {
            "search": None,
            "shape": None,
            "require_team": False,
            "use_team_evidence": False,
            "use_legacy_search": False,
            "note": "Best of A–D without team evidence on the observation",
        },
        "E_best_require_team": {
            "search": None,
            "shape": None,
            "require_team": True,
            "use_team_evidence": True,
            "use_legacy_search": False,
            "note": "Best of A–D but reject tips without team-color vote",
        },
    }


def run_d2_experiment(
    study_dir: Path,
    model_path: Path,
    *,
    write_diagnostics: bool = True,
) -> dict:
    """Run D2 ablations on map-cropped CRAFT candidates."""
    manifest = json.loads((study_dir / "manifest.json").read_text(encoding="utf-8"))
    polygon = _load_stage_polygon(manifest)
    sources = _development_sources(study_dir)
    network = cv2.dnn.readNetFromONNX(str(model_path))
    started = time.perf_counter()

    # Cache map-cropped CRAFT once (D1 declared settings).
    craft_by_frame: dict[str, list[dict]] = {}
    images: dict[str, np.ndarray] = {}
    for source in sources:
        image_path = study_dir / source["image_path"]
        if file_sha256(image_path) != source["image_sha256"]:
            raise ValueError(f"source frame hash mismatch: {source['frame_id']}")
        image = cv2.imread(str(image_path))
        if image is None:
            raise ValueError(f"unreadable frame: {source['frame_id']}")
        regions, _bounds = craft_regions_map_cropped(
            image,
            network,
            manifest,
            mask_outside_quad=False,
            max_side=1280,
        )
        regions = _filter_map_nameplates(regions, manifest, polygon)
        craft_by_frame[source["frame_id"]] = regions
        images[source["frame_id"]] = image

    configs = d2_configurations()
    primary = ["A_d1_baseline", "B_expand_vertical", "C_expand_vertical_horizontal", "D_expand_relaxed_shape"]
    results: dict[str, dict] = {}
    for name in primary:
        spec = configs[name]
        results[name] = _evaluate_configuration(
            name,
            sources,
            images,
            craft_by_frame,
            manifest,
            polygon,
            spec["search"],
            spec["shape"],
            require_team=spec["require_team"],
            use_team_evidence=spec["use_team_evidence"],
            use_legacy_search=bool(spec["use_legacy_search"]),
            note=spec["note"],
        )

    best_name = max(
        primary, key=lambda key: (results[key]["metrics"]["recall"], results[key]["metrics"]["precision"])
    )
    best_search = configs[best_name]["search"]
    best_shape = configs[best_name]["shape"]
    best_legacy = bool(configs[best_name]["use_legacy_search"])
    for name in ("E_best_with_team", "E_best_without_team", "E_best_require_team"):
        spec = configs[name]
        # Team ablations always go through the configurable path so evidence
        # flags can vary; when A wins, reuse baseline window/shape values.
        results[name] = _evaluate_configuration(
            name,
            sources,
            images,
            craft_by_frame,
            manifest,
            polygon,
            best_search,
            best_shape,
            require_team=spec["require_team"],
            use_team_evidence=spec["use_team_evidence"],
            use_legacy_search=False if name != "E_best_with_team" else best_legacy,
            note=f"{spec['note']} (base={best_name})",
        )

    runtime_s = time.perf_counter() - started
    out_dir = study_dir / "craft_d2_geometry_v1"
    if write_diagnostics:
        _write_diagnostics(
            out_dir / "diagnostics",
            sources,
            images,
            craft_by_frame,
            manifest,
            polygon,
            best_name,
            best_search,
            best_shape,
            results[best_name],
        )

    baseline = results["A_d1_baseline"]["metrics"]
    if abs(baseline["recall"] - 0.44) > 1e-9 or abs(baseline["precision"] - 0.4) > 1e-9:
        # Allow tiny float noise but flag larger drift.
        if round(baseline["recall"], 3) != 0.44 or round(baseline["precision"], 3) != 0.4:
            raise RuntimeError(
                f"D1 baseline not reproduced: recall={baseline['recall']} precision={baseline['precision']}"
            )

    return {
        "schema_version": 1,
        "experiment_id": "craft_d2_geometry_v1",
        "scope": "completed development frames only; holdout excluded; no temporal filter",
        "source_recording_sha256": manifest["source_recording"]["sha256"],
        "manifest_sha256": file_sha256(study_dir / "manifest.json"),
        "model_path": str(model_path),
        "model_sha256": file_sha256(model_path),
        "d1_candidate_settings": {
            "map_crop": True,
            "mask_outside_quad": False,
            "max_side": 1280,
        },
        "localization_tolerance_px": LOCALIZATION_TOLERANCE_PX,
        "runtime_seconds": round(runtime_s, 3),
        "best_of_A_to_D": best_name,
        "craft_region_counts": {
            frame_id: len(regions) for frame_id, regions in craft_by_frame.items()
        },
        "configurations": results,
    }


def _evaluate_configuration(
    name: str,
    sources: list[dict],
    images: dict[str, np.ndarray],
    craft_by_frame: dict[str, list[dict]],
    manifest: dict,
    polygon: np.ndarray,
    search: TriangleSearchConfig,
    shape: TriangleShapeConfig,
    *,
    require_team: bool,
    use_team_evidence: bool,
    use_legacy_search: bool,
    note: str,
) -> dict:
    """Score one geometry configuration with shared CRAFT candidates."""
    comparisons = []
    frame_rows = []
    errors: list[float] = []
    triangle_candidates = 0
    triangle_confirmations = 0
    craft_total = 0
    frame_times: list[float] = []
    for source in sources:
        frame_id = source["frame_id"]
        stamp = float(source["video_time_seconds"])
        t0 = time.perf_counter()
        observations, stats = detect_with_geometry(
            images[frame_id],
            craft_by_frame[frame_id],
            frame_id,
            stamp,
            manifest,
            polygon,
            search,
            shape,
            require_team=require_team,
            use_team_evidence=use_team_evidence,
            use_legacy_search=use_legacy_search,
        )
        frame_times.append(time.perf_counter() - t0)
        comparison = compare_annotations(
            _observations_as_candidates(observations), source["annotation"]
        )
        comparisons.append(comparison)
        craft_total += stats["craft_candidates"]
        triangle_candidates += stats["triangle_candidates"]
        triangle_confirmations += stats["triangle_confirmations"]
        if comparison["localization_errors_pixels"]["mean"] is not None:
            # Reconstruct per-match errors via centers for distribution.
            errors.extend(
                _match_errors(observations, source["annotation"])
            )
        frame_rows.append(
            {
                "frame_id": frame_id,
                "video_time_seconds": stamp,
                "stats": stats,
                "comparison": comparison,
                "runtime_seconds": round(frame_times[-1], 4),
            }
        )
    metrics = _aggregate(comparisons)
    err = np.asarray(errors, dtype=np.float64) if errors else np.asarray([])
    return {
        "note": note,
        "search": asdict(search),
        "shape": {
            **{k: v for k, v in asdict(shape).items() if k != "top_width_over_height"},
            "top_width_over_height": list(shape.top_width_over_height),
        },
        "require_team": require_team,
        "use_team_evidence": use_team_evidence,
        "use_legacy_search": use_legacy_search,
        "metrics": metrics,
        "true_positives": metrics["matched"],
        "false_positives": metrics["false_positives"],
        "false_negatives": metrics["missed"],
        "triangle_candidates_total": triangle_candidates,
        "triangle_confirmations_total": triangle_confirmations,
        "triangle_confirmation_rate": (
            triangle_confirmations / craft_total if craft_total else None
        ),
        "craft_candidates_total": craft_total,
        "localization_error_px": {
            "count": int(err.size),
            "mean": float(err.mean()) if err.size else None,
            "median": float(np.median(err)) if err.size else None,
            "p90": float(np.percentile(err, 90)) if err.size else None,
            "max": float(err.max()) if err.size else None,
        },
        "runtime_seconds_per_frame": {
            "mean": float(np.mean(frame_times)),
            "median": float(np.median(frame_times)),
            "max": float(np.max(frame_times)),
        },
        "frames": frame_rows,
    }


def _match_errors(
    observations: list[PlayerObservation], annotation: dict
) -> list[float]:
    """One-to-one match distances for localization distribution."""
    certain = [item for item in annotation["annotations"] if not item["identity_uncertain"]]
    pairs = []
    for oi, observation in enumerate(observations):
        px, py = observation.position
        for hi, human in enumerate(certain):
            hx = human["image_xy"][0] * 1920
            hy = human["image_xy"][1] * 1080
            distance = float(np.hypot(px - hx, py - hy))
            if distance <= LOCALIZATION_TOLERANCE_PX:
                pairs.append((distance, oi, hi))
    pairs.sort()
    used_o: set[int] = set()
    used_h: set[int] = set()
    errors = []
    for distance, oi, hi in pairs:
        if oi in used_o or hi in used_h:
            continue
        used_o.add(oi)
        used_h.add(hi)
        errors.append(distance)
    return errors


def _write_diagnostics(
    directory: Path,
    sources: list[dict],
    images: dict[str, np.ndarray],
    craft_by_frame: dict[str, list[dict]],
    manifest: dict,
    polygon: np.ndarray,
    best_name: str,
    search: TriangleSearchConfig,
    shape: TriangleShapeConfig,
    best_result: dict,
) -> None:
    """Save overlay PNGs for selected development frames."""
    directory.mkdir(parents=True, exist_ok=True)
    by_id = {item["frame_id"]: item for item in sources}
    for frame_id in DIAG_FRAME_IDS:
        if frame_id not in by_id:
            continue
        source = by_id[frame_id]
        image = images[frame_id].copy()
        regions = craft_by_frame[frame_id]
        annotation = source["annotation"]
        for human in annotation["annotations"]:
            if human["identity_uncertain"]:
                continue
            hx = int(round(human["image_xy"][0] * 1920))
            hy = int(round(human["image_xy"][1] * 1080))
            cv2.drawMarker(image, (hx, hy), (0, 215, 255), cv2.MARKER_CROSS, 18, 2)
        observations, _stats = detect_with_geometry(
            images[frame_id],
            regions,
            frame_id,
            float(source["video_time_seconds"]),
            manifest,
            polygon,
            search,
            shape,
        )
        for region in regions:
            x1, y1, x2, y2 = (int(round(v)) for v in region["bbox_px"])
            cv2.rectangle(image, (x1, y1), (x2, y2), (255, 180, 0), 2)
            left, top, right, bottom = search_roi(
                [float(v) for v in region["bbox_px"]], search, image.shape
            )
            cv2.rectangle(image, (left, top), (right, bottom), (180, 180, 180), 1)
            found = search_triangle_configured(
                images[frame_id],
                [float(v) for v in region["bbox_px"]],
                manifest,
                polygon,
                search,
                shape,
            )
            if found is not None:
                for cand in found["candidates"]:
                    tip = (int(cand["tip"][0]), int(cand["tip"][1]))
                    cv2.circle(image, tip, 4, (255, 0, 255), 1)
                tip = (int(found["tip"][0]), int(found["tip"][1]))
                cv2.circle(image, tip, 6, (0, 255, 0), 2)
        for observation in observations:
            px, py = (int(round(observation.position[0])), int(round(observation.position[1])))
            color = (0, 255, 0) if "triangle" in observation.evidence else (0, 165, 255)
            cv2.circle(image, (px, py), 8, color, 2)
        out = directory / f"{frame_id}_{best_name}.png"
        cv2.imwrite(str(out), image)
        meta = {
            "frame_id": frame_id,
            "configuration": best_name,
            "legend": {
                "gold_cross": "human center",
                "blue_box": "CRAFT nameplate",
                "gray_box": "triangle search ROI",
                "magenta_dot": "triangle candidate tip",
                "green_dot": "accepted tip",
                "orange_circle": "nameplate-only position",
                "green_circle": "accepted player position",
            },
            "comparison": next(
                row["comparison"]
                for row in best_result["frames"]
                if row["frame_id"] == frame_id
            ),
        }
        (directory / f"{frame_id}_{best_name}.json").write_text(
            json.dumps(meta, indent=2) + "\n", encoding="utf-8"
        )


def main(argv: list[str] | None = None) -> int:
    """CLI for D2 expanded geometric search."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study-dir", type=Path, default=STUDY_DEFAULT)
    parser.add_argument("--model", type=Path, default=ROOT / "models" / "craft.onnx")
    parser.add_argument(
        "--out",
        type=Path,
        default=STUDY_DEFAULT / "craft_d2_geometry_v1" / "results.json",
    )
    args = parser.parse_args(argv)
    result = run_d2_experiment(args.study_dir, args.model)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    if args.out.exists():
        raise SystemExit(f"refusing to overwrite existing results: {args.out}")
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for name, block in result["configurations"].items():
        metrics = block["metrics"]
        print(
            f"{name}: recall={metrics['recall']:.3f} precision={metrics['precision']:.3f} "
            f"matched={metrics['matched']} fp={metrics['false_positives']} "
            f"tri_rate={block['triangle_confirmation_rate']}"
        )
    print(f"best_of_A_to_D={result['best_of_A_to_D']}")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
