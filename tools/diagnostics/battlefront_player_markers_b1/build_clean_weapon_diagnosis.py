"""Build source-pinned visual examples from completed clean-weapon reviews."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[3]
STUDY = ROOT / "analysis" / "battlefront_clean_weapon_templates_v1"
MARKER_STUDY = ROOT / "analysis" / "battlefront_player_markers_b1"
RUN = STUDY / "matching_runs" / "run_0001"
OUTPUT = RUN / "visual_failure_examples"


def sha256(path: Path) -> str:
    """Return SHA-256 of the exact stored bytes."""
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_json(path: Path) -> dict:
    """Load a study JSON artifact."""
    return json.loads(path.read_text(encoding="utf-8"))


def _latest_review(frame_id: str) -> dict:
    revisions = sorted(
        (STUDY / "matching_reviews").glob(
            f"{frame_id}.weapon_matches.r[0-9][0-9][0-9][0-9].json"
        )
    )
    if not revisions:
        raise ValueError(f"missing human review for {frame_id}")
    review = load_json(revisions[-1])
    if not review.get("frame_complete"):
        raise ValueError(f"review is not complete for {frame_id}")
    return review


def _find_proposal(frame: dict, arm: str, proposal_id: str) -> dict:
    return next(
        item
        for item in frame["arms"][arm]
        if item["proposal_id"] == proposal_id
    )


def _confirmed_matches(frames: list[dict]) -> list[dict]:
    matches = []
    for frame in frames:
        review = _latest_review(frame["frame_id"])
        for arm, arm_review in review["arms"].items():
            for proposal_id, label in arm_review["decisions"].items():
                if label.get("decision") != "correct":
                    continue
                proposal = _find_proposal(frame, arm, proposal_id)
                weapon_id = label.get("weapon_id")
                hypothesis = next(
                    (
                        item
                        for item in proposal["hypotheses"]
                        if item["weapon_id"] == weapon_id
                    ),
                    proposal["hypotheses"][0],
                )
                matches.append(
                    {
                        "frame_id": frame["frame_id"],
                        "video_time_seconds": frame["video_time_seconds"],
                        "image_sha256": frame["image_sha256"],
                        "arm": arm,
                        "proposal_id": proposal_id,
                        "bbox_px": proposal["bbox_px"],
                        "center_px": proposal["center_px"],
                        "weapon_id": weapon_id,
                        "weapon_name": hypothesis["weapon_name"],
                        "slot_id": hypothesis["slot_id"],
                        "score": proposal["top_score"],
                        "matching_method": hypothesis["matching_method"],
                    }
                )
    return matches


def _deduplicate(matches: list[dict]) -> list[dict]:
    examples = []
    for match in matches:
        duplicate = next(
            (
                item
                for item in examples
                if item["frame_id"] == match["frame_id"]
                and item["weapon_id"] == match["weapon_id"]
                and sum(
                    (a - b) ** 2
                    for a, b in zip(
                        item["center_px"], match["center_px"], strict=True
                    )
                )
                <= 24**2
            ),
            None,
        )
        if duplicate:
            duplicate["confirmed_by"].append(
                {
                    "arm": match["arm"],
                    "proposal_id": match["proposal_id"],
                    "score": match["score"],
                    "matching_method": match["matching_method"],
                }
            )
            continue
        examples.append(
            {
                **match,
                "confirmed_by": [
                    {
                        "arm": match["arm"],
                        "proposal_id": match["proposal_id"],
                        "score": match["score"],
                        "matching_method": match["matching_method"],
                    }
                ],
            }
        )
    return examples


def _asset_indexes() -> tuple[dict, dict]:
    catalog = load_json(STUDY / "reference_catalog.json")
    assets = {item["stable_id"]: item for item in catalog["assets"]}
    step1 = load_json(STUDY / "step1_manifest.json")
    slots = {item["slot_id"]: item for item in step1["slots"]}
    return assets, slots


def _write_map_crop(example: dict, image_path: Path, destination: Path) -> None:
    image = cv2.imread(str(image_path), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"cannot read source image: {image_path}")
    height, width = image.shape[:2]
    x, y, box_width, box_height = example["bbox_px"]
    pad_x = max(3, round(box_width * 0.25))
    pad_y = max(3, round(box_height * 0.25))
    left = max(0, x - pad_x)
    top = max(0, y - pad_y)
    right = min(width, x + box_width + pad_x)
    bottom = min(height, y + box_height + pad_y)
    crop = image[top:bottom, left:right]
    if crop.size == 0:
        raise ValueError(f"empty map crop for {example['frame_id']}")
    if not cv2.imwrite(str(destination), crop):
        raise OSError(f"cannot write map crop: {destination}")


def build() -> Path:
    """Create the small deduplicated set of confirmed visual examples."""
    artifact_path = RUN / "proposals.json"
    artifact = load_json(artifact_path)
    source_manifest_path = MARKER_STUDY / "manifest.json"
    source_manifest = load_json(source_manifest_path)
    source_frames = {item["frame_id"]: item for item in source_manifest["frames"]}
    frames = artifact["frames"]
    examples = _deduplicate(_confirmed_matches(frames))
    assets, slots = _asset_indexes()
    OUTPUT.mkdir(parents=True, exist_ok=True)

    records = []
    for index, example in enumerate(examples, start=1):
        frame_source = source_frames[example["frame_id"]]
        image_path = MARKER_STUDY / frame_source["image_path"]
        if sha256(image_path) != example["image_sha256"]:
            raise ValueError(f"source frame hash mismatch: {example['frame_id']}")
        asset = assets[example["weapon_id"]]
        slot = slots[example["slot_id"]]
        map_name = f"example_{index:02d}_map_crop.png"
        _write_map_crop(example, image_path, OUTPUT / map_name)
        example.update(
            {
                "example_id": f"example_{index:02d}",
                "map_crop_path": f"visual_failure_examples/{map_name}",
                "map_crop_note": (
                    "source crop around reviewed proposal bounds with 25% context margin"
                ),
                "map_crop_sha256": sha256(OUTPUT / map_name),
                "clean_image_path": asset["local_path"],
                "clean_image_sha256": asset["sha256"],
                "hud_crop_path": slot["crop_path"],
                "hud_crop_sha256": slot["crop_sha256"],
                "source_frame_path": frame_source["image_path"],
                "source_recording_sha256": artifact["source_recording_sha256"],
            }
        )
        records.append(example)

    output = {
        "schema_version": 1,
        "purpose": "human_visual_diagnosis_of_confirmed_weapon_match_proposals",
        "source_proposals_sha256": sha256(artifact_path),
        "source_manifest_sha256": sha256(source_manifest_path),
        "records": records,
        "deduplication": (
            "same frame and weapon; centers within 24 px; retain both method labels"
        ),
    }
    destination = OUTPUT / "manifest.json"
    destination.write_text(
        json.dumps(output, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return destination


if __name__ == "__main__":
    print(build())
