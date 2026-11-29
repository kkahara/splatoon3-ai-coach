"""TC1: temporal cumulative coverage on the frozen D1 B_mapcrop detector.

Primary metric: cumulative GT-marker-instance coverage (no trajectory needed).
Secondary metric: cumulative player-trajectory coverage under high-confidence
GT associations. Detector parameters are not modified.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from tools.diagnostics.battlefront_player_markers_b1.review_server import (
    LOCALIZATION_TOLERANCE_PX,
    compare_annotations,
    file_sha256,
    latest_annotation,
)

ROOT = Path(__file__).resolve().parents[3]
STUDY_DEFAULT = ROOT / "analysis" / "cumulative_coverage_10fps_v1"
HORIZONS = (1, 2, 5, 10, 20)
MAX_SPEED_PX_S = 45.0
MAX_GAP_S = 0.3
DT_S = 0.1
CLIP_START_S_DEFAULT = 120.0


def load_completed_frames(study_dir: Path) -> list[dict]:
    """Load all study frames with completed annotations and detector outputs."""
    manifest = json.loads((study_dir / "manifest.json").read_text(encoding="utf-8"))
    outputs = {
        item["frame_id"]: item
        for item in json.loads(
            (study_dir / "raw_detector_outputs.json").read_text(encoding="utf-8")
        )
    }
    rows = []
    for frame in sorted(manifest["frames"], key=lambda item: item["clip_index"]):
        frame_id = frame["frame_id"]
        annotation = latest_annotation(study_dir / "annotations", frame_id)
        if annotation is None or not annotation.get("frame_complete"):
            raise ValueError(f"frame not completely annotated: {frame_id}")
        if annotation.get("source_frame_sha256") != frame["image_sha256"]:
            raise ValueError(f"annotation SHA mismatch: {frame_id}")
        image_path = study_dir / frame["image_path"]
        if file_sha256(image_path) != frame["image_sha256"]:
            raise ValueError(f"image SHA mismatch: {frame_id}")
        output = outputs[frame_id]
        comparison = compare_annotations(output, annotation)
        clear = [
            item
            for item in annotation["annotations"]
            if not item["identity_uncertain"]
        ]
        uncertain = [
            item
            for item in annotation["annotations"]
            if item["identity_uncertain"]
        ]
        rows.append(
            {
                "frame_id": frame_id,
                "clip_index": int(frame["clip_index"]),
                "video_time_seconds": float(frame["video_time_seconds"]),
                "image_path": frame["image_path"],
                "image_sha256": frame["image_sha256"],
                "annotation": annotation,
                "output": output,
                "comparison": comparison,
                "clear_humans": clear,
                "uncertain_humans": uncertain,
                "instances": [
                    {
                        "instance_id": f"{frame_id}:{item['id']}",
                        "human_id": item["id"],
                        "frame_id": frame_id,
                        "clip_index": int(frame["clip_index"]),
                        "video_time_seconds": float(frame["video_time_seconds"]),
                        "center_px": [
                            float(item["image_xy"][0] * 1920),
                            float(item["image_xy"][1] * 1080),
                        ],
                        "team": item.get("team", "unknown"),
                    }
                    for item in clear
                ],
            }
        )
    if len(rows) != 20:
        raise ValueError(f"expected 20 completed frames, found {len(rows)}")
    return rows


def match_instances(frame: dict) -> list[dict]:
    """Attach 24 px match status to each clear GT instance in one frame."""
    proposals = frame["output"]["candidates"]
    humans = frame["instances"]
    pairs = []
    for pi, proposal in enumerate(proposals):
        px, py = proposal["center_px"]
        for hi, human in enumerate(humans):
            hx, hy = human["center_px"]
            dist = float(np.hypot(px - hx, py - hy))
            if dist <= LOCALIZATION_TOLERANCE_PX:
                pairs.append((dist, pi, hi))
    pairs.sort()
    used_p: set[int] = set()
    used_h: set[int] = set()
    matched: dict[int, tuple[int, float]] = {}
    for dist, pi, hi in pairs:
        if pi in used_p or hi in used_h:
            continue
        used_p.add(pi)
        used_h.add(hi)
        matched[hi] = (pi, dist)
    rows = []
    for hi, human in enumerate(humans):
        hit = hi in matched
        rows.append(
            {
                **human,
                "detected": hit,
                "match_distance_px": matched[hi][1] if hit else None,
                "matched_proposal_index": matched[hi][0] if hit else None,
            }
        )
    return rows


def greedy_assign(cost: np.ndarray, max_cost: float) -> list[tuple[int, int, float]]:
    """Greedy one-to-one assignment for costs <= max_cost."""
    pairs = []
    rows, cols = cost.shape
    flat = []
    for r in range(rows):
        for c in range(cols):
            value = float(cost[r, c])
            if value <= max_cost:
                flat.append((value, r, c))
    flat.sort()
    used_r: set[int] = set()
    used_c: set[int] = set()
    for value, r, c in flat:
        if r in used_r or c in used_c:
            continue
        used_r.add(r)
        used_c.add(c)
        pairs.append((r, c, value))
    return pairs


def associate_trajectories(instance_rows: list[list[dict]]) -> list[dict]:
    """Link clear GT instances across frames with velocity + team gates."""
    next_track = 1
    active: list[dict] = []
    finished: list[dict] = []

    def close_stale(current_index: int, stamp: float) -> None:
        keep = []
        for track in active:
            last_index = track["observations"][-1]["clip_index"]
            last_stamp = track["observations"][-1]["video_time_seconds"]
            if stamp - last_stamp > MAX_GAP_S + 1e-9:
                finished.append(track)
            elif current_index - last_index > int(round(MAX_GAP_S / DT_S)) + 1:
                finished.append(track)
            else:
                keep.append(track)
        active[:] = keep

    for clip_index, frame_instances in enumerate(instance_rows):
        stamp = CLIP_START_S_DEFAULT + clip_index * DT_S
        if frame_instances:
            stamp = float(frame_instances[0]["video_time_seconds"])
            clip_index = int(frame_instances[0]["clip_index"])
        close_stale(clip_index, stamp)
        if not frame_instances:
            continue
        if not active:
            for human in frame_instances:
                track = {
                    "trajectory_id": f"P{next_track:02d}",
                    "team": human["team"],
                    "observations": [human],
                }
                next_track += 1
                active.append(track)
            continue

        cost = np.full((len(active), len(frame_instances)), 1e9, dtype=np.float64)
        for ti, track in enumerate(active):
            obs = track["observations"]
            last = obs[-1]
            dt = stamp - float(last["video_time_seconds"])
            if dt <= 0:
                continue
            if len(obs) >= 2:
                prev = obs[-2]
                dt_prev = float(last["video_time_seconds"]) - float(
                    prev["video_time_seconds"]
                )
                if dt_prev > 0:
                    vx = (last["center_px"][0] - prev["center_px"][0]) / dt_prev
                    vy = (last["center_px"][1] - prev["center_px"][1]) / dt_prev
                else:
                    vx = vy = 0.0
            else:
                vx = vy = 0.0
            pred = [
                last["center_px"][0] + vx * dt,
                last["center_px"][1] + vy * dt,
            ]
            max_dist = min(90.0, MAX_SPEED_PX_S * dt + 8.0)
            for hi, human in enumerate(frame_instances):
                if not _team_compatible(track["team"], human["team"]):
                    continue
                dist = float(
                    np.hypot(
                        pred[0] - human["center_px"][0],
                        pred[1] - human["center_px"][1],
                    )
                )
                if dist <= max_dist:
                    cost[ti, hi] = dist
        # Use the loosest max among cells as gate; greedy_assign filters by value.
        assignments = greedy_assign(cost, max_cost=90.0)
        assigned_humans = {hi for _ti, hi, _d in assignments}
        assigned_tracks = {ti for ti, _hi, _d in assignments}
        for ti, hi, _dist in assignments:
            human = frame_instances[hi]
            track = active[ti]
            track["observations"].append(human)
            if track["team"] == "unknown" and human["team"] != "unknown":
                track["team"] = human["team"]
        for hi, human in enumerate(frame_instances):
            if hi in assigned_humans:
                continue
            track = {
                "trajectory_id": f"P{next_track:02d}",
                "team": human["team"],
                "observations": [human],
            }
            next_track += 1
            active.append(track)
        # Drop tracks that were not assigned and exceeded gap is handled next loop.
        _ = assigned_tracks

    finished.extend(active)
    for track in finished:
        detected_flags = [bool(item["detected"]) for item in track["observations"]]
        track["frames_observed"] = len(track["observations"])
        track["frames_detected"] = sum(detected_flags)
        track["detected_any"] = any(detected_flags)
        track["first_detection_index"] = next(
            (
                item["clip_index"]
                for item in track["observations"]
                if item["detected"]
            ),
            None,
        )
        track["hit_rate"] = (
            track["frames_detected"] / track["frames_observed"]
            if track["frames_observed"]
            else None
        )
    finished.sort(key=lambda item: item["trajectory_id"])
    return finished


def _team_compatible(a: str, b: str) -> bool:
    """Unknown is compatible with either side; orange/purple conflict."""
    if a == "unknown" or b == "unknown":
        return True
    return a == b


def per_frame_metrics(frames: list[dict]) -> dict:
    """Aggregate single-frame detector metrics under the frozen protocol."""
    matched = sum(frame["comparison"]["matched_markers"] for frame in frames)
    false_positives = sum(frame["comparison"]["false_positives"] for frame in frames)
    missed = sum(frame["comparison"]["missed_markers"] for frame in frames)
    clear = sum(frame["comparison"]["clear_human_markers"] for frame in frames)
    proposals = sum(frame["comparison"]["computer_proposals"] for frame in frames)
    precision_den = matched + false_positives
    recall_den = matched + missed
    return {
        "frames": len(frames),
        "clear_human_markers": clear,
        "matched": matched,
        "false_positives": false_positives,
        "missed": missed,
        "proposals": proposals,
        "recall": matched / recall_den if recall_den else None,
        "precision": matched / precision_den if precision_den else None,
        "per_frame": [
            {
                "frame_id": frame["frame_id"],
                "clip_index": frame["clip_index"],
                "video_time_seconds": frame["video_time_seconds"],
                "clear_human_markers": frame["comparison"]["clear_human_markers"],
                "matched": frame["comparison"]["matched_markers"],
                "false_positives": frame["comparison"]["false_positives"],
                "missed": frame["comparison"]["missed_markers"],
                "proposals": frame["comparison"]["computer_proposals"],
                "recall": frame["comparison"]["recall"],
                "precision": frame["comparison"]["precision"],
            }
            for frame in frames
        ],
    }


def instance_coverage(
    instance_rows: list[list[dict]], horizons: tuple[int, ...] = HORIZONS
) -> dict:
    """Primary metric: cumulative coverage of GT marker instances."""
    n = len(instance_rows)
    # Flatten ordered instance list with clip index.
    all_instances = [item for frame in instance_rows for item in frame]
    total = len(all_instances)
    detected_total = sum(1 for item in all_instances if item["detected"])

    def window_stats(start: int, stop: int) -> dict:
        window = [item for frame in instance_rows[start:stop] for item in frame]
        if not window:
            return {
                "instances": 0,
                "detected": 0,
                "coverage": None,
            }
        hits = sum(1 for item in window if item["detected"])
        return {
            "instances": len(window),
            "detected": hits,
            "coverage": hits / len(window),
        }

    prefix = {}
    sliding = {}
    for k in horizons:
        if k > n:
            continue
        prefix[str(k)] = window_stats(0, k)
        values = [window_stats(start, start + k)["coverage"] for start in range(0, n - k + 1)]
        finite = [value for value in values if value is not None]
        sliding[str(k)] = {
            "window_count": len(values),
            "mean": float(np.mean(finite)) if finite else None,
            "median": float(np.median(finite)) if finite else None,
            "min": float(np.min(finite)) if finite else None,
            "max": float(np.max(finite)) if finite else None,
            "values": values,
        }
    return {
        "total_instances": total,
        "detected_instances": detected_total,
        "instantaneous_instance_recall": (
            detected_total / total if total else None
        ),
        "prefix": prefix,
        "sliding": sliding,
        "instances": all_instances,
    }


def trajectory_coverage(
    trajectories: list[dict], horizons: tuple[int, ...] = HORIZONS
) -> dict:
    """Secondary metric: cumulative coverage of associated player trajectories."""
    n_frames = 20

    def active_in_window(track: dict, start: int, stop: int) -> bool:
        return any(start <= item["clip_index"] < stop for item in track["observations"])

    def detected_in_window(track: dict, start: int, stop: int) -> bool:
        return any(
            start <= item["clip_index"] < stop and item["detected"]
            for item in track["observations"]
        )

    def window_stats(start: int, stop: int) -> dict:
        active = [track for track in trajectories if active_in_window(track, start, stop)]
        if not active:
            return {"trajectories": 0, "detected_any": 0, "coverage": None}
        hits = sum(1 for track in active if detected_in_window(track, start, stop))
        return {
            "trajectories": len(active),
            "detected_any": hits,
            "coverage": hits / len(active),
        }

    prefix = {}
    sliding = {}
    for k in horizons:
        if k > n_frames:
            continue
        prefix[str(k)] = window_stats(0, k)
        values = [
            window_stats(start, start + k)["coverage"]
            for start in range(0, n_frames - k + 1)
        ]
        finite = [value for value in values if value is not None]
        sliding[str(k)] = {
            "window_count": len(values),
            "mean": float(np.mean(finite)) if finite else None,
            "median": float(np.median(finite)) if finite else None,
            "min": float(np.min(finite)) if finite else None,
            "max": float(np.max(finite)) if finite else None,
            "values": values,
        }

    sequence = {
        "trajectories": len(trajectories),
        "detected_any": sum(1 for track in trajectories if track["detected_any"]),
        "detected_ge_2": sum(
            1 for track in trajectories if track["frames_detected"] >= 2
        ),
        "detected_ge_3": sum(
            1 for track in trajectories if track["frames_detected"] >= 3
        ),
        "coverage_any": (
            sum(1 for track in trajectories if track["detected_any"]) / len(trajectories)
            if trajectories
            else None
        ),
    }
    return {
        "sequence": sequence,
        "prefix": prefix,
        "sliding": sliding,
        "trajectories": trajectories,
    }


def association_quality(trajectories: list[dict]) -> dict:
    """Summarize how reliable the high-confidence GT links look."""
    lengths = [track["frames_observed"] for track in trajectories]
    speeds = []
    team_flips = 0
    for track in trajectories:
        obs = track["observations"]
        teams = {item["team"] for item in obs if item["team"] != "unknown"}
        if len(teams) > 1:
            team_flips += 1
        for earlier, later in zip(obs, obs[1:], strict=False):
            dt = later["video_time_seconds"] - earlier["video_time_seconds"]
            if dt <= 0:
                continue
            dist = float(
                np.hypot(
                    later["center_px"][0] - earlier["center_px"][0],
                    later["center_px"][1] - earlier["center_px"][1],
                )
            )
            speeds.append(dist / dt)
    return {
        "trajectory_count": len(trajectories),
        "mean_length_frames": float(np.mean(lengths)) if lengths else None,
        "median_length_frames": float(np.median(lengths)) if lengths else None,
        "singleton_trajectories": sum(1 for length in lengths if length == 1),
        "team_conflict_trajectories": team_flips,
        "link_speed_px_s": {
            "mean": float(np.mean(speeds)) if speeds else None,
            "median": float(np.median(speeds)) if speeds else None,
            "p90": float(np.percentile(speeds, 90)) if speeds else None,
            "max": float(np.max(speeds)) if speeds else None,
            "count": len(speeds),
        },
        "parameters": {
            "max_speed_px_s": MAX_SPEED_PX_S,
            "max_gap_s": MAX_GAP_S,
            "dt_s": DT_S,
            "localization_tolerance_px": LOCALIZATION_TOLERANCE_PX,
        },
    }


def write_instance_hit_matrix_png(
    path: Path, instance_rows: list[list[dict]]
) -> None:
    """Render GT-instance × frame hit matrix (primary visualization)."""
    instances = [item for frame in instance_rows for item in frame]
    n_frames = len(instance_rows)
    n_inst = len(instances)
    cell_w, cell_h = 28, 18
    left, top, right, bottom = 220, 40, 20, 40
    width = left + n_frames * cell_w + right
    height = top + max(n_inst, 1) * cell_h + bottom
    canvas = np.full((height, width, 3), 24, dtype=np.uint8)
    for index in range(n_frames):
        x = left + index * cell_w
        cv2.putText(
            canvas,
            str(index),
            (x + 4, top - 12),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.35,
            (200, 200, 200),
            1,
            cv2.LINE_AA,
        )
    for row, instance in enumerate(instances):
        y = top + row * cell_h
        label = instance["instance_id"]
        cv2.putText(
            canvas,
            label,
            (4, y + 13),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.35,
            (210, 210, 210),
            1,
            cv2.LINE_AA,
        )
        for frame_index in range(n_frames):
            x = left + frame_index * cell_w
            if instance["clip_index"] != frame_index:
                color = (50, 50, 50)
            elif instance["detected"]:
                color = (40, 160, 70)
            else:
                color = (40, 40, 180)
            cv2.rectangle(
                canvas, (x, y), (x + cell_w - 2, y + cell_h - 2), color, -1
            )
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), canvas)


def write_trajectory_hit_matrix_png(path: Path, trajectories: list[dict]) -> None:
    """Render trajectory × frame hit matrix (secondary visualization)."""
    n_frames = 20
    n_tracks = len(trajectories)
    cell_w, cell_h = 28, 22
    left, top, right, bottom = 80, 40, 20, 40
    width = left + n_frames * cell_w + right
    height = top + max(n_tracks, 1) * cell_h + bottom
    canvas = np.full((height, width, 3), 24, dtype=np.uint8)
    for index in range(n_frames):
        x = left + index * cell_w
        cv2.putText(
            canvas,
            str(index),
            (x + 4, top - 12),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.35,
            (200, 200, 200),
            1,
            cv2.LINE_AA,
        )
    for row, track in enumerate(trajectories):
        y = top + row * cell_h
        cv2.putText(
            canvas,
            track["trajectory_id"],
            (8, y + 15),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.4,
            (210, 210, 210),
            1,
            cv2.LINE_AA,
        )
        by_index = {item["clip_index"]: item for item in track["observations"]}
        for frame_index in range(n_frames):
            x = left + frame_index * cell_w
            item = by_index.get(frame_index)
            if item is None:
                color = (50, 50, 50)
            elif item["detected"]:
                color = (40, 160, 70)
            else:
                color = (40, 40, 180)
            cv2.rectangle(
                canvas, (x, y), (x + cell_w - 2, y + cell_h - 2), color, -1
            )
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), canvas)


def write_coverage_curve_png(
    path: Path, instance: dict, trajectory: dict, per_frame: dict
) -> None:
    """Plot prefix cumulative coverage curves vs single-frame recall."""
    width, height = 900, 520
    canvas = np.full((height, width, 3), 30, dtype=np.uint8)
    margin = 60
    plot_w = width - 2 * margin
    plot_h = height - 2 * margin
    cv2.rectangle(
        canvas,
        (margin, margin),
        (margin + plot_w, margin + plot_h),
        (60, 60, 60),
        1,
    )
    ks = [k for k in HORIZONS if str(k) in instance["prefix"]]
    if not ks:
        cv2.imwrite(str(path), canvas)
        return

    def y_of(value: float | None) -> int:
        if value is None:
            return margin + plot_h
        return int(margin + plot_h - value * plot_h)

    def x_of(k: int) -> int:
        return int(margin + (ks.index(k) / max(len(ks) - 1, 1)) * plot_w)

    # Single-frame recall baseline.
    baseline = per_frame["recall"] or 0.0
    yb = y_of(baseline)
    cv2.line(canvas, (margin, yb), (margin + plot_w, yb), (120, 120, 120), 1)

    inst_points = []
    traj_points = []
    for k in ks:
        xi = x_of(k)
        yi = y_of(instance["prefix"][str(k)]["coverage"])
        yt = y_of(trajectory["prefix"][str(k)]["coverage"])
        inst_points.append((xi, yi))
        traj_points.append((xi, yt))
        cv2.circle(canvas, (xi, yi), 5, (80, 180, 255), -1)
        cv2.circle(canvas, (xi, yt), 5, (80, 255, 120), -1)
        cv2.putText(
            canvas,
            str(k),
            (xi - 6, margin + plot_h + 24),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (200, 200, 200),
            1,
            cv2.LINE_AA,
        )
    for a, b in zip(inst_points, inst_points[1:], strict=False):
        cv2.line(canvas, a, b, (80, 180, 255), 2)
    for a, b in zip(traj_points, traj_points[1:], strict=False):
        cv2.line(canvas, a, b, (80, 255, 120), 2)
    cv2.putText(
        canvas,
        "blue=GT-instance prefix coverage; green=trajectory prefix coverage; gray=per-frame recall",
        (margin, 28),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.45,
        (210, 210, 210),
        1,
        cv2.LINE_AA,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), canvas)


def run_evaluation(study_dir: Path) -> dict:
    """Compute TC1 metrics and write diagnostic artifacts."""
    frames = load_completed_frames(study_dir)
    instance_rows = [match_instances(frame) for frame in frames]
    for frame, matched in zip(frames, instance_rows, strict=True):
        frame["matched_instances"] = matched
    trajectories = associate_trajectories(instance_rows)
    per_frame = per_frame_metrics(frames)
    instance = instance_coverage(instance_rows)
    trajectory = trajectory_coverage(trajectories)
    association = association_quality(trajectories)

    results_dir = study_dir / "results"
    diagnostics = results_dir / "diagnostics"
    diagnostics.mkdir(parents=True, exist_ok=True)
    write_instance_hit_matrix_png(diagnostics / "gt_instance_hit_matrix.png", instance_rows)
    write_trajectory_hit_matrix_png(
        diagnostics / "trajectory_hit_matrix.png", trajectories
    )
    write_coverage_curve_png(
        diagnostics / "cumulative_coverage_curve.png",
        instance,
        trajectory,
        per_frame,
    )

    # Serialize trajectories without numpy types.
    trajectory_public = []
    for track in trajectories:
        trajectory_public.append(
            {
                "trajectory_id": track["trajectory_id"],
                "team": track["team"],
                "frames_observed": track["frames_observed"],
                "frames_detected": track["frames_detected"],
                "detected_any": track["detected_any"],
                "first_detection_index": track["first_detection_index"],
                "hit_rate": track["hit_rate"],
                "observations": [
                    {
                        "instance_id": item["instance_id"],
                        "clip_index": item["clip_index"],
                        "video_time_seconds": item["video_time_seconds"],
                        "center_px": item["center_px"],
                        "team": item["team"],
                        "detected": item["detected"],
                        "match_distance_px": item["match_distance_px"],
                    }
                    for item in track["observations"]
                ],
            }
        )

    result = {
        "schema_version": 1,
        "experiment_id": "cumulative_coverage_10fps_v1",
        "detector": "frozen_d1_b_mapcrop",
        "localization_tolerance_px": LOCALIZATION_TOLERANCE_PX,
        "horizons": list(HORIZONS),
        "clip": {
            "start_s": frames[0]["video_time_seconds"],
            "end_s": frames[-1]["video_time_seconds"],
            "fps": 10.0,
            "frame_count": len(frames),
        },
        "per_frame_recall": per_frame,
        "cumulative_gt_instance_coverage": {
            "total_instances": instance["total_instances"],
            "detected_instances": instance["detected_instances"],
            "instantaneous_instance_recall": instance["instantaneous_instance_recall"],
            "prefix": instance["prefix"],
            "sliding": instance["sliding"],
        },
        "cumulative_player_trajectory_coverage": {
            "sequence": trajectory["sequence"],
            "prefix": trajectory["prefix"],
            "sliding": trajectory["sliding"],
        },
        "tracking_association_quality": association,
        "trajectories": trajectory_public,
        "gt_instances": [
            {
                "instance_id": item["instance_id"],
                "clip_index": item["clip_index"],
                "video_time_seconds": item["video_time_seconds"],
                "team": item["team"],
                "center_px": item["center_px"],
                "detected": item["detected"],
                "match_distance_px": item["match_distance_px"],
            }
            for frame in instance_rows
            for item in frame
        ],
        "diagnostics": {
            "gt_instance_hit_matrix": "results/diagnostics/gt_instance_hit_matrix.png",
            "trajectory_hit_matrix": "results/diagnostics/trajectory_hit_matrix.png",
            "cumulative_coverage_curve": "results/diagnostics/cumulative_coverage_curve.png",
        },
    }
    out = results_dir / "cumulative_coverage_v1.json"
    if out.exists():
        raise FileExistsError(f"refusing to overwrite {out}")
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def write_report(result: dict, report_path: Path) -> None:
    """Write the four-way separated TC1 report."""
    pf = result["per_frame_recall"]
    inst = result["cumulative_gt_instance_coverage"]
    traj = result["cumulative_player_trajectory_coverage"]
    assoc = result["tracking_association_quality"]

    def pct(value: float | None) -> str:
        return "n/a" if value is None else f"{100.0 * value:.1f}%"

    prefix_lines = []
    for k in result["horizons"]:
        key = str(k)
        if key not in inst["prefix"]:
            continue
        prefix_lines.append(
            f"- K={k}: instance prefix {pct(inst['prefix'][key]['coverage'])}; "
            f"trajectory prefix {pct(traj['prefix'][key]['coverage'])}; "
            f"instance sliding mean {pct(inst['sliding'][key]['mean'])}; "
            f"trajectory sliding mean {pct(traj['sliding'][key]['mean'])}"
        )
    text = f"""# TC1 — Temporal coverage study

**Branch:** `wip/player-detection-map`  
**Detector:** frozen D1 B_mapcrop (unchanged)  
**Clip:** {result['clip']['start_s']}s–{result['clip']['end_s']}s @ {result['clip']['fps']} FPS ({result['clip']['frame_count']} frames)  
**Holdout:** 150s / 160s untouched  
**Artifact:** `analysis/cumulative_coverage_10fps_v1/results/cumulative_coverage_v1.json`

## 1. Per-frame recall (frozen detector)

| Metric | Value |
|---|---:|
| Clear GT markers | {pf['clear_human_markers']} |
| Matched | {pf['matched']} |
| False positives | {pf['false_positives']} |
| Missed | {pf['missed']} |
| Recall | {pct(pf['recall'])} |
| Precision | {pct(pf['precision'])} |

This is the detector’s normal instantaneous performance on the dense clip.

## 2. Cumulative GT-instance coverage (primary)

No trajectory association is required. Each annotated clear marker in each frame is one instance.

| Metric | Value |
|---|---:|
| Total GT instances | {inst['total_instances']} |
| Detected instances | {inst['detected_instances']} |
| Instantaneous instance recall | {pct(inst['instantaneous_instance_recall'])} |

Prefix / sliding horizons:

{chr(10).join(prefix_lines)}

Diagnostic: `results/diagnostics/gt_instance_hit_matrix.png`  
Rows = GT marker instances; columns = frames 0…19; green = detected, red = missed, gray = not that instance’s frame.

## 3. Cumulative player-trajectory coverage (secondary)

Depends on high-confidence GT associations (velocity + team gate).

| Metric | Value |
|---|---:|
| Trajectories | {traj['sequence']['trajectories']} |
| Detected ≥1 frame | {traj['sequence']['detected_any']} ({pct(traj['sequence']['coverage_any'])}) |
| Detected ≥2 frames | {traj['sequence']['detected_ge_2']} |
| Detected ≥3 frames | {traj['sequence']['detected_ge_3']} |

Diagnostic: `results/diagnostics/trajectory_hit_matrix.png`

## 4. Tracking / association quality

| Metric | Value |
|---|---:|
| Mean trajectory length (frames) | {assoc['mean_length_frames']} |
| Median trajectory length | {assoc['median_length_frames']} |
| Singleton trajectories | {assoc['singleton_trajectories']} |
| Team-conflict trajectories | {assoc['team_conflict_trajectories']} |
| Link speed median (px/s) | {assoc['link_speed_px_s']['median']} |
| Link speed p90 (px/s) | {assoc['link_speed_px_s']['p90']} |

Association parameters: max_speed={assoc['parameters']['max_speed_px_s']} px/s, max_gap={assoc['parameters']['max_gap_s']} s, match={assoc['parameters']['localization_tolerance_px']} px.

## Verdict

Compare section 1 vs section 2 to test whether instantaneous recall understates temporal coverage of annotated markers. Section 3 is interpreted only after section 4 looks stable.
"""
    if report_path.exists():
        raise FileExistsError(f"refusing to overwrite {report_path}")
    report_path.write_text(text, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    """CLI for TC1 evaluation."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study-dir", type=Path, default=STUDY_DEFAULT)
    parser.add_argument(
        "--report",
        type=Path,
        default=ROOT / "PLAYER_DETECTION_CUMULATIVE_COVERAGE_REPORT.md",
    )
    args = parser.parse_args(argv)
    result = run_evaluation(args.study_dir)
    write_report(result, args.report)
    print(json.dumps({
        "per_frame_recall": result["per_frame_recall"]["recall"],
        "per_frame_precision": result["per_frame_recall"]["precision"],
        "instance_recall": result["cumulative_gt_instance_coverage"][
            "instantaneous_instance_recall"
        ],
        "trajectory_coverage_any": result["cumulative_player_trajectory_coverage"][
            "sequence"
        ]["coverage_any"],
        "report": str(args.report),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
