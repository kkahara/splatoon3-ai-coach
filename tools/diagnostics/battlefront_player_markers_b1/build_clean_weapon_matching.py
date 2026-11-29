"""Create a small provenance-pinned clean-template/raw-HUD comparison run."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
MARKER_STUDY = ROOT / "analysis" / "battlefront_player_markers_b1"
STUDY = ROOT / "analysis" / "battlefront_clean_weapon_templates_v1"
FRAME_IDS = ("m08_f07200", "m08_f07800", "m08_f08700")
MAP_SEARCH_RECT = [0, 128, 1668, 930]
MAX_PROPOSALS_PER_ARM_FRAME = 12
PEAKS_PER_TEMPLATE_SCALE = 8
CLEAN_SCALES = (0.10, 0.125, 0.15)
RAW_HUD_SCALES = (0.29, 0.36, 0.43)


def sha256(path: Path) -> str:
    """Hash original artifact bytes for input provenance."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def proposal_peaks(
    result: np.ndarray, width: int, height: int, limit: int
) -> list[tuple[float, int, int]]:
    """Return ranked spatial peaks while suppressing nearby peaks of one template."""
    working = result.copy()
    peaks = []
    for _ in range(limit):
        _, score, _, location = cv2.minMaxLoc(working)
        if not np.isfinite(score):
            break
        x, y = location
        peaks.append((float(score), x, y))
        left = max(0, x - max(1, width // 2))
        top = max(0, y - max(1, height // 2))
        right = min(working.shape[1], x + width + max(1, width // 2))
        bottom = min(working.shape[0], y + height + max(1, height // 2))
        working[top:bottom, left:right] = -1.0
    return peaks


def intersection_over_union(first: list[int], second: list[int]) -> float:
    """Calculate IoU for source-image [x, y, width, height] boxes."""
    left = max(first[0], second[0])
    top = max(first[1], second[1])
    right = min(first[0] + first[2], second[0] + second[2])
    bottom = min(first[1] + first[3], second[1] + second[3])
    intersection = max(0, right - left) * max(0, bottom - top)
    area_first = first[2] * first[3]
    area_second = second[2] * second[3]
    union = area_first + area_second - intersection
    return intersection / union if union else 0.0


def find_arm_peaks(
    frame: np.ndarray,
    assets: list[dict],
    arm: str,
    crop_root: Path,
) -> list[dict]:
    """Generate ranked template-match locations for one comparison arm."""
    x0, y0, x1, y1 = MAP_SEARCH_RECT
    search = cv2.cvtColor(frame[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    records = []
    for asset in assets:
        template_path = (
            STUDY / asset["local_path"]
            if arm == "clean_templates"
            else crop_root / f"{asset['slot_index']:02d}_{asset['slot_id']}.png"
        )
        source = cv2.imread(str(template_path), cv2.IMREAD_UNCHANGED)
        if source is None:
            raise ValueError(f"unable to read weapon template: {template_path}")
        if arm == "clean_templates":
            template_gray = cv2.cvtColor(source, cv2.COLOR_BGRA2GRAY)
            source_mask = np.where(source[:, :, 3] > 0, 255, 0).astype(np.uint8)
            scales = CLEAN_SCALES
            method = cv2.TM_CCORR_NORMED
        else:
            template_gray = cv2.cvtColor(source, cv2.COLOR_BGR2GRAY)
            source_mask = None
            scales = RAW_HUD_SCALES
            method = cv2.TM_CCOEFF_NORMED
        for scale in scales:
            width = max(8, round(template_gray.shape[1] * scale))
            height = max(8, round(template_gray.shape[0] * scale))
            resized = cv2.resize(
                template_gray, (width, height), interpolation=cv2.INTER_AREA
            )
            mask = (
                cv2.resize(source_mask, (width, height), interpolation=cv2.INTER_NEAREST)
                if source_mask is not None
                else None
            )
            response = cv2.matchTemplate(search, resized, method, mask=mask)
            for score, x, y in proposal_peaks(
                response, width, height, PEAKS_PER_TEMPLATE_SCALE
            ):
                records.append(
                    {
                        "bbox_px": [x + x0, y + y0, width, height],
                        "score": score,
                        "weapon_id": asset["stable_id"],
                        "weapon_name": asset["weapon_name"],
                        "slot_id": asset["slot_id"],
                        "scale": scale,
                        "template_dimensions_px": [
                            int(template_gray.shape[1]),
                            int(template_gray.shape[0]),
                        ],
                        "mask_used": mask is not None,
                        "matching_method": (
                            "TM_CCORR_NORMED with alpha mask"
                            if mask is not None
                            else "TM_CCOEFF_NORMED grayscale"
                        ),
                    }
                )
    return records


def consolidate(records: list[dict], arm: str) -> list[dict]:
    """Merge overlapping scale/duplicate-weapon peaks and retain a fixed budget."""
    records.sort(key=lambda item: item["score"], reverse=True)
    groups: list[dict] = []
    for record in records:
        group = next(
            (
                item
                for item in groups
                if intersection_over_union(item["bbox_px"], record["bbox_px"]) >= 0.25
            ),
            None,
        )
        if group is None:
            groups.append({"bbox_px": record["bbox_px"], "hypotheses": [record]})
        else:
            group["hypotheses"].append(record)
    groups.sort(
        key=lambda item: max(h["score"] for h in item["hypotheses"]), reverse=True
    )
    output = []
    for index, group in enumerate(groups[:MAX_PROPOSALS_PER_ARM_FRAME], start=1):
        box = group["bbox_px"]
        output.append(
            {
                "proposal_id": f"{arm}_{index:02d}",
                "bbox_px": box,
                "center_px": [box[0] + box[2] / 2, box[1] + box[3] / 2],
                "top_score": max(
                    hypothesis["score"] for hypothesis in group["hypotheses"]
                ),
                "hypotheses": group["hypotheses"],
            }
        )
    return output


def build_run() -> Path:
    """Build one run; check source identity and stop on any provenance mismatch."""
    catalog_path = STUDY / "reference_catalog.json"
    approval_path = sorted(
        (STUDY / "reference_reviews").glob(
            "clean_weapon_assets.r[0-9][0-9][0-9][0-9].json"
        )
    )[-1]
    approval = json.loads(approval_path.read_text(encoding="utf-8"))
    if any(item["decision"] != "approve" for item in approval["decisions"].values()):
        raise ValueError("all eight clean artwork references require human approval")
    if approval["map_matching_authorized"] is not False:
        raise ValueError("artwork review must remain separate from match judgments")
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    if approval["catalog_sha256"] != sha256(catalog_path):
        raise ValueError("artwork approval refers to a different catalog revision")

    manifest_path = MARKER_STUDY / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_by_id = {frame["frame_id"]: frame for frame in manifest["frames"]}
    for frame_id in FRAME_IDS:
        entry = manifest_by_id[frame_id]
        if entry["split"] != "development":
            raise ValueError(f"frame is not development-only: {frame_id}")
        image_path = MARKER_STUDY / entry["image_path"]
        if sha256(image_path) != entry["image_sha256"]:
            raise ValueError(f"source frame hash mismatch: {frame_id}")
    output_root = STUDY / "matching_runs"
    output_root.mkdir(exist_ok=True)
    run_path = output_root / "run_0001"
    if run_path.exists():
        raise FileExistsError(f"refusing to overwrite existing matching run: {run_path}")
    run_path.mkdir()
    crop_catalog = {slot["slot_id"]: slot for slot in json.loads(
        (STUDY / "step1_manifest.json").read_text(encoding="utf-8")
    )["slots"]}
    assets = [
        {**asset, "slot_index": crop_catalog[asset["slot_id"]]["slot_index"]}
        for asset in catalog["assets"]
    ]
    frames = []
    crop_root = STUDY / "hud_crops"
    for frame_id in FRAME_IDS:
        entry = manifest_by_id[frame_id]
        image_path = MARKER_STUDY / entry["image_path"]
        frame = cv2.imread(str(image_path), cv2.IMREAD_COLOR)
        if frame is None:
            raise ValueError(f"unable to decode source frame: {frame_id}")
        arms = {}
        for arm in ("clean_templates", "raw_hud_crops"):
            peaks = find_arm_peaks(frame, assets, arm, crop_root)
            arms[arm] = consolidate(peaks, arm)
        frames.append(
            {
                "frame_id": frame_id,
                "video_time_seconds": entry["video_time_seconds"],
                "image_path": entry["image_path"],
                "image_sha256": entry["image_sha256"],
                "split": "development",
                "arms": arms,
            }
        )
    artifact = {
        "schema_version": 1,
        "run_id": "clean_weapon_map_matching_run_0001",
        "study_only": True,
        "source_recording_sha256": manifest["source_recording"]["sha256"],
        "source_manifest_sha256": sha256(manifest_path),
        "asset_catalog_sha256": sha256(catalog_path),
        "asset_approval_sha256": sha256(approval_path),
        "frames": frames,
        "configuration": {
            "method": "multi-scale grayscale template matching",
            "search_region_px_xyxy": MAP_SEARCH_RECT,
            "clean_scales_of_original_template": list(CLEAN_SCALES),
            "raw_hud_scales_of_original_crop": list(RAW_HUD_SCALES),
            "clean_template_policy": (
                "source PNG preserved; grayscale match with resized alpha mask"
            ),
            "raw_hud_policy": "source HUD crop preserved; grayscale rectangular match",
            "peak_selection": {
                "peaks_per_template_scale": PEAKS_PER_TEMPLATE_SCALE,
                "cross_template_merge_iou": 0.25,
                "proposal_budget_per_arm_frame": MAX_PROPOSALS_PER_ARM_FRAME,
            },
            "matching_scores_are_calibrated_probabilities": False,
            "frames_selected_from": "development only: 120s, 130s, 145s",
            "excluded": [
                "150s temporal holdout",
                "160s temporal holdout",
                "frozen battle-line baseline",
            ],
        },
    }
    (run_path / "proposals.json").write_text(
        json.dumps(artifact, indent=2) + "\n", encoding="utf-8"
    )
    return run_path


if __name__ == "__main__":
    print(build_run())
