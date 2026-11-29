"""Evaluate preserved structural marker outputs against pinned human centers."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DEVELOPMENT = ("m08_f07200", "m08_f07800", "m08_f08700")
HOLDOUT = ("m08_f09000", "m08_f09600")
RADIUS = 24.0


def digest(path: Path) -> str:
    """Return the SHA-256 of a source artifact."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path: Path) -> dict:
    """Load a JSON object."""
    return json.loads(path.read_text(encoding="utf-8"))


def evaluate_frame(frame: dict, annotation: dict, annotation_path: Path) -> dict:
    """Score one frame with the protocol's fixed one-to-one matching rule."""
    humans = annotation["annotations"]
    proposals = frame["proposals"]
    distances = []
    for pi, proposal in enumerate(proposals):
        for hi, human in enumerate(humans):
            x, y = human["image_xy"]
            distance = math.dist(proposal["center_px"], [x * 1920, y * 1080])
            if distance <= RADIUS:
                distances.append((distance, pi, hi))
    pairs, used_p, used_h = [], set(), set()
    for distance, pi, hi in sorted(distances):
        if pi not in used_p and hi not in used_h:
            pairs.append((distance, pi, hi))
            used_p.add(pi)
            used_h.add(hi)
    duplicate = []
    for pi, proposal in enumerate(proposals):
        if pi in used_p:
            continue
        if any(
            math.dist(
                proposal["center_px"],
                [humans[hi]["image_xy"][0] * 1920, humans[hi]["image_xy"][1] * 1080],
            )
            <= RADIUS
            for hi in used_h
        ):
            duplicate.append(pi)
    errors = [pair[0] for pair in pairs]
    team = {"correct": 0, "incorrect": 0, "unknown": 0, "not_scorable": 0}
    matched = []
    for distance, pi, hi in pairs:
        human, proposal = humans[hi], proposals[pi]
        actual, predicted = human.get("team"), proposal.get("team_color", "unknown")
        category = (
            "not_scorable"
            if actual not in ("orange", "purple")
            or human.get("identity_uncertain", False)
            else "unknown"
            if predicted not in ("orange", "purple")
            else "correct"
            if predicted == actual
            else "incorrect"
        )
        team[category] += 1
        matched.append(
            {
                "human_id": human["id"],
                "proposal_id": proposal["proposal_id"],
                "distance_px": distance,
                "human_team": actual,
                "predicted_team": predicted,
                "team_result": category,
            }
        )
    return {
        "frame_id": frame["frame_id"],
        "video_time_seconds": frame["video_time_seconds"],
        "annotation_file": str(annotation_path.name),
        "annotation_sha256": digest(annotation_path),
        "human_markers": len(humans),
        "proposals": len(proposals),
        "matched": len(pairs),
        "missed": len(humans) - len(pairs),
        "possible_duplicates": len(duplicate),
        "apparent_false_positives": len(proposals) - len(pairs) - len(duplicate),
        "team": team,
        "errors_px": errors,
        "matched_pairs": matched,
    }


def aggregate(frames: list[dict]) -> dict:
    """Aggregate frame counts and conditional localization and team statistics."""
    result = {
        key: sum(frame[key] for frame in frames)
        for key in (
            "human_markers",
            "proposals",
            "matched",
            "missed",
            "possible_duplicates",
            "apparent_false_positives",
        )
    }
    result["recall"] = (
        result["matched"] / result["human_markers"] if result["human_markers"] else None
    )
    errors = [x for frame in frames for x in frame["errors_px"]]
    result["position_error_px"] = {
        "count": len(errors),
        "mean": statistics.mean(errors) if errors else None,
        "median": statistics.median(errors) if errors else None,
        "max": max(errors) if errors else None,
    }
    team = {
        key: sum(frame["team"][key] for frame in frames)
        for key in ("correct", "incorrect", "unknown", "not_scorable")
    }
    known = team["correct"] + team["incorrect"]
    eligible = known + team["unknown"]
    team["known_accuracy"] = team["correct"] / known if known else None
    team["coverage"] = known / eligible if eligible else None
    result["team"] = team
    return result


def run(study: Path) -> dict:
    """Evaluate development first and then the previously revealed holdouts."""
    manifest_path = study / "manifest.json"
    manifest = read(manifest_path)
    dev_path = study / "structure_v1/proposals.json"
    held_path = study / "structure_v1/holdout_proposals.json"
    artifacts = {"development": read(dev_path), "historical_holdout": read(held_path)}
    manifest_frames = {f["frame_id"]: f for f in manifest["frames"]}
    source_hash = digest(Path(__file__).with_name("structure_detector.py"))
    for artifact in artifacts.values():
        generator_hash = artifact.get(
            "proposal_generator_sha256", artifact.get("detector_source_sha256")
        )
        if (
            artifact["manifest_sha256"] != digest(manifest_path)
            or generator_hash != source_hash
            or artifact["source_recording_sha256"]
            != manifest["source_recording"]["sha256"]
        ):
            raise ValueError("Proposal provenance mismatch")
    result = {
        "schema_version": 1,
        "detector_id": artifacts["development"]["detector_id"],
        "matching_radius_px": RADIUS,
        "holdout_status": "previously revealed and evaluated",
        "missing_cue_per_player_evaluation": "unavailable: cue visibility not annotated",
        "input_sha256": {
            "development": digest(dev_path),
            "historical_holdout": digest(held_path),
            "manifest": digest(manifest_path),
            "detector_source": source_hash,
        },
        "splits": {},
    }
    for split, ids in (("development", DEVELOPMENT), ("historical_holdout", HOLDOUT)):
        by_id = {f["frame_id"]: f for f in artifacts[split]["frames"]}
        scored = []
        for frame_id in ids:
            frame, source = by_id[frame_id], manifest_frames[frame_id]
            if source["split"] != (
                "development" if split == "development" else "held_out"
            ):
                raise ValueError(f"Unexpected split for {frame_id}")
            if (
                digest(study / source["image_path"]) != source["image_sha256"]
                or frame["image_sha256"] != source["image_sha256"]
            ):
                raise ValueError(f"Frame hash mismatch: {frame_id}")
            if split == "development":
                path = (
                    study
                    / "annotations"
                    / f"{frame_id}.annotation.r{frame['annotation_version']:04d}.json"
                )
                if digest(path) != frame["annotation_sha256"]:
                    raise ValueError(f"Development annotation changed: {frame_id}")
            else:
                paths = sorted(
                    (study / "holdout_annotations").glob(
                        f"{frame_id}.markers.r[0-9][0-9][0-9][0-9].json"
                    )
                )
                if not paths:
                    raise ValueError(f"No holdout annotation: {frame_id}")
                path = paths[-1]
            annotation = read(path)
            if (
                not annotation["frame_complete"]
                or annotation["frame_id"] != frame_id
                or annotation["source_frame_sha256"] != source["image_sha256"]
                or annotation["source_recording_sha256"]
                != manifest["source_recording"]["sha256"]
            ):
                raise ValueError(f"Annotation incomplete or mismatched: {frame_id}")
            scored.append(evaluate_frame(frame, annotation, path))
        result["splits"][split] = {"aggregate": aggregate(scored), "frames": scored}
    return result


def main() -> None:
    """Write a separate reproducible evaluation artifact."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--study-dir", type=Path, default=ROOT / "analysis/battlefront_player_markers_b1"
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT
        / "analysis/battlefront_player_markers_b1/marker_evaluation_v1/results.json",
    )
    args = parser.parse_args()
    result = run(args.study_dir)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for split, data in result["splits"].items():
        print(split, json.dumps(data["aggregate"]))


if __name__ == "__main__":
    main()
