"""Shared helpers for catalog tests."""

from __future__ import annotations

from pathlib import Path

from splatoon3_ai_coach.analysis.catalog.adapters import load_catalog_sources
from splatoon3_ai_coach.analysis.catalog.build import build_catalog_from_sources
from splatoon3_ai_coach.analysis.catalog.clocks import CatalogClock
from splatoon3_ai_coach.analysis.catalog.models import MatchCatalog
from splatoon3_ai_coach.analysis.timeline.models import (
    ContinuityInterval,
    IntervalObservations,
    MatchTimeline,
    RawEvidenceStats,
    SignificantEvent,
    TimelineClock,
)
from splatoon3_ai_coach.coach.match_timeline import make_game_clock_lookup
from splatoon3_ai_coach.vision.models import (
    GameEvent,
    GameEventReason,
    GameEventSource,
    GameEventType,
)

ROOT = Path(__file__).resolve().parents[1]

H_CASES = {
    "H12": ROOT / "evaluations/m7_timeline_comparison_20261218/from_frozen/match_D",
    "H13": ROOT / "evaluations/m7_timeline_comparison_20261218/from_frozen/match_E",
    "H14": ROOT / "evaluations/m7_timeline_comparison_20261218/from_frozen/match_G",
    "H15": ROOT / "evaluations/m7_timeline_comparison_20261218/from_frozen/match_I",
    "H16": ROOT
    / "evaluations/id_pool_vs_timeline_blind_20261219/match_ja_2/analysis",
    "H17": ROOT
    / "evaluations/id_pool_vs_timeline_blind_20261219/match_ja_2/timeline_v1",
    "H18": ROOT / "evaluations/sequence_prompt_ja_blind_20261219/match_1/timeline_v1",
}


def catalog_clock_lookup(analysis_dir: Path):
    """Wrap the existing GameClock lookup for catalog tests."""
    timeline_lookup = make_game_clock_lookup(analysis_dir)

    def lookup(video_time: float) -> CatalogClock | None:
        clock = timeline_lookup(video_time)
        if clock is None:
            return None
        return CatalogClock(
            seconds_remaining=clock.seconds_remaining,
            display=clock.display,
            observation_video_time=clock.observation_video_time,
            gap_seconds=clock.gap_seconds,
            source=clock.source,
        )

    return lookup


def build_h_catalog(case_id: str) -> MatchCatalog:
    """Load one stored H-case analysis and build its catalog."""
    analysis_dir = H_CASES[case_id]
    lookup = catalog_clock_lookup(analysis_dir)
    sources = load_catalog_sources(analysis_dir, clock_lookup=lookup)
    return build_catalog_from_sources(sources, clock_lookup=lookup)


def items_of(catalog: MatchCatalog, catalog_type: str):
    """Return catalog items of one type."""
    return [item for item in catalog.items if item.catalog_type == catalog_type]


def empty_stats() -> RawEvidenceStats:
    """Minimal timeline stats for synthetic fixtures."""
    return RawEvidenceStats(
        total_raw_detector_results=0,
        total_snapshots=0,
        total_game_events=0,
        unique_evidence_ids_in_timeline=0,
        unique_evidence_ids_in_authorized_payload=0,
    )


def timeline_clock(seconds: int, video_time: float, display: str) -> TimelineClock:
    """One observed timer sample."""
    return TimelineClock(
        seconds_remaining=seconds,
        display=display,
        observation_video_time=video_time,
        gap_seconds=0.0,
    )


def make_interval(
    interval_id: str,
    dimension: str,
    state: str,
    start: float,
    end: float,
    *,
    evidence_basis: str = "directly_observed",
    end_reason: str = "state_change",
    deaths: int | None = None,
    splats: int | None = None,
    coverage_status: str = "continuous",
    start_clock: TimelineClock | None = None,
    end_clock: TimelineClock | None = None,
    quality: str | None = "observed",
) -> ContinuityInterval:
    """Build one synthetic continuity interval."""
    return ContinuityInterval(
        id=interval_id,
        dimension=dimension,  # type: ignore[arg-type]
        state=state,
        start_video_time=start,
        end_video_time=end,
        duration=end - start,
        start_clock=start_clock,
        end_clock=end_clock,
        evidence_basis=evidence_basis,  # type: ignore[arg-type]
        quality=quality,
        end_reason=end_reason,  # type: ignore[arg-type]
        end_time_observed=end_reason != "match_end",
        start_boundary_certainty="exact",
        end_boundary_certainty="exact",
        sample_count=1,
        coverage={
            dimension: {
                "dimension": dimension,
                "status": coverage_status,
            },
            "splat_detection": {
                "dimension": "splat_detection",
                "status": coverage_status,
            },
        },
        observations=IntervalObservations(deaths=deaths, splats=splats),
    )


def make_event(
    event_id: str,
    event_type: str,
    video_time: float,
    *,
    category: str = "player",
    state_before: str | None = None,
    state_after: str | None = None,
    clock: TimelineClock | None = None,
) -> SignificantEvent:
    """Build one synthetic significant event."""
    return SignificantEvent(
        id=event_id,
        event_type=event_type,
        category=category,  # type: ignore[arg-type]
        video_time=video_time,
        game_clock=clock,
        state_before=state_before,
        state_after=state_after,
        evidence_basis="fused_deterministic",
    )


def make_timeline(
    *,
    analysis_id: str = "analysis",
    battle_mode_id: str | None = "splat_zones",
    events: list[SignificantEvent] | None = None,
    intervals: list[ContinuityInterval] | None = None,
    domain_start: float = 0.0,
    domain_end: float | None = 100.0,
) -> MatchTimeline:
    """Build one synthetic MatchTimeline."""
    return MatchTimeline(
        analysis_id=analysis_id,
        battle_mode_id=battle_mode_id,
        domain_start=domain_start,
        domain_end=domain_end,
        events=events or [],
        intervals=intervals or [],
        raw_evidence_stats=empty_stats(),
    )


def death_event(time: float) -> GameEvent:
    """One local DEATH GameEvent."""
    return GameEvent(
        start_time=time,
        event_type=GameEventType.DEATH,
        source=GameEventSource.LIFECYCLE,
        reason=GameEventReason.ALIVE_TO_DEAD,
        confidence=1.0,
    )


def match_end_event(time: float) -> GameEvent:
    """One MATCH_END GameEvent."""
    return GameEvent(
        start_time=time,
        event_type=GameEventType.MATCH_END,
        source=GameEventSource.STATE,
        reason=GameEventReason.CLOCK_ZERO,
        confidence=1.0,
    )
