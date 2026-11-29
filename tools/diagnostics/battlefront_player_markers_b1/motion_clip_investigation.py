"""Decode a short tactical-map clip and emit motion-cue diagnostics.

Inspection only. Does not modify the frozen D1 B_mapcrop detector. Holdout
times are never used. Hard outside-quad masking stays off.
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import time
from pathlib import Path

import cv2
import numpy as np

from tools.diagnostics.battlefront_player_markers_b1.craft_d1_mapcrop import (
    map_crop_bounds,
)
from tools.diagnostics.battlefront_player_markers_b1.review_server import (
    LOCALIZATION_TOLERANCE_PX,
    file_sha256,
    latest_annotation,
)
from tools.diagnostics.battlefront_player_markers_b1.structure_detector import (
    _inside_registered_polygon,
    _load_stage_polygon,
    _registration_transform,
)

ROOT = Path(__file__).resolve().parents[3]
STUDY_DEFAULT = ROOT / "analysis" / "battlefront_player_markers_b1"
CLIP_START_S = 120.0
CLIP_END_S = 121.9
CLIP_FPS = 10.0
HOLDOUT_TIMES = {150.0, 160.0}
DIFF_BLUR_SIGMA = 1.5
DIFF_THRESHOLD = 18
FLOW_PARAMS = {
    "pyr_scale": 0.5,
    "levels": 3,
    "winsize": 15,
    "iterations": 3,
    "poly_n": 5,
    "poly_sigma": 1.2,
    "flags": 0,
}
BLOB_MIN_AREA = 20
BLOB_MAX_AREA = 2500
FLOW_MAG_THRESHOLD = 1.2


def sample_times(start_s: float, end_s: float, fps: float) -> list[float]:
    """Return inclusive sample timestamps at fixed fps within [start, end]."""
    if start_s in HOLDOUT_TIMES or end_s in HOLDOUT_TIMES:
        raise ValueError("holdout times are sealed")
    step = 1.0 / fps
    times = []
    t = start_s
    while t <= end_s + 1e-9:
        times.append(round(t, 3))
        t += step
    return times


def decode_clip_frames(
    video_path: Path,
    times: list[float],
    out_dir: Path,
) -> list[dict]:
    """Extract one PNG per sample time using accurate FFmpeg seeks."""
    out_dir.mkdir(parents=True, exist_ok=True)
    records = []
    for index, stamp in enumerate(times):
        path = out_dir / f"t{index:02d}_original.png"
        # Accurate seek: input first, then -ss.
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                str(video_path),
                "-ss",
                f"{stamp:.3f}",
                "-frames:v",
                "1",
                "-q:v",
                "2",
                str(path),
            ],
            check=True,
        )
        image = cv2.imread(str(path))
        if image is None or image.shape[:2] != (1080, 1920):
            raise ValueError(f"unexpected decode at t={stamp}: {path}")
        records.append(
            {
                "index": index,
                "video_time_seconds": stamp,
                "path": path,
                "image_sha256": file_sha256(path),
                "image": image,
            }
        )
    return records


def frame_difference(
    previous: np.ndarray | None, current: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return absdiff heatmap (BGR), binary mask, and grayscale diff."""
    gray = cv2.cvtColor(current, cv2.COLOR_BGR2GRAY)
    if previous is None:
        diff = np.zeros_like(gray)
    else:
        prev_gray = cv2.cvtColor(previous, cv2.COLOR_BGR2GRAY)
        diff = cv2.absdiff(prev_gray, gray)
        diff = cv2.GaussianBlur(diff, (0, 0), DIFF_BLUR_SIGMA)
    _ok, mask = cv2.threshold(diff, DIFF_THRESHOLD, 255, cv2.THRESH_BINARY)
    heatmap = cv2.applyColorMap(diff, cv2.COLORMAP_INFERNO)
    return heatmap, mask, diff


def optical_flow_visualization(
    previous: np.ndarray | None, current: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Farneback flow HSV viz and magnitude map."""
    gray = cv2.cvtColor(current, cv2.COLOR_BGR2GRAY)
    if previous is None:
        zeros = np.zeros(gray.shape, dtype=np.float32)
        blank = np.zeros((*gray.shape, 3), dtype=np.uint8)
        return blank, zeros
    prev_gray = cv2.cvtColor(previous, cv2.COLOR_BGR2GRAY)
    flow = cv2.calcOpticalFlowFarneback(prev_gray, gray, None, **FLOW_PARAMS)
    magnitude, angle = cv2.cartToPolar(flow[..., 0], flow[..., 1])
    hsv = np.zeros((*gray.shape, 3), dtype=np.uint8)
    hsv[..., 0] = (angle * 180 / np.pi / 2).astype(np.uint8)
    hsv[..., 1] = 255
    hsv[..., 2] = cv2.normalize(magnitude, None, 0, 255, cv2.NORM_MINMAX).astype(
        np.uint8
    )
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), magnitude


def moving_object_candidates(
    diff_mask: np.ndarray,
    flow_mag: np.ndarray,
    manifest: dict,
    polygon: np.ndarray,
) -> list[dict]:
    """Connected components from diff∪flow, gated by map AABB + stage polygon."""
    height, width = diff_mask.shape[:2]
    x1, y1, x2, y2 = map_crop_bounds(manifest, width, height)
    flow_mask = (flow_mag >= FLOW_MAG_THRESHOLD).astype(np.uint8) * 255
    combined = cv2.bitwise_or(diff_mask, flow_mask)
    gated = np.zeros_like(combined)
    gated[y1:y2, x1:x2] = combined[y1:y2, x1:x2]
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    gated = cv2.morphologyEx(gated, cv2.MORPH_OPEN, kernel)
    count, _labels, stats, centroids = cv2.connectedComponentsWithStats(gated, 8)
    transform = _registration_transform(manifest)
    candidates = []
    for label in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[label])
        if area < BLOB_MIN_AREA or area > BLOB_MAX_AREA:
            continue
        cx, cy = float(centroids[label][0]), float(centroids[label][1])
        if not _inside_registered_polygon([cx, cy], transform, polygon):
            continue
        candidates.append(
            {
                "candidate_id": f"m{len(candidates) + 1:03d}",
                "center_px": [round(cx, 2), round(cy, 2)],
                "bbox_px": [x, y, w, h],
                "area_px": area,
                "mean_flow_mag": float(
                    flow_mag[y : y + h, x : x + w].mean() if h > 0 and w > 0 else 0.0
                ),
                "inside_stage_polygon": True,
                "inside_map_aabb": True,
            }
        )
    return candidates


def load_anchor_annotation(study_dir: Path, manifest: dict) -> dict | None:
    """Load the completed annotation for the 120s development anchor frame."""
    frame = next(
        item
        for item in manifest["frames"]
        if abs(float(item["video_time_seconds"]) - CLIP_START_S) < 1e-6
    )
    if frame.get("split") != "development":
        raise ValueError("anchor frame is not development")
    annotation = latest_annotation(study_dir / "annotations", frame["frame_id"])
    if annotation is None or not annotation.get("frame_complete"):
        raise ValueError(f"missing completed annotation for {frame['frame_id']}")
    return {
        "frame_id": frame["frame_id"],
        "video_time_seconds": float(frame["video_time_seconds"]),
        "image_sha256": frame["image_sha256"],
        "annotation": annotation,
        "humans": [
            {
                "center_px": [
                    float(item["image_xy"][0] * 1920),
                    float(item["image_xy"][1] * 1080),
                ],
                "team": item.get("team"),
                "identity_uncertain": bool(item.get("identity_uncertain")),
            }
            for item in annotation["annotations"]
        ],
    }


def draw_candidates(image: np.ndarray, candidates: list[dict]) -> np.ndarray:
    """Overlay candidate boxes and centroids."""
    canvas = image.copy()
    for item in candidates:
        x, y, w, h = item["bbox_px"]
        cv2.rectangle(canvas, (x, y), (x + w, y + h), (0, 255, 0), 1)
        cx, cy = (int(round(v)) for v in item["center_px"])
        cv2.circle(canvas, (cx, cy), 4, (0, 255, 0), -1)
    return canvas


def draw_humans(image: np.ndarray, humans: list[dict] | None, label: str) -> np.ndarray:
    """Overlay GT crosses or a no-annotation banner."""
    canvas = image.copy()
    if humans is None:
        cv2.putText(
            canvas,
            "no_annotation",
            (40, 60),
            cv2.FONT_HERSHEY_SIMPLEX,
            1.4,
            (0, 0, 255),
            3,
            cv2.LINE_AA,
        )
        return canvas
    for human in humans:
        if human["identity_uncertain"]:
            continue
        hx, hy = (int(round(v)) for v in human["center_px"])
        cv2.drawMarker(canvas, (hx, hy), (0, 215, 255), cv2.MARKER_CROSS, 22, 2)
    cv2.putText(
        canvas,
        label,
        (40, 60),
        cv2.FONT_HERSHEY_SIMPLEX,
        1.0,
        (0, 215, 255),
        2,
        cv2.LINE_AA,
    )
    return canvas


def side_by_side_panel(
    original: np.ndarray,
    diff_heat: np.ndarray,
    flow_viz: np.ndarray,
    candidates_img: np.ndarray,
    humans: list[dict] | None,
    title: str,
) -> np.ndarray:
    """2x2 panel: GT original, diff, flow, candidates."""
    top_left = draw_humans(original, humans, title)
    top_right = diff_heat
    bottom_left = flow_viz
    bottom_right = candidates_img.copy()
    if humans is not None:
        for human in humans:
            if human["identity_uncertain"]:
                continue
            hx, hy = (int(round(v)) for v in human["center_px"])
            cv2.drawMarker(
                bottom_right, (hx, hy), (0, 215, 255), cv2.MARKER_CROSS, 22, 2
            )
    top = np.hstack([top_left, top_right])
    bottom = np.hstack([bottom_left, bottom_right])
    panel = np.vstack([top, bottom])
    # Downscale for easier browsing while keeping a full-res copy optional elsewhere.
    return cv2.resize(panel, (1920, 1080), interpolation=cv2.INTER_AREA)


def nearest_gt_distances(
    candidates: list[dict], humans: list[dict]
) -> dict:
    """Report nearest GT distance per certain human and match counts at 24 px."""
    certain = [h for h in humans if not h["identity_uncertain"]]
    if not certain:
        return {"certain_humans": 0, "matched_within_24px": 0, "distances_px": []}
    distances = []
    matched = 0
    for human in certain:
        hx, hy = human["center_px"]
        if not candidates:
            distances.append(None)
            continue
        best = min(
            math.hypot(hx - c["center_px"][0], hy - c["center_px"][1])
            for c in candidates
        )
        distances.append(round(best, 2))
        if best <= LOCALIZATION_TOLERANCE_PX:
            matched += 1
    return {
        "certain_humans": len(certain),
        "candidate_count": len(candidates),
        "matched_within_24px": matched,
        "extra_candidates_approx": max(0, len(candidates) - matched),
        "distances_px": distances,
        "median_nearest_px": (
            float(np.median([d for d in distances if d is not None]))
            if any(d is not None for d in distances)
            else None
        ),
    }


def run_investigation(study_dir: Path, out_dir: Path) -> dict:
    """Decode the clip and write all motion-cue artifacts."""
    if out_dir.exists():
        raise FileExistsError(f"refusing to overwrite existing results: {out_dir}")
    manifest = json.loads((study_dir / "manifest.json").read_text(encoding="utf-8"))
    recording = Path(manifest["source_recording"]["path"])
    if not recording.exists():
        raise FileNotFoundError(recording)
    expected_sha = manifest["source_recording"]["sha256"]
    print("hashing recording…")
    actual_sha = file_sha256(recording)
    if actual_sha != expected_sha:
        raise ValueError("recording SHA-256 mismatch vs study manifest")
    if CLIP_START_S in HOLDOUT_TIMES or CLIP_END_S in HOLDOUT_TIMES:
        raise ValueError("clip window intersects sealed holdout")

    times = sample_times(CLIP_START_S, CLIP_END_S, CLIP_FPS)
    anchor = load_anchor_annotation(study_dir, manifest)
    polygon = _load_stage_polygon(manifest)
    started = time.perf_counter()

    frames_dir = out_dir / "frames"
    panels_dir = out_dir / "panels"
    out_dir.mkdir(parents=True)
    frames_dir.mkdir()
    panels_dir.mkdir()

    # Warmup frame immediately before the clip so the annotated first sample
    # has a real previous image for diff/flow (not emitted as a clip frame).
    warmup_time = round(CLIP_START_S - (1.0 / CLIP_FPS), 3)
    if warmup_time in HOLDOUT_TIMES:
        raise ValueError("warmup intersects sealed holdout")
    print(f"decoding warmup @ {warmup_time}s + {len(times)} clip frames…")
    warmup_dir = out_dir / "_warmup"
    warmup_records = decode_clip_frames(recording, [warmup_time], warmup_dir)
    previous = warmup_records[0]["image"]
    decoded = decode_clip_frames(recording, times, frames_dir)

    frame_rows = []
    all_candidates: dict[str, list[dict]] = {}
    for record in decoded:
        index = record["index"]
        stamp = record["video_time_seconds"]
        image = record["image"]
        diff_heat, diff_mask, _diff = frame_difference(previous, image)
        flow_viz, flow_mag = optical_flow_visualization(previous, image)
        candidates = moving_object_candidates(diff_mask, flow_mag, manifest, polygon)
        cand_img = draw_candidates(image, candidates)

        cv2.imwrite(str(frames_dir / f"t{index:02d}_diff.png"), diff_heat)
        cv2.imwrite(str(frames_dir / f"t{index:02d}_diff_mask.png"), diff_mask)
        cv2.imwrite(str(frames_dir / f"t{index:02d}_flow.png"), flow_viz)
        cv2.imwrite(str(frames_dir / f"t{index:02d}_candidates.png"), cand_img)

        has_gt = abs(stamp - anchor["video_time_seconds"]) <= 1e-3
        humans = anchor["humans"] if has_gt else None
        title = (
            f"GT {anchor['frame_id']} @ {stamp:.1f}s"
            if has_gt
            else f"{stamp:.1f}s no_annotation"
        )
        panel = side_by_side_panel(
            image, diff_heat, flow_viz, cand_img, humans, title
        )
        cv2.imwrite(str(panels_dir / f"t{index:02d}_panel.png"), panel)

        gt_score = nearest_gt_distances(candidates, humans) if humans else None
        frame_rows.append(
            {
                "index": index,
                "video_time_seconds": stamp,
                "original": f"frames/t{index:02d}_original.png",
                "diff": f"frames/t{index:02d}_diff.png",
                "diff_mask": f"frames/t{index:02d}_diff_mask.png",
                "flow": f"frames/t{index:02d}_flow.png",
                "candidates_overlay": f"frames/t{index:02d}_candidates.png",
                "panel": f"panels/t{index:02d}_panel.png",
                "image_sha256": record["image_sha256"],
                "has_annotation": has_gt,
                "candidate_count": len(candidates),
                "gt_comparison": gt_score,
            }
        )
        all_candidates[f"t{index:02d}"] = candidates
        previous = image
        # Free decoded ndarray from record to keep memory bounded.
        record["image"] = None

    annotated_rows = [row for row in frame_rows if row["has_annotation"]]
    candidate_counts = [row["candidate_count"] for row in frame_rows]
    result = {
        "schema_version": 1,
        "experiment_id": "motion_clip_v1",
        "scope": "inspection-only motion cues; detector unchanged; holdout unused",
        "clip": {
            "start_s": CLIP_START_S,
            "end_s": CLIP_END_S,
            "fps": CLIP_FPS,
            "frame_count": len(times),
            "sample_times_s": times,
            "warmup_time_s": warmup_time,
            "warmup_emitted": False,
        },
        "parameters": {
            "diff_blur_sigma": DIFF_BLUR_SIGMA,
            "diff_threshold": DIFF_THRESHOLD,
            "flow": FLOW_PARAMS,
            "flow_mag_threshold": FLOW_MAG_THRESHOLD,
            "blob_min_area": BLOB_MIN_AREA,
            "blob_max_area": BLOB_MAX_AREA,
            "spatial_gate": "map_aabb_plus_stage_polygon",
            "hard_outside_quad_mask": False,
            "localization_tolerance_px": LOCALIZATION_TOLERANCE_PX,
        },
        "source_recording_sha256": actual_sha,
        "manifest_sha256": file_sha256(study_dir / "manifest.json"),
        "anchor": {
            "frame_id": anchor["frame_id"],
            "video_time_seconds": anchor["video_time_seconds"],
            "annotation_frame_sha256": anchor["annotation"].get("source_frame_sha256"),
            "certain_humans": sum(
                1 for h in anchor["humans"] if not h["identity_uncertain"]
            ),
        },
        "runtime_seconds": round(time.perf_counter() - started, 3),
        "frames": frame_rows,
        "summary": {
            "mean_candidates_per_frame": float(np.mean(candidate_counts)),
            "median_candidates_per_frame": float(np.median(candidate_counts)),
            "max_candidates_per_frame": int(np.max(candidate_counts)),
            "annotated_frame_comparisons": [
                {
                    "video_time_seconds": row["video_time_seconds"],
                    "gt_comparison": row["gt_comparison"],
                }
                for row in annotated_rows
            ],
        },
    }
    clip_manifest = {
        "experiment_id": "motion_clip_v1",
        "recording_path": str(recording),
        "recording_sha256": actual_sha,
        "clip": result["clip"],
        "parameters": result["parameters"],
        "anchor_frame_id": anchor["frame_id"],
        "outputs": {
            "frames_dir": "frames",
            "panels_dir": "panels",
            "candidates_json": "candidates.json",
            "results_json": "results.json",
        },
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(clip_manifest, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "candidates.json").write_text(
        json.dumps({"frames": all_candidates}, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "results.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8"
    )
    return result


def write_report(result: dict, report_path: Path) -> None:
    """Write a short qualitative report for the motion clip."""
    summary = result["summary"]
    comparisons = summary["annotated_frame_comparisons"]
    gt_line = "No annotated sample landed in the clip."
    if comparisons:
        gt = comparisons[0]["gt_comparison"]
        gt_line = (
            f"At {comparisons[0]['video_time_seconds']:.1f}s: "
            f"{gt['matched_within_24px']}/{gt['certain_humans']} GT centers have a "
            f"motion candidate within 24 px; {gt['candidate_count']} polygon-gated "
            f"candidates total; median nearest distance "
            f"{gt['median_nearest_px']} px; ~{gt['extra_candidates_approx']} extras."
        )
    mean_c = summary["mean_candidates_per_frame"]
    verdict = (
        "Motion blobs are numerous inside the stage polygon even in two seconds; "
        "treat as a weak prior only. A denser-label D3 experiment is warranted only "
        "if a much stricter motion filter can suppress ink/UI churn—do not replace "
        "the frozen 44% CRAFT path with raw motion."
        if mean_c >= 10
        else "Motion candidate density is moderate; denser labels could test temporal "
        "association as a soft prior without replacing CRAFT candidacy."
    )
    text = f"""# Motion-cue clip investigation

**Branch:** `wip/player-detection-map`  
**Experiment:** `motion_clip_v1`  
**Clip:** {result['clip']['start_s']}s → {result['clip']['end_s']}s @ {result['clip']['fps']} FPS ({result['clip']['frame_count']} frames)  
**Anchor GT:** {result['anchor']['frame_id']} @ {result['anchor']['video_time_seconds']}s  
**Baseline detector:** unchanged (frozen D1 B_mapcrop 44%/40%)  
**Holdout:** unused

## Artifacts

`analysis/battlefront_player_markers_b1/motion_clip_v1/`

| Output | Path pattern |
|---|---|
| Original frames | `frames/tXX_original.png` |
| Frame-difference heatmaps | `frames/tXX_diff.png` |
| Difference masks | `frames/tXX_diff_mask.png` |
| Optical-flow viz | `frames/tXX_flow.png` |
| Moving-object overlays | `frames/tXX_candidates.png` |
| Side-by-side panels | `panels/tXX_panel.png` |
| Candidates JSON | `candidates.json` |
| Results JSON | `results.json` |

## Findings

- Warmup previous frame at **{result['clip'].get('warmup_time_s')}s** (not emitted) so the annotated 120.0s sample has real diff/flow.
- Mean polygon-gated moving candidates / frame: **{mean_c:.1f}** (median {summary['median_candidates_per_frame']:.1f}, max {summary['max_candidates_per_frame']}).
- {gt_line}
- Spatial gate: map AABB + stage polygon; hard outside-quad mask off.
- Parameters fixed (not swept): diff threshold {result['parameters']['diff_threshold']}, Farneback winsize {result['parameters']['flow']['winsize']}, blob area {result['parameters']['blob_min_area']}–{result['parameters']['blob_max_area']}.

## Verdict

{verdict}

Do **not** auto-start D3 from this clip alone. Review panels before approving any temporal follow-up.
"""
    report_path.write_text(text, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    """CLI for the motion-cue clip investigation."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study-dir", type=Path, default=STUDY_DEFAULT)
    parser.add_argument(
        "--out",
        type=Path,
        default=STUDY_DEFAULT / "motion_clip_v1",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=ROOT / "MOTION_CLIP_REPORT.md",
    )
    args = parser.parse_args(argv)
    result = run_investigation(args.study_dir, args.out)
    if args.report.exists():
        raise SystemExit(f"refusing to overwrite existing report: {args.report}")
    write_report(result, args.report)
    print(json.dumps(result["summary"], indent=2))
    print(f"wrote {args.out}")
    print(f"wrote {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
