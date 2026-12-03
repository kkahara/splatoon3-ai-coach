"""Tests for tools/calibration/sync_templates.py."""

from __future__ import annotations

import unicodedata
from pathlib import Path

import sync_templates


def _write_png(root: Path, rel: str, data: bytes) -> Path:
    path = root / "calibration" / "templates" / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_sync_and_prune_propagates_renames_and_skips_archive(tmp_path: Path) -> None:
    """--sync --prune copies additions, updates changed files, and removes renames."""
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    _write_png(src, "match_intro/es/stages/es-sturgeon_shipyard.png", b"new-stage")
    _write_png(src, "death/splatted/es/es-te_reventaron_con.png", b"new-splatted")
    _write_png(src, "archive/old_backup.png", b"archived")

    _write_png(dst, "match_intro/es/stages/es-sturgen_shipyard.png", b"old-stage")
    _write_png(dst, "death/splatted/es/es-élimination_par.png", b"old-splatted")

    assert (
        sync_templates.main(["--source", str(src), "--dest", str(dst), "--check"]) == 1
    )

    rc = sync_templates.main(
        ["--source", str(src), "--dest", str(dst), "--sync", "--prune"]
    )
    assert rc == 0
    assert (
        sync_templates.main(["--source", str(src), "--dest", str(dst), "--check"]) == 0
    )

    dst_active = sync_templates.active_templates(dst)
    assert sorted(dst_active) == [
        "death/splatted/es/es-te_reventaron_con.png",
        "match_intro/es/stages/es-sturgeon_shipyard.png",
    ]


def test_check_detects_dest_only_unless_ignored(tmp_path: Path) -> None:
    """Stale dest-only files fail --check by default so renames are not missed."""
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    nfc_rel = unicodedata.normalize("NFC", "respawn/es/es-regeneración.png")
    _write_png(src, nfc_rel, b"same")
    _write_png(dst, nfc_rel, b"same")
    _write_png(dst, "respawn/es/stale.png", b"extra")

    assert (
        sync_templates.main(["--source", str(src), "--dest", str(dst), "--check"]) == 1
    )
    assert (
        sync_templates.main(
            [
                "--source",
                str(src),
                "--dest",
                str(dst),
                "--check",
                "--ignore-dest-only",
            ]
        )
        == 0
    )
