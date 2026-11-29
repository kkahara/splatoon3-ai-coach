"""CRAFT-anchored geometric player-position detector (inspection only).

Configurations:
  A — CRAFT nameplate candidates alone
  B — CRAFT + constrained triangle confirmation
  C — B + lightweight nearest-neighbor temporal association

Holdout frames are never used for parameter selection.
"""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import cv2
import numpy as np

from tools.diagnostics.battlefront_player_markers_b1.review_server import (
    LOCALIZATION_TOLERANCE_PX,
    _annotation_matches_source,
    compare_annotations,
    file_sha256,
    latest_annotation,
)
from tools.diagnostics.battlefront_player_markers_b1.structure_detector import (
    _inside_registered_polygon,
    _load_stage_polygon,
    _registration_transform,
    _team_color_support,
    _triangle_geometry,
    _triangle_mask,
)

ROOT = Path(__file__).resolve().parents[3]
STUDY_DEFAULT = ROOT / "analysis" / "battlefront_player_markers_b1"
HOLDOUT_TIMES = {150.0, 160.0}
NAMEPLATE_TIP_OFFSET_PX = 22.0
TRIANGLE_SEARCH = {"x_pad": 48, "y_above": 4, "y_below": 72}
TEMPORAL_MAX_SPEED_PX_S = 45.0
TEMPORAL_MAX_GAP_S = 15.0


@dataclass
class PlayerObservation:
    """Sparse map-player observation with explicit evidence provenance."""

    position: tuple[float, float]
    confidence: float
    evidence: list[str]
    frame_timestamp: float
    frame_id: str
    nameplate_bbox: list[float] | None = None
    triangle_tip: tuple[float, float] | None = None
    team_color: str = "unknown"
    status: str = "detected"
    track_id: int | None = None


@dataclass
class FrameDetections:
    """One frame of observations for a named configuration."""

    frame_id: str
    video_time_seconds: float
    configuration: str
    observations: list[PlayerObservation] = field(default_factory=list)


def _network_image(
    image: np.ndarray, *, max_side: int = 1280
) -> tuple[np.ndarray, tuple[int, int]]:
    """Resize without distortion and pad to a CRAFT-compatible multiple of 32."""
    height, width = image.shape[:2]
    scale = min(max_side / width, max_side / height, 1.0)
    resized_width = int(round(width * scale))
    resized_height = int(round(height * scale))
    resized = cv2.resize(image, (resized_width, resized_height))
    padded_width = (resized_width + 31) // 32 * 32
    padded_height = (resized_height + 31) // 32 * 32
    padded = np.zeros((padded_height, padded_width, 3), dtype=np.uint8)
    padded[:resized_height, :resized_width] = resized
    return padded, (resized_width, resized_height)


def craft_regions(
    image: np.ndarray,
    network: cv2.dnn.Net,
    *,
    text_threshold: float = 0.5,
    low_text_threshold: float = 0.3,
    link_threshold: float = 0.3,
    max_side: int = 1280,
) -> list[dict]:
    """Detect permissive text-shaped regions without reading their contents."""
    padded, (resized_width, resized_height) = _network_image(image, max_side=max_side)
    blob = cv2.dnn.blobFromImage(
        padded,
        scalefactor=1 / 255,
        size=(padded.shape[1], padded.shape[0]),
        mean=(0.485 * 255, 0.456 * 255, 0.406 * 255),
        swapRB=True,
    )
    network.setInput(blob)
    text_map, link_map = _score_maps(network, padded.shape[1], padded.shape[0])
    text_map[resized_height:, :] = 0
    text_map[:, resized_width:] = 0
    link_map[resized_height:, :] = 0
    link_map[:, resized_width:] = 0
    support = ((text_map >= low_text_threshold) | (link_map >= link_threshold)).astype(
        np.uint8
    )
    return _regions_from_support(
        support, text_map, image, resized_width, resized_height, text_threshold
    )


def _score_maps(
    network: cv2.dnn.Net, width: int, height: int
) -> tuple[np.ndarray, np.ndarray]:
    """Normalize CRAFT score tensors across common ONNX export layouts."""
    names = list(network.getUnconnectedOutLayersNames())
    score_name = next((name for name in names if "score" in name.lower()), None)
    if score_name is not None:
        scores = network.forward(score_name)[0]
        text_score, link_score = scores[:, :, 0], scores[:, :, 1]
    else:
        preferred = next((name for name in names if name == "output"), names[0])
        scores = np.asarray(network.forward(preferred))
        if scores.ndim == 4 and scores.shape[-1] == 2:
            text_score, link_score = scores[0, :, :, 0], scores[0, :, :, 1]
        elif scores.ndim == 4 and scores.shape[1] == 2:
            text_score, link_score = scores[0, 0], scores[0, 1]
        else:
            raise ValueError(f"unsupported CRAFT score layout: {scores.shape}")
    text_map = cv2.resize(text_score.astype(np.float32), (width, height))
    link_map = cv2.resize(link_score.astype(np.float32), (width, height))
    return text_map, link_map


def _regions_from_support(
    support: np.ndarray,
    text_map: np.ndarray,
    image: np.ndarray,
    resized_width: int,
    resized_height: int,
    text_threshold: float,
) -> list[dict]:
    """Convert a binary support map into image-space bounding boxes."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats(support, 8)
    regions = []
    scale_x = image.shape[1] / resized_width
    scale_y = image.shape[0] / resized_height
    for label in range(1, count):
        x, y, width, height, area = (int(value) for value in stats[label])
        component = labels[y : y + height, x : x + width] == label
        values = text_map[y : y + height, x : x + width][component]
        if area < 3 or not np.any(values >= text_threshold):
            continue
        if height > 80 or width > 320:
            continue
        box = [
            max(0, int(round(x * scale_x))),
            max(0, int(round(y * scale_y))),
            min(image.shape[1], int(round((x + width) * scale_x))),
            min(image.shape[0], int(round((y + height) * scale_y))),
        ]
        regions.append(
            {
                "bbox_px": box,
                "confidence": round(float(values.max()), 6),
                "pixel_area_at_network_scale": area,
            }
        )
    regions.sort(key=lambda item: (item["bbox_px"][1], item["bbox_px"][0]))
    return regions


def nameplate_position_estimate(bbox: list[float]) -> tuple[float, float]:
    """Estimate player position from a nameplate box when no triangle is found."""
    x1, y1, x2, y2 = (float(value) for value in bbox)
    return ((x1 + x2) / 2.0, y2 + NAMEPLATE_TIP_OFFSET_PX)


def _search_triangle_near_nameplate(
    image: np.ndarray,
    bbox: list[float],
    manifest: dict,
    polygon: np.ndarray,
) -> tuple[tuple[float, float], float, str, float] | None:
    """Search a constrained ROI below the nameplate for a downward triangle tip."""
    x1, y1, x2, y2 = (int(round(value)) for value in bbox)
    center_x = (x1 + x2) // 2
    left = max(0, center_x - TRIANGLE_SEARCH["x_pad"])
    right = min(image.shape[1], center_x + TRIANGLE_SEARCH["x_pad"])
    top = max(0, y2 - TRIANGLE_SEARCH["y_above"])
    bottom = min(image.shape[0], y2 + TRIANGLE_SEARCH["y_below"])
    if right - left < 8 or bottom - top < 8:
        return None
    mask = _triangle_mask(image)
    roi_mask = mask[top:bottom, left:right]
    contours, _ = cv2.findContours(roi_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    transform = _registration_transform(manifest)
    best = None
    for contour in contours:
        shifted = contour + np.array([[[left, top]]], dtype=contour.dtype)
        geometry = _triangle_geometry(shifted)
        if geometry is None:
            continue
        tip, _bbox, shape_score = geometry
        if tip[1] < y2 - 2:
            continue
        if not _inside_registered_polygon(tip, transform, polygon):
            continue
        distance = abs(tip[0] - center_x) + abs(tip[1] - y2)
        if best is None or distance < best[0]:
            best = (distance, tip, shape_score)
    if best is None:
        return None
    _distance, tip, shape_score = best
    color_ref = manifest["color_reference"]
    team, _support, team_confidence = _team_color_support(
        image, tip, color_ref["ally_h"], color_ref["opponent_h"]
    )
    return (float(tip[0]), float(tip[1])), float(shape_score), team, float(team_confidence)


def _filter_map_nameplates(
    regions: list[dict],
    manifest: dict,
    polygon: np.ndarray,
) -> list[dict]:
    """Keep CRAFT boxes whose bottom-center maps inside the stage polygon."""
    transform = _registration_transform(manifest)
    kept = []
    for region in regions:
        x1, y1, x2, y2 = region["bbox_px"]
        point = [(x1 + x2) / 2.0, float(y2)]
        if _inside_registered_polygon(point, transform, polygon):
            kept.append(region)
    return kept


def detect_craft_alone(
    regions: list[dict],
    frame_id: str,
    timestamp: float,
) -> list[PlayerObservation]:
    """Configuration A: position from nameplate geometry only."""
    observations = []
    for region in regions:
        position = nameplate_position_estimate(region["bbox_px"])
        observations.append(
            PlayerObservation(
                position=position,
                confidence=float(region["confidence"]),
                evidence=["nameplate"],
                frame_timestamp=timestamp,
                frame_id=frame_id,
                nameplate_bbox=[float(v) for v in region["bbox_px"]],
            )
        )
    return observations


def detect_craft_geometric(
    image: np.ndarray,
    regions: list[dict],
    frame_id: str,
    timestamp: float,
    manifest: dict,
    polygon: np.ndarray,
) -> list[PlayerObservation]:
    """Configuration B: CRAFT nameplate + optional constrained triangle tip."""
    observations = []
    for region in regions:
        bbox = [float(v) for v in region["bbox_px"]]
        triangle = _search_triangle_near_nameplate(image, bbox, manifest, polygon)
        evidence = ["nameplate"]
        team = "unknown"
        if triangle is None:
            position = nameplate_position_estimate(bbox)
            confidence = 0.55 * float(region["confidence"])
            tip = None
        else:
            tip, shape_score, team, _team_confidence = triangle
            position = tip
            evidence.append("triangle")
            confidence = 0.45 * float(region["confidence"]) + 0.55 * shape_score
            if team != "unknown":
                evidence.append("team_color")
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
    return observations


def associate_temporal(
    frames: list[FrameDetections],
    *,
    max_speed_px_s: float = TEMPORAL_MAX_SPEED_PX_S,
    max_gap_s: float = TEMPORAL_MAX_GAP_S,
) -> list[FrameDetections]:
    """Keep observations that associate to a neighbor within a plausible speed."""
    ordered = sorted(frames, key=lambda item: item.video_time_seconds)
    confirmed: dict[tuple[str, int], bool] = {}
    next_track = 1
    prev: FrameDetections | None = None
    prev_tracks: list[int | None] = []
    for frame in ordered:
        tracks: list[int | None] = [None] * len(frame.observations)
        if prev is not None:
            dt = frame.video_time_seconds - prev.video_time_seconds
            if 0 < dt <= max_gap_s:
                max_disp = max_speed_px_s * dt
                pairs = []
                for i, current in enumerate(frame.observations):
                    for j, earlier in enumerate(prev.observations):
                        distance = float(
                            np.hypot(
                                current.position[0] - earlier.position[0],
                                current.position[1] - earlier.position[1],
                            )
                        )
                        if distance <= max_disp:
                            pairs.append((distance, i, j))
                pairs.sort()
                used_i: set[int] = set()
                used_j: set[int] = set()
                for _distance, i, j in pairs:
                    if i in used_i or j in used_j:
                        continue
                    used_i.add(i)
                    used_j.add(j)
                    track = prev_tracks[j] or next_track
                    if prev_tracks[j] is None:
                        next_track += 1
                        prev.observations[j].track_id = track
                        confirmed[(prev.frame_id, j)] = True
                    tracks[i] = track
                    frame.observations[i].track_id = track
                    confirmed[(frame.frame_id, i)] = True
        prev = frame
        prev_tracks = tracks
    return _filter_temporally_confirmed(ordered, confirmed)


def _filter_temporally_confirmed(
    frames: list[FrameDetections],
    confirmed: dict[tuple[str, int], bool],
) -> list[FrameDetections]:
    """Drop observations that never linked to an adjacent frame."""
    result = []
    for frame in frames:
        kept = []
        for index, observation in enumerate(frame.observations):
            if confirmed.get((frame.frame_id, index)):
                evidence = list(observation.evidence)
                if "temporal" not in evidence:
                    evidence.append("temporal")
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
                        status=observation.status,
                        track_id=observation.track_id,
                    )
                )
        result.append(
            FrameDetections(
                frame_id=frame.frame_id,
                video_time_seconds=frame.video_time_seconds,
                configuration="C",
                observations=kept,
            )
        )
    return result


def _development_sources(study_dir: Path) -> list[dict]:
    """List completed development frames with annotations; skip holdout times."""
    raw = json.loads((study_dir / "raw_detector_outputs.json").read_text(encoding="utf-8"))
    queue = {
        item["frame_id"]: item
        for item in json.loads((study_dir / "review_queue_v2.json").read_text())["frames"]
    }
    annotation_dir = study_dir / "annotations"
    rows = []
    for frame in raw:
        if frame.get("split") != "development":
            continue
        if frame["video_time_seconds"] in HOLDOUT_TIMES:
            continue
        annotation = latest_annotation(annotation_dir, frame["frame_id"])
        selected = queue.get(frame["frame_id"], {})
        if not annotation or not _annotation_matches_source(
            annotation,
            {"frame_id": frame["frame_id"], "image_sha256": frame["image_sha256"]},
            {
                "source_frame_sha256": selected.get(
                    "source_frame_sha256", frame["image_sha256"]
                ),
                "recording_sha256": selected.get("recording_sha256"),
            }
            if selected
            else None,
        ):
            continue
        rows.append({**frame, "annotation": annotation, "selected": selected})
    rows.sort(key=lambda item: item["video_time_seconds"])
    return rows


def _observations_as_candidates(observations: list[PlayerObservation]) -> dict:
    """Adapt observations to the shared 24 px matching contract."""
    return {
        "candidates": [
            {
                "candidate_id": f"p{index:03d}",
                "center_px": [observation.position[0], observation.position[1]],
                "image_xy": [
                    observation.position[0] / 1920,
                    observation.position[1] / 1080,
                ],
                "bbox_px": observation.nameplate_bbox or [0, 0, 0, 0],
                "observed_color_side": {
                    "orange": "ally_color",
                    "purple": "opponent_color",
                }.get(observation.team_color, "unknown"),
                "team_association": "unknown",
                "evidence": list(observation.evidence),
                "confidence": observation.confidence,
            }
            for index, observation in enumerate(observations, start=1)
        ]
    }


def _aggregate(comparisons: list[dict]) -> dict:
    """Aggregate per-frame compare_annotations results."""
    matched = sum(item["matched_markers"] for item in comparisons)
    false_positives = sum(item["false_positives"] for item in comparisons)
    missed = sum(item["missed_markers"] for item in comparisons)
    humans = sum(item["clear_human_markers"] for item in comparisons)
    proposals = sum(item["computer_proposals"] for item in comparisons)
    errors = [
        error
        for item in comparisons
        for error in item["localization_errors_pixels"].get("values", [])
    ]
    # compare_annotations stores mean/median/max but not values; gather means carefully
    error_means = [
        item["localization_errors_pixels"]["mean"]
        for item in comparisons
        if item["localization_errors_pixels"]["mean"] is not None
    ]
    precision_den = matched + false_positives
    recall_den = matched + missed
    return {
        "frames": len(comparisons),
        "human_markers": humans,
        "proposals": proposals,
        "matched": matched,
        "false_positives": false_positives,
        "missed": missed,
        "precision": matched / precision_den if precision_den else None,
        "recall": matched / recall_den if recall_den else None,
        "localization_error_mean_px": float(np.mean(error_means)) if error_means else None,
        "localization_tolerance_px": LOCALIZATION_TOLERANCE_PX,
    }


def run_experiment(
    study_dir: Path,
    model_path: Path,
    *,
    text_threshold: float = 0.5,
    low_text_threshold: float = 0.3,
    link_threshold: float = 0.3,
) -> dict:
    """Run A/B/C on completed development frames and return versioned metrics."""
    manifest = json.loads((study_dir / "manifest.json").read_text(encoding="utf-8"))
    polygon = _load_stage_polygon(manifest)
    sources = _development_sources(study_dir)
    network = cv2.dnn.readNetFromONNX(str(model_path))
    started = time.perf_counter()
    craft_cache: dict[str, list[dict]] = {}
    frames_a: list[FrameDetections] = []
    frames_b: list[FrameDetections] = []
    for source in sources:
        image_path = study_dir / source["image_path"]
        if file_sha256(image_path) != source["image_sha256"]:
            raise ValueError(f"source frame hash mismatch: {source['frame_id']}")
        image = cv2.imread(str(image_path))
        if image is None:
            raise ValueError(f"unreadable frame: {source['frame_id']}")
        regions = craft_regions(
            image,
            network,
            text_threshold=text_threshold,
            low_text_threshold=low_text_threshold,
            link_threshold=link_threshold,
        )
        regions = _filter_map_nameplates(regions, manifest, polygon)
        craft_cache[source["frame_id"]] = regions
        stamp = float(source["video_time_seconds"])
        obs_a = detect_craft_alone(regions, source["frame_id"], stamp)
        obs_b = detect_craft_geometric(
            image, regions, source["frame_id"], stamp, manifest, polygon
        )
        frames_a.append(
            FrameDetections(source["frame_id"], stamp, "A", obs_a)
        )
        frames_b.append(
            FrameDetections(source["frame_id"], stamp, "B", obs_b)
        )
    frames_c = associate_temporal(frames_b)
    runtime_s = time.perf_counter() - started
    return _package_results(
        study_dir,
        manifest,
        model_path,
        sources,
        frames_a,
        frames_b,
        frames_c,
        craft_cache,
        runtime_s,
        {
            "text_threshold": text_threshold,
            "low_text_threshold": low_text_threshold,
            "link_threshold": link_threshold,
            "nameplate_tip_offset_px": NAMEPLATE_TIP_OFFSET_PX,
            "triangle_search": TRIANGLE_SEARCH,
            "temporal_max_speed_px_s": TEMPORAL_MAX_SPEED_PX_S,
            "temporal_max_gap_s": TEMPORAL_MAX_GAP_S,
            "localization_tolerance_px": LOCALIZATION_TOLERANCE_PX,
        },
    )


def _package_results(
    study_dir: Path,
    manifest: dict,
    model_path: Path,
    sources: list[dict],
    frames_a: list[FrameDetections],
    frames_b: list[FrameDetections],
    frames_c: list[FrameDetections],
    craft_cache: dict[str, list[dict]],
    runtime_s: float,
    parameters: dict,
) -> dict:
    """Compare each configuration with the same annotations and match rule."""
    by_id = {item["frame_id"]: item for item in sources}
    configs = {"A": frames_a, "B": frames_b, "C": frames_c}
    payload = {
        "schema_version": 1,
        "experiment_id": "craft_geometric_abc_v1",
        "scope": "completed development frames only; holdout excluded",
        "source_recording_sha256": manifest["source_recording"]["sha256"],
        "manifest_sha256": file_sha256(study_dir / "manifest.json"),
        "model_path": str(model_path),
        "model_sha256": file_sha256(model_path),
        "parameters": parameters,
        "runtime_seconds": round(runtime_s, 3),
        "configurations": {},
        "craft_region_counts": {
            frame_id: len(regions) for frame_id, regions in craft_cache.items()
        },
    }
    for name, frames in configs.items():
        comparisons = []
        serialized = []
        evidence_counts: dict[str, int] = {}
        for frame in frames:
            source = by_id[frame.frame_id]
            comparison = compare_annotations(
                _observations_as_candidates(frame.observations), source["annotation"]
            )
            comparisons.append(comparison)
            for observation in frame.observations:
                for cue in observation.evidence:
                    evidence_counts[cue] = evidence_counts.get(cue, 0) + 1
            serialized.append(
                {
                    "frame_id": frame.frame_id,
                    "video_time_seconds": frame.video_time_seconds,
                    "observations": [asdict(item) for item in frame.observations],
                    "comparison": comparison,
                }
            )
        payload["configurations"][name] = {
            "metrics": _aggregate(comparisons),
            "evidence_counts": evidence_counts,
            "frames": serialized,
        }
    return payload


def main(argv: list[str] | None = None) -> int:
    """CLI entry for the CRAFT-anchored three-way experiment."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study-dir", type=Path, default=STUDY_DEFAULT)
    parser.add_argument(
        "--model",
        type=Path,
        default=ROOT / "models" / "craft.onnx",
        help="CRAFT ONNX weights",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=STUDY_DEFAULT / "craft_geometric_abc_v1" / "results.json",
    )
    args = parser.parse_args(argv)
    result = run_experiment(args.study_dir, args.model)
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
            f"loc_mean={metrics['localization_error_mean_px']}"
        )
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
