"""S8-C2: classify and migrate pre-S8 share aliases out of ``by_token``.

Legacy owner-share mints wrote into ``by_token`` and stayed write-capable.
Confirmed orphans (hash ≠ ``Submission.access_token_hash``) move to
``by_share_token`` so existing plaintext tokens keep working as read-only
links. Primary owner/guest pointers are never modified.

Reports never include raw token hashes — only opaque refs and submission ids.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

from loguru import logger

from public_site.models import Submission

_ID = re.compile(r"^[0-9a-f]{32}$")
_HASH = re.compile(r"^[0-9a-f]{64}$")

Classification = Literal[
    "primary",
    "legacy_share",
    "already_migrated",
    "ambiguous",
    "missing_submission",
    "duplicate_conflict",
    "invalid",
]


@dataclass(frozen=True)
class ClassifiedPointer:
    """One classified ``by_token`` entry without exposing the token hash."""

    classification: Classification
    reason: str
    ref: str
    submission_id: str | None = None


@dataclass
class InventoryReport:
    """Dry-run or migration summary with counts and redacted rows."""

    primary: int = 0
    legacy_share: int = 0
    already_migrated: int = 0
    ambiguous: int = 0
    missing_submission: int = 0
    duplicate_conflict: int = 0
    invalid: int = 0
    migrated: int = 0
    repaired: int = 0
    skipped: int = 0
    items: list[ClassifiedPointer] = field(default_factory=list)

    def to_public_dict(self) -> dict:
        """JSON-ready payload with no token hashes."""
        return asdict(self)


@dataclass(frozen=True)
class _InternalPointer:
    path: Path
    token_hash: str
    classified: ClassifiedPointer


def opaque_ref(token_hash: str) -> str:
    """Stable non-reversible label for ops correlation (not a lookup key)."""
    digest = hashlib.sha256(f"s8-c2|{token_hash}".encode("utf-8")).hexdigest()
    return digest[:12]


def inventory(root: Path) -> InventoryReport:
    """Classify every ``by_token`` pointer under ``root`` without changing files."""
    report = InventoryReport()
    for item in _scan(root):
        _bump(report, item.classified.classification)
        report.items.append(item.classified)
    return report


def migrate(root: Path, *, apply: bool = False) -> InventoryReport:
    """Dry-run (default) or migrate confirmed legacy / repair already-migrated.

    Ambiguous, missing, duplicate, invalid, and primary pointers are never
    changed. Re-running after a successful or interrupted migrate is safe.
    """
    root = Path(root)
    report = InventoryReport()
    for item in _scan(root):
        _bump(report, item.classified.classification)
        report.items.append(item.classified)
        if not apply:
            continue
        if item.classified.classification == "legacy_share":
            outcome = _migrate_confirmed(root, item)
            if outcome == "migrated":
                report.migrated += 1
            else:
                report.skipped += 1
                logger.warning(
                    "legacy share migrate skipped ref={} reason={}",
                    item.classified.ref,
                    outcome,
                )
        elif item.classified.classification == "already_migrated":
            outcome = _repair_already_migrated(root, item)
            if outcome == "repaired":
                report.repaired += 1
            else:
                report.skipped += 1
                logger.warning(
                    "legacy share repair skipped ref={} reason={}",
                    item.classified.ref,
                    outcome,
                )
    return report


def _scan(root: Path) -> list[_InternalPointer]:
    by_token = Path(root) / "by_token"
    if not by_token.is_dir():
        return []
    items: list[_InternalPointer] = []
    for path in sorted(by_token.iterdir()):
        if not path.is_file() or path.name.startswith("."):
            continue
        items.append(_classify(Path(root), path))
    return items


def _classify(root: Path, path: Path) -> _InternalPointer:
    name = path.name
    if not _HASH.fullmatch(name):
        ref = opaque_ref(f"invalid|{name}")
        return _InternalPointer(
            path,
            name,
            ClassifiedPointer("invalid", "pointer filename is not a token hash", ref),
        )
    token_hash = name
    ref = opaque_ref(token_hash)
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return _row(path, token_hash, "invalid", "pointer unreadable", ref)

    submission_id, parse_reason = _parse_pointer_body(raw)
    if submission_id is None:
        return _row(path, token_hash, "ambiguous", parse_reason, ref)

    record_path = root / "submissions" / f"{submission_id}.json"
    submission = _load_submission(record_path)
    if submission is None:
        if record_path.is_file():
            return _row(
                path,
                token_hash,
                "ambiguous",
                "submission record present but unreadable or invalid",
                ref,
                submission_id,
            )
        return _row(
            path,
            token_hash,
            "missing_submission",
            "submission record missing",
            ref,
            submission_id,
        )

    access = submission.access_token_hash
    if not isinstance(access, str) or not _HASH.fullmatch(access):
        return _row(
            path,
            token_hash,
            "ambiguous",
            "submission access_token_hash missing or invalid",
            ref,
            submission_id,
        )

    share_sid, share_ok = _read_share_sid(root, token_hash)
    if share_ok == "ambiguous":
        return _row(
            path,
            token_hash,
            "ambiguous",
            "by_share_token pointer body is malformed",
            ref,
            submission_id,
        )
    if share_ok == "present" and share_sid != submission_id:
        return _row(
            path,
            token_hash,
            "duplicate_conflict",
            "by_share_token maps this hash to a different submission",
            ref,
            submission_id,
        )

    if token_hash == access:
        if share_ok == "present":
            return _row(
                path,
                token_hash,
                "ambiguous",
                "primary hash also present under by_share_token",
                ref,
                submission_id,
            )
        return _row(
            path,
            token_hash,
            "primary",
            "matches submission access_token_hash",
            ref,
            submission_id,
        )

    if share_ok == "present" and share_sid == submission_id:
        return _row(
            path,
            token_hash,
            "already_migrated",
            "read-only share pointer already present for this submission",
            ref,
            submission_id,
        )

    return _row(
        path,
        token_hash,
        "legacy_share",
        "orphan by_token alias differs from access_token_hash",
        ref,
        submission_id,
    )


def _row(
    path: Path,
    token_hash: str,
    classification: Classification,
    reason: str,
    ref: str,
    submission_id: str | None = None,
) -> _InternalPointer:
    return _InternalPointer(
        path,
        token_hash,
        ClassifiedPointer(classification, reason, ref, submission_id),
    )


def _parse_pointer_body(raw: str) -> tuple[str | None, str]:
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    if not lines:
        return None, "pointer body empty"
    unique = set(lines)
    if len(unique) > 1:
        return None, "pointer body lists multiple submission ids"
    candidate = next(iter(unique))
    if not _ID.fullmatch(candidate):
        return None, "pointer body is not a submission id"
    return candidate, ""


def _load_submission(path: Path) -> Submission | None:
    if not path.is_file():
        return None
    try:
        return Submission.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return None


def _read_share_sid(
    root: Path, token_hash: str
) -> tuple[str | None, Literal["absent", "present", "ambiguous"]]:
    path = root / "by_share_token" / token_hash
    if not path.is_file():
        return None, "absent"
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return None, "ambiguous"
    share_sid, _reason = _parse_pointer_body(raw)
    if share_sid is None:
        return None, "ambiguous"
    return share_sid, "present"


def _migrate_confirmed(root: Path, item: _InternalPointer) -> str:
    """Move one confirmed legacy alias to ``by_share_token`` then drop ``by_token``."""
    submission_id = item.classified.submission_id
    if submission_id is None:
        return "missing_submission_id"
    # Re-classify immediately before mutation so races cannot promote ambiguity.
    current = _classify(root, item.path)
    if current.classified.classification == "already_migrated":
        return _repair_already_migrated(root, current)
    if current.classified.classification != "legacy_share":
        return f"reclassified_{current.classified.classification}"
    if current.classified.submission_id != submission_id:
        return "submission_id_changed"
    if current.token_hash != item.token_hash:
        return "hash_changed"

    submission = _load_submission(root / "submissions" / f"{submission_id}.json")
    if submission is None:
        return "submission_missing"
    if item.token_hash == submission.access_token_hash:
        return "refuses_primary"
    body_sid, _reason = _parse_pointer_body(item.path.read_text(encoding="utf-8"))
    if body_sid != submission_id:
        return "pointer_body_mismatch"

    share_path = root / "by_share_token" / item.token_hash
    share_path.parent.mkdir(parents=True, exist_ok=True)
    if share_path.is_file():
        existing, state = _read_share_sid(root, item.token_hash)
        if state != "present" or existing != submission_id:
            return "share_conflict"
    else:
        _write_atomic(share_path, submission_id + "\n")

    written, state = _read_share_sid(root, item.token_hash)
    if state != "present" or written != submission_id:
        return "share_write_unconfirmed"

    # Final primary guard immediately before unlinking the write pointer.
    submission = _load_submission(root / "submissions" / f"{submission_id}.json")
    if submission is None or item.token_hash == submission.access_token_hash:
        return "refuses_primary_before_unlink"
    if not item.path.is_file():
        return "migrated"
    item.path.unlink()
    return "migrated"


def _repair_already_migrated(root: Path, item: _InternalPointer) -> str:
    """Remove a leftover ``by_token`` orphan after the share pointer exists."""
    submission_id = item.classified.submission_id
    if submission_id is None:
        return "missing_submission_id"
    current = _classify(root, item.path)
    if current.classified.classification == "legacy_share":
        return _migrate_confirmed(root, current)
    if current.classified.classification != "already_migrated":
        return f"reclassified_{current.classified.classification}"
    submission = _load_submission(root / "submissions" / f"{submission_id}.json")
    if submission is None:
        return "submission_missing"
    if item.token_hash == submission.access_token_hash:
        return "refuses_primary"
    share_sid, state = _read_share_sid(root, item.token_hash)
    if state != "present" or share_sid != submission_id:
        return "share_missing"
    if not item.path.is_file():
        return "repaired"
    item.path.unlink()
    return "repaired"


def _write_atomic(path: Path, text: str) -> None:
    temporary = path.with_name(f".{path.name}.{threading.get_ident()}.tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def _bump(report: InventoryReport, classification: Classification) -> None:
    setattr(report, classification, getattr(report, classification) + 1)
