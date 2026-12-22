"""Select accepted Rainmaker knowledge for one match context.

The runtime pack is YAML. Markdown collection files are not read. An entry
reaches the context only when the M4 contract allows it.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from splatoon3_ai_coach.coach.match_context import KnowledgeRef
from splatoon3_ai_coach.config.paths import PROJECT_ROOT

KnowledgeStatus = Literal[
    "draft",
    "proposed",
    "engineering_proposed",
    "coach_reviewed",
    "accepted",
    "contested",
    "blocked_on_evidence",
    "retired",
]
KnowledgeMode = Literal[
    "all",
    "turf_war",
    "splat_zones",
    "rainmaker",
    "tower_control",
    "clam_blitz",
]
_BASE_KINDS = frozenset(
    {
        "player_lifecycle",
        "roster",
        "special_gauge",
        "low_ink",
        "map_overlay",
    }
)
_SPLAT_ZONES_KINDS = frozenset({"zone_control", "objective_progress", "score"})


class KnowledgePackError(ValueError):
    """A present knowledge pack cannot be selected."""


class KnowledgeEntry(BaseModel):
    """One runtime pack entry. Contributor identity is not a field."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    mode: KnowledgeMode
    status: KnowledgeStatus
    principle: str = Field(min_length=1)
    situation: str = Field(min_length=1)
    sequence_or_transition: str = Field(min_length=1)
    evidence_kinds: list[str]
    evidence_needed_to_apply: str = Field(min_length=1)
    cannot_be_concluded: str = Field(min_length=1)


class KnowledgePackFile(BaseModel):
    """Exported Rainmaker pack. Unknown keys are rejected."""

    model_config = ConfigDict(extra="forbid")

    entries: list[KnowledgeEntry] = Field(default_factory=list)


def default_rainmaker_pack_path() -> Path:
    """Return the repository Rainmaker pack path. The file may be absent."""
    return PROJECT_ROOT / "configs" / "coaching_knowledge" / "rainmaker.yaml"


def allowlist_for(battle_mode_id: str | None) -> frozenset[str]:
    """Evidence kinds M4 may cite for this battle mode."""
    if battle_mode_id == "splat_zones":
        return _BASE_KINDS | _SPLAT_ZONES_KINDS
    return _BASE_KINDS


def select_knowledge(
    battle_mode_id: str | None,
    pack_path: Path | None = None,
) -> tuple[list[KnowledgeRef], str | None]:
    """Return injected entries and the SHA-256 of the pack bytes.

    A missing default pack selects nothing and has no hash. A path passed by
    the caller must exist. Entries are ordered by id.
    """
    path = default_rainmaker_pack_path() if pack_path is None else Path(pack_path)
    if pack_path is None and not path.is_file():
        return [], None
    if not path.is_file():
        raise KnowledgePackError(f"knowledge pack is missing: {path}")
    raw = path.read_bytes()
    entries = _injected(battle_mode_id, _parse_pack(raw))
    return entries, hashlib.sha256(raw).hexdigest()


def _parse_pack(raw: bytes) -> list[KnowledgeEntry]:
    try:
        payload = yaml.safe_load(raw.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        raise KnowledgePackError("knowledge pack is not valid UTF-8 YAML") from exc
    if payload is None:
        payload = {"entries": []}
    try:
        pack = KnowledgePackFile.model_validate(payload)
    except ValidationError as exc:
        raise KnowledgePackError("knowledge pack entries are invalid") from exc
    ids = [item.id for item in pack.entries]
    if len(ids) != len(set(ids)):
        raise KnowledgePackError("knowledge pack contains a duplicate id")
    return pack.entries


def _injected(
    battle_mode_id: str | None,
    entries: list[KnowledgeEntry],
) -> list[KnowledgeRef]:
    allowed = allowlist_for(battle_mode_id)
    chosen = [
        _reference(item) for item in entries if _injectable(item, battle_mode_id, allowed)
    ]
    return sorted(chosen, key=lambda item: item.id)


def _injectable(
    entry: KnowledgeEntry,
    battle_mode_id: str | None,
    allowed: frozenset[str],
) -> bool:
    if entry.status != "accepted":
        return False
    mode_matches = entry.mode == "all" or (
        entry.mode == "rainmaker" and battle_mode_id == "rainmaker"
    )
    return mode_matches and all(kind in allowed for kind in entry.evidence_kinds)


def _reference(entry: KnowledgeEntry) -> KnowledgeRef:
    return KnowledgeRef(
        id=entry.id,
        title=entry.title,
        mode=entry.mode,
        principle=entry.principle,
        situation=entry.situation,
        sequence_or_transition=entry.sequence_or_transition,
        evidence_kinds=list(entry.evidence_kinds),
        evidence_needed_to_apply=entry.evidence_needed_to_apply,
        cannot_be_concluded=entry.cannot_be_concluded,
    )
