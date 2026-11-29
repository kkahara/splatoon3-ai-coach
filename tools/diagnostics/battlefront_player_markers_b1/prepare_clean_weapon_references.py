"""Validate the eight reviewed Leanny PNGs and record a small internal catalog."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[3]
STUDY = ROOT / "analysis" / "battlefront_clean_weapon_templates_v1"
ASSET_DIR = STUDY / "reference_assets" / "leanny_weapon_flat"
REVIEW_PATH = STUDY / "human_reviews" / "hud_weapon_decisions.r0001.json"
REPOSITORY = "https://github.com/Leanny/splat3"
COMMIT = "7280ff9cde8bb1c5dcef46c700c326471584d2e6"
WEAPONS = {
    "orange_1": ("Splattershot Pro", "Path_Wst_Shooter_Expert_00.png"),
    "orange_2": ("Splattershot Pro FRZ-N", "Path_Wst_Shooter_Expert_02.png"),
    "orange_3": ("Painbrush", "Path_Wst_Brush_Heavy_00.png"),
    "orange_4": ("Carbon Roller Deco", "Path_Wst_Roller_Compact_01.png"),
    "purple_1": ("Bulbz Tri-Stringer", "Path_Wst_Stringer_Normal_02.png"),
    "purple_2": ("Enperry Splat Dualies", "Path_Wst_Maneuver_Normal_01.png"),
    "purple_3": ("Blaster", "Path_Wst_Blaster_Middle_00.png"),
    "purple_4": ("Bamboozler 14 Mk II", "Path_Wst_Charger_Light_01.png"),
}
GIT_BLOBS = {
    "Path_Wst_Shooter_Expert_00.png": "50c02998636b723010f86dcaa5a93c98b9eaa993",
    "Path_Wst_Shooter_Expert_02.png": "beb54c1262f78c937fee3e19c310f9b7dd5e2bc7",
    "Path_Wst_Brush_Heavy_00.png": "9d49c7be1786eed2bffa8b2edf84eb70a088e1c5",
    "Path_Wst_Roller_Compact_01.png": "4d6ae55666e0df387cc73bdbd53349be33670357",
    "Path_Wst_Stringer_Normal_02.png": "227dceda7af82b22195a6670420ab7b812bb9b6c",
    "Path_Wst_Maneuver_Normal_01.png": "5b1c95161f22732277ee9ee0b6f2e433c2e0330e",
    "Path_Wst_Blaster_Middle_00.png": "8f16ac31013203ce4b763ec47082212f8eb84ea1",
    "Path_Wst_Charger_Light_01.png": "e1b01e2eb5f0195a665e864f407714341631515e",
}


def sha256(path: Path) -> str:
    """Hash a file's original bytes for study provenance."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_blob_sha(path: Path) -> str:
    """Calculate Git's SHA-1 blob identity for comparison with GitHub metadata."""
    data = path.read_bytes()
    return hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()


def build_catalog() -> Path:
    """Validate confirmed references and create a non-overwriting asset catalog."""
    destination = STUDY / "reference_catalog.json"
    if destination.exists():
        raise FileExistsError(f"refusing to replace reference catalog: {destination}")
    decisions = json.loads(REVIEW_PATH.read_text(encoding="utf-8"))["decisions"]
    if set(decisions) != set(WEAPONS):
        raise ValueError("review decisions do not match the eight pinned HUD slots")
    if any(decisions[key]["decision"] not in {"confirm", "correct"} for key in WEAPONS):
        raise ValueError("all eight weapons must be confirmed before catalog creation")

    entries = []
    for slot_id, (weapon_name, filename) in WEAPONS.items():
        decision = decisions[slot_id]
        if decision.get("candidate_label") != weapon_name:
            raise ValueError(
                f"human label changed for {slot_id}; review the asset mapping"
            )
        path = ASSET_DIR / filename
        if not path.is_file() or git_blob_sha(path) != GIT_BLOBS[filename]:
            raise ValueError(f"missing or mismatched pinned Leanny PNG: {filename}")
        image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
        if image is None or image.ndim != 3:
            raise ValueError(f"unsupported image format: {filename}")
        height, width, channels = image.shape
        entries.append(
            {
                "slot_id": slot_id,
                "weapon_name": weapon_name,
                "stable_id": Path(filename).stem,
                "local_path": str(path.relative_to(STUDY)),
                "sha256": sha256(path),
                "github_blob_sha1": GIT_BLOBS[filename],
                "source_url": f"{REPOSITORY}/blob/{COMMIT}/images/weapon_flat/{filename}",
                "raw_url": (
                    "https://raw.githubusercontent.com/Leanny/splat3/"
                    f"{COMMIT}/images/weapon_flat/{filename}"
                ),
                "dimensions_px": [width, height],
                "channels": channels,
                "alpha_channel_present": channels == 4,
                "asset_terms": (
                    "no repository license declared; internal study use only "
                    "pending rights clarification"
                ),
                "source_commit": COMMIT,
                "review_status": "pending_human_visual_approval",
                "source_hud_slot": slot_id,
                "source_hud_label": weapon_name,
                "human_step1_review_version": 1,
            }
        )
    catalog = {
        "schema_version": 1,
        "catalog_id": "leanny_confirmed_weapons_step2_v1",
        "study_only": True,
        "redistribution_status": "unresolved_do_not_redistribute",
        "repository": REPOSITORY,
        "source_commit": COMMIT,
        "license_file_status": "not_found_by_github_api",
        "assets": entries,
    }
    destination.write_text(json.dumps(catalog, indent=2) + "\n", encoding="utf-8")
    return destination


if __name__ == "__main__":
    print(build_catalog())
