"""Presentation media for match_v2 key moments (recording-time seeks only).

Builds a deterministic index from the internal match report + context, then
extracts stills/clips with the same ffmpeg helpers as unit_v1. Game clock is
never used for seeking.
"""

from __future__ import annotations

import hashlib
import json
import math
import subprocess
from pathlib import Path
from typing import Any

from loguru import logger
from pydantic import BaseModel, ConfigDict, Field

from public_site.clips import clip_argv, clip_path, has_clip
from public_site.frames import Runner, ffmpeg_argv, frame_path, frame_seek, has_frame
from splatoon3_ai_coach.coach.match_context import EvidenceRef, MatchCoachingContext
from splatoon3_ai_coach.coach.match_report import MatchCoachingReport, MatchReportItem
from splatoon3_ai_coach.coach.match_report_hygiene import withhold_prose_alias_statements
from splatoon3_ai_coach.coach.match_shadow import (
    COACH_MATCH_DIRNAME,
    CONTEXT_FILENAME,
    REPORT_FILENAME,
)

MATCH_MEDIA_INDEX_FILENAME = "match_media_index.json"
MATCH_MEDIA_KIND = "match_key_moment_media_v1"


class MatchMediaEntry(BaseModel):
    """One key-moment presentation media slot (recording seconds only)."""

    model_config = ConfigDict(extra="forbid")

    index: int = Field(ge=0)
    safe_id: str
    video_time: float = Field(ge=0)
    aliases_used: list[str] = Field(default_factory=list)


class MatchMediaIndex(BaseModel):
    """Deterministic index written beside the match report."""

    model_config = ConfigDict(extra="forbid")

    kind: str = MATCH_MEDIA_KIND
    report_sha256: str | None = None
    entries: list[MatchMediaEntry] = Field(default_factory=list)


def match_media_index_path(analysis_dir: Path) -> Path:
    """Path of the derived match media index."""
    return Path(analysis_dir) / COACH_MATCH_DIRNAME / MATCH_MEDIA_INDEX_FILENAME


def primary_video_time(ref: EvidenceRef) -> float | None:
    """Recording-relative seek time for one evidence ref, or None if unavailable.

    Precedence matches game-clock lookup: ``anchor_time``, else ``start_earliest``,
    else the first finite ``snapshot_times`` value. Never invents a time.
    """
    if ref.anchor_time is not None and math.isfinite(float(ref.anchor_time)):
        return float(ref.anchor_time)
    if ref.start_earliest is not None and math.isfinite(float(ref.start_earliest)):
        return float(ref.start_earliest)
    for sample in ref.snapshot_times:
        if sample is not None and math.isfinite(float(sample)):
            return float(sample)
    return None


def build_match_media_index(
    report: MatchCoachingReport,
    context: MatchCoachingContext,
) -> MatchMediaIndex:
    """Index surviving key moments after alias-prose withhold.

    Public key-moment order matches this index. Moments without a resolvable
    video time are omitted (prose-only).
    """
    surviving = withhold_prose_alias_statements(report).key_moments
    by_alias = {item.alias: item for item in context.evidence}
    entries: list[MatchMediaEntry] = []
    # ``index`` is the public key_moments position after hygiene (may have gaps
    # when a moment has no resolvable recording time).
    for public_index, item in enumerate(surviving):
        resolved = _resolve_moment_time(item, by_alias)
        if resolved is None:
            continue
        video_time, aliases = resolved
        entries.append(
            MatchMediaEntry(
                index=public_index,
                safe_id=f"match_km_{public_index:03d}",
                video_time=video_time,
                aliases_used=aliases,
            )
        )
    return MatchMediaIndex(report_sha256=_report_sha256(report), entries=entries)


def write_match_media_index(analysis_dir: Path, index: MatchMediaIndex) -> Path:
    """Atomically write ``coach_match/match_media_index.json``."""
    path = match_media_index_path(analysis_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(index.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    tmp.replace(path)
    return path


def load_match_media_index(analysis_dir: Path | None) -> MatchMediaIndex | None:
    """Load a match media index, or None when missing/invalid."""
    if analysis_dir is None:
        return None
    path = match_media_index_path(Path(analysis_dir))
    if not path.is_file():
        return None
    try:
        return MatchMediaIndex.model_validate_json(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — invalid index is treated as absent
        return None


def match_media_entry_at(
    index: MatchMediaIndex | None, moment_index: int
) -> MatchMediaEntry | None:
    """Return the media entry whose public key-moment index matches."""
    if index is None:
        return None
    return next((entry for entry in index.entries if entry.index == moment_index), None)


def build_and_write_match_media_index(analysis_dir: Path) -> MatchMediaIndex:
    """Load report+context from disk, build the index, and write it."""
    root = Path(analysis_dir)
    report = MatchCoachingReport.model_validate_json(
        (root / COACH_MATCH_DIRNAME / REPORT_FILENAME).read_text(encoding="utf-8")
    )
    context = MatchCoachingContext.model_validate_json(
        (root / COACH_MATCH_DIRNAME / CONTEXT_FILENAME).read_text(encoding="utf-8")
    )
    index = build_match_media_index(report, context)
    write_match_media_index(root, index)
    return index


def missing_match_clips(analysis_dir: Path) -> bool:
    """True when an indexed match media entry still lacks its clip."""
    index = load_match_media_index(analysis_dir)
    if index is None or not index.entries:
        return False
    return any(not has_clip(analysis_dir, entry.safe_id) for entry in index.entries)


def extract_match_media(
    analysis_dir: Path,
    video: Path,
    *,
    submission_id: str = "",
    run: Runner | None = None,
) -> MatchMediaIndex:
    """Build the index (if needed) and extract missing stills/clips."""
    index = load_match_media_index(analysis_dir)
    report_hash = _report_sha256_from_disk(analysis_dir)
    if index is None or index.report_sha256 != report_hash:
        if index is not None:
            _remove_indexed_media(analysis_dir, index)
        index = build_and_write_match_media_index(analysis_dir)
    if not video.is_file():
        return index
    for entry in index.entries:
        _extract_match_clip(analysis_dir, video, entry, submission_id, run)
        _extract_match_frame(analysis_dir, video, entry, submission_id, run)
    return index


def _report_sha256(report: MatchCoachingReport) -> str:
    payload = (report.model_dump_json(indent=2) + "\n").encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _report_sha256_from_disk(analysis_dir: Path) -> str:
    report = MatchCoachingReport.model_validate_json(
        (Path(analysis_dir) / COACH_MATCH_DIRNAME / REPORT_FILENAME).read_text(
            encoding="utf-8"
        )
    )
    return _report_sha256(report)


def _remove_indexed_media(analysis_dir: Path, index: MatchMediaIndex) -> None:
    """Drop stale local files before reusing positional key-moment identifiers."""
    for entry in index.entries:
        clip = clip_path(analysis_dir, entry.safe_id)
        if clip is not None:
            clip.unlink(missing_ok=True)
        frame = frame_path(analysis_dir, entry.safe_id)
        if frame is not None:
            frame.unlink(missing_ok=True)


def _resolve_moment_time(
    item: MatchReportItem,
    by_alias: dict[str, EvidenceRef],
) -> tuple[float, list[str]] | None:
    used: list[str] = []
    for alias in item.evidence_aliases:
        ref = by_alias.get(alias)
        if ref is None:
            continue
        used.append(alias)
        video_time = primary_video_time(ref)
        if video_time is not None:
            return video_time, used
    return None


def _extract_match_clip(
    analysis: Path,
    video: Path,
    entry: MatchMediaEntry,
    submission_id: str,
    run: Runner | None,
) -> None:
    dest = clip_path(analysis, entry.safe_id)
    if dest is None or has_clip(analysis, entry.safe_id):
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_suffix(".part.mp4")
    try:
        argv = clip_argv(video, partial, entry.video_time)
        code = run(argv) if run else subprocess.run(
            argv, capture_output=True, timeout=180, check=False
        ).returncode
        if code == 0 and partial.is_file() and partial.stat().st_size > 0:
            partial.replace(dest)
            return
    except (OSError, subprocess.TimeoutExpired):
        pass
    partial.unlink(missing_ok=True)
    logger.warning(
        "match clip extraction failed for submission {} moment {}",
        submission_id,
        entry.safe_id,
    )


def _extract_match_frame(
    analysis: Path,
    video: Path,
    entry: MatchMediaEntry,
    submission_id: str,
    run: Runner | None,
) -> None:
    dest = frame_path(analysis, entry.safe_id)
    if dest is None or has_frame(analysis, entry.safe_id) or not video.is_file():
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(f"{dest.stem}.part.jpg")
    try:
        at = frame_seek(entry.video_time)
        argv = ffmpeg_argv(video, partial, at)
        code = run(argv) if run else subprocess.run(
            argv, capture_output=True, timeout=120, check=False
        ).returncode
        if code == 0 and partial.is_file():
            partial.replace(dest)
            return
    except (OSError, subprocess.TimeoutExpired):
        pass
    if partial.is_file():
        partial.unlink()
    logger.warning(
        "match frame extraction failed for submission {} moment {}",
        submission_id,
        entry.safe_id,
    )


def media_flags_for_index(
    analysis_dir: Path | None,
    index: MatchMediaIndex | None,
    *,
    published_frames: set[int] | None = None,
    published_clips: set[int] | None = None,
) -> dict[int, dict[str, Any]]:
    """Per public key-moment index: frame/clip presence and recording ``video_time``."""
    if index is None:
        return {}
    flags: dict[int, dict[str, Any]] = {}
    for entry in index.entries:
        if published_frames is not None or published_clips is not None:
            frame = entry.index in (published_frames or set())
            clip = entry.index in (published_clips or set())
        elif analysis_dir is not None:
            frame = has_frame(Path(analysis_dir), entry.safe_id)
            clip = has_clip(Path(analysis_dir), entry.safe_id)
        else:
            frame = False
            clip = False
        flags[entry.index] = {
            "video_time": entry.video_time,
            "frame": frame,
            "clip": clip,
        }
    return flags


def apply_match_media_flags(
    report: Any,
    flags_by_index: dict[int, dict[str, Any]],
) -> Any:
    """Copy frame/clip/video_time onto public key_moments by list index."""
    if not flags_by_index:
        return report
    moments = []
    for index, item in enumerate(report.key_moments):
        flag = flags_by_index.get(index)
        if flag is None:
            moments.append(item)
            continue
        moments.append(
            item.model_copy(
                update={
                    "frame": bool(flag.get("frame")),
                    "clip": bool(flag.get("clip")),
                    "video_time": flag.get("video_time"),
                }
            )
        )
    return report.model_copy(update={"key_moments": moments})
