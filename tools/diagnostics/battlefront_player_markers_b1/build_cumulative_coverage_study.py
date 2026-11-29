"""Assemble the isolated 20-frame 10 FPS TC1 study from motion_clip_v1 frames.

Copies lossless PNGs for 120.0s–121.9s, runs the frozen D1 B_mapcrop detector
unchanged, and seeds the 120.0s ground-truth annotation. Does not touch the
sealed holdout or modify detector parameters.
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import cv2

from tools.diagnostics.battlefront_player_markers_b1.craft_d1_mapcrop import (
    craft_regions_map_cropped,
)
from tools.diagnostics.battlefront_player_markers_b1.craft_geometric_detector import (
    _filter_map_nameplates,
    _observations_as_candidates,
    detect_craft_geometric,
)
from tools.diagnostics.battlefront_player_markers_b1.review_server import file_sha256
from tools.diagnostics.battlefront_player_markers_b1.structure_detector import (
    _load_stage_polygon,
)

ROOT = Path(__file__).resolve().parents[3]
SOURCE_STUDY = ROOT / "analysis" / "battlefront_player_markers_b1"
MOTION_FRAMES = SOURCE_STUDY / "motion_clip_v1" / "frames"
OUT_DEFAULT = ROOT / "analysis" / "cumulative_coverage_10fps_v1"
CLIP_START_S = 120.0
CLIP_FPS = 10.0
FRAME_COUNT = 20
SOURCE_FPS = 60
ANCHOR_INDEX = 7200
HOLDOUT_TIMES = {150.0, 160.0}


def clip_times() -> list[float]:
    """Return the 20 sample times 120.0 … 121.9 inclusive."""
    return [round(CLIP_START_S + index / CLIP_FPS, 3) for index in range(FRAME_COUNT)]


def frame_indices() -> list[int]:
    """Exact 60 FPS source indices for the 10 FPS clip."""
    step = SOURCE_FPS // int(CLIP_FPS)
    return [ANCHOR_INDEX + index * step for index in range(FRAME_COUNT)]


def observation_candidates(observations) -> list[dict]:
    """Adapt frozen detector observations to the review/compare schema."""
    return _observations_as_candidates(observations)["candidates"]


def build_study(
    source_study: Path,
    motion_frames: Path,
    out_dir: Path,
    model_path: Path,
) -> dict:
    """Write the isolated TC1 study directory."""
    if out_dir.exists():
        raise FileExistsError(f"refusing to overwrite existing study: {out_dir}")
    for stamp in clip_times():
        if stamp in HOLDOUT_TIMES:
            raise ValueError("clip intersects sealed holdout")

    parent_manifest = json.loads(
        (source_study / "manifest.json").read_text(encoding="utf-8")
    )
    recording = parent_manifest["source_recording"]
    if file_sha256(Path(recording["path"])) != recording["sha256"]:
        raise ValueError("source recording SHA-256 mismatch")

    anchor_src = source_study / "annotations" / "m08_f07200.annotation.r0002.json"
    anchor = json.loads(anchor_src.read_text(encoding="utf-8"))
    if not anchor.get("frame_complete"):
        raise ValueError("anchor annotation is not complete")

    polygon = _load_stage_polygon(parent_manifest)
    network = cv2.dnn.readNetFromONNX(str(model_path))

    out_dir.mkdir(parents=True)
    frames_dir = out_dir / "source_frames"
    frames_dir.mkdir()
    annotations_dir = out_dir / "annotations"
    annotations_dir.mkdir()

    manifest_frames = []
    raw_outputs = []
    queue_frames = []
    times = clip_times()
    indices = frame_indices()

    for clip_index, (frame_index, stamp) in enumerate(zip(indices, times, strict=True)):
        frame_id = f"m08_f{frame_index:05d}"
        src_png = motion_frames / f"t{clip_index:02d}_original.png"
        if not src_png.is_file():
            raise FileNotFoundError(src_png)
        dst_png = frames_dir / f"{frame_id}.png"
        shutil.copy2(src_png, dst_png)
        image_sha = file_sha256(dst_png)
        image = cv2.imread(str(dst_png))
        if image is None or image.shape[:2] != (1080, 1920):
            raise ValueError(f"bad frame image: {frame_id}")

        if clip_index == 0:
            expected = parent_manifest["frames"]
            parent_anchor = next(
                item
                for item in expected
                if abs(float(item["video_time_seconds"]) - CLIP_START_S) < 1e-9
            )
            if image_sha != parent_anchor["image_sha256"]:
                raise ValueError(
                    "120.0s PNG hash does not match sealed m08_f07200 source frame"
                )
            if image_sha != anchor.get("source_frame_sha256"):
                raise ValueError("anchor annotation SHA does not match copied PNG")

        regions, _ = craft_regions_map_cropped(
            image,
            network,
            parent_manifest,
            mask_outside_quad=False,
            max_side=1280,
        )
        regions = _filter_map_nameplates(regions, parent_manifest, polygon)
        observations = detect_craft_geometric(
            image, regions, frame_id, stamp, parent_manifest, polygon
        )
        candidates = observation_candidates(observations)

        frame_record = {
            "frame_id": frame_id,
            "split": "development",
            "frame_index": frame_index,
            "source_pts": frame_index,
            "source_time_base": "1/60",
            "video_time_seconds": stamp,
            "image_path": f"source_frames/{frame_id}.png",
            "image_sha256": image_sha,
            "stage_id": parent_manifest["stage"]["stage_id"],
            "map_registration_verified": True,
            "frame_excluded_from_frozen_baseline": True,
            "clip_index": clip_index,
        }
        manifest_frames.append(frame_record)
        raw_outputs.append(
            {
                **frame_record,
                "detector_version": "frozen_d1_b_mapcrop_v1",
                "detector_parameters": {
                    "map_crop": True,
                    "mask_outside_quad": False,
                    "max_side": 1280,
                    "triangle_search": {"x_pad": 48, "y_above": 4, "y_below": 72},
                },
                "candidates": candidates,
                "craft_region_count": len(regions),
            }
        )
        queue_frames.append(
            {
                "frame_id": frame_id,
                "role": "tc1_temporal_coverage_10fps",
                "video_time_seconds": stamp,
                "split": "development",
                "source_frame_sha256": image_sha,
                "recording_sha256": recording["sha256"],
                "selection_note": (
                    f"TC1 10 FPS clip frame {clip_index}/19 @ {stamp:.1f}s "
                    "(frozen D1 B_mapcrop; human-first annotation)."
                ),
            }
        )

    # Seed only the completed 120.0s annotation as revision 1.
    seeded = dict(anchor)
    seeded["annotation_version"] = 1
    seeded["frame_id"] = "m08_f07200"
    (annotations_dir / "m08_f07200.annotation.r0001.json").write_text(
        json.dumps(seeded, indent=2) + "\n", encoding="utf-8"
    )

    manifest = {
        "schema_version": 1,
        "study_id": "cumulative_coverage_10fps_v1",
        "purpose": "tc1_temporal_coverage_frozen_d1_b_mapcrop",
        "source_recording": recording,
        "stage": parent_manifest["stage"],
        "color_reference": parent_manifest["color_reference"],
        "timing_policy": "exact 60 FPS frame indices; 10 FPS subsample 120.0–121.9s",
        "split_policy": "all 20 frames are development; holdout 150/160 unused",
        "clip": {
            "start_s": CLIP_START_S,
            "end_s": times[-1],
            "fps": CLIP_FPS,
            "frame_count": FRAME_COUNT,
            "source_frame_indices": indices,
            "sample_times_s": times,
            "detector": "frozen_d1_b_mapcrop",
        },
        "frames": manifest_frames,
    }
    queue = {
        "schema_version": 1,
        "queue_id": "tc1_cumulative_coverage_10fps_v1",
        "purpose": "human_first_annotation_for_temporal_coverage",
        "selection_basis": "Reuse motion_clip_v1 lossless 10 FPS frames at 120.0–121.9s",
        "source_manifest": "manifest.json",
        "frames": queue_frames,
        "preserved_pinned_frames": [],
        "frozen_battle_line_baseline": True,
    }

    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "raw_detector_outputs.json").write_text(
        json.dumps(raw_outputs, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "review_queue_v2.json").write_text(
        json.dumps(queue, indent=2) + "\n", encoding="utf-8"
    )
    summary = {
        "study_dir": str(out_dir),
        "frame_count": FRAME_COUNT,
        "annotated_seeded": 1,
        "remaining_to_annotate": FRAME_COUNT - 1,
        "times_s": times,
        "detector_proposal_counts": [len(item["candidates"]) for item in raw_outputs],
    }
    (out_dir / "build_summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    """CLI entry for TC1 study assembly."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-study", type=Path, default=SOURCE_STUDY)
    parser.add_argument("--motion-frames", type=Path, default=MOTION_FRAMES)
    parser.add_argument("--out", type=Path, default=OUT_DEFAULT)
    parser.add_argument(
        "--model", type=Path, default=ROOT / "models" / "craft.onnx"
    )
    args = parser.parse_args(argv)
    summary = build_study(
        args.source_study, args.motion_frames, args.out, args.model
    )
    print(json.dumps(summary, indent=2))
    print(
        "Next: python -m tools.diagnostics.battlefront_player_markers_b1.review_server "
        f"--study-dir {args.out} --port 8776"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
