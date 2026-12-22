"""Local analysis stays until indexed match stills and clips verify in storage."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from public_site.match_media import (
    MatchMediaEntry,
    MatchMediaIndex,
    match_media_index_path,
)
from public_site.match_media_publish import match_media_cleanup_hold


def _write_index(analysis: Path, *, entries: bool) -> None:
    payload = MatchMediaIndex(
        entries=(
            [
                MatchMediaEntry(
                    index=0,
                    safe_id="match_km_000",
                    video_time=12.0,
                    aliases_used=["E1"],
                )
            ]
            if entries
            else []
        )
    )
    path = match_media_index_path(analysis)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(payload.model_dump_json(), encoding="utf-8")
    (path.parent / "report.json").write_text("{}", encoding="utf-8")


def _asset(kind: str, *, size: int = 10, sha: str = "a" * 64) -> SimpleNamespace:
    return SimpleNamespace(
        moment_index=0,
        asset_type=kind,
        object_key=f"reports/sub/run/attempt-1/public_{kind}",
        size_bytes=size,
        sha256=sha,
    )


def _head(stat: SimpleNamespace | None):
    def head(_key: str) -> SimpleNamespace | None:
        return stat

    return head


def test_unit_analysis_is_not_held(tmp_path: Path) -> None:
    analysis = tmp_path / "analysis"
    analysis.mkdir()
    assert match_media_cleanup_hold(analysis, [], None) is None


def test_missing_index_holds_a_match_report(tmp_path: Path) -> None:
    analysis = tmp_path / "analysis"
    report = analysis / "coach_match" / "report.json"
    report.parent.mkdir(parents=True)
    report.write_text("{}", encoding="utf-8")
    hold = match_media_cleanup_hold(analysis, [], _head(None))
    assert hold == "match_media_index_missing"


def test_empty_index_allows_cleanup(tmp_path: Path) -> None:
    analysis = tmp_path / "analysis"
    _write_index(analysis, entries=False)
    assert match_media_cleanup_hold(analysis, [], None) is None


def test_indexed_media_without_a_verified_object_is_held(tmp_path: Path) -> None:
    analysis = tmp_path / "analysis"
    _write_index(analysis, entries=True)
    assert match_media_cleanup_hold(analysis, [], None) == "match_media_not_verified"
    assert (
        match_media_cleanup_hold(
            analysis,
            [_asset("frame")],
            _head(SimpleNamespace(size_bytes=10, sha256="a" * 64)),
        )
        == "match_media_missing:clip:0"
    )


def test_size_or_sha_mismatch_is_held(tmp_path: Path) -> None:
    analysis = tmp_path / "analysis"
    _write_index(analysis, entries=True)
    assets = [_asset("frame"), _asset("clip")]
    assert (
        match_media_cleanup_hold(
            analysis, assets, _head(SimpleNamespace(size_bytes=9, sha256="a" * 64))
        )
        == "match_media_size_mismatch:frame:0"
    )
    assert (
        match_media_cleanup_hold(
            analysis, assets, _head(SimpleNamespace(size_bytes=10, sha256="b" * 64))
        )
        == "match_media_sha_mismatch:frame:0"
    )


def test_matching_head_allows_cleanup(tmp_path: Path) -> None:
    analysis = tmp_path / "analysis"
    _write_index(analysis, entries=True)
    assets = [_asset("frame"), _asset("clip")]
    assert (
        match_media_cleanup_hold(
            analysis, assets, _head(SimpleNamespace(size_bytes=10, sha256="a" * 64))
        )
        is None
    )


def test_missing_directory_is_not_held(tmp_path: Path) -> None:
    assert match_media_cleanup_hold(tmp_path / "gone", [], None) is None
