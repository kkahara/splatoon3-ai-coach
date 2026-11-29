#!/usr/bin/env python3
"""Stage 1: assisted geometry extraction + review artifacts for nametag spatial validation.

Assisted proposals are NOT ground truth. Verified boxes live in geometry_gt.json only
after visual review. Stage 2 (validators/eval) is out of scope for this script.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import statistics
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from loguru import logger

EXPECTED_SIZE = (1920, 1080)
ARTIFACT_DIR_NAME = "nametag_spatial_validation_v1"


@dataclass(frozen=True)
class Box:
    """Axis-aligned box in pixel coordinates."""

    x1: int
    y1: int
    x2: int
    y2: int

    @property
    def w(self) -> int:
        return self.x2 - self.x1

    @property
    def h(self) -> int:
        return self.y2 - self.y1

    @property
    def area(self) -> int:
        return max(0, self.w) * max(0, self.h)

    @property
    def center(self) -> tuple[float, float]:
        return ((self.x1 + self.x2) / 2.0, (self.y1 + self.y2) / 2.0)

    def as_tuple(self) -> tuple[int, int, int, int]:
        return (self.x1, self.y1, self.x2, self.y2)

    def contains(self, other: Box, margin: int = 2) -> bool:
        return (
            self.x1 <= other.x1 + margin
            and self.y1 <= other.y1 + margin
            and self.x2 >= other.x2 - margin
            and self.y2 >= other.y2 - margin
        )


def artifact_root(repo_root: Path) -> Path:
    """Return the Stage-1 artifact directory."""
    return repo_root / "analysis" / "battlefront_player_markers_b1" / ARTIFACT_DIR_NAME


def sha256_file(path: Path) -> str:
    """Return hex SHA-256 of a file."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def red_annotation_mask(image: np.ndarray) -> np.ndarray:
    """Binary mask of saturated red annotation ink (uint8 0/255)."""
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    hue = hsv[:, :, 0]
    sat = hsv[:, :, 1]
    val = hsv[:, :, 2]
    hsv_red = ((hue <= 6) | (hue >= 174)) & (sat >= 100) & (val >= 100)
    b, g, r = (channel.astype(np.int16) for channel in cv2.split(image))
    rgb_red = (r >= 170) & (g <= 100) & (b <= 100) & ((r - g) >= 80) & ((r - b) >= 80)
    return ((hsv_red | rgb_red).astype(np.uint8)) * 255


def propose_red_boxes(image: np.ndarray) -> list[Box]:
    """Propose hollow-ish red rectangles without treating them as GT."""
    mask = red_annotation_mask(image)
    # Light dilation only — avoid closing that merges nearby artifact rings.
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2))
    mask = cv2.dilate(mask, kernel, iterations=1)
    contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    raw: list[Box] = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if w < 8 or h < 8 or w * h < 64 or w * h > 250_000:
            continue
        if y < 40 and h < 90:
            continue  # HUD strip noise
        contour_area = abs(cv2.contourArea(contour))
        fill = contour_area / float(w * h)
        if fill < 0.35:
            continue
        peri = cv2.arcLength(contour, True)
        approx = cv2.approxPolyDP(contour, 0.04 * peri, True)
        if len(approx) > 10:
            continue
        raw.append(Box(x, y, x + w, y + h))
    # Drop outer boxes that fully contain a smaller proposal.
    kept: list[Box] = []
    for box in sorted(raw, key=lambda b: b.area):
        if any(box.contains(inner) and box.area > inner.area * 1.2 for inner in kept):
            continue
        kept.append(box)
    # Also drop any remaining box that still contains another kept box.
    final: list[Box] = []
    for box in kept:
        if any(box.contains(other) and box is not other for other in kept if other.area < box.area):
            continue
        final.append(box)
    return sorted(final, key=lambda b: (b.y1, b.x1))


def classify_artifact_heuristic(box: Box) -> str:
    """Rough label proposal for review sheets only (not GT)."""
    aspect = box.w / max(box.h, 1)
    if aspect >= 2.2 and box.w >= 40:
        return "name_candidate"
    if box.w <= 28 and box.h <= 28:
        return "triangle_candidate"
    if 0.6 <= aspect <= 1.6 and 16 <= box.w <= 70:
        return "icon_candidate"
    return "unknown"


def cluster_player_groups(boxes: list[Box], x_tol: float = 40.0, y_gap: float = 120.0) -> list[list[Box]]:
    """Group vertically stacked nearby boxes by approximate center-x."""
    if not boxes:
        return []
    ordered = sorted(boxes, key=lambda b: b.center[0])
    groups: list[list[Box]] = []
    for box in ordered:
        placed = False
        for group in groups:
            gx = statistics.mean(b.center[0] for b in group)
            gy_max = max(b.y2 for b in group)
            gy_min = min(b.y1 for b in group)
            if abs(box.center[0] - gx) <= x_tol and (
                abs(box.y1 - gy_max) <= y_gap or abs(box.y2 - gy_min) <= y_gap
            ):
                group.append(box)
                placed = True
                break
        if not placed:
            groups.append([box])
    return [sorted(group, key=lambda b: b.y1) for group in groups]


def draw_review_overlay(image: np.ndarray, boxes: list[Box]) -> np.ndarray:
    """Draw labeled proposal boxes for visual review."""
    overlay = image.copy()
    colors = {
        "name_candidate": (0, 255, 255),
        "icon_candidate": (255, 128, 0),
        "triangle_candidate": (0, 165, 255),
        "unknown": (200, 200, 200),
    }
    for index, box in enumerate(boxes):
        label = classify_artifact_heuristic(box)
        color = colors[label]
        cv2.rectangle(overlay, (box.x1, box.y1), (box.x2, box.y2), color, 2)
        text = f"{index}:{label[:4]}"
        cv2.putText(
            overlay,
            text,
            (box.x1, max(20, box.y1 - 6)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            color,
            1,
            cv2.LINE_AA,
        )
    return overlay


def write_contact_sheet(
    image: np.ndarray,
    boxes: list[Box],
    groups: list[list[Box]],
    out_path: Path,
) -> None:
    """Write a contact sheet of clustered proposal crops with labels."""
    tiles: list[np.ndarray] = []
    for group_index, group in enumerate(groups):
        xs = [b.x1 for b in group] + [b.x2 for b in group]
        ys = [b.y1 for b in group] + [b.y2 for b in group]
        pad = 36
        x1 = max(0, min(xs) - pad)
        y1 = max(0, min(ys) - pad)
        x2 = min(image.shape[1], max(xs) + pad)
        y2 = min(image.shape[0], max(ys) + pad)
        crop = image[y1:y2, x1:x2].copy()
        for box in group:
            label = classify_artifact_heuristic(box)
            color = {
                "name_candidate": (0, 255, 255),
                "icon_candidate": (255, 128, 0),
                "triangle_candidate": (0, 165, 255),
                "unknown": (200, 200, 200),
            }[label]
            cv2.rectangle(
                crop,
                (box.x1 - x1, box.y1 - y1),
                (box.x2 - x1, box.y2 - y1),
                color,
                2,
            )
            cv2.putText(
                crop,
                label,
                (box.x1 - x1, max(12, box.y1 - y1 - 4)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.4,
                color,
                1,
                cv2.LINE_AA,
            )
        cv2.putText(
            crop,
            f"group {group_index} n={len(group)}",
            (8, 18),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )
        # Normalize tile height
        target_h = 220
        scale = target_h / max(crop.shape[0], 1)
        tile = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
        tiles.append(tile)
    if not tiles:
        blank = np.zeros((220, 400, 3), dtype=np.uint8)
        cv2.putText(blank, "no proposal groups", (20, 110), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
        cv2.imwrite(str(out_path), blank)
        return
    max_w = max(t.shape[1] for t in tiles)
    padded = []
    for tile in tiles:
        if tile.shape[1] < max_w:
            pad = np.zeros((tile.shape[0], max_w - tile.shape[1], 3), dtype=np.uint8)
            tile = np.hstack([tile, pad])
        padded.append(tile)
    # Arrange in rows of 3
    rows = []
    for i in range(0, len(padded), 3):
        chunk = padded[i : i + 3]
        while len(chunk) < 3:
            chunk.append(np.zeros_like(chunk[0]))
        rows.append(np.hstack(chunk))
    sheet = np.vstack(rows)
    cv2.imwrite(str(out_path), sheet, [int(cv2.IMWRITE_JPEG_QUALITY), 92])


def center_of(box: dict[str, Any] | None) -> tuple[float, float] | None:
    """Return center of a verified box dict, or None."""
    if box is None:
        return None
    return ((box["x1"] + box["x2"]) / 2.0, (box["y1"] + box["y2"]) / 2.0)


def summarize_offsets(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute summary stats for verified offset rows."""

    def stats(values: list[float]) -> dict[str, float] | None:
        if not values:
            return None
        return {
            "n": len(values),
            "mean": float(statistics.mean(values)),
            "median": float(statistics.median(values)),
            "stdev": float(statistics.stdev(values)) if len(values) > 1 else 0.0,
            "min": float(min(values)),
            "max": float(max(values)),
        }

    icon_dx = [r["icon_dx"] for r in rows if r.get("icon_dx") is not None]
    icon_dy = [r["icon_dy"] for r in rows if r.get("icon_dy") is not None]
    tri_dx = [r["triangle_dx"] for r in rows if r.get("triangle_dx") is not None]
    tri_dy = [r["triangle_dy"] for r in rows if r.get("triangle_dy") is not None]
    return {
        "icon_horizontal_error": stats(icon_dx),
        "icon_vertical_offset": stats(icon_dy),
        "triangle_horizontal_error": stats(tri_dx),
        "triangle_vertical_offset": stats(tri_dy),
        "name_width": stats([r["name_w"] for r in rows if r.get("name_w") is not None]),
        "name_height": stats([r["name_h"] for r in rows if r.get("name_h") is not None]),
    }


def search_window_from_stats(
    offset_mean: tuple[float, float],
    offset_stdev: tuple[float, float],
    artifact_size_mean: tuple[float, float],
    k: float = 2.0,
    min_half: float = 12.0,
) -> dict[str, float]:
    """Build a rectangular search window around expected offset."""
    half_w = max(min_half, abs(offset_stdev[0]) * k + artifact_size_mean[0] / 2.0)
    half_h = max(min_half, abs(offset_stdev[1]) * k + artifact_size_mean[1] / 2.0)
    return {
        "expected_dx": offset_mean[0],
        "expected_dy": offset_mean[1],
        "half_w": half_w,
        "half_h": half_h,
        "k_sigma": k,
    }


def draw_search_windows(
    image: np.ndarray,
    name_box: Box,
    icon_window: dict[str, float],
    triangle_window: dict[str, float],
) -> np.ndarray:
    """Overlay expected icon/triangle search windows for a name anchor."""
    out = image.copy()
    nx, ny = name_box.center
    cv2.rectangle(out, (name_box.x1, name_box.y1), (name_box.x2, name_box.y2), (0, 255, 255), 2)
    cv2.circle(out, (int(nx), int(ny)), 3, (0, 255, 255), -1)

    def draw_window(window: dict[str, float], color: tuple[int, int, int], label: str) -> None:
        cx = nx + window["expected_dx"]
        cy = ny + window["expected_dy"]
        x1 = int(round(cx - window["half_w"]))
        y1 = int(round(cy - window["half_h"]))
        x2 = int(round(cx + window["half_w"]))
        y2 = int(round(cy + window["half_h"]))
        cv2.rectangle(out, (x1, y1), (x2, y2), color, 2)
        cv2.circle(out, (int(round(cx)), int(round(cy))), 3, color, -1)
        cv2.putText(out, label, (x1, max(20, y1 - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1)

    draw_window(icon_window, (255, 128, 0), "icon_search")
    draw_window(triangle_window, (0, 165, 255), "triangle_search")
    return out


def ingest_inputs(repo_root: Path, zip_path: Path) -> dict[str, Any]:
    """Copy/verify PNGs already present under inputs/ and write manifest."""
    root = artifact_root(repo_root)
    inputs = root / "inputs"
    inputs.mkdir(parents=True, exist_ok=True)
    images = []
    for path in sorted(inputs.glob("*.png")):
        if path.name.startswith("._"):
            path.unlink()
            continue
        image = cv2.imread(str(path))
        if image is None:
            raise RuntimeError(f"failed to read {path}")
        height, width = image.shape[:2]
        if (width, height) != EXPECTED_SIZE:
            raise RuntimeError(f"{path.name} is {width}x{height}, expected 1920x1080")
        digest = sha256_file(path)
        images.append(
            {
                "filename": path.name,
                "width": width,
                "height": height,
                "bytes": path.stat().st_size,
                "sha256": digest,
            }
        )
        logger.info("verified {} {}x{} sha={}", path.name, width, height, digest[:16])
    manifest = {
        "source_zip": str(zip_path),
        "expected_size": list(EXPECTED_SIZE),
        "images": images,
    }
    (root / "inputs_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def write_assisted_proposals(repo_root: Path) -> dict[str, Any]:
    """Generate assisted proposals + contact sheets (not GT)."""
    root = artifact_root(repo_root)
    review = root / "annotation_review"
    review.mkdir(parents=True, exist_ok=True)
    proposal_doc: dict[str, Any] = {
        "note": "Assisted proposals only. Not ground truth until visually verified into geometry_gt.json.",
        "images": {},
    }
    for path in sorted((root / "inputs").glob("*.png")):
        image = cv2.imread(str(path))
        boxes = propose_red_boxes(image)
        groups = cluster_player_groups(boxes)
        proposal_doc["images"][path.name] = {
            "boxes": [
                {
                    "index": i,
                    "xyxy": list(box.as_tuple()),
                    "w": box.w,
                    "h": box.h,
                    "proposed_label": classify_artifact_heuristic(box),
                }
                for i, box in enumerate(boxes)
            ],
            "groups": [
                {"group_index": gi, "box_indices": [boxes.index(b) for b in group]}
                for gi, group in enumerate(groups)
            ],
        }
        overlay = draw_review_overlay(image, boxes)
        panel = np.hstack(
            [
                cv2.resize(overlay, (960, 540)),
                cv2.resize(cv2.cvtColor(red_annotation_mask(image), cv2.COLOR_GRAY2BGR), (960, 540)),
            ]
        )
        cv2.imwrite(str(review / f"{path.stem}_proposals_panel.jpg"), panel, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
        write_contact_sheet(image, boxes, groups, review / f"{path.stem}_contact_sheet.jpg")
        logger.info("{} proposals={} groups={}", path.name, len(boxes), len(groups))
    (review / "proposals.json").write_text(json.dumps(proposal_doc, indent=2) + "\n")
    return proposal_doc


def measurement_row(player: dict[str, Any]) -> dict[str, Any]:
    """Compute geometry fields for one verified player record."""
    name = player.get("name_bbox")
    icon = player.get("icon_bbox")
    triangle = player.get("triangle_bbox")
    row: dict[str, Any] = {
        "image": player["image"],
        "player_id": player["player_id"],
        "label": player.get("label"),
        "verification": player.get("verification"),
        "notes": player.get("notes"),
    }
    if name is not None:
        name_box = Box(**name)
        row.update(
            {
                "name_bbox": list(name_box.as_tuple()),
                "name_center": list(name_box.center),
                "name_w": name_box.w,
                "name_h": name_box.h,
            }
        )
        nc = name_box.center
    else:
        row.update({"name_bbox": None, "name_center": None, "name_w": None, "name_h": None})
        nc = None
    if icon is not None and nc is not None:
        icon_box = Box(**icon)
        ic = icon_box.center
        row.update(
            {
                "icon_bbox": list(icon_box.as_tuple()),
                "icon_center": list(ic),
                "icon_w": icon_box.w,
                "icon_h": icon_box.h,
                "icon_dx": ic[0] - nc[0],
                "icon_dy": ic[1] - nc[1],
                "icon_dx_norm": (ic[0] - nc[0]) / max(name_box.w, 1),
                "icon_dy_norm": (ic[1] - nc[1]) / max(name_box.h, 1),
            }
        )
    else:
        row.update(
            {
                "icon_bbox": None if icon is None else list(Box(**icon).as_tuple()),
                "icon_center": None,
                "icon_w": None if icon is None else Box(**icon).w,
                "icon_h": None if icon is None else Box(**icon).h,
                "icon_dx": None,
                "icon_dy": None,
                "icon_dx_norm": None,
                "icon_dy_norm": None,
            }
        )
    if triangle is not None and nc is not None:
        tri_box = Box(**triangle)
        tc = tri_box.center
        row.update(
            {
                "triangle_bbox": list(tri_box.as_tuple()),
                "triangle_center": list(tc),
                "triangle_w": tri_box.w,
                "triangle_h": tri_box.h,
                "triangle_dx": tc[0] - nc[0],
                "triangle_dy": tc[1] - nc[1],
                "triangle_dx_norm": (tc[0] - nc[0]) / max(name_box.w, 1),
                "triangle_dy_norm": (tc[1] - nc[1]) / max(name_box.h, 1),
            }
        )
    else:
        row.update(
            {
                "triangle_bbox": None if triangle is None else list(Box(**triangle).as_tuple()),
                "triangle_center": None,
                "triangle_w": None if triangle is None else Box(**triangle).w,
                "triangle_h": None if triangle is None else Box(**triangle).h,
                "triangle_dx": None,
                "triangle_dy": None,
                "triangle_dx_norm": None,
                "triangle_dy_norm": None,
            }
        )
    if row.get("icon_dx") is not None and row.get("triangle_dx") is not None:
        row["horizontal_alignment_span"] = abs(row["icon_dx"]) + abs(row["triangle_dx"])
        row["vertical_icon_to_triangle"] = row["triangle_dy"] - row["icon_dy"]
    else:
        row["horizontal_alignment_span"] = None
        row["vertical_icon_to_triangle"] = None
    return row


def write_measurements(repo_root: Path, geometry_gt: dict[str, Any]) -> dict[str, Any]:
    """Write measurement table, stats, and search-window overlays from verified GT."""
    root = artifact_root(repo_root)
    overlays = root / "overlays"
    overlays.mkdir(parents=True, exist_ok=True)
    rows = [measurement_row(player) for player in geometry_gt["players"]]
    complete = [
        r
        for r in rows
        if r.get("name_bbox") is not None
        and r.get("icon_dx") is not None
        and r.get("triangle_dx") is not None
    ]
    summary = summarize_offsets(complete)
    fieldnames = list(rows[0].keys()) if rows else []
    with (root / "geometry_table.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)

    icon_window = None
    triangle_window = None
    if summary["icon_horizontal_error"] and summary["icon_vertical_offset"]:
        icon_sizes = [
            (r["icon_w"], r["icon_h"])
            for r in complete
            if r.get("icon_w") is not None and r.get("icon_h") is not None
        ]
        mean_icon_size = (
            statistics.mean(s[0] for s in icon_sizes),
            statistics.mean(s[1] for s in icon_sizes),
        )
        icon_window = search_window_from_stats(
            (
                summary["icon_horizontal_error"]["mean"],
                summary["icon_vertical_offset"]["mean"],
            ),
            (
                summary["icon_horizontal_error"]["stdev"],
                summary["icon_vertical_offset"]["stdev"],
            ),
            mean_icon_size,
        )
    if summary["triangle_horizontal_error"] and summary["triangle_vertical_offset"]:
        tri_sizes = [
            (r["triangle_w"], r["triangle_h"])
            for r in complete
            if r.get("triangle_w") is not None and r.get("triangle_h") is not None
        ]
        mean_tri_size = (
            statistics.mean(s[0] for s in tri_sizes),
            statistics.mean(s[1] for s in tri_sizes),
        )
        triangle_window = search_window_from_stats(
            (
                summary["triangle_horizontal_error"]["mean"],
                summary["triangle_vertical_offset"]["mean"],
            ),
            (
                summary["triangle_horizontal_error"]["stdev"],
                summary["triangle_vertical_offset"]["stdev"],
            ),
            mean_tri_size,
        )

    # Per verified complete player: crop overlay of measured boxes + proposed search windows
    for player in geometry_gt["players"]:
        if player.get("name_bbox") is None:
            continue
        image_path = root / "inputs" / player["image"]
        image = cv2.imread(str(image_path))
        name_box = Box(**player["name_bbox"])
        canvas = image.copy()
        cv2.rectangle(canvas, (name_box.x1, name_box.y1), (name_box.x2, name_box.y2), (0, 255, 255), 2)
        if player.get("icon_bbox") is not None:
            ib = Box(**player["icon_bbox"])
            cv2.rectangle(canvas, (ib.x1, ib.y1), (ib.x2, ib.y2), (255, 128, 0), 2)
        if player.get("triangle_bbox") is not None:
            tb = Box(**player["triangle_bbox"])
            cv2.rectangle(canvas, (tb.x1, tb.y1), (tb.x2, tb.y2), (0, 165, 255), 2)
        if icon_window is not None and triangle_window is not None:
            canvas = draw_search_windows(canvas, name_box, icon_window, triangle_window)
        pad = 80
        xs = [name_box.x1, name_box.x2]
        ys = [name_box.y1, name_box.y2]
        if player.get("icon_bbox"):
            ib = Box(**player["icon_bbox"])
            xs += [ib.x1, ib.x2]
            ys += [ib.y1, ib.y2]
        if player.get("triangle_bbox"):
            tb = Box(**player["triangle_bbox"])
            xs += [tb.x1, tb.x2]
            ys += [tb.y1, tb.y2]
        x1 = max(0, min(xs) - pad)
        y1 = max(0, min(ys) - pad)
        x2 = min(image.shape[1], max(xs) + pad)
        y2 = min(image.shape[0], max(ys) + pad)
        crop = canvas[y1:y2, x1:x2]
        out = overlays / f"{Path(player['image']).stem}__{player['player_id']}.jpg"
        cv2.imwrite(str(out), crop, [int(cv2.IMWRITE_JPEG_QUALITY), 93])

    payload = {
        "n_players_total": len(rows),
        "n_players_complete_triplet": len(complete),
        "summary": summary,
        "recommended_search_windows_preliminary": {
            "icon": icon_window,
            "triangle": triangle_window,
            "note": "Derived only from verified complete triplets in Stage 1. Not tuned on detector eval.",
        },
        "rows": rows,
    }
    (root / "geometry_stats.json").write_text(json.dumps(payload, indent=2) + "\n")
    return payload


def main() -> None:
    """CLI entry for assisted Stage-1 proposal generation."""
    repo_root = Path(__file__).resolve().parents[3]
    zip_path = Path("/Users/kenjikahara/Pictures/Archive.zip")
    ingest_inputs(repo_root, zip_path)
    write_assisted_proposals(repo_root)
    logger.info("Stage 1 assisted proposals written. Awaiting verified geometry_gt.json.")


if __name__ == "__main__":
    main()
