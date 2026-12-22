"""Observation coverage policy and absence-claim gating for timeline intervals.

Enforces the contract rule: *no detected event does not automatically mean no
event occurred.* Zero-count observations (e.g. ``deaths=0``) are permitted only
when the governing detector is enabled and continuously covers the window.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from statistics import median

from splatoon3_ai_coach.analysis.timeline.models import (
    CoverageGap,
    CoverageStatus,
    DimensionCoverage,
    IntervalObservations,
)
from splatoon3_ai_coach.vision.models import GameEvent, GameEventType

# Maps a timeline dimension to the primary detector(s) required for coverage.
DIMENSION_DETECTORS: dict[str, tuple[str, ...]] = {
    "zone_control": ("zone_control",),
    "roster": ("player_count",),
    "player_lifecycle": ("death", "respawn", "active_gameplay"),
    "death_detection": ("death",),
    "splat_detection": ("splat",),
    "special_gauge": ("special_gauge",),
    "special_activation": (),  # No detector exists in the repository.
    "low_ink": ("low_ink",),
    "map_overlay": ("map_overlay",),
    "tower_control": ("tower_control",),
    "rainmaker_possession": ("rainmaker_possession",),
    "clam_basket": ("clam_basket",),
}


@dataclass(frozen=True)
class DimensionGapPolicy:
    """Maximum permissible observation gaps for one state dimension."""

    continuous_max_gap_s: float
    internal_gap_max_s: float
    allow_internal_gaps: bool = True


DEFAULT_GAP_POLICIES: dict[str, DimensionGapPolicy] = {
    "zone_control": DimensionGapPolicy(1.5, 4.0, allow_internal_gaps=True),
    "roster": DimensionGapPolicy(2.0, 5.0, allow_internal_gaps=True),
    "player_lifecycle": DimensionGapPolicy(1.5, 4.0, allow_internal_gaps=True),
    "special_gauge": DimensionGapPolicy(2.0, 5.0, allow_internal_gaps=True),
    "low_ink": DimensionGapPolicy(1.5, 3.0, allow_internal_gaps=False),
    "map_overlay": DimensionGapPolicy(1.5, 3.0, allow_internal_gaps=False),
    "tower_control": DimensionGapPolicy(1.5, 4.0, allow_internal_gaps=True),
    "rainmaker_possession": DimensionGapPolicy(1.5, 4.0, allow_internal_gaps=True),
    "clam_basket": DimensionGapPolicy(1.5, 4.0, allow_internal_gaps=True),
}


@dataclass(frozen=True)
class CoveragePolicy:
    """Collection of per-dimension gap policies."""

    dimensions: dict[str, DimensionGapPolicy] = field(
        default_factory=lambda: dict(DEFAULT_GAP_POLICIES)
    )
    fallback: DimensionGapPolicy = field(
        default_factory=lambda: DimensionGapPolicy(1.5, 4.0, allow_internal_gaps=True)
    )

    def for_dimension(self, dimension: str) -> DimensionGapPolicy:
        """Return the gap policy for ``dimension``."""
        return self.dimensions.get(dimension, self.fallback)


@dataclass(frozen=True)
class CoverageIndex:
    """Pre-indexed detector metadata and timestamps for fast window queries."""

    enabled_detectors: frozenset[str]
    snapshot_times: tuple[float, ...]
    cadence_seconds: float | None
    zone_observed_times: tuple[float, ...]
    roster_times: tuple[float, ...]
    special_visible_times: tuple[float, ...]
    detector_times: dict[str, tuple[float, ...]]


def estimate_cadence(snapshot_times: Sequence[float]) -> float | None:
    """Estimate nominal sampling cadence from positive snapshot deltas."""
    if len(snapshot_times) < 2:
        return None
    ordered = sorted(snapshot_times)
    deltas = [
        round(b - a, 6) for a, b in zip(ordered, ordered[1:], strict=False) if b > a
    ]
    return float(median(deltas)) if deltas else None


def find_gaps(
    times: Sequence[float],
    continuous_max_gap_s: float,
    *,
    reason: str = "observation_gap",
) -> tuple[list[CoverageGap], float | None]:
    """Return gaps exceeding ``continuous_max_gap_s`` and max observed gap."""
    if len(times) < 2:
        return [], None
    ordered = sorted(times)
    gaps: list[CoverageGap] = []
    max_gap = 0.0
    for start, end in zip(ordered, ordered[1:], strict=False):
        delta = round(end - start, 6)
        if delta > max_gap:
            max_gap = delta
        if delta > continuous_max_gap_s:
            gaps.append(
                CoverageGap(
                    start_video_time=start,
                    end_video_time=end,
                    duration=delta,
                    reason=reason,
                )
            )
    return gaps, max_gap


def is_detector_enabled(dimension: str, enabled_detectors: frozenset[str]) -> bool:
    """True when at least one required detector for ``dimension`` ran.

    If ``enabled_detectors`` is empty, we treat availability as not declared
    (only ``special_activation`` is explicitly unobservable).
    """
    required = DIMENSION_DETECTORS.get(dimension, ())
    if not required:
        return False
    if not enabled_detectors:
        return False
    return any(det in enabled_detectors for det in required)


def evaluate_dimension_coverage(
    dimension: str,
    start: float,
    end: float,
    index: CoverageIndex,
    policy: CoveragePolicy,
    *,
    is_held: bool = False,
) -> DimensionCoverage:
    """Evaluate coverage of ``dimension`` over closed window ``[start, end]``."""
    required = DIMENSION_DETECTORS.get(dimension, ())
    if not required:
        return DimensionCoverage(
            dimension=dimension,
            status="unavailable",
            detector_enabled=False,
            note="No detector exists for this dimension.",
        )
    if not index.enabled_detectors or not any(
        det in index.enabled_detectors for det in required
    ):
        return DimensionCoverage(
            dimension=dimension,
            status="not_run",
            detector_enabled=False,
            note=f"Required detector(s) not enabled: {', '.join(required)}.",
        )
    if is_held:
        return DimensionCoverage(
            dimension=dimension,
            status="held",
            detector_enabled=True,
            note="State carried forward by fusion without fresh observation.",
        )
    samples = _window_samples(dimension, start, end, index)
    expected = _expected_samples(start, end, index.cadence_seconds)
    dim_policy = policy.for_dimension(dimension)
    if not samples:
        return DimensionCoverage(
            dimension=dimension,
            status="unavailable",
            detector_enabled=True,
            observed_samples=0,
            expected_cadence_samples=expected,
            note="No usable observations inside interval.",
        )
    gaps, max_gap = find_gaps(samples, dim_policy.continuous_max_gap_s)
    # Also check leading/trailing uncovered margins inside [start, end].
    if samples[0] - start > dim_policy.continuous_max_gap_s:
        lead = round(samples[0] - start, 6)
        max_gap = max(max_gap or 0.0, lead)
        gaps.insert(
            0,
            CoverageGap(
                start_video_time=start,
                end_video_time=samples[0],
                duration=lead,
                reason="leading_gap",
            ),
        )
    if end - samples[-1] > dim_policy.continuous_max_gap_s:
        trail = round(end - samples[-1], 6)
        max_gap = max(max_gap or 0.0, trail)
        gaps.append(
            CoverageGap(
                start_video_time=samples[-1],
                end_video_time=end,
                duration=trail,
                reason="trailing_gap",
            )
        )
    status: CoverageStatus
    if gaps:
        status = "partial"
    elif start == end and len(samples) == 1:
        status = "observed"
    else:
        status = "continuous"
    return DimensionCoverage(
        dimension=dimension,
        status=status,
        detector_enabled=True,
        observed_samples=len(samples),
        expected_cadence_samples=expected,
        max_gap_seconds=max_gap,
        gap_count=len(gaps),
    )


def compute_interval_observations(
    start: float,
    end: float,
    events: Sequence[GameEvent],
    index: CoverageIndex,
    policy: CoveragePolicy,
    *,
    is_splat_zones: bool,
) -> tuple[IntervalObservations, dict[str, DimensionCoverage]]:
    """Compute gated event counts and companion coverage for an interval."""
    death_cov = evaluate_dimension_coverage("death_detection", start, end, index, policy)
    splat_cov = evaluate_dimension_coverage("splat_detection", start, end, index, policy)
    special_act_cov = evaluate_dimension_coverage(
        "special_activation", start, end, index, policy
    )
    companion: dict[str, DimensionCoverage] = {
        "death_detection": death_cov,
        "splat_detection": splat_cov,
        "special_activation": special_act_cov,
    }
    in_window = [
        ev for ev in events if start - 1e-6 <= float(ev.start_time) <= end + 1e-6
    ]
    deaths = _gated_count(
        death_cov,
        sum(1 for ev in in_window if ev.event_type is GameEventType.DEATH),
    )
    splats = _gated_count(
        splat_cov,
        sum(1 for ev in in_window if ev.event_type is GameEventType.SPLAT),
    )
    ownership_changes: int | None = None
    if is_splat_zones:
        zone_cov = evaluate_dimension_coverage("zone_control", start, end, index, policy)
        companion["zone_control"] = zone_cov
        zone_types = {
            GameEventType.ZONE_CONTROL_CHANGED,
            GameEventType.ALLY_GAIN_CONTROL,
            GameEventType.ALLY_LOSE_CONTROL,
            GameEventType.OPPONENT_GAIN_CONTROL,
            GameEventType.OPPONENT_LOSE_CONTROL,
        }
        zone_times = {
            (round(float(ev.start_time), 3), ev.from_zone_control, ev.to_zone_control)
            for ev in in_window
            if ev.event_type in zone_types
        }
        ownership_changes = _gated_count(zone_cov, len(zone_times))

    low_ink_cov = evaluate_dimension_coverage("low_ink", start, end, index, policy)
    low_ink_events = _gated_count(
        low_ink_cov,
        sum(1 for ev in in_window if ev.event_type is GameEventType.LOW_INK),
    )
    map_cov = evaluate_dimension_coverage("map_overlay", start, end, index, policy)
    map_overlays = _gated_count(
        map_cov,
        sum(1 for ev in in_window if ev.event_type is GameEventType.MAP_OVERLAY),
    )
    return (
        IntervalObservations(
            deaths=deaths,
            splats=splats,
            ownership_changes=ownership_changes,
            low_ink_events=low_ink_events,
            map_overlays=map_overlays,
            special_activations=None,
        ),
        companion,
    )


def _gated_count(coverage: DimensionCoverage, count: int) -> int | None:
    """Return ``count`` when >0, or ``0`` only under continuous coverage."""
    if count > 0:
        return count
    return 0 if coverage.status == "continuous" else None


def _window_samples(
    dimension: str, start: float, end: float, index: CoverageIndex
) -> list[float]:
    if dimension == "zone_control":
        pool = index.zone_observed_times
    elif dimension == "roster":
        pool = index.roster_times
    elif dimension == "special_gauge":
        pool = index.special_visible_times
    else:
        # Sparse event detectors (death, splat, low_ink, map_overlay, respawn)
        # drop None readings in vision_manifest; once enabled in
        # detector_versions, cadence coverage comes from evaluated snapshots
        # (unless explicit per-detector times were provided).
        pool = index.snapshot_times
    return [t for t in pool if start - 1e-6 <= t <= end + 1e-6]


def _expected_samples(
    start: float, end: float, cadence_seconds: float | None
) -> int | None:
    if cadence_seconds is None or cadence_seconds <= 0:
        return None
    if end <= start:
        return 1
    return int(round((end - start) / cadence_seconds)) + 1
