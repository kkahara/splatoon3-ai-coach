"""D1: map-cropped CRAFT candidate generation (inspection only).

Runs CRAFT on the registered map screenshot quad instead of the full frame,
then evaluates configuration A (nameplate alone) and B (nameplate + geometry)
with the same 24 px development protocol as the prior ABC experiment.

Holdout frames are excluded. Prior result files are never overwritten.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import cv2
import numpy as np

from tools.diagnostics.battlefront_player_markers_b1.craft_geometric_detector import (
    FrameDetections,
    STUDY_DEFAULT,
    _aggregate,
    _development_sources,
    _filter_map_nameplates,
    _observations_as_candidates,
    craft_regions,
    detect_craft_alone,
    detect_craft_geometric,
)
from tools.diagnostics.battlefront_player_markers_b1.review_server import (
    compare_annotations,
    file_sha256,
)
from tools.diagnostics.battlefront_player_markers_b1.structure_detector import (
    _load_stage_polygon,
)

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_PAD_PX = 24


def map_screenshot_quad_px(manifest: dict, width: int, height: int) -> np.ndarray:
    """Return the reviewed map quad in source pixels (4×2)."""
    points = manifest["stage"]["registration"]["screenshot_points"]
    return np.asarray(
        [[p["x"] * width, p["y"] * height] for p in points],
        dtype=np.float32,
    )


def map_crop_bounds(
    manifest: dict,
    width: int,
    height: int,
    *,
    pad_px: int = DEFAULT_PAD_PX,
) -> tuple[int, int, int, int]:
    """Axis-aligned crop of the registered map quad, padded and clipped."""
    quad = map_screenshot_quad_px(manifest, width, height)
    x1 = int(np.floor(quad[:, 0].min())) - pad_px
    y1 = int(np.floor(quad[:, 1].min())) - pad_px
    x2 = int(np.ceil(quad[:, 0].max())) + pad_px
    y2 = int(np.ceil(quad[:, 1].max())) + pad_px
    x1 = max(0, x1)
    y1 = max(0, y1)
    x2 = min(width, x2)
    y2 = min(height, y2)
    if x2 - x1 < 32 or y2 - y1 < 32:
        raise ValueError("map crop bounds are too small for CRAFT")
    return x1, y1, x2, y2


def _mask_outside_quad(crop: np.ndarray, quad: np.ndarray, origin: tuple[int, int]) -> np.ndarray:
    """Black out pixels outside the map quad inside the crop (HUD/edges)."""
    ox, oy = origin
    local = quad.copy()
    local[:, 0] -= ox
    local[:, 1] -= oy
    mask = np.zeros(crop.shape[:2], dtype=np.uint8)
    cv2.fillConvexPoly(mask, np.round(local).astype(np.int32), 255)
    masked = crop.copy()
    masked[mask == 0] = 0
    return masked


def craft_regions_map_cropped(
    image: np.ndarray,
    network: cv2.dnn.Net,
    manifest: dict,
    *,
    pad_px: int = DEFAULT_PAD_PX,
    mask_outside_quad: bool = False,
    text_threshold: float = 0.5,
    low_text_threshold: float = 0.3,
    link_threshold: float = 0.3,
    max_side: int = 1280,
) -> tuple[list[dict], tuple[int, int, int, int]]:
    """Run CRAFT on the map crop and return boxes in full-image coordinates."""
    height, width = image.shape[:2]
    x1, y1, x2, y2 = map_crop_bounds(manifest, width, height, pad_px=pad_px)
    crop = image[y1:y2, x1:x2]
    if mask_outside_quad:
        quad = map_screenshot_quad_px(manifest, width, height)
        crop = _mask_outside_quad(crop, quad, (x1, y1))
    regions = craft_regions(
        crop,
        network,
        text_threshold=text_threshold,
        low_text_threshold=low_text_threshold,
        link_threshold=link_threshold,
        max_side=max_side,
    )
    shifted = []
    for region in regions:
        box = region["bbox_px"]
        shifted.append(
            {
                "bbox_px": [
                    box[0] + x1,
                    box[1] + y1,
                    box[2] + x1,
                    box[3] + y1,
                ],
                "confidence": region["confidence"],
                "pixel_area_at_network_scale": region["pixel_area_at_network_scale"],
            }
        )
    return shifted, (x1, y1, x2, y2)


def run_d1_experiment(
    study_dir: Path,
    model_path: Path,
    *,
    pad_px: int = DEFAULT_PAD_PX,
    mask_outside_quad: bool = False,
    text_threshold: float = 0.5,
    low_text_threshold: float = 0.3,
    link_threshold: float = 0.3,
    crop_max_side: int = 1280,
) -> dict:
    """Compare full-frame vs map-cropped CRAFT on the same development labels."""
    manifest = json.loads((study_dir / "manifest.json").read_text(encoding="utf-8"))
    polygon = _load_stage_polygon(manifest)
    sources = _development_sources(study_dir)
    network = cv2.dnn.readNetFromONNX(str(model_path))
    started = time.perf_counter()

    caches: dict[str, dict[str, list[dict]]] = {"full": {}, "mapcrop": {}}
    frames: dict[str, list[FrameDetections]] = {
        "A_full": [],
        "A_mapcrop": [],
        "B_full": [],
        "B_mapcrop": [],
    }
    crop_bounds_by_frame: dict[str, list[int]] = {}

    for source in sources:
        image_path = study_dir / source["image_path"]
        if file_sha256(image_path) != source["image_sha256"]:
            raise ValueError(f"source frame hash mismatch: {source['frame_id']}")
        image = cv2.imread(str(image_path))
        if image is None:
            raise ValueError(f"unreadable frame: {source['frame_id']}")
        stamp = float(source["video_time_seconds"])
        frame_id = source["frame_id"]

        full = craft_regions(
            image,
            network,
            text_threshold=text_threshold,
            low_text_threshold=low_text_threshold,
            link_threshold=link_threshold,
        )
        full = _filter_map_nameplates(full, manifest, polygon)
        cropped, bounds = craft_regions_map_cropped(
            image,
            network,
            manifest,
            pad_px=pad_px,
            mask_outside_quad=mask_outside_quad,
            text_threshold=text_threshold,
            low_text_threshold=low_text_threshold,
            link_threshold=link_threshold,
            max_side=crop_max_side,
        )
        cropped = _filter_map_nameplates(cropped, manifest, polygon)
        caches["full"][frame_id] = full
        caches["mapcrop"][frame_id] = cropped
        crop_bounds_by_frame[frame_id] = list(bounds)

        frames["A_full"].append(
            FrameDetections(frame_id, stamp, "A_full", detect_craft_alone(full, frame_id, stamp))
        )
        frames["A_mapcrop"].append(
            FrameDetections(
                frame_id, stamp, "A_mapcrop", detect_craft_alone(cropped, frame_id, stamp)
            )
        )
        frames["B_full"].append(
            FrameDetections(
                frame_id,
                stamp,
                "B_full",
                detect_craft_geometric(image, full, frame_id, stamp, manifest, polygon),
            )
        )
        frames["B_mapcrop"].append(
            FrameDetections(
                frame_id,
                stamp,
                "B_mapcrop",
                detect_craft_geometric(image, cropped, frame_id, stamp, manifest, polygon),
            )
        )

    runtime_s = time.perf_counter() - started
    return _package_d1(
        study_dir,
        manifest,
        model_path,
        sources,
        frames,
        caches,
        crop_bounds_by_frame,
        runtime_s,
        {
            "pad_px": pad_px,
            "mask_outside_quad": mask_outside_quad,
            "text_threshold": text_threshold,
            "low_text_threshold": low_text_threshold,
            "link_threshold": link_threshold,
            "crop_max_side": crop_max_side,
        },
    )


def _package_d1(
    study_dir: Path,
    manifest: dict,
    model_path: Path,
    sources: list[dict],
    frames: dict[str, list[FrameDetections]],
    caches: dict[str, dict[str, list[dict]]],
    crop_bounds_by_frame: dict[str, list[int]],
    runtime_s: float,
    parameters: dict,
) -> dict:
    """Serialize D1 metrics with the shared annotation match rule."""
    by_id = {item["frame_id"]: item for item in sources}
    payload = {
        "schema_version": 1,
        "experiment_id": "craft_d1_mapcrop_v1",
        "scope": "completed development frames only; holdout excluded",
        "source_recording_sha256": manifest["source_recording"]["sha256"],
        "manifest_sha256": file_sha256(study_dir / "manifest.json"),
        "model_path": str(model_path),
        "model_sha256": file_sha256(model_path),
        "parameters": parameters,
        "runtime_seconds": round(runtime_s, 3),
        "crop_bounds_by_frame": crop_bounds_by_frame,
        "craft_region_counts": {
            "full": {fid: len(regs) for fid, regs in caches["full"].items()},
            "mapcrop": {fid: len(regs) for fid, regs in caches["mapcrop"].items()},
        },
        "configurations": {},
    }
    for name, series in frames.items():
        comparisons = []
        serialized = []
        for frame in series:
            source = by_id[frame.frame_id]
            comparison = compare_annotations(
                _observations_as_candidates(frame.observations), source["annotation"]
            )
            comparisons.append(comparison)
            serialized.append(
                {
                    "frame_id": frame.frame_id,
                    "video_time_seconds": frame.video_time_seconds,
                    "observation_count": len(frame.observations),
                    "comparison": comparison,
                }
            )
        payload["configurations"][name] = {
            "metrics": _aggregate(comparisons),
            "frames": serialized,
        }
    return payload


def main(argv: list[str] | None = None) -> int:
    """CLI for the D1 map-crop CRAFT experiment."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study-dir", type=Path, default=STUDY_DEFAULT)
    parser.add_argument("--model", type=Path, default=ROOT / "models" / "craft.onnx")
    parser.add_argument(
        "--out",
        type=Path,
        default=STUDY_DEFAULT / "craft_d1_mapcrop_v1" / "results.json",
    )
    parser.add_argument("--pad-px", type=int, default=DEFAULT_PAD_PX)
    parser.add_argument(
        "--mask-outside-quad",
        action="store_true",
        help="Black outside the map quad (ablation; hurts recall)",
    )
    parser.add_argument("--crop-max-side", type=int, default=1280)
    args = parser.parse_args(argv)
    result = run_d1_experiment(
        args.study_dir,
        args.model,
        pad_px=args.pad_px,
        mask_outside_quad=args.mask_outside_quad,
        crop_max_side=args.crop_max_side,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    if args.out.exists():
        raise SystemExit(f"refusing to overwrite existing results: {args.out}")
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for name, block in result["configurations"].items():
        metrics = block["metrics"]
        print(
            f"{name}: recall={metrics['recall']:.3f} "
            f"precision={metrics['precision']:.3f} "
            f"matched={metrics['matched']}/{metrics['human_markers']} "
            f"fp={metrics['false_positives']} "
            f"props={metrics['proposals']}"
        )
    full_n = sum(result["craft_region_counts"]["full"].values())
    crop_n = sum(result["craft_region_counts"]["mapcrop"].values())
    print(f"craft regions full={full_n} mapcrop={crop_n}")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
