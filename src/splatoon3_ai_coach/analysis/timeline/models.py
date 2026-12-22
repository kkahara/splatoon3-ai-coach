"""Pydantic v2 models for the Significant Events & Continuity timeline.

Contract: ``docs/architecture/SIGNIFICANT_EVENTS_CONTINUITY_CONTRACT.md``.
Server-side ``MatchTimeline`` retains full detector provenance in
``evidence_map``. LLM-facing ``CompactTimelinePayload`` carries only compact
``E*`` aliases, observation basis, coverage, and gated observations.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

TIMELINE_SCHEMA_VERSION = "timeline-v1"

CoverageStatus = Literal[
    "continuous",
    "observed",
    "partial",
    "held",
    "unavailable",
    "not_run",
]

EvidenceBasis = Literal[
    "directly_observed",
    "fused_deterministic",
    "held",
    "mixed",
    "unavailable",
]

BoundaryCertainty = Literal["exact", "bounded", "uncertain"]

IntervalEndReason = Literal[
    "state_change",
    "quality_change",
    "unknown_state",
    "coverage_gap",
    "match_end",
    "event_closed",
    "end_of_stream",
]

TimelineDimension = Literal[
    "zone_control",
    "roster",
    "player_lifecycle",
    "special_gauge",
    "low_ink",
    "map_overlay",
    "tower_control",
    "rainmaker_possession",
    "clam_basket",
]

EventCategory = Literal[
    "player",
    "ink",
    "special",
    "map",
    "objective",
    "match",
]

EventSupportStatus = Literal[
    "authorized",
    "unauthorized",
    "unobservable",
]

ClockSource = Literal["timer_detection"]


class TimelineClock(BaseModel):
    """Optional observed HUD match-timer sample from ``GameClock.at`` only.

    Never derived from video time, match duration, or held snapshots.
    """

    model_config = ConfigDict(extra="forbid")

    seconds_remaining: int = Field(ge=0)
    display: str | None = None
    observation_video_time: float = Field(ge=0)
    gap_seconds: float = Field(ge=0)
    source: ClockSource = "timer_detection"


class EvidenceTimeRange(BaseModel):
    """Actual time range covered by supporting evidence observations."""

    model_config = ConfigDict(extra="forbid")

    start: float | None = Field(default=None, ge=0)
    end: float | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> EvidenceTimeRange:
        if self.start is not None and self.end is not None and self.start > self.end:
            raise ValueError("evidence_time_range start is after end")
        return self


class EvidenceLink(BaseModel):
    """Independently auditable server-side provenance for one timeline record.

    Answers: which detector observations, which fusion snapshots / events /
    Game Flow segments, what actual time range, which producing detectors, and
    whether the state was directly observed, fused, or held.
    """

    model_config = ConfigDict(extra="forbid")

    alias: str
    record_id: str
    record_kind: Literal["event", "continuity_interval"]
    evidence_basis: EvidenceBasis
    evidence_ids: list[str] = Field(default_factory=list)
    event_keys: list[str] = Field(default_factory=list)
    snapshot_times: list[float] = Field(default_factory=list)
    game_flow_segment_refs: list[str] = Field(default_factory=list)
    source_frames: list[str] = Field(default_factory=list)
    scenario_id: str | None = None
    detector_names: list[str] = Field(default_factory=list)
    evidence_time_range: EvidenceTimeRange = Field(default_factory=EvidenceTimeRange)

    @model_validator(mode="after")
    def _has_primary_reference(self) -> EvidenceLink:
        if not (
            self.evidence_ids
            or self.event_keys
            or self.snapshot_times
            or self.scenario_id
        ):
            raise ValueError(
                "EvidenceLink requires evidence_ids, event_keys, "
                "snapshot_times, or scenario_id"
            )
        return self


class CoverageGap(BaseModel):
    """One internal observation gap inside a continuity interval."""

    model_config = ConfigDict(extra="forbid")

    start_video_time: float = Field(ge=0)
    end_video_time: float = Field(ge=0)
    duration: float = Field(gt=0)
    reason: str = "observation_gap"

    @model_validator(mode="after")
    def _ordered(self) -> CoverageGap:
        if self.start_video_time >= self.end_video_time:
            raise ValueError("coverage gap start must be before end")
        return self


class DimensionCoverage(BaseModel):
    """Explicit detector/observation coverage metadata over a time window."""

    model_config = ConfigDict(extra="forbid")

    dimension: str
    status: CoverageStatus
    detector_enabled: bool = True
    observed_samples: int = Field(default=0, ge=0)
    expected_cadence_samples: int | None = Field(default=None, ge=0)
    max_gap_seconds: float | None = Field(default=None, ge=0)
    gap_count: int = Field(default=0, ge=0)
    note: str | None = None


class IntervalObservations(BaseModel):
    """Gated event counts within a continuity interval.

    ``0`` is permitted ONLY when the governing detector coverage is continuous
    over the full interval. Otherwise the field MUST stay ``None``.
    ``special_activations`` is always ``None`` until a detector exists.
    """

    model_config = ConfigDict(extra="forbid")

    deaths: int | None = Field(default=None, ge=0)
    splats: int | None = Field(default=None, ge=0)
    ownership_changes: int | None = Field(default=None, ge=0)
    low_ink_events: int | None = Field(default=None, ge=0)
    map_overlays: int | None = Field(default=None, ge=0)
    special_activations: int | None = Field(default=None, ge=0)


class SignificantEvent(BaseModel):
    """One deterministic, authoritative occurrence or state transition."""

    model_config = ConfigDict(extra="forbid")

    id: str
    event_type: str
    category: EventCategory
    battle_mode_id: str | None = None
    video_time: float = Field(ge=0)
    game_clock: TimelineClock | None = None
    state_before: str | None = None
    state_after: str | None = None
    evidence_alias: str = ""
    evidence_basis: EvidenceBasis
    confidence: float | None = Field(default=None, ge=0, le=1)
    observability: CoverageStatus = "observed"
    source_detectors: list[str] = Field(default_factory=list)
    scenario_id: str | None = None
    authorized: bool = True
    reason: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class ContinuityInterval(BaseModel):
    """One persistent game state supported by observations over a time range.

    Carries explicit evidence basis, internal coverage gaps, boundary
    certainty, and per-dimension coverage so endpoints separated by gaps or
    held states are never overstated as continuous direct observation.
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    dimension: TimelineDimension
    state: str
    start_video_time: float = Field(ge=0)
    end_video_time: float = Field(ge=0)
    duration: float = Field(ge=0)
    start_clock: TimelineClock | None = None
    end_clock: TimelineClock | None = None
    evidence_basis: EvidenceBasis
    quality: str | None = None
    end_reason: IntervalEndReason
    end_time_observed: bool
    start_boundary_certainty: BoundaryCertainty
    end_boundary_certainty: BoundaryCertainty
    sample_count: int = Field(ge=1)
    coverage_gaps: list[CoverageGap] = Field(default_factory=list)
    coverage: dict[str, DimensionCoverage] = Field(default_factory=dict)
    observations: IntervalObservations = Field(default_factory=IntervalObservations)
    evidence_alias: str = ""
    authorized: bool = True
    note: str | None = None

    @model_validator(mode="after")
    def _ordered(self) -> ContinuityInterval:
        if self.start_video_time > self.end_video_time:
            raise ValueError("interval start_video_time is after end_video_time")
        return self


class TimelineLimitation(BaseModel):
    """Factual limitation carried alongside the match timeline."""

    model_config = ConfigDict(extra="forbid")

    code: str
    note: str


class RawEvidenceStats(BaseModel):
    """Measured server-side vs. timeline-represented observation counts."""

    model_config = ConfigDict(extra="forbid")

    total_raw_detector_results: int = Field(ge=0)
    total_snapshots: int = Field(ge=0)
    total_game_events: int = Field(ge=0)
    unique_evidence_ids_in_timeline: int = Field(ge=0)
    unique_evidence_ids_in_authorized_payload: int = Field(ge=0)


class MatchTimeline(BaseModel):
    """Canonical server-side chronological timeline for one match."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["timeline-v1"] = TIMELINE_SCHEMA_VERSION
    analysis_id: str
    battle_mode_id: str | None = None
    stage_id: str | None = None
    game_flow_sha256: str | None = None
    domain_start: float | None = None
    domain_end: float | None = None
    domain_end_reason: Literal["clock_zero", "hud_loss"] | None = None
    events: list[SignificantEvent] = Field(default_factory=list)
    intervals: list[ContinuityInterval] = Field(default_factory=list)
    evidence_map: dict[str, EvidenceLink] = Field(default_factory=dict)
    limitations: list[TimelineLimitation] = Field(default_factory=list)
    raw_evidence_stats: RawEvidenceStats


class CompactTimelineEntry(BaseModel):
    """One compact LLM-facing chronological entry (event or continuity interval).

    Deliberately excludes raw SHA-256 ``evidence_ids``, ``snapshot_times``,
    ``source_frames``, and integer pool indexes.
    """

    model_config = ConfigDict(extra="forbid")

    kind: Literal["event", "continuity_interval"]
    alias: str
    basis: EvidenceBasis
    # Event fields (None for continuity_interval)
    event_type: str | None = None
    category: EventCategory | None = None
    video_time: float | None = None
    clock: str | None = None
    clock_seconds_remaining: int | None = None
    state_before: str | None = None
    state_after: str | None = None
    reason: str | None = None
    scenario_id: str | None = None
    # Continuity interval fields (None for event)
    dimension: TimelineDimension | None = None
    state: str | None = None
    start_video_time: float | None = None
    end_video_time: float | None = None
    duration: float | None = None
    start_clock: str | None = None
    start_clock_seconds_remaining: int | None = None
    end_clock: str | None = None
    end_clock_seconds_remaining: int | None = None
    quality: str | None = None
    end_reason: IntervalEndReason | None = None
    end_time_observed: bool | None = None
    start_certainty: BoundaryCertainty | None = None
    end_certainty: BoundaryCertainty | None = None
    coverage_status: CoverageStatus | None = None
    coverage_gaps: list[CoverageGap] = Field(default_factory=list)
    coverage_summary: dict[str, CoverageStatus] = Field(default_factory=dict)
    observations: dict[str, int] = Field(default_factory=dict)
    note: str | None = None


class CompactTimelinePayload(BaseModel):
    """LLM-facing compact match representation (``timeline_v1``)."""

    model_config = ConfigDict(extra="forbid")

    payload_schema_version: Literal["timeline-payload-v1"] = "timeline-payload-v1"
    analysis_id: str
    battle_mode_id: str | None = None
    stage_id: str | None = None
    domain_start: float | None = None
    domain_end: float | None = None
    domain_end_reason: Literal["clock_zero", "hud_loss"] | None = None
    entries: list[CompactTimelineEntry] = Field(default_factory=list)
    scenarios: list[dict[str, Any]] = Field(default_factory=list)
    knowledge: list[dict[str, Any]] = Field(default_factory=list)
    limitations: list[TimelineLimitation] = Field(default_factory=list)
