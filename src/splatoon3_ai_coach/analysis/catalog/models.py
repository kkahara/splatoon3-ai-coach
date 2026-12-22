"""Pydantic models for the deterministic match catalog.

Contract: ``analysis/catalog/CATALOG_CONTRACT.md``.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

CATALOG_SCHEMA_VERSION = "catalog-v0"

CatalogKind = Literal["interval", "transition", "event_pattern"]
AvailabilityClass = Literal["A"]
BoundaryBasis = Literal[
    "observed_event",
    "fused_state",
    "state_transition",
    "coverage_gap",
    "match_end_clip",
    "observation_end",
    "unknown",
]
BoundaryCertainty = Literal["exact", "bounded", "uncertain"]
EvidenceBasis = Literal[
    "directly_observed",
    "fused_deterministic",
    "held",
    "mixed",
    "unavailable",
]
ClockSource = Literal["timer_detection"]


class CatalogClock(BaseModel):
    """Optional HUD annotation from an observed timer sample only."""

    model_config = ConfigDict(extra="forbid")

    seconds_remaining: int = Field(ge=0)
    display: str | None = None
    observation_video_time: float = Field(ge=0)
    gap_seconds: float = Field(ge=0)
    source: ClockSource = "timer_detection"


class CatalogProvenance(BaseModel):
    """Canonical source refs. Payload aliases are not catalog identity."""

    model_config = ConfigDict(extra="forbid")

    event_keys: list[str] = Field(default_factory=list)
    scenario_id: str | None = None
    timeline_interval_id: str | None = None
    timeline_event_id: str | None = None
    game_flow_segment_ref: str | None = None
    member_event_keys: list[str] = Field(default_factory=list)
    member_timeline_ids: list[str] = Field(default_factory=list)


class CatalogItem(BaseModel):
    """One catalog occurrence: interval, transition, or event pattern."""

    model_config = ConfigDict(extra="forbid")

    catalog_id: str
    catalog_type: str
    kind: CatalogKind
    availability_class: AvailabilityClass = "A"
    video_time: float | None = Field(default=None, ge=0)
    start_video_time: float | None = Field(default=None, ge=0)
    end_video_time: float | None = Field(default=None, ge=0)
    duration: float | None = Field(default=None, ge=0)
    clock: CatalogClock | None = None
    start_clock: CatalogClock | None = None
    end_clock: CatalogClock | None = None
    start_boundary_basis: BoundaryBasis | None = None
    end_boundary_basis: BoundaryBasis | None = None
    start_boundary_certainty: BoundaryCertainty | None = None
    end_boundary_certainty: BoundaryCertainty | None = None
    start_event_key: str | None = None
    end_event_key: str | None = None
    end_time_observed: bool | None = None
    state: str | None = None
    state_before: str | None = None
    state_after: str | None = None
    evidence_basis: EvidenceBasis
    coverage_status: str | None = None
    quality: str | None = None
    counts: dict[str, int | None] = Field(default_factory=dict)
    values: dict[str, Any] = Field(default_factory=dict)
    provenance: CatalogProvenance = Field(default_factory=CatalogProvenance)

    @model_validator(mode="after")
    def _kind_fields(self) -> CatalogItem:
        if self.kind == "interval":
            if self.start_video_time is None or self.end_video_time is None:
                raise ValueError("interval requires start and end video times")
            if self.start_video_time > self.end_video_time:
                raise ValueError("interval start is after end")
            expected = self.end_video_time - self.start_video_time
            if self.duration is None or abs(self.duration - expected) > 1e-9:
                raise ValueError("interval duration must equal end - start")
        if self.kind == "transition" and self.video_time is None:
            raise ValueError("transition requires video_time")
        return self


class MatchCatalog(BaseModel):
    """One deterministic catalog artifact for a stored analysis."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["catalog-v0"] = CATALOG_SCHEMA_VERSION
    analysis_id: str
    battle_mode_id: str | None = None
    stage_id: str | None = None
    domain_end: float | None = None
    items: list[CatalogItem] = Field(default_factory=list)
