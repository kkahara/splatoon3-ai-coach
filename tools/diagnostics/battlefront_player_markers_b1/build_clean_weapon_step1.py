"""Build provenance-pinned HUD crops for the human-guided weapon review."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[3]
MARKER_STUDY = ROOT / "analysis" / "battlefront_player_markers_b1"
OUT = ROOT / "analysis" / "battlefront_clean_weapon_templates_v1"
REFERENCE_FRAME_INDEX = 60
SLOT_CROPS = (
    ("orange_1", "orange", 516, 18, 88, 94),
    ("orange_2", "orange", 610, 18, 88, 94),
    ("orange_3", "orange", 700, 18, 88, 94),
    ("orange_4", "orange", 796, 18, 88, 94),
    ("purple_1", "purple", 1040, 18, 88, 94),
    ("purple_2", "purple", 1137, 18, 88, 94),
    ("purple_3", "purple", 1227, 18, 88, 94),
    ("purple_4", "purple", 1318, 18, 88, 94),
)


def sha256(path: Path) -> str:
    """Return a SHA-256 digest for immutable source or derivative bytes."""
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def frame_pts(video: Path, frame_index: int) -> int | None:
    """Read an observed frame PTS; return unavailable when ffprobe lacks it."""
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-read_intervals",
            "0%+2",
            "-show_entries",
            "frame=best_effort_timestamp",
            "-of",
            "json",
            str(video),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    frames = json.loads(result.stdout).get("frames", [])
    value = (
        frames[frame_index].get("best_effort_timestamp")
        if len(frames) > frame_index
        else None
    )
    return int(value) if value not in (None, "N/A") else None


def extract_frame(video: Path, frame_index: int) -> object:
    """Decode one exact zero-based frame without deriving timing from FPS."""
    capture = cv2.VideoCapture(str(video))
    try:
        capture.set(cv2.CAP_PROP_POS_FRAMES, frame_index)
        ok, image = capture.read()
    finally:
        capture.release()
    if not ok or image is None:
        raise ValueError(f"unable to decode source frame {frame_index}")
    if image.shape[:2] != (1080, 1920):
        raise ValueError(
            f"unexpected source image dimensions: {image.shape[1]}x{image.shape[0]}"
        )
    return image


def build(output: Path = OUT) -> Path:
    """Create the Step 1 study once; never overwrite human review history."""
    if output.exists():
        raise FileExistsError(f"refusing to overwrite existing Step 1 study: {output}")
    manifest_path = MARKER_STUDY / "manifest.json"
    marker_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    source = marker_manifest["source_recording"]
    video = Path(source["path"])
    if not video.is_file() or sha256(video) != source["sha256"]:
        raise ValueError("Scorch Gorge source recording is missing or hash-mismatched")
    image = extract_frame(video, REFERENCE_FRAME_INDEX)
    pts = frame_pts(video, REFERENCE_FRAME_INDEX)
    time_base = source.get("time_base")
    output.mkdir(parents=True)
    crops = output / "hud_crops"
    crops.mkdir()
    source_frame = output / "source_frame_f00060.png"
    if not cv2.imwrite(str(source_frame), image):
        raise ValueError("unable to write source-frame derivative")
    slots = []
    for ordinal, crop_spec in enumerate(SLOT_CROPS, start=1):
        slot_id, observed_team_color, x, y, width, height = crop_spec
        crop = image[y : y + height, x : x + width]
        crop_path = crops / f"{ordinal:02d}_{slot_id}.png"
        if crop.shape[:2] != (height, width) or not cv2.imwrite(str(crop_path), crop):
            raise ValueError(f"unable to write crop for {slot_id}")
        slots.append(
            {
                "slot_id": slot_id,
                "slot_index": ordinal,
                "observed_team_color": observed_team_color,
                "team_color_is_player_team_identity": False,
                "crop_path": str(crop_path.relative_to(output)),
                "crop_sha256": sha256(crop_path),
                "crop_bounds_px": [x, y, x + width, y + height],
                "source_frame_sha256": sha256(source_frame),
                "roster_x_status": "requires_human_visual_review",
                "proposed_weapon_candidates": [],
                "clean_reference_status": "not_imported_pending_weapon_confirmation",
            }
        )
    document = {
        "schema_version": 1,
        "study_id": "clean_weapon_templates_step1_v1",
        "purpose": "inspection_only_human_guided_hud_weapon_confirmation",
        "source_recording": {
            "filename": video.name,
            "sha256": source["sha256"],
            "path": str(video),
            "source_marker_manifest_sha256": sha256(manifest_path),
        },
        "source_frame": {
            "frame_index": REFERENCE_FRAME_INDEX,
            "source_pts": pts,
            "source_time_base": time_base,
            "video_time_seconds": (
                pts / 60 if pts is not None and time_base == "1/60" else None
            ),
            "timing_status": "observed_pts" if pts is not None else "unavailable",
            "image_dimensions": [1920, 1080],
            "derived_frame_path": source_frame.name,
            "derived_frame_sha256": sha256(source_frame),
        },
        "slots": slots,
        "external_reference_catalog": [
            {
                "catalog_id": "s3_pixel_icons",
                "url": "https://github.com/hacceuee/s3-pixel-icons",
                "asset_bytes_imported": False,
                "terms_status": (
                    "catalog disclaims Nintendo IP authority and limits icons to "
                    "non-commercial/personal fan-project use; exact asset and use "
                    "must be reviewed before import"
                ),
                "candidate_role": (
                    "possible clean-reference source after human weapon confirmation"
                ),
            },
            {
                "catalog_id": "nintendo_game_content_guidelines",
                "url": "https://www.nintendo.co.jp/networkservice_guideline/en/index.html",
                "asset_bytes_imported": False,
                "terms_status": (
                    "guidelines concern sharing gameplay content and do not grant a "
                    "standalone asset license"
                ),
                "candidate_role": "rights boundary, not an asset source",
            },
        ],
        "limitations": [
            "HUD cards are source-derived roster crops, not clean weapon templates.",
            (
                "No external artwork is imported before exact weapon identity and "
                "asset terms are confirmed."
            ),
            "Observed roster-side color is not team identity or player identity.",
            (
                "No roster X at this step would not establish actual survival or "
                "connectivity."
            ),
        ],
    }
    (output / "step1_manifest.json").write_text(
        json.dumps(document, indent=2) + "\n", encoding="utf-8"
    )
    return output


if __name__ == "__main__":
    print(build())
