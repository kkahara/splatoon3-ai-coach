"""Trace frozen structure-detector gates near existing annotated player centers."""

from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from pathlib import Path

import cv2

from tools.diagnostics.battlefront_player_markers_b1.evaluate_marker_conditions import (
    digest,
)
from tools.diagnostics.battlefront_player_markers_b1.marker_diagnosis_server import (
    build_queue,
)
from tools.diagnostics.battlefront_player_markers_b1.structure_detector import (
    _inside_registered_polygon,
    _load_stage_polygon,
    _nameplate_layout_score,
    _registration_transform,
    _triangle_geometry,
    _triangle_mask,
)

ROOT = Path(__file__).resolve().parents[3]
STUDY = ROOT / "analysis/battlefront_player_markers_b1"


def trace_contour(contour, mask, transform, polygon) -> dict:
    """Record the original gate outputs for one contour."""
    x, y, width, height = cv2.boundingRect(contour)
    geometry = _triangle_geometry(contour)
    result = {
        "bbox_xywh": [x, y, width, height],
        "geometry_accepted": geometry is not None,
    }
    if geometry is not None:
        tip, _, shape = geometry
        inside = _inside_registered_polygon(tip, transform, polygon)
        layout = _nameplate_layout_score(mask, tip) if inside else None
        result.update(
            {
                "tip_px": tip,
                "shape_score": shape,
                "inside_stage": inside,
                "layout_score": layout,
                "passes_all_gates": bool(inside and layout >= 0.12 and shape >= 0.3),
            }
        )
    return result


def point_box_distance(point: list[float], box: list[int]) -> float:
    """Return distance from a point to the nearest point on a contour box."""
    x, y, width, height = box
    return math.hypot(
        max(x - point[0], 0, point[0] - (x + width)),
        max(y - point[1], 0, point[1] - (y + height)),
    )


def run(study: Path) -> dict:
    """Replay the unchanged mask and gates on the five pinned frames."""
    source = Path(__file__).with_name("structure_detector.py")
    result = json.loads((study / "marker_evaluation_v1/results.json").read_text())
    if digest(source) != result["input_sha256"]["detector_source"]:
        raise ValueError("Detector source differs from the saved proposal generator")
    queue = [item for item in build_queue(study) if item["kind"] == "player"]
    manifest = json.loads((study / "manifest.json").read_text())
    transform, polygon = _registration_transform(manifest), _load_stage_polygon(manifest)
    frames = {}
    for item in queue:
        fid = item["frame_id"]
        if fid in frames:
            continue
        image = cv2.imread(str(study / "source_frames" / f"{fid}.png"))
        if image is None:
            raise ValueError(f"Source image unavailable: {fid}")
        mask = _triangle_mask(image)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        frames[fid] = [trace_contour(c, mask, transform, polygon) for c in contours]
    records = []
    for item in queue:
        center = item["center_px"]
        nearby = [
            c
            for c in frames[item["frame_id"]]
            if point_box_distance(center, c["bbox_xywh"]) <= 24
        ]
        accepted = [
            c
            for c in nearby
            if c["geometry_accepted"] and math.dist(center, c["tip_px"]) <= 24
        ]
        gates = Counter(
            "outside_stage"
            if not c["inside_stage"]
            else "passed_all_gates"
            if c["passes_all_gates"]
            else "shape_or_layout_rejected"
            for c in accepted
        )
        records.append(
            {
                "item_id": item["item_id"],
                "center_px": center,
                "automatic_match": item["automatic_match"],
                "nearby_mask_contours": len(nearby),
                "triangle_geometry_tips_within_24px": len(accepted),
                "accepted_tip_gate_counts": dict(gates),
                "accepted_tip_details": accepted,
                "interpretation": (
                    "diagnostic replay of frozen implementation; "
                    "contour proximity is not a human cue label"
                ),
            }
        )
    return {
        "schema_version": 1,
        "detector_source_sha256": digest(source),
        "method": (
            "original bright-stroke mask, contours, geometry, registration, "
            "and shape/layout gates; per human nearest box within 24 px; "
            "accepted tips within 24 px"
        ),
        "records": records,
    }


def main() -> None:
    """Write a separate diagnostic trace without touching detector outputs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study-dir", type=Path, default=STUDY)
    parser.add_argument(
        "--out", type=Path, default=STUDY / "marker_diagnosis_v1/gate_trace.json"
    )
    args = parser.parse_args()
    result = run(args.study_dir)
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print("Traced", len(result["records"]), "player centers")


if __name__ == "__main__":
    main()
