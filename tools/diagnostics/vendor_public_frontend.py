#!/usr/bin/env python3
"""Replace s3-coach ``web/public/`` with a pinned frontend ``git archive``.

This is a local operator helper. The production image build never runs it and
never clones the frontend repository.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from loguru import logger

from splatoon3_ai_coach.config.paths import PROJECT_ROOT

SOURCE_REPOSITORY = "kkahara/s3-coach-public-frontend"
EXTRACTION_BASELINE = "e80c50bcb446c93a930c30cf383a5c145673091c"
VENDOR_MD_NAME = "VENDOR.md"
MANIFEST_NAME = "VENDOR_MANIFEST.sha256"
PIN_FILENAMES = frozenset({VENDOR_MD_NAME, MANIFEST_NAME})
LOCAL_ARTIFACT_NAMES = frozenset({"node_modules", "dist"})
FORBIDDEN_ARCHIVE_NAMES = frozenset({"node_modules", "dist", ".env", ".env.local"})
FULL_SHA = re.compile(r"^[0-9a-f]{40}$")


class VendorError(Exception):
    """A pin update was refused."""


def require_full_sha(sha: str) -> str:
    """Return a lowercase 40-character commit SHA, or raise."""
    value = sha.strip().lower()
    if FULL_SHA.fullmatch(value) is None:
        raise VendorError("frontend SHA must be a full 40-character commit SHA")
    return value


def git_output(repo: Path, *args: str) -> str:
    """Run ``git -C repo`` and return stripped stdout."""
    try:
        completed = subprocess.run(
            ["git", "-C", str(repo), *args],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "").strip() or str(exc)
        raise VendorError(detail) from exc
    return completed.stdout.strip()


def require_clean_frontend_repo(repo: Path, sha: str) -> None:
    """Refuse a missing, dirty, or unknown frontend checkout."""
    if not repo.is_dir():
        raise VendorError(f"frontend repository does not exist: {repo}")
    git_output(repo, "rev-parse", "--is-inside-work-tree")
    dirty = git_output(repo, "status", "--porcelain")
    if dirty:
        raise VendorError("frontend repository has uncommitted changes")
    git_output(repo, "cat-file", "-e", f"{sha}^{{commit}}")


def archive_members(repo: Path, sha: str) -> list[str]:
    """Return file paths exported by ``git archive`` at ``sha``."""
    listing = git_output(repo, "ls-tree", "-r", "--name-only", sha)
    names = [line for line in listing.splitlines() if line]
    if not names:
        raise VendorError(f"frontend commit {sha} has no tracked files")
    for name in names:
        parts = Path(name).parts
        if any(part in FORBIDDEN_ARCHIVE_NAMES for part in parts):
            raise VendorError(f"archive contains forbidden path: {name}")
        if name in PIN_FILENAMES:
            raise VendorError(f"frontend archive must not contain {name}")
    return names


def extract_archive(repo: Path, sha: str, destination: Path) -> None:
    """Extract ``git archive sha`` into an empty destination directory."""
    destination.mkdir(parents=True, exist_ok=True)
    archive = subprocess.run(
        ["git", "-C", str(repo), "archive", sha],
        check=True,
        capture_output=True,
    )
    with tempfile.NamedTemporaryFile(suffix=".tar") as handle:
        handle.write(archive.stdout)
        handle.flush()
        with tarfile.open(handle.name, "r:") as tar:
            tar.extractall(destination, filter="data")


def sha256_file(path: Path) -> str:
    """Return the SHA-256 hex digest of one file."""
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def write_manifest(vendor_dir: Path, relative_paths: list[str]) -> None:
    """Write SHA-256 lines for archived frontend files."""
    lines = [
        f"{sha256_file(vendor_dir / relative)}  {relative}"
        for relative in sorted(relative_paths)
    ]
    (vendor_dir / MANIFEST_NAME).write_text("\n".join(lines) + "\n", encoding="utf-8")


def vendor_markdown(sha: str) -> str:
    """Return the s3-coach pin record for one frontend commit."""
    lines = [
        "# Vendored public frontend",
        "",
        "This directory is a pinned copy of the independent public frontend.",
        "It exists so the combined s3-coach production image can keep building",
        "UI from the local tree.",
        "",
        "```text",
        "Source repository:",
        SOURCE_REPOSITORY,
        "",
        "Source commit:",
        sha,
        "",
        "Original extraction baseline:",
        f"kkahara/splatoon3-ai-coach {EXTRACTION_BASELINE}",
        "path web/public/",
        "```",
        "",
        "The files in this directory, except "
        f"`{VENDOR_MD_NAME}` and `{MANIFEST_NAME}`, were exported with:",
        "",
        "```bash",
        f"git archive {sha}",
        "```",
        "",
        "Do not edit this vendored copy as the source of truth. Frontend",
        f"changes belong in `{SOURCE_REPOSITORY}`. A later pin updates this",
        "directory from a new frontend commit.",
        "",
        "The production image still builds with the existing Dockerfile:",
        "",
        "```text",
        "COPY web/public/... -> npm ci && npm run build -> copy dist -> "
        "FastAPI serves dist",
        "```",
        "",
        "The image build does not clone the frontend repository and does not",
        "use GitHub credentials.",
        "",
    ]
    return "\n".join(lines)


def clear_vendor_tree(vendor_dir: Path) -> None:
    """Remove previously vendored files, keeping local build artifacts."""
    if not vendor_dir.exists():
        vendor_dir.mkdir(parents=True)
        return
    for child in vendor_dir.iterdir():
        if child.name in LOCAL_ARTIFACT_NAMES:
            continue
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()


def vendor_frontend(frontend_repo: Path, sha: str, s3_coach_root: Path) -> Path:
    """Replace ``web/public/`` from one frontend commit and rewrite the pin files."""
    sha = require_full_sha(sha)
    frontend_repo = frontend_repo.resolve()
    s3_coach_root = s3_coach_root.resolve()
    require_clean_frontend_repo(frontend_repo, sha)
    members = archive_members(frontend_repo, sha)
    vendor_dir = (s3_coach_root / "web" / "public").resolve()
    if vendor_dir.parent.parent != s3_coach_root or vendor_dir.name != "public":
        raise VendorError("refusing to write outside web/public")
    with tempfile.TemporaryDirectory() as raw_tmp:
        extracted = Path(raw_tmp) / "archive"
        extract_archive(frontend_repo, sha, extracted)
        clear_vendor_tree(vendor_dir)
        for name in members:
            source = extracted / name
            target = vendor_dir / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    (vendor_dir / VENDOR_MD_NAME).write_text(vendor_markdown(sha), encoding="utf-8")
    write_manifest(vendor_dir, members)
    logger.info("Vendored {} at {} into {}", SOURCE_REPOSITORY, sha, vendor_dir)
    return vendor_dir


def build_parser() -> argparse.ArgumentParser:
    """Return the CLI parser."""
    parser = argparse.ArgumentParser(
        description="Vendor a pinned public frontend commit into web/public/."
    )
    parser.add_argument(
        "--frontend-repo",
        required=True,
        type=Path,
        help="Local checkout of kkahara/s3-coach-public-frontend",
    )
    parser.add_argument(
        "--sha",
        required=True,
        help="Full 40-character frontend commit SHA",
    )
    parser.add_argument(
        "--s3-coach-root",
        type=Path,
        default=PROJECT_ROOT,
        help="s3-coach repository root (default: this checkout)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the vendor helper. Returns a process exit code."""
    args = build_parser().parse_args(argv)
    try:
        vendor_frontend(args.frontend_repo, args.sha, args.s3_coach_root)
    except VendorError as exc:
        logger.error("{}", exc)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
