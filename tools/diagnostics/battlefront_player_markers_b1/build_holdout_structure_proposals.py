"""Save unchanged structure-detector proposals for the two pinned holdout frames."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2

from tools.diagnostics.battlefront_player_markers_b1.review_server import file_sha256
from tools.diagnostics.battlefront_player_markers_b1.structure_detector import (
    DETECTOR_ID,
    _load_stage_polygon,
    detect_structure_markers,
)

ROOT = Path(__file__).resolve().parents[3]
HOLDOUT_IDS = {"m08_f09000", "m08_f09600"}


def build_holdout_proposals(study_dir: Path) -> dict:
    """Run the existing detector only on exact hash-pinned held-out images."""
    manifest_path = study_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_frames = {item["frame_id"]: item for item in manifest["frames"]}
    polygon = _load_stage_polygon(manifest)
    records = []
    for frame_id in sorted(HOLDOUT_IDS):
        frame = manifest_frames[frame_id]
        if frame["split"] != "held_out":
            raise ValueError(f"frame is not temporal holdout: {frame_id}")
        image_path = study_dir / frame["image_path"]
        actual_hash = file_sha256(image_path)
        if actual_hash != frame["image_sha256"]:
            raise ValueError(f"source frame hash mismatch: {frame_id}")
        image = cv2.imread(str(image_path))
        if image is None:
            raise ValueError(f"source frame unreadable: {frame_id}")
        proposals = detect_structure_markers(image, manifest, polygon)
        records.append(
            {
                **frame,
                "proposals": [item.model_dump(mode="json") for item in proposals],
            }
        )
    return {
        "schema_version": 1,
        "study_id": "b2_structure_temporal_holdout_v1",
        "split": "held_out_only",
        "detector_id": DETECTOR_ID,
        "detector_source_sha256": file_sha256(
            Path(__file__).with_name("structure_detector.py")
        ),
        "manifest_sha256": file_sha256(manifest_path),
        "source_recording_sha256": manifest["source_recording"]["sha256"],
        "stage_id": manifest["stage"]["stage_id"],
        "stage_polygon_sha256": manifest["stage"]["polygon_sha256"],
        "matching_rule": (
            "fixed inclusive 24 source-image pixels; no tuning on this split"
        ),
        "frames": records,
    }


def main() -> None:
    """Write a separate raw-output artifact without touching development results."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--study-dir", type=Path, default=ROOT / "analysis/battlefront_player_markers_b1"
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT
        / "analysis/battlefront_player_markers_b1/structure_v1/holdout_proposals.json",
    )
    args = parser.parse_args()
    result = build_holdout_proposals(args.study_dir)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(
        f"Wrote unchanged detector proposals for {len(result['frames'])} holdout frames"
    )


if __name__ == "__main__":
    main()
