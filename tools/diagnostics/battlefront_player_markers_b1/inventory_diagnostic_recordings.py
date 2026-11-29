"""Inventory top-down source recordings without decoding reserved images."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ADDITIONAL = (
    "RB27-M6H7-V94L-V95Q",
    "RCWX-8B5F-8MSH-CC7R",
    "ROK5-ME16-JB9D-3999",
    "RUFO-JMFG-D1A7-KX9G",
    "RMQ2-MCOR-PPP9-3BYН",
)
RESERVED = {"RB27-M6H7-V94L-V95Q", "RCWX-8B5F-8MSH-CC7R"}


def sha256(path: Path) -> str:
    """Hash the entire original file without modifying it."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def probe(path: Path) -> dict:
    """Read video stream/container metadata using ffprobe."""
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    data = json.loads(result.stdout)
    video = next(stream for stream in data["streams"] if stream["codec_type"] == "video")
    return {
        "duration_seconds": float(data["format"]["duration"]),
        "width": video["width"],
        "height": video["height"],
        "frame_rate": video["avg_frame_rate"],
        "container_creation_time": data["format"].get("tags", {}).get("creation_time"),
    }


def inventory(movies: Path) -> dict:
    """Build a conservative recording-level partition and integrity manifest."""
    old = sorted((movies / "review_topdown").rglob("*.mov"))
    discovered = sorted(
        path
        for path in movies.rglob("*")
        if path.is_file()
        and path.suffix.lower() == ".mov"
        and ("topdown" in path.name.lower() or "review_both" in path.name.lower())
    )
    additional = [path for path in discovered if path not in set(old)]
    for replay in ADDITIONAL:
        found = [path for path in additional if replay in path.name]
        if len(found) != 1:
            raise ValueError(
                f"Expected exactly one provided recording for {replay}: {found}"
            )
    prior_study = json.loads(
        (ROOT / "analysis/battle_frontline_phase1b/study.json").read_text()
    )
    examined = {x["recording_filename"] for x in prior_study["cases"]}
    old_inventory = json.loads(
        (ROOT / "analysis/battle_frontline_phase1b/recording_inventory.json").read_text()
    )
    old_hashes = {x["filename"]: x["sha256"] for x in old_inventory}
    items = []
    for path in old + additional:
        replay = next(
            (
                part
                for part in path.stem.split("_")
                if re.fullmatch(r"R[^_]+-[^_]+-[^_]+-[^_]+", part)
            ),
            None,
        )
        file_hash = sha256(path)
        if path.name in old_hashes and file_hash != old_hashes[path.name]:
            raise ValueError(f"Previously inventoried file changed: {path}")
        prior = path.name in examined
        partition = (
            "previously_examined"
            if prior
            else "candidate_reserved_evaluation"
            if replay in RESERVED
            else "new_development"
            if replay in ADDITIONAL
            else "unallocated_unverified"
        )
        date = re.search(r"(\d{4}-\d{2}-\d{2} \d{2}-\d{2}-\d{2})", path.name)
        items.append(
            {
                "source_id": replay or f"sha256:{file_hash}",
                "path": str(path),
                "filename": path.name,
                "bytes": path.stat().st_size,
                "sha256": file_hash,
                **probe(path),
                "recording_date_from_filename": date.group(1) if date else None,
                "stage": "scorch_gorge" if replay == "RJIG-LYDA-ASPU-VCHF" else None,
                "stage_status": "verified_prior_study"
                if replay == "RJIG-LYDA-ASPU-VCHF"
                else "unverified",
                "partition": partition,
                "prior_history": ["battle_frontline_phase1b/study.json"] if prior else [],
                "prior_marker_study": replay == "RJIG-LYDA-ASPU-VCHF",
                "replay_group": replay or f"unknown:{file_hash}",
                "duplicate_status": "unresolved_content_similarity",
            }
        )
    groups = defaultdict(list)
    for item in items:
        groups[item["sha256"]].append(item["source_id"])
    for item in items:
        item["byte_identical_source_ids"] = [
            x for x in groups[item["sha256"]] if x != item["source_id"]
        ]
    replay_groups = defaultdict(set)
    for item in items:
        replay_groups[item["replay_group"]].add(item["partition"])
    if any(len(x) > 1 for x in replay_groups.values()):
        raise ValueError("Replay group crosses partitions")
    if any(
        len({x["partition"] for x in items if x["sha256"] == sha}) > 1 for sha in groups
    ):
        raise ValueError("Byte-identical files cross partitions")
    return {
        "schema_version": 1,
        "inventory_roots": [str(movies / "review_topdown"), str(movies)],
        "selection": (
            "recursive MOV inventory under review_topdown and recursive Movies "
            "filename discovery for topdown and review_both"
        ),
        "old_inventory_count": len(old),
        "additional_count": len(additional),
        "recordings": items,
        "leakage_checks": {
            "byte_identical_and_equal_replay_ids_across_partitions": "none",
            "different_replay_ids_same_match": (
                "not established; manual provenance verification required"
            ),
            "reserved_non_use": (
                "candidate only; broader prior use and independence not yet established"
            ),
        },
    }


def main() -> None:
    """Write the recording inventory to a new diagnostic artifact."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--movies", type=Path, default=Path.home() / "Movies")
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT
        / "analysis/battlefront_player_markers_b1"
        / "marker_diagnosis_v1/recording_inventory.json",
    )
    args = parser.parse_args()
    result = inventory(args.movies)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(
        f"Inventoried {len(result['recordings'])} recordings; "
        f"{result['additional_count']} additional"
    )


if __name__ == "__main__":
    main()
