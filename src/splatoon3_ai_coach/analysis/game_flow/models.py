"""Game Flow artifact models.

These describe ``game_flow.json``. They do not decide what happened in a match.
Field names follow the accepted M1B plan. No ``game_flow_version`` and no
segment id that could be mistaken for an event id.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from splatoon3_ai_coach.analysis.objective_progress import ProgressState
from splatoon3_ai_coach.analysis.player_count_series import NumbersState
from splatoon3_ai_coach.analysis.scenario_evidence import SpecialGaugeState
from splatoon3_ai_coach.vision.models import (
    PlayerLifecycle,
    ZoneControlQuality,
    ZoneControlState,
)

SegmentTrack = Literal[
    "player_lifecycle",
    "roster",
    "special_gauge",
    "low_ink",
    "map_overlay",
    "zone_control",
    "objective_progress",
    "tower_control",
    "rainmaker_possession",
    "clam_basket",
]
SequenceKind = Literal["death_recovery", "splat_cluster", "objective_exchange"]
DomainEndReason = Literal["clock_zero", "hud_loss"]
ClockSource = Literal["timer_detection"]


class ClockObservationRef(BaseModel):
    """Stored timer sample. M2 does not populate this; D5 has no max gap."""

    video_time: float = Field(ge=0)
    seconds_remaining: int = Field(ge=0)
    confidence: float = Field(ge=0, le=1)
    display: str | None = None
    source: ClockSource = "timer_detection"


class IntervalEdge(BaseModel):
    """Video-time bound. ``clock`` is a separate observation, not the edge time."""

    earliest: float = Field(ge=0)
    latest: float = Field(ge=0)
    clock: ClockObservationRef | None = None

    @model_validator(mode="after")
    def _ordered(self) -> IntervalEdge:
        if self.earliest > self.latest:
            raise ValueError("earliest is after latest")
        return self


class GameFlowProvenance(BaseModel):
    """References copied from stored objects. ``source_frames`` is supplementary."""

    event_keys: list[str] = Field(default_factory=list)
    scenario_id: str | None = None
    snapshot_times: list[float] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    source_frames: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _has_primary_reference(self) -> GameFlowProvenance:
        if not (
            self.event_keys
            or self.scenario_id
            or self.snapshot_times
            or self.evidence_ids
        ):
            raise ValueError(
                "provenance needs event_keys, scenario_id, snapshot_times, "
                "or evidence_ids"
            )
        return self


class MatchDomain(BaseModel):
    """Match-domain metadata. Not a phase and not a segment edge."""

    domain_start: float | None = None
    domain_end: float | None = None
    domain_end_reason: DomainEndReason | None = None
    battle_mode_id: str | None = None
    stage_id: str | None = None


class GameFlowSegment(BaseModel):
    """One track, one copied state, two edges. No segment id."""

    track: SegmentTrack
    state: str
    quality: ZoneControlQuality | None = None
    end_time_observed: bool | None = None
    start: IntervalEdge
    end: IntervalEdge
    provenance: GameFlowProvenance

    @model_validator(mode="after")
    def _ordered_edges(self) -> GameFlowSegment:
        if self.start.earliest > self.end.latest:
            raise ValueError("segment start is after segment end")
        return self


class FacetVector(BaseModel):
    """Mechanics facets at one video time. Missing stays null or unknown."""

    lifecycle: PlayerLifecycle = "unknown"
    numbers_state: NumbersState | None = None
    ally_alive_count: int | None = None
    opponent_alive_count: int | None = None
    zone_control: ZoneControlState = "unknown"
    zone_control_quality: ZoneControlQuality = "unknown"
    remaining_count_differential: int | None = None
    special_gauge: SpecialGaugeState = SpecialGaugeState.NOT_OBSERVED
    low_ink: bool | None = None
    progress: ProgressState = "unknown"


class GameFlowSequence(BaseModel):
    """A reference to an existing scenario. Not a new event."""

    kind: SequenceKind
    anchor_time: float = Field(ge=0)
    scenario_id: str | None = None
    event_keys: list[str] = Field(default_factory=list)
    end_reason: str | None = None
    provenance: GameFlowProvenance


class GameFlowSituation(BaseModel):
    """Facets at one anchor. Provenance is only the observations used."""

    anchor_time: float = Field(ge=0)
    facets: FacetVector
    provenance: GameFlowProvenance


class AvailabilityRow(BaseModel):
    """Whether this artifact includes usable observations of ``kind``."""

    kind: str
    coaching_allowed: bool | None = None
    coverage_note: str | None = None


class GameFlow(BaseModel):
    """One match-level artifact. ``phases`` stays empty until D4."""

    analysis_id: str
    match: MatchDomain
    availability: list[AvailabilityRow] = Field(default_factory=list)
    phases: list[Any] = Field(default_factory=list)
    segments: list[GameFlowSegment] = Field(default_factory=list)
    sequences: list[GameFlowSequence] = Field(default_factory=list)
    situations: list[GameFlowSituation] = Field(default_factory=list)

    @model_validator(mode="after")
    def _phases_stay_empty(self) -> GameFlow:
        if self.phases:
            raise ValueError("phases is empty until D4")
        return self
