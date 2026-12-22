"""Match-level coaching context models (M4A).

The context is a deterministic, authorized projection of persisted analysis
artifacts. It is not a new source of gameplay facts.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

CONTEXT_SCHEMA_VERSION = "m4a-2"
PROMPT_VERSION = "coach_match_system.txt"


class EvidenceGameClock(BaseModel):
    """Optional observed match-timer sample for one evidence reference.

    Values come only from ``GameClock.at``. Missing lookups stay null on
    ``EvidenceRef.game_clock``. ``gap_seconds`` is lookup distance, not a
    remaining-time estimate. Remaining time is never derived from video time.
    """

    model_config = ConfigDict(extra="forbid")

    seconds_remaining: int = Field(ge=0)
    display: str | None = None
    observation_video_time: float = Field(ge=0)
    gap_seconds: float = Field(ge=0)
    source: Literal["timer_detection"] = "timer_detection"


class EvidenceRef(BaseModel):
    """Stable prompt handle for one included source record."""

    model_config = ConfigDict(extra="forbid")

    alias: str
    source: Literal["segment", "situation", "sequence", "scenario"]
    track: str | None = None
    anchor_time: float | None = None
    start_earliest: float | None = None
    end_latest: float | None = None
    state: str | None = None
    scenario_id: str | None = None
    event_keys: list[str] = Field(default_factory=list)
    snapshot_times: list[float] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    game_clock: EvidenceGameClock | None = None

    @model_validator(mode="after")
    def _has_primary_reference(self) -> EvidenceRef:
        if not (
            self.event_keys
            or self.scenario_id
            or self.snapshot_times
            or self.evidence_ids
        ):
            raise ValueError(
                "evidence reference needs event_keys, scenario_id, "
                "snapshot_times, or evidence_ids"
            )
        return self


class KnowledgeRef(BaseModel):
    """Accepted coaching principle selected for this match.

    Contributor identity is not included.
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    mode: str
    principle: str
    situation: str
    sequence_or_transition: str
    evidence_kinds: list[str]
    evidence_needed_to_apply: str
    cannot_be_concluded: str


class ContextLimitation(BaseModel):
    """Closed-vocabulary factual limitation attached to the context."""

    model_config = ConfigDict(extra="forbid")

    code: Literal[
        "match_result_unavailable",
        "phases_unavailable",
        "coaching_allowed_unset",
        "knowledge_pack_empty",
        "progress_not_supplied",
        "track_not_authorized",
        "map_ink_not_in_context",
        "mode_unresolved",
        "domain_end_unobserved",
    ]
    note: str


class MatchCoachingContext(BaseModel):
    """Bounded, deterministic context for one complete match."""

    model_config = ConfigDict(extra="forbid")

    context_schema_version: Literal["m4a-2"] = CONTEXT_SCHEMA_VERSION
    analysis_id: str
    battle_mode_id: str | None
    stage_id: str | None
    game_flow_sha256: str
    knowledge_pack_sha256: str | None = None
    prompt_version: str = PROMPT_VERSION
    match: dict[str, Any]
    availability: list[dict[str, Any]] = Field(default_factory=list)
    segments: list[dict[str, Any]] = Field(default_factory=list)
    sequences: list[dict[str, Any]] = Field(default_factory=list)
    situations: list[dict[str, Any]] = Field(default_factory=list)
    scenarios: list[dict[str, Any]] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)
    knowledge: list[KnowledgeRef] = Field(default_factory=list)
    limitations: list[ContextLimitation] = Field(default_factory=list)
