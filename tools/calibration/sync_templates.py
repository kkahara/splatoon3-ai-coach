#!/usr/bin/env python3
"""Diff or sync active ``calibration/templates`` trees between two checkouts.

Use this before a QA image rebuild when template work landed in one worktree
(for example, the main development checkout) while the deploy build context is
another worktree (for example, an integration branch).

Examples::

    python tools/calibration/sync_templates.py \\
        --source /path/to/main --dest /path/to/integration --check

    python tools/calibration/sync_templates.py \\
        --source /path/to/main --dest /path/to/integration --sync --prune
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path

_SUFFIXES = {".png", ".jpg", ".jpeg"}


@dataclass(frozen=True)
class TemplateDiff:
    """Differences between active source and destination template trees."""

    only_source: list[str]
    only_dest: list[str]
    changed: list[str]

    def has_drift(self, *, ignore_dest_only: bool = False) -> bool:
        """Return whether destination drifts from source."""
        if self.only_source or self.changed:
            return True
        return bool(self.only_dest) and not ignore_dest_only


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def active_templates(root: Path) -> dict[str, Path]:
    """Map NFC-relative path to file path under ``calibration/templates``."""
    templates = root / "calibration" / "templates"
    if not templates.is_dir():
        raise SystemExit(f"missing templates dir: {templates}")
    out: dict[str, Path] = {}
    for path in templates.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in _SUFFIXES:
            continue
        rel = path.relative_to(templates)
        if "archive" in rel.parts:
            continue
        out[_nfc(str(rel))] = path
    return out


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def diff_templates(source: dict[str, Path], dest: dict[str, Path]) -> TemplateDiff:
    """Compute missing, extra, and byte-changed active template paths."""
    only_source = sorted(set(source) - set(dest))
    only_dest = sorted(set(dest) - set(source))
    changed = sorted(
        key
        for key in set(source) & set(dest)
        if _sha256(source[key]) != _sha256(dest[key])
    )
    return TemplateDiff(
        only_source=only_source,
        only_dest=only_dest,
        changed=changed,
    )


def sync_templates(
    source_root: Path,
    dest_root: Path,
    *,
    prune: bool = False,
) -> tuple[int, int, int]:
    """Copy active source templates into ``dest_root`` (copied, updated, pruned)."""
    source = active_templates(source_root)
    dest = active_templates(dest_root)
    dest_templates = dest_root / "calibration" / "templates"
    copied = updated = pruned = 0
    for key, src in source.items():
        dest_path = dest_templates / Path(_nfc(key))
        existing = dest.get(key)
        payload = src.read_bytes()
        if existing is not None and existing.read_bytes() == payload:
            if existing.resolve() == dest_path.resolve():
                continue
            existing.unlink()
        elif existing is not None and existing.resolve() != dest_path.resolve():
            existing.unlink()
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        if existing is None:
            copied += 1
        else:
            updated += 1
        dest_path.write_bytes(payload)
    if prune:
        for key in sorted(set(dest) - set(source)):
            dest[key].unlink()
            pruned += 1
    return copied, updated, pruned


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        type=Path,
        required=True,
        help="Repo root whose templates are authoritative",
    )
    parser.add_argument(
        "--dest",
        type=Path,
        required=True,
        help="Repo root / worktree to compare or update",
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--check",
        action="store_true",
        help="Exit 1 when dest drifts from source",
    )
    mode.add_argument(
        "--sync",
        action="store_true",
        help="Copy active source templates into dest (archive/ skipped)",
    )
    parser.add_argument(
        "--prune",
        action="store_true",
        help="With --sync, remove active templates present only in dest",
    )
    parser.add_argument(
        "--ignore-dest-only",
        action="store_true",
        help="With --check, allow extra active templates in dest",
    )
    return parser


def _report_drift(
    diff: TemplateDiff,
    source: dict[str, Path],
    dest: dict[str, Path],
) -> None:
    print("template drift detected (source -> dest):")
    for key in diff.only_source:
        print(f"  missing    {key}")
    for key in diff.changed:
        src_sz = source[key].stat().st_size
        dst_sz = dest[key].stat().st_size
        print(f"  differ     {key}  source={src_sz}B dest={dst_sz}B")
    for key in diff.only_dest:
        print(f"  dest-only  {key}")


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for template tree comparison and synchronization."""
    args = _build_parser().parse_args(argv)
    src_root = args.source.resolve()
    dst_root = args.dest.resolve()

    if args.check:
        source = active_templates(src_root)
        dest = active_templates(dst_root)
        diff = diff_templates(source, dest)
        if not diff.has_drift(ignore_dest_only=args.ignore_dest_only):
            extra = (
                f" ({len(diff.only_dest)} dest-only ignored)"
                if diff.only_dest
                else ""
            )
            print(f"ok: {len(source)} active templates; dest matches source{extra}")
            return 0
        _report_drift(diff, source, dest)
        return 1

    copied, updated, pruned = sync_templates(src_root, dst_root, prune=args.prune)
    print(f"synced: copied={copied} updated={updated} pruned={pruned}")
    post = diff_templates(active_templates(src_root), active_templates(dst_root))
    if post.has_drift(ignore_dest_only=not args.prune):
        print("error: drift remains after sync", file=sys.stderr)
        return 1
    print("ok: dest matches source")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
