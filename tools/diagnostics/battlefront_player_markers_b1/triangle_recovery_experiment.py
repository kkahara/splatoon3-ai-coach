"""Run a fixed inspection-only triangle candidate cascade on pinned frames."""

from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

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
    _team_color_support,
    _triangle_geometry,
    _triangle_mask,
)

ROOT = Path(__file__).resolve().parents[3]
STUDY = ROOT / "analysis/battlefront_player_markers_b1"
STAGES = ("raw", "shape_scale", "stage_polygon", "nameplate_context")
RADIUS = 24.0


def raw_candidates(image: np.ndarray) -> list[dict]:
    """Collect broadly bounded bright-stroke contours, without a map gate."""
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array([0, 0, 150]), np.array([179, 180, 255]))
    contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    result = []
    for contour in contours:
        x, y, width, height = cv2.boundingRect(contour)
        if not (3 <= width <= 80 and 3 <= height <= 80):
            continue
        points = contour.reshape(-1, 2)
        bottom = int(points[:, 1].max())
        tip = [float(np.median(points[points[:, 1] == bottom, 0])), float(bottom)]
        geometry = _triangle_geometry(contour)
        shape_score = geometry[2] if geometry else None
        result.append(
            {
                "center_px": tip,
                "bbox_xywh": [x, y, width, height],
                "shape_score": shape_score,
                "shape_scale": bool(geometry is not None and shape_score >= 0.3),
            }
        )
    result.sort(key=lambda x: (*x["center_px"][::-1], *x["bbox_xywh"]))
    for index, candidate in enumerate(result):
        candidate["candidate_id"] = f"t{index + 1:05d}"
    return result


def apply_filters(
    image: np.ndarray, candidates: list[dict], manifest: dict, polygon: np.ndarray
) -> None:
    """Add sequential decisions and classify teams only after context filtering."""
    mask = _triangle_mask(image)
    transform = _registration_transform(manifest)
    hues = manifest["color_reference"]
    for item in candidates:
        item["raw"] = True
        item["stage_polygon"] = item["shape_scale"] and _inside_registered_polygon(
            item["center_px"], transform, polygon
        )
        item["nameplate_context"] = False
        if not item["stage_polygon"]:
            continue
        score = _nameplate_layout_score(mask, item["center_px"])
        item["nameplate_score"] = score
        item["nameplate_context"] = score >= 0.12
        if item["nameplate_context"]:
            team, support, confidence = _team_color_support(
                image, item["center_px"], hues["ally_h"], hues["opponent_h"]
            )
            item.update(
                team_color=team,
                team_color_support=support,
                team_color_confidence=confidence,
            )


def score_stage(humans: list[dict], candidates: list[dict], stage: str) -> dict:
    """Measure neighborhood coverage and one-to-one matching for one stage."""
    active = [c for c in candidates if c[stage]]
    edges = []
    near_humans = set()
    near_candidates = set()
    for ci, candidate in enumerate(active):
        for hi, human in enumerate(humans):
            distance = math.dist(candidate["center_px"], human["center_px"])
            if distance <= RADIUS:
                edges.append((distance, ci, hi))
                near_humans.add(hi)
                near_candidates.add(ci)
    matched_c, matched_h, matches = set(), set(), []
    for distance, ci, hi in sorted(edges):
        if ci in matched_c or hi in matched_h:
            continue
        matched_c.add(ci)
        matched_h.add(hi)
        candidate, human = active[ci], humans[hi]
        matches.append(
            {
                "human_id": human["id"],
                "candidate_id": candidate["candidate_id"],
                "distance_px": distance,
                "predicted_team": candidate.get("team_color"),
                "human_team": human["team"],
                "identity_uncertain": human.get("identity_uncertain", False),
            }
        )
    return {
        "candidate_count": len(active),
        "human_count": len(humans),
        "covered_human_ids": [humans[i]["id"] for i in sorted(near_humans)],
        "covered": len(near_humans),
        "one_to_one_matches": len(matches),
        "possible_duplicate_candidates": len(near_candidates - matched_c),
        "geometric_nonmatches": len(active) - len(near_candidates),
        "matches": matches,
    }


def score_teams(frames: list[dict]) -> dict:
    """Summarize team decisions on final-stage matched human centers."""
    counts = Counter()
    for frame in frames:
        for pair in frame["scores"]["nameplate_context"]["matches"]:
            human, predicted = pair["human_team"], pair["predicted_team"]
            if human not in {"orange", "purple"} or pair["identity_uncertain"]:
                counts["not_scorable"] += 1
            elif predicted not in {"orange", "purple"}:
                counts["unknown"] += 1
            else:
                counts["correct" if human == predicted else "wrong"] += 1
    return {k: counts[k] for k in ("correct", "wrong", "unknown", "not_scorable")}


def run(study: Path) -> dict:
    """Run the fixed cascade, preserving the existing split and input hashes."""
    evaluation_path = study / "marker_evaluation_v1/results.json"
    evaluation = json.loads(evaluation_path.read_text())
    detector_path = Path(__file__).with_name("structure_detector.py")
    if digest(detector_path) != evaluation["input_sha256"]["detector_source"]:
        raise ValueError("Frozen detector source changed")
    manifest = json.loads((study / "manifest.json").read_text())
    polygon = _load_stage_polygon(manifest)
    queue = build_queue(study)
    players = [item for item in queue if item["kind"] == "player"]
    frames = []
    for frame_id in dict.fromkeys(item["frame_id"] for item in players):
        items = [item for item in players if item["frame_id"] == frame_id]
        source = items[0]
        image_path = study / "source_frames" / f"{frame_id}.png"
        if digest(image_path) != source["source_frame_sha256"]:
            raise ValueError(f"Source frame changed: {frame_id}")
        image = cv2.imread(str(image_path))
        if image is None or image.shape[:2] != (1080, 1920):
            raise ValueError(f"Unexpected image dimensions: {frame_id}")
        humans = [{**item["human"], "center_px": item["center_px"]} for item in items]
        candidates = raw_candidates(image)
        apply_filters(image, candidates, manifest, polygon)
        scores = {stage: score_stage(humans, candidates, stage) for stage in STAGES}
        frames.append(
            {
                "frame_id": frame_id,
                "split": source["split"],
                "video_time_seconds": source["video_time_seconds"],
                "image_sha256": source["source_frame_sha256"],
                "annotation_sha256": source["annotation_sha256"],
                "humans": humans,
                "candidates": candidates,
                "scores": scores,
            }
        )
    result = {
        "schema_version": 1,
        "experiment": "triangle_recovery_v1",
        "historical_holdout_status": "previously examined; not independent",
        "matching_radius_px": RADIUS,
        "evaluation_sha256": digest(evaluation_path),
        "source_recording_sha256": manifest["source_recording"]["sha256"],
        "detector_source_sha256": digest(detector_path),
        "generator_sha256": digest(Path(__file__)),
        "frames": frames,
        "summaries": {},
    }
    for split in ("development", "historical_holdout"):
        rows = [frame for frame in frames if frame["split"] == split]
        aggregates = {}
        for stage in STAGES:
            aggregates[stage] = {
                key: sum(row["scores"][stage][key] for row in rows)
                for key in (
                    "candidate_count",
                    "human_count",
                    "covered",
                    "one_to_one_matches",
                    "possible_duplicate_candidates",
                    "geometric_nonmatches",
                )
            }
        losses = {}
        for previous, current in zip(STAGES[:-1], STAGES[1:], strict=True):
            losses[current] = sum(
                len(
                    set(f["scores"][previous]["covered_human_ids"])
                    - set(f["scores"][current]["covered_human_ids"])
                )
                for f in rows
            )
        result["summaries"][split] = {
            "stages": aggregates,
            "human_coverage_lost": losses,
            "team_on_final_matches": score_teams(rows),
        }
    return result


def main() -> None:
    """Write candidate locations and cascade metrics as a separate artifact."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study-dir", type=Path, default=STUDY)
    parser.add_argument(
        "--out", type=Path, default=STUDY / "triangle_recovery_v1/results.json"
    )
    args = parser.parse_args()
    result = run(args.study_dir)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    for split, summary in result["summaries"].items():
        print(split, json.dumps(summary))


if __name__ == "__main__":
    main()
