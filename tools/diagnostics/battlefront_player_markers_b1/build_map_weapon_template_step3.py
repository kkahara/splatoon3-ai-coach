"""Build a bounded, provenance-pinned map-derived weapon-template study."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
STUDY = ROOT / "analysis" / "battlefront_clean_weapon_templates_v1"
MARKER_STUDY = ROOT / "analysis" / "battlefront_player_markers_b1"
OUTPUT_ROOT = STUDY / "map_derived_runs"
TARGET_FRAME_IDS = ("m08_f07200", "m08_f07800", "m08_f08700")
TEMPORAL_EXCLUSION_SECONDS = 30.0
MAP_SEARCH_RECT = (0, 128, 1668, 930)
MAP_SCALES = (0.65, 0.85)
MAX_PROPOSALS_PER_METHOD = 12
PEAKS_PER_TEMPLATE_SCALE = 2
MASK_METHOD = cv2.TM_CCORR_NORMED
USER_NOT_VISIBLE = {
    ("m08_f01800", "Path_Wst_Charger_Light_01"),
    ("m08_f03600", "Path_Wst_Shooter_Expert_00"),
    ("m08_f07800", "Path_Wst_Brush_Heavy_00"),
    ("m08_f08400", "Path_Wst_Shooter_Expert_00"),
    ("m08_f08700", "Path_Wst_Roller_Compact_01"),
    ("m08_f12300", "Path_Wst_Blaster_Middle_00"),
    ("m08_f13800", "Path_Wst_Blaster_Middle_00"),
    ("m08_f13800", "Path_Wst_Stringer_Normal_02"),
    ("m08_f15600", "Path_Wst_Brush_Heavy_00"),
    ("m08_f16200", "Path_Wst_Maneuver_Normal_01"),
    ("m08_f16200", "Path_Wst_Shooter_Expert_02"),
}


def sha256(path: Path) -> str:
    """Hash an artifact's exact stored bytes."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path: Path) -> dict:
    """Read one JSON artifact."""
    return json.loads(path.read_text(encoding="utf-8"))


def all_example_revisions() -> list[dict]:
    """Load every immutable crop revision and verify every crop hash."""
    directory = STUDY / "map_weapon_examples"
    examples = []
    for path in directory.glob("map_weapon_example_*.r[0-9][0-9][0-9][0-9].json"):
        record = read_json(path)
        record["source_record_path"] = path.relative_to(STUDY).as_posix()
        examples.append(record)
    examples = sorted(
        examples,
        key=lambda item: (
            item["video_time_seconds"],
            item["weapon_id"],
            item["example_id"],
        ),
    )
    for record in examples:
        crop = STUDY / record["crop_path"]
        if not crop.is_file() or sha256(crop) != record["crop_sha256"]:
            raise ValueError(f"saved crop hash mismatch: {record['example_id']}")
        if record["decision"] not in {"confirmed", "corrected"}:
            raise ValueError(f"crop is not identity-confirmed: {record['example_id']}")
    return examples


def background_mask(image: np.ndarray) -> tuple[np.ndarray | None, str]:
    """Return a conservative foreground mask only for simple border backgrounds."""
    height, width = image.shape[:2]
    lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB).astype(np.float32)
    border_width = max(2, min(height, width) // 6)
    border = np.concatenate(
        (
            lab[:border_width].reshape(-1, 3),
            lab[-border_width:].reshape(-1, 3),
            lab[:, :border_width].reshape(-1, 3),
            lab[:, -border_width:].reshape(-1, 3),
        )
    )
    background = np.median(border, axis=0)
    distances = np.linalg.norm(border - background, axis=1)
    border_spread = float(np.percentile(distances, 90))
    if border_spread > 18.0:
        return None, f"unusable: textured crop border (p90={border_spread:.1f})"
    full_distance = np.linalg.norm(lab - background, axis=2)
    threshold = max(18.0, border_spread + 8.0)
    mask = (full_distance > threshold).astype(np.uint8) * 255
    mask = cv2.morphologyEx(
        mask, cv2.MORPH_CLOSE, np.ones((3, 3), dtype=np.uint8), iterations=1
    )
    foreground_fraction = float(np.count_nonzero(mask)) / mask.size
    if not 0.08 <= foreground_fraction <= 0.82:
        return None, f"unusable: foreground coverage {foreground_fraction:.2f}"
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if count <= 1 or int(stats[1:, cv2.CC_STAT_AREA].max()) < 6:
        return None, "unusable: no stable foreground component"
    largest_label = int(np.argmax(stats[1:, cv2.CC_STAT_AREA])) + 1
    cleaned = np.where(labels == largest_label, 255, 0).astype(np.uint8)
    retained = float(np.count_nonzero(cleaned)) / max(1, np.count_nonzero(mask))
    if retained < 0.35:
        return None, "unusable: foreground separates into competing components"
    return cleaned, f"usable: border spread {border_spread:.1f}, retained {retained:.2f}"


def save_template_variants(record: dict, output: Path) -> dict:
    """Write original reference metadata and derived background/edge variants."""
    crop_path = STUDY / record["crop_path"]
    image = cv2.imread(str(crop_path), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"unable to decode crop: {crop_path}")
    key = record["example_id"] + f"_r{record['annotation_revision']:04d}"
    reduced_rel = Path("templates") / key / "background_reduced.png"
    edge_rel = Path("templates") / key / "edges.png"
    folder = output / "templates" / key
    folder.mkdir(parents=True)
    mask, reason = background_mask(image)
    reduced_sha = None
    reduced_available = mask is not None
    if mask is not None:
        rgba = cv2.cvtColor(image, cv2.COLOR_BGR2BGRA)
        rgba[:, :, 3] = mask
        if not cv2.imwrite(str(output / reduced_rel), rgba):
            raise OSError(f"could not write reduced template: {key}")
        reduced_sha = sha256(output / reduced_rel)
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(gray, (3, 3), 0), 35, 100)
    if not cv2.imwrite(str(output / edge_rel), edges):
        raise OSError(f"could not write edge template: {key}")
    return {
        "example_id": record["example_id"],
        "annotation_revision": record["annotation_revision"],
        "weapon_id": record["weapon_id"],
        "weapon_name": record["weapon_name"],
        "source_frame_id": record["frame_id"],
        "source_video_time_seconds": record["video_time_seconds"],
        "source_crop_path": record["crop_path"],
        "source_record_path": record.get("source_record_path"),
        "source_crop_sha256": record["crop_sha256"],
        "source_frame_sha256": record["source_frame_sha256"],
        "source_crop_xywh": record["crop_xywh"],
        "variants": {
            "map_original": {
                "path": record["crop_path"],
                "sha256": record["crop_sha256"],
                "derived": False,
                "status": "available",
            },
            "map_background_reduced": {
                "path": reduced_rel.as_posix() if reduced_available else None,
                "sha256": reduced_sha,
                "derived": True,
                "status": "available" if reduced_available else "unusable",
                "reason": reason,
            },
            "map_edges": {
                "path": edge_rel.as_posix(),
                "sha256": sha256(output / edge_rel),
                "derived": True,
                "status": "available",
                "method": "grayscale, GaussianBlur 3x3, Canny thresholds 35/100",
            },
        },
    }


def find_peaks(
    response: np.ndarray, width: int, height: int
) -> list[tuple[float, int, int]]:
    """Select spatially separated maxima for a single template scale."""
    working = response.copy()
    result = []
    for _ in range(PEAKS_PER_TEMPLATE_SCALE):
        _, score, _, point = cv2.minMaxLoc(working)
        if not np.isfinite(score):
            break
        x, y = point
        result.append((float(score), x, y))
        x0, y0 = max(0, x - width), max(0, y - height)
        x1 = min(working.shape[1], x + width * 2)
        y1 = min(working.shape[0], y + height * 2)
        working[y0:y1, x0:x1] = -1.0
    return result


def box_iou(first: list[int], second: list[int]) -> float:
    """Calculate overlap for [x, y, width, height] boxes."""
    x0, y0 = max(first[0], second[0]), max(first[1], second[1])
    x1 = min(first[0] + first[2], second[0] + second[2])
    y1 = min(first[1] + first[3], second[1] + second[3])
    intersection = max(0, x1 - x0) * max(0, y1 - y0)
    union = first[2] * first[3] + second[2] * second[3] - intersection
    return intersection / union if union else 0.0


def template_image(
    template: dict, variant: str, output: Path
) -> tuple[np.ndarray, np.ndarray | None]:
    """Load one template and optional foreground mask for matching."""
    record = template["variants"][variant]
    path = STUDY / record["path"] if not record["derived"] else output / record["path"]
    raw = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if raw is None:
        raise ValueError(f"unable to read template: {path}")
    if variant == "map_background_reduced":
        return cv2.cvtColor(raw[:, :, :3], cv2.COLOR_BGR2GRAY), raw[:, :, 3]
    if variant == "map_edges":
        return raw, None
    return cv2.cvtColor(raw, cv2.COLOR_BGR2GRAY), None


def map_proposals(
    frame_id: str,
    source_time: float,
    source_image: np.ndarray,
    templates: list[dict],
    variant: str,
    output: Path,
) -> list[dict]:
    """Match eligible, non-neighboring map templates and retain 12 proposals."""
    x0, y0, x1, y1 = MAP_SEARCH_RECT
    search_source = source_image[y0:y1, x0:x1]
    search = (
        cv2.Canny(
            cv2.GaussianBlur(cv2.cvtColor(search_source, cv2.COLOR_BGR2GRAY), (3, 3), 0),
            35,
            100,
        )
        if variant == "map_edges"
        else cv2.cvtColor(search_source, cv2.COLOR_BGR2GRAY)
    )
    hypotheses = []
    for template in templates:
        if (
            abs(template["source_video_time_seconds"] - source_time)
            <= TEMPORAL_EXCLUSION_SECONDS
        ):
            continue
        if template["variants"][variant]["status"] != "available":
            continue
        base, source_mask = template_image(template, variant, output)
        method = MASK_METHOD if source_mask is not None else cv2.TM_CCOEFF_NORMED
        for scale in MAP_SCALES:
            width, height = (
                max(8, round(base.shape[1] * scale)),
                max(8, round(base.shape[0] * scale)),
            )
            if width >= search.shape[1] or height >= search.shape[0]:
                continue
            resized = cv2.resize(base, (width, height), interpolation=cv2.INTER_AREA)
            mask = (
                cv2.resize(source_mask, (width, height), interpolation=cv2.INTER_NEAREST)
                if source_mask is not None
                else None
            )
            response = cv2.matchTemplate(search, resized, method, mask=mask)
            for score, px, py in find_peaks(response, width, height):
                box = [px + x0, py + y0, width, height]
                hypotheses.append(
                    {
                        "bbox_px": box,
                        "score": score,
                        "weapon_id": template["weapon_id"],
                        "weapon_name": template["weapon_name"],
                        "source_example_id": template["example_id"],
                        "source_example_revision": template["annotation_revision"],
                        "source_frame_id": template["source_frame_id"],
                        "source_crop_path": template["variants"][variant]["path"],
                        "source_crop_sha256": template["variants"][variant]["sha256"],
                        "scale": scale,
                        "matching_method": "TM_CCORR_NORMED with alpha mask"
                        if mask is not None
                        else "TM_CCOEFF_NORMED grayscale/edge",
                        "mask_used": mask is not None,
                    }
                )
    hypotheses.sort(key=lambda item: item["score"], reverse=True)
    groups = []
    for hypothesis in hypotheses:
        group = next(
            (
                item
                for item in groups
                if box_iou(item["bbox_px"], hypothesis["bbox_px"]) >= 0.25
            ),
            None,
        )
        if group is None:
            groups.append({"bbox_px": hypothesis["bbox_px"], "hypotheses": [hypothesis]})
        else:
            group["hypotheses"].append(hypothesis)
    groups.sort(
        key=lambda item: max(h["score"] for h in item["hypotheses"]), reverse=True
    )
    proposals = []
    for index, group in enumerate(groups[:MAX_PROPOSALS_PER_METHOD], start=1):
        box = group["bbox_px"]
        ordered = sorted(
            group["hypotheses"], key=lambda item: item["score"], reverse=True
        )
        proposals.append(
            {
                "proposal_id": f"{variant}_{index:02d}",
                "bbox_px": box,
                "center_px": [box[0] + box[2] / 2, box[1] + box[3] / 2],
                "top_score": ordered[0]["score"],
                "top_weapon_id": ordered[0]["weapon_id"],
                "top_weapon_name": ordered[0]["weapon_name"],
                "hypotheses": ordered[:20],
            }
        )
    return proposals


def make_inventory_labels(
    examples: list[dict], weapons: list[dict], frames: list[dict]
) -> list[dict]:
    """Freeze observed crop labels and user-designated not-visible combinations."""
    visible: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for item in examples:
        visible[(item["frame_id"], item["weapon_id"])].append(item)
    labels = []
    for frame in frames:
        for weapon in weapons:
            key = (frame["frame_id"], weapon["stable_id"])
            records = visible.get(key, [])
            if key in USER_NOT_VISIBLE:
                if records:
                    raise ValueError(
                        "user-designated not-visible item has a saved crop: "
                        f"{key[0]} / {weapon['weapon_name']}"
                    )
                labels.append(
                    {
                        "frame_id": frame["frame_id"],
                        "video_time_seconds": frame["video_time_seconds"],
                        "weapon_id": weapon["stable_id"],
                        "weapon_name": weapon["weapon_name"],
                        "visibility": "not_visible",
                        "basis": "user_designated",
                        "independently_verified": False,
                    }
                )
            elif records:
                labels.append(
                    {
                        "frame_id": frame["frame_id"],
                        "video_time_seconds": frame["video_time_seconds"],
                        "weapon_id": weapon["stable_id"],
                        "weapon_name": weapon["weapon_name"],
                        "visibility": "visible",
                        "basis": "human_confirmed_map_crop",
                        "source_examples": [
                            {
                                "example_id": item["example_id"],
                                "annotation_revision": item["annotation_revision"],
                                "crop_xywh": item["crop_xywh"],
                                "crop_sha256": item["crop_sha256"],
                            }
                            for item in records
                        ],
                    }
                )
            else:
                labels.append(
                    {
                        "frame_id": frame["frame_id"],
                        "video_time_seconds": frame["video_time_seconds"],
                        "weapon_id": weapon["stable_id"],
                        "weapon_name": weapon["weapon_name"],
                        "visibility": "unknown",
                        "basis": "no current crop record outside user designations",
                        "independently_verified": False,
                    }
                )
    not_visible_count = sum(item["visibility"] == "not_visible" for item in labels)
    if not_visible_count != len(USER_NOT_VISIBLE):
        raise ValueError(
            f"expected {len(USER_NOT_VISIBLE)} user-designated absences, "
            f"found {not_visible_count}"
        )
    return labels


def build_run() -> Path:
    """Write templates, labels, and proposals as a new immutable run."""
    output = OUTPUT_ROOT / "run_0001"
    if output.exists():
        raise FileExistsError(f"refusing to overwrite existing run: {output}")
    source_manifest_path = MARKER_STUDY / "manifest.json"
    source_manifest = read_json(source_manifest_path)
    source_by_id = {item["frame_id"]: item for item in source_manifest["frames"]}
    inventory_frames = [
        item
        for item in source_manifest["frames"]
        if item.get("split") == "development"
        and item.get("stage_id") == "scorch_gorge"
        and item.get("map_registration_verified")
    ]
    inventory_frames.sort(key=lambda item: item["video_time_seconds"])
    targets = [source_by_id[item] for item in TARGET_FRAME_IDS]
    if any(item["split"] != "development" for item in targets):
        raise ValueError("all Step 3 target frames must be development frames")
    catalog_path = STUDY / "reference_catalog.json"
    catalog = read_json(catalog_path)
    approval_paths = sorted(
        (STUDY / "reference_reviews").glob(
            "clean_weapon_assets.r[0-9][0-9][0-9][0-9].json"
        )
    )
    approval_path = approval_paths[-1]
    approval = read_json(approval_path)
    if any(item["decision"] != "approve" for item in approval["decisions"].values()):
        raise ValueError("clean reference artwork approval is incomplete")
    example_revisions = all_example_revisions()
    for record in example_revisions:
        source = source_by_id.get(record["frame_id"])
        if not source or source["split"] != "development":
            raise ValueError(
                f"map crop is not from a development frame: {record['example_id']}"
            )
        if record["source_frame_sha256"] != source["image_sha256"]:
            raise ValueError(
                f"map crop source-frame provenance mismatch: {record['example_id']}"
            )
    slot_manifest = read_json(STUDY / "step1_manifest.json")
    slots = {item["slot_id"]: item for item in slot_manifest["slots"]}
    weapons = []
    for asset in catalog["assets"]:
        slot = slots[asset["slot_id"]]
        weapons.append(
            {
                **asset,
                "hud_crop_path": slot["crop_path"],
                "hud_crop_sha256": slot["crop_sha256"],
            }
        )
    inventory = make_inventory_labels(example_revisions, weapons, inventory_frames)
    output.mkdir(parents=True)
    variant_records = [save_template_variants(item, output) for item in example_revisions]
    baseline_path = STUDY / "matching_runs" / "run_0001" / "proposals.json"
    baseline = read_json(baseline_path)
    baseline_by_id = {item["frame_id"]: item for item in baseline["frames"]}
    frames = []
    for target in targets:
        if target["frame_id"] not in baseline_by_id:
            raise ValueError(f"no preserved Step 2 baseline for {target['frame_id']}")
        image_path = MARKER_STUDY / target["image_path"]
        if sha256(image_path) != target["image_sha256"]:
            raise ValueError(f"target frame hash mismatch: {target['frame_id']}")
        image = cv2.imread(str(image_path), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError(f"could not decode target frame: {target['frame_id']}")
        arms = {
            "clean_templates": baseline_by_id[target["frame_id"]]["arms"][
                "clean_templates"
            ],
            "raw_hud_crops": baseline_by_id[target["frame_id"]]["arms"]["raw_hud_crops"],
        }
        for variant in ("map_original", "map_background_reduced", "map_edges"):
            arms[variant] = map_proposals(
                target["frame_id"],
                target["video_time_seconds"],
                image,
                variant_records,
                variant,
                output,
            )
        frames.append(
            {
                "frame_id": target["frame_id"],
                "video_time_seconds": target["video_time_seconds"],
                "image_path": target["image_path"],
                "image_sha256": target["image_sha256"],
                "split": "development",
                "arms": arms,
            }
        )
    artifact = {
        "schema_version": 1,
        "run_id": "map_derived_weapon_template_run_0001",
        "study_only": True,
        "source_recording_sha256": source_manifest["source_recording"]["sha256"],
        "source_manifest_sha256": sha256(source_manifest_path),
        "baseline_proposal_sha256": sha256(baseline_path),
        "asset_catalog_sha256": sha256(catalog_path),
        "artwork_approval_sha256": sha256(approval_path),
        "inventory_labels": inventory,
        "not_visible_user_designations": [
            {"frame_id": frame_id, "weapon_id": weapon_id}
            for frame_id, weapon_id in sorted(USER_NOT_VISIBLE)
        ],
        "templates": variant_records,
        "frames": frames,
        "configuration": {
            "target_frames": list(TARGET_FRAME_IDS),
            "target_split": "development only",
            "temporal_source_exclusion_seconds": TEMPORAL_EXCLUSION_SECONDS,
            "template_source_exclusion": "same frame and source crops within 30 seconds",
            "map_scales": list(MAP_SCALES),
            "proposal_budget_per_method_frame": MAX_PROPOSALS_PER_METHOD,
            "map_search_region_px_xyxy": list(MAP_SEARCH_RECT),
            "not_visible_labels": (
                "user-designated from absent crop records, based on the user's "
                "visual review; not independently verified; not counted as "
                "detector false negatives"
            ),
            "score_is_calibrated_confidence": False,
            "baseline_artifact_is_unchanged": True,
        },
    }
    (output / "proposals.json").write_text(
        json.dumps(artifact, indent=2) + "\n", encoding="utf-8"
    )
    (output / "inventory_labels.json").write_text(
        json.dumps({"schema_version": 1, "labels": inventory}, indent=2) + "\n",
        encoding="utf-8",
    )
    return output


if __name__ == "__main__":
    print(build_run())
