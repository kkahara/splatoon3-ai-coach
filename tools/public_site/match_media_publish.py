"""Upload match_v2 presentation media to R2 and register ``published_assets``.

Text stays in the PostgreSQL match envelope. Bytes never go into Postgres.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from loguru import logger

from public_site.clips import has_clip
from public_site.frames import has_frame
from public_site.match_media import (
    MatchMediaEntry,
    MatchMediaIndex,
    load_match_media_index,
    match_media_index_path,
)
from public_site.report_bundle import attempt_key
from public_site.report_store import (
    PublishedAsset,
    PublishedReport,
    ReportStore,
    StaleAttemptError,
    new_asset_id,
)
from public_site.storage import file_sha256
from splatoon3_ai_coach.coach.match_shadow import COACH_MATCH_DIRNAME, REPORT_FILENAME

_CONTENT_TYPES = {
    "clip": "video/mp4",
    "frame": "image/jpeg",
    "thumbnail": "image/jpeg",
}
_REQUIRED_KINDS = ("frame", "clip")


class _HeadStat(Protocol):
    """The HEAD fields cleanup compares to a registered asset."""

    size_bytes: int
    sha256: str | None


def required_match_media_count(analysis_dir: Path) -> int:
    """Frame plus clip for every indexed key moment, or 0 when there is no index."""
    index = load_match_media_index(analysis_dir)
    if index is None:
        return 0
    return len(index.entries) * len(_REQUIRED_KINDS)


def match_media_cleanup_hold(
    analysis_dir: Path | None,
    assets: Sequence[PublishedAsset],
    head: Callable[[str], _HeadStat | None] | None,
) -> str | None:
    """Why local analysis must stay, or None when cleanup may remove it.

    A match report with indexed moments stays until every required still and
    clip is registered and HEAD matches that registration. Unit paths with no
    match report are not held. An empty index has nothing required.
    """
    if analysis_dir is None or not Path(analysis_dir).exists():
        return None
    root = Path(analysis_dir)
    report_path = root / COACH_MATCH_DIRNAME / REPORT_FILENAME
    index_path = match_media_index_path(root)
    if not report_path.is_file() and not index_path.is_file():
        return None
    if not index_path.is_file():
        return "match_media_index_missing"
    index = load_match_media_index(root)
    if index is None:
        return "match_media_index_unreadable"
    if not index.entries:
        return None
    if head is None:
        return "match_media_not_verified"
    return _hold_for_entries(index, assets, head)


def _hold_for_entries(
    index: MatchMediaIndex,
    assets: Sequence[PublishedAsset],
    head: Callable[[str], _HeadStat | None],
) -> str | None:
    registered = {
        (asset.moment_index, asset.asset_type): asset
        for asset in assets
        if asset.moment_index is not None and asset.asset_type in _REQUIRED_KINDS
    }
    for entry in index.entries:
        for kind in _REQUIRED_KINDS:
            reason = _hold_for_object(
                registered.get((entry.index, kind)), head, kind, entry.index
            )
            if reason is not None:
                return reason
    return None


def _hold_for_object(
    asset: PublishedAsset | None,
    head: Callable[[str], _HeadStat | None],
    kind: str,
    moment_index: int,
) -> str | None:
    if asset is None:
        return f"match_media_missing:{kind}:{moment_index}"
    try:
        stat = head(asset.object_key)
    except OSError:
        return f"match_media_head_failed:{kind}:{moment_index}"
    if stat is None or stat.size_bytes != asset.size_bytes:
        return f"match_media_size_mismatch:{kind}:{moment_index}"
    if stat.sha256 is not None and stat.sha256 != asset.sha256:
        return f"match_media_sha_mismatch:{kind}:{moment_index}"
    return None


def publish_match_media(
    report_store: ReportStore,
    *,
    writer,
    bucket: str,
    published: PublishedReport,
    analysis_dir: Path,
    now: datetime | None = None,
) -> int:
    """PUT available clips/frames and register asset rows. Returns asset count.

    No-op when the media index is empty or the writer/bucket is unavailable.
    Failures are logged and re-raised so the caller can decide severity.
    """
    if writer is None or not bucket:
        return 0
    if (
        published.active_run_id is None
        or published.publication_state != "verified"
    ):
        return 0
    index = load_match_media_index(analysis_dir)
    if index is None or not index.entries:
        return 0
    clock = now or datetime.now(UTC)
    assets = _build_assets(
        analysis_dir,
        index,
        submission_id=published.submission_id,
        run_id=published.active_run_id,
        generation=published.attempt_generation,
        bucket=bucket,
        created_at=clock,
        expires_at=published.expires_at,
    )
    if not assets:
        return 0
    # Upload one object at a time. Only successful PUTs are registered so
    # public frame/clip flags never claim an asset that is not retrievable.
    uploaded: list[PublishedAsset] = []
    for asset in assets:
        relative = _relative_path(asset)
        source = analysis_dir / relative
        if not _put_verified(writer, asset, source, published.submission_id):
            continue
        uploaded.append(asset)
    if not uploaded:
        return 0
    try:
        report_store.register_match_media_assets(
            published.submission_id,
            run_id=published.active_run_id,
            generation=published.attempt_generation,
            assets=uploaded,
            now=clock,
        )
    except StaleAttemptError:
        logger.warning(
            "match media asset registration stale for submission {}",
            published.submission_id,
        )
        raise
    return len(uploaded)


def _put_verified(writer, asset: PublishedAsset, source: Path, submission_id: str) -> bool:
    """PUT one object and accept it only when HEAD matches the registration."""
    try:
        writer.put_file(
            asset.object_key,
            source,
            asset.content_type,
            asset.sha256,
            asset.size_bytes,
        )
        stat = writer.head(asset.object_key)
    except Exception:
        logger.warning(
            "match media put failed for submission {} {} moment {}",
            submission_id,
            asset.asset_type,
            asset.moment_index,
        )
        return False
    if stat is None or stat.size_bytes != asset.size_bytes:
        logger.warning(
            "match media head mismatch for submission {} {} moment {}",
            submission_id,
            asset.asset_type,
            asset.moment_index,
        )
        return False
    if stat.sha256 is not None and stat.sha256 != asset.sha256:
        logger.warning(
            "match media sha mismatch for submission {} {} moment {}",
            submission_id,
            asset.asset_type,
            asset.moment_index,
        )
        return False
    return True


def _build_assets(
    analysis_dir: Path,
    index: MatchMediaIndex,
    *,
    submission_id: str,
    run_id: str,
    generation: int,
    bucket: str,
    created_at: datetime,
    expires_at: datetime | None,
) -> list[PublishedAsset]:
    assets: list[PublishedAsset] = []
    for entry in index.entries:
        for asset_type, relative, present in _media_files(analysis_dir, entry):
            if not present:
                continue
            source = analysis_dir / relative
            digest = file_sha256(source)
            size = source.stat().st_size
            assets.append(
                PublishedAsset(
                    asset_id=new_asset_id(),
                    submission_id=submission_id,
                    run_id=run_id,
                    attempt_generation=generation,
                    asset_type=asset_type,  # type: ignore[arg-type]
                    moment_index=entry.index,
                    safe_id=entry.safe_id,
                    storage_provider="r2",
                    bucket=bucket,
                    object_key=attempt_key(
                        submission_id, run_id, generation, relative
                    ),
                    content_type=_CONTENT_TYPES[asset_type],
                    size_bytes=size,
                    sha256=digest,
                    publication_state="verified",
                    deletion_state="retained",
                    created_at=created_at,
                    expires_at=expires_at,
                    deleted_at=None,
                )
            )
    return assets


def _media_files(
    analysis_dir: Path, entry: MatchMediaEntry
) -> list[tuple[str, str, bool]]:
    frame_rel = f"public_frames/{entry.safe_id}.jpg"
    clip_rel = f"public_clips/{entry.safe_id}.mp4"
    return [
        ("frame", frame_rel, has_frame(analysis_dir, entry.safe_id)),
        ("clip", clip_rel, has_clip(analysis_dir, entry.safe_id)),
    ]


def _relative_path(asset: PublishedAsset) -> str:
    if asset.asset_type == "clip":
        return f"public_clips/{asset.safe_id}.mp4"
    if asset.asset_type in {"frame", "thumbnail"}:
        return f"public_frames/{asset.safe_id}.jpg"
    raise ValueError(f"unexpected asset type {asset.asset_type}")
