"""Score Step 3 proposal geometry against frozen crop labels for review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RUN = (
    ROOT
    / "analysis"
    / "battlefront_clean_weapon_templates_v1"
    / "map_derived_runs"
    / "run_0001"
)
METRICS_PATH = RUN / "automatic_spatial_metrics.json"
METHODS = (
    "clean_templates",
    "raw_hud_crops",
    "map_original",
    "map_background_reduced",
    "map_edges",
)


def sha256(path: Path) -> str:
    """Return the SHA-256 digest of exact file bytes."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def proposal_weapon(proposal: dict) -> str | None:
    """Return the highest-scoring weapon hypothesis for one proposal."""
    hypotheses = proposal.get("hypotheses", [])
    if not hypotheses:
        return None
    return max(hypotheses, key=lambda item: item["score"]).get("weapon_id")


def center_inside(center: list[float], box: list[int]) -> bool:
    """Check whether a proposal center falls inside a human crop rectangle."""
    return (
        box[0] <= center[0] <= box[0] + box[2] and box[1] <= center[1] <= box[1] + box[3]
    )


def score_frame(frame: dict, labels: list[dict], method: str) -> dict:
    """Apply one declared, top-hypothesis center-in-box scoring rule."""
    visible = [
        label
        for label in labels
        if label["frame_id"] == frame["frame_id"] and label["visibility"] == "visible"
    ]
    not_visible_ids = {
        label["weapon_id"]
        for label in labels
        if label["frame_id"] == frame["frame_id"] and label["visibility"] == "not_visible"
    }
    ground_truth = []
    for label in visible:
        for source in label.get("source_examples", []):
            ground_truth.append(
                {
                    "weapon_id": label["weapon_id"],
                    "box": source["crop_xywh"],
                    "example_id": source["example_id"],
                }
            )
    matched = set()
    correct = 0
    not_visible_proposals = 0
    proposals = sorted(
        frame["arms"][method],
        key=lambda item: max(
            (hypothesis["score"] for hypothesis in item.get("hypotheses", [])),
            default=item.get("top_score", 0.0),
        ),
        reverse=True,
    )
    for proposal in proposals:
        weapon_id = proposal_weapon(proposal)
        if weapon_id in not_visible_ids:
            not_visible_proposals += 1
        candidate = next(
            (
                index
                for index, truth in enumerate(ground_truth)
                if index not in matched
                and truth["weapon_id"] == weapon_id
                and center_inside(proposal["center_px"], truth["box"])
            ),
            None,
        )
        if candidate is not None:
            matched.add(candidate)
            correct += 1
    proposal_count = len(proposals)
    ground_truth_count = len(ground_truth)
    return {
        "frame_id": frame["frame_id"],
        "video_time_seconds": frame["video_time_seconds"],
        "proposals": proposal_count,
        "annotation_box_matches": correct,
        "nonmatching_proposals": proposal_count - correct,
        "proposal_precision": correct / proposal_count if proposal_count else None,
        "visible_crop_annotations": ground_truth_count,
        "visible_crop_annotations_matched": len(matched),
        "visible_annotation_coverage": (
            len(matched) / ground_truth_count if ground_truth_count else None
        ),
        "user_not_visible_weapon_hypotheses": not_visible_proposals,
        "not_visible_labels_used_as_false_negatives": False,
    }


def evaluate() -> dict:
    """Create per-method, per-frame spatial measurements without editing inputs."""
    artifact_path = RUN / "proposals.json"
    artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
    results = {}
    for method in METHODS:
        per_frame = [
            score_frame(frame, artifact["inventory_labels"], method)
            for frame in artifact["frames"]
        ]
        proposal_count = sum(item["proposals"] for item in per_frame)
        correct = sum(item["annotation_box_matches"] for item in per_frame)
        ground_truth = sum(item["visible_crop_annotations"] for item in per_frame)
        matched = sum(item["visible_crop_annotations_matched"] for item in per_frame)
        results[method] = {
            "per_frame": per_frame,
            "proposals": proposal_count,
            "annotation_box_matches": correct,
            "nonmatching_proposals": proposal_count - correct,
            "proposal_precision": correct / proposal_count if proposal_count else None,
            "visible_crop_annotations": ground_truth,
            "visible_crop_annotations_matched": matched,
            "visible_annotation_coverage": matched / ground_truth
            if ground_truth
            else None,
            "user_not_visible_weapon_hypotheses": sum(
                item["user_not_visible_weapon_hypotheses"] for item in per_frame
            ),
            "interpretation": (
                "automatic geometry check: highest-scoring weapon identity must match "
                "and proposal center must fall inside a human crop rectangle; not a "
                "substitute for the browser review"
            ),
        }
    return {
        "schema_version": 1,
        "run_id": artifact["run_id"],
        "proposal_artifact_sha256": sha256(artifact_path),
        "scoring_rule": (
            "greedy one-to-one top-hypothesis identity match with proposal center "
            "inside saved crop_xywh"
        ),
        "labels": (
            "human-confirmed crop rectangles are positives; 11 user-designated "
            "not_visible labels are not independently verified and are never "
            "false negatives"
        ),
        "methods": results,
    }


if __name__ == "__main__":
    report = evaluate()
    METRICS_PATH.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for method, values in report["methods"].items():
        precision = values["proposal_precision"]
        coverage = values["visible_annotation_coverage"]
        print(
            method,
            values["annotation_box_matches"],
            "/",
            values["proposals"],
            "precision",
            round(precision, 3) if precision is not None else "n/a",
            "coverage",
            round(coverage, 3) if coverage is not None else "n/a",
        )
