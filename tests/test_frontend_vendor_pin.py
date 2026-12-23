"""Vendored public frontend pin identity and image-build inputs."""

from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path

import pytest
from vendor_public_frontend import (
    MANIFEST_NAME,
    PIN_FILENAMES,
    SOURCE_REPOSITORY,
    VENDOR_MD_NAME,
    VendorError,
    require_full_sha,
    vendor_frontend,
)

from splatoon3_ai_coach.config.paths import PROJECT_ROOT

VENDOR_DIR = PROJECT_ROOT / "web" / "public"
VENDOR_MD = VENDOR_DIR / VENDOR_MD_NAME
MANIFEST = VENDOR_DIR / MANIFEST_NAME
FRONTEND_DOC = PROJECT_ROOT / "docs" / "public_site" / "FRONTEND_VENDOR.md"
DOCKERFILE = PROJECT_ROOT / "Dockerfile"
CI_WORKFLOW = PROJECT_ROOT / ".github" / "workflows" / "ci.yml"
FULL_SHA = re.compile(r"\b[0-9a-f]{40}\b")
DOCKER_COPY_INPUTS = (
    "web/public/package.json",
    "web/public/package-lock.json",
    "web/public/index.html",
    "web/public/vite.config.js",
    "web/public/public",
    "web/public/src",
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _manifest_entries() -> dict[str, str]:
    entries: dict[str, str] = {}
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        digest, relative = line.split("  ", 1)
        entries[relative] = digest
    return entries


def _vendor_sha() -> str:
    matches = FULL_SHA.findall(VENDOR_MD.read_text(encoding="utf-8"))
    unique = list(dict.fromkeys(matches))
    assert unique, "VENDOR.md must record a full frontend commit SHA"
    return unique[0]


def test_vendor_record_names_the_frontend_repository_and_sha() -> None:
    text = VENDOR_MD.read_text(encoding="utf-8")
    assert SOURCE_REPOSITORY in text
    sha = _vendor_sha()
    assert sha == require_full_sha(sha)
    doc = FRONTEND_DOC.read_text(encoding="utf-8")
    assert SOURCE_REPOSITORY in doc
    assert sha in doc


def test_dockerfile_copy_inputs_exist() -> None:
    dockerfile = DOCKERFILE.read_text(encoding="utf-8")
    for relative in DOCKER_COPY_INPUTS:
        path = PROJECT_ROOT / relative
        assert path.exists(), relative
        assert relative in dockerfile


def test_vendored_tree_matches_the_pin_manifest() -> None:
    entries = _manifest_entries()
    assert entries, "VENDOR_MANIFEST.sha256 must list archived frontend files"
    tracked = {
        path.relative_to(VENDOR_DIR).as_posix()
        for path in VENDOR_DIR.rglob("*")
        if path.is_file()
        and "node_modules" not in path.parts
        and "dist" not in path.parts
    }
    assert tracked == set(entries) | PIN_FILENAMES
    for relative, digest in entries.items():
        assert _sha256(VENDOR_DIR / relative) == digest, relative


def test_image_build_and_ci_do_not_clone_the_frontend_repo() -> None:
    dockerfile = DOCKERFILE.read_text(encoding="utf-8")
    workflow = CI_WORKFLOW.read_text(encoding="utf-8")
    for text in (dockerfile, workflow):
        assert "s3-coach-public-frontend" not in text
        assert "git clone" not in text
        assert "git archive" not in text


def _init_frontend_repo(root: Path) -> str:
    root.mkdir()
    (root / "package.json").write_text("{}\n", encoding="utf-8")
    (root / "src").mkdir()
    (root / "src" / "main.jsx").write_text("export {}\n", encoding="utf-8")
    subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "vendor@example.test"],
        cwd=root,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Vendor Test"],
        cwd=root,
        check=True,
        capture_output=True,
    )
    subprocess.run(["git", "add", "."], cwd=root, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "frontend fixture"],
        cwd=root,
        check=True,
        capture_output=True,
    )
    return subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def test_vendor_helper_replaces_web_public_from_git_archive(tmp_path: Path) -> None:
    frontend = tmp_path / "frontend"
    sha = _init_frontend_repo(frontend)
    coach = tmp_path / "coach"
    vendor_frontend(frontend, sha, coach)
    vendor_dir = coach / "web" / "public"
    assert (vendor_dir / "package.json").read_text(encoding="utf-8") == "{}\n"
    assert (vendor_dir / "src" / "main.jsx").is_file()
    assert sha in (vendor_dir / VENDOR_MD_NAME).read_text(encoding="utf-8")
    manifest = (vendor_dir / MANIFEST_NAME).read_text(encoding="utf-8")
    assert "package.json" in manifest
    assert "src/main.jsx" in manifest


def test_vendor_helper_refuses_short_sha_and_dirty_trees(tmp_path: Path) -> None:
    frontend = tmp_path / "frontend"
    sha = _init_frontend_repo(frontend)
    with pytest.raises(VendorError, match="40-character"):
        require_full_sha(sha[:12])
    (frontend / "dirty.txt").write_text("dirty\n", encoding="utf-8")
    with pytest.raises(VendorError, match="uncommitted"):
        vendor_frontend(frontend, sha, tmp_path / "coach")
