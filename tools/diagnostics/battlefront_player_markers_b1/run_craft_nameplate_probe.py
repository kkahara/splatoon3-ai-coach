"""Run pretrained CRAFT on the pinned 120s, 130s and 145s development frames."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
FRAME_IDS = ("m08_f07200", "m08_f07800", "m08_f08700")


def sha256_file(path: Path) -> str:
    """Hash exact source or model bytes."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _network_image(image: np.ndarray) -> tuple[np.ndarray, tuple[int, int]]:
    """Resize without distortion and pad to a CRAFT-compatible multiple of 32."""
    height, width = image.shape[:2]
    scale = min(1280 / width, 1280 / height)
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
    text_threshold: float = 0.7,
    low_text_threshold: float = 0.4,
    link_threshold: float = 0.4,
) -> list[dict]:
    """Detect text-shaped connected regions without reading their contents."""
    padded, (resized_width, resized_height) = _network_image(image)
    blob = cv2.dnn.blobFromImage(
        padded,
        scalefactor=1 / 255,
        size=(padded.shape[1], padded.shape[0]),
        mean=(0.485 * 255, 0.456 * 255, 0.406 * 255),
        swapRB=True,
    )
    network.setInput(blob)
    score_name = next(
        name for name in network.getUnconnectedOutLayersNames() if "score" in name
    )
    scores = network.forward(score_name)[0]
    text_score, link_score = scores[:, :, 0], scores[:, :, 1]
    text_map = cv2.resize(text_score, (padded.shape[1], padded.shape[0]))
    link_map = cv2.resize(link_score, (padded.shape[1], padded.shape[0]))
    text_map[resized_height:, :] = 0
    text_map[:, resized_width:] = 0
    link_map[resized_height:, :] = 0
    link_map[:, resized_width:] = 0
    support = ((text_map >= low_text_threshold) | (link_map >= link_threshold)).astype(
        np.uint8
    )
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


def build_probe(study_dir: Path, model_path: Path) -> dict:
    """Infer only the three requested development frames with pinned hashes."""
    manifest_path = study_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    frames = {item["frame_id"]: item for item in manifest["frames"]}
    net = cv2.dnn.readNetFromONNX(str(model_path))
    records = []
    for frame_id in FRAME_IDS:
        frame = frames[frame_id]
        if frame["split"] != "development":
            raise ValueError(f"frame is not development: {frame_id}")
        image_path = study_dir / frame["image_path"]
        actual_hash = sha256_file(image_path)
        if actual_hash != frame["image_sha256"]:
            raise ValueError(f"source frame hash mismatch: {frame_id}")
        image = cv2.imread(str(image_path))
        if image is None:
            raise ValueError(f"source frame unreadable: {frame_id}")
        records.append(
            {
                "frame_id": frame_id,
                "video_time_seconds": frame["video_time_seconds"],
                "image_path": frame["image_path"],
                "source_frame_sha256": actual_hash,
                "regions": craft_regions(image, net),
            }
        )
    return {
        "schema_version": 1,
        "study_id": "b2_craft_nameplate_probe_v1",
        "split": "development_only",
        "model": "CRAFT MLT 25K ONNX (pretrained, no fine-tuning)",
        "model_sha256": sha256_file(model_path),
        "source_manifest_sha256": sha256_file(manifest_path),
        "opencv_version": cv2.__version__,
        "parameters": {
            "canvas_long_side_px": 1280,
            "text_threshold": 0.7,
            "low_text_threshold": 0.4,
            "link_threshold": 0.4,
            "matching": "human rectangle evaluation pending annotation",
        },
        "frames": records,
        "limitations": [
            "Regions are text-shaped proposals, not player-name classifications.",
            "No OCR transcription is run or scored.",
            "Connected-region postprocessing is fixed; no tuning was performed.",
        ],
    }


def main() -> None:
    """Save an immutable model result artifact for the browser review tool."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--study-dir", type=Path, default=ROOT / "analysis/battlefront_player_markers_b1"
    )
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT
        / (
            "analysis/battlefront_player_markers_b1/text_roster_investigation/"
            "craft_nameplate_regions.json"
        ),
    )
    args = parser.parse_args()
    result = build_probe(args.study_dir, args.model)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote CRAFT regions for {len(result['frames'])} pinned development frames")


if __name__ == "__main__":
    main()
