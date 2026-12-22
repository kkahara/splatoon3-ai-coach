"""Concurrent, coverage-qualified Continuity Interval builder.

Contract: ``docs/architecture/SIGNIFICANT_EVENTS_CONTINUITY_CONTRACT.md`` §3.
Key invariants:
- Dimensions are independent and may overlap (never collapsed into one state).
- A ``held`` state NEVER extends a ``directly_observed`` interval.
- Gaps > ``internal_gap_max_s`` hard-split the interval; gaps between
  ``continuous_max_gap_s`` and ``internal_gap_max_s`` record explicit
  ``CoverageGap`` entries and downgrade coverage to ``partial``.
- Zero-count observations (e.g. ``deaths=0``) are emitted only when the
  governing detector continuously covers the interval.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass

from splatoon3_ai_coach.analysis.game_flow.models import GameFlowSegment
from splatoon3_ai_coach.analysis.scenario_evidence import (
    PlayerCountPoint,
    SpecialReading,
)
from splatoon3_ai_coach.analysis.scenarios import event_id as canonical_event_key
from splatoon3_ai_coach.analysis.timeline.coverage import (
    CoverageIndex,
    CoveragePolicy,
    compute_interval_observations,
    evaluate_dimension_coverage,
)
from splatoon3_ai_coach.analysis.timeline.models import (
    BoundaryCertainty,
    ContinuityInterval,
    CoverageGap,
    DimensionCoverage,
    EvidenceBasis,
    IntervalEndReason,
    TimelineDimension,
)
from splatoon3_ai_coach.analysis.timeline.registry import (
    SPLAT_ZONES_MODE,
    RawProvenanceBundle,
    parse_detector_name,
)
from splatoon3_ai_coach.vision.models import (
    GameEvent,
    GameEventType,
    GameStateSnapshot,
)

UNAUTHORIZED_DIMENSIONS: frozenset[TimelineDimension] = frozenset(
    {"tower_control", "rainmaker_possession", "clam_basket"}
)


@dataclass(frozen=True)
class ExtractedInterval:
    """One ``ContinuityInterval`` paired with its server-side provenance."""

    interval: ContinuityInterval
    provenance: RawProvenanceBundle


@dataclass(frozen=True)
class _Sample:
    """One normalized point along a single state dimension."""

    time: float
    state: str
    quality: str | None
    basis: EvidenceBasis
    evidence_ids: tuple[str, ...]
    source_frames: tuple[str, ...]
    detector_names: tuple[str, ...]
    is_unknown: bool = False


@dataclass(frozen=True)
class _Run:
    """One contiguous accepted run of samples before interval materialization."""

    samples: tuple[_Sample, ...]
    gaps: tuple[CoverageGap, ...]
    start_certainty: BoundaryCertainty
    end_certainty: BoundaryCertainty
    end_reason: IntervalEndReason
    end_time_observed: bool


def make_stable_interval_id(
    analysis_id: str,
    dimension: str,
    state: str,
    start: float,
    end: float,
    basis: str,
) -> str:
    """Return a deterministic stable ID for one continuity interval."""
    key = f"{analysis_id}|{dimension}|{state}|{start:.3f}|{end:.3f}|{basis}"
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
    return f"int_{digest}"


def build_all_intervals(
    *,
    analysis_id: str,
    battle_mode_id: str | None,
    snapshots: Sequence[GameStateSnapshot],
    events: Sequence[GameEvent],
    roster_points: Sequence[PlayerCountPoint],
    special_readings: Sequence[SpecialReading],
    game_flow_segments: Sequence[GameFlowSegment],
    coverage_index: CoverageIndex,
    policy: CoveragePolicy,
    match_end: float | None,
    detector_by_evidence_id: dict[str, str],
) -> tuple[list[ExtractedInterval], set[str]]:
    """Build concurrent continuity intervals across all dimensions.

    Returns ``(extracted_intervals, unauthorized_dimensions_with_data)``.
    """
    is_zones = battle_mode_id == SPLAT_ZONES_MODE
    ordered_snaps = sorted(snapshots, key=lambda s: float(s.timestamp))
    snap_by_time = {float(s.timestamp): s for s in ordered_snaps}
    results: list[ExtractedInterval] = []
    unauthorized_seen: set[str] = set()

    common = {
        "analysis_id": analysis_id,
        "events": events,
        "game_flow_segments": game_flow_segments,
        "coverage_index": coverage_index,
        "policy": policy,
        "is_splat_zones": is_zones,
        "match_end": match_end,
    }

    # 1. Zone control (authorized only in Splat Zones; split observed vs held).
    if is_zones:
        zone_samples = _zone_samples(ordered_snaps, detector_by_evidence_id)
        results.extend(
            _materialize_dimension(
                "zone_control", zone_samples, authorized=True, **common
            )
        )

    # 2. Roster (reliable fused alive counts; gaps interrupt).
    roster_samples = _roster_samples(ordered_snaps, roster_points, snap_by_time)
    results.extend(
        _materialize_dimension("roster", roster_samples, authorized=True, **common)
    )

    # 3. Player lifecycle (fused state; unknown interrupts).
    lifecycle_samples = _lifecycle_samples(ordered_snaps, detector_by_evidence_id)
    results.extend(
        _materialize_dimension(
            "player_lifecycle", lifecycle_samples, authorized=True, **common
        )
    )

    # 4. Special gauge (visible readings only: ready / not_ready).
    special_samples = _special_samples(special_readings)
    results.extend(
        _materialize_dimension(
            "special_gauge", special_samples, authorized=True, **common
        )
    )

    # 5. Authoritative span events: low_ink and map_overlay.
    results.extend(
        _event_span_intervals(
            "low_ink",
            GameEventType.LOW_INK,
            "low_ink",
            **common,
            detector_by_evidence_id=detector_by_evidence_id,
        )
    )
    results.extend(
        _event_span_intervals(
            "map_overlay",
            GameEventType.MAP_OVERLAY,
            "open",
            **common,
            detector_by_evidence_id=detector_by_evidence_id,
        )
    )

    # 6. Unauthorized objective tracks (retained server-side only).
    for dim, attr, det in (
        ("tower_control", "tower_control_state", "tower_control"),
        ("rainmaker_possession", "rainmaker_possession_state", "rainmaker_possession"),
        ("clam_basket", "basket_state", "clam_basket"),
    ):
        samples = _simple_snapshot_samples(ordered_snaps, attr, det)
        built = _materialize_dimension(dim, samples, authorized=False, **common)
        if built:
            unauthorized_seen.add(dim)
            results.extend(built)

    results.sort(
        key=lambda item: (
            item.interval.start_video_time,
            item.interval.end_video_time,
            item.interval.dimension,
            item.interval.state,
            item.interval.id,
        )
    )
    return results, unauthorized_seen


def _zone_samples(
    snapshots: Sequence[GameStateSnapshot],
    detector_by_evidence_id: dict[str, str],
) -> list[_Sample]:
    out: list[_Sample] = []
    for snap in snapshots:
        t = float(snap.timestamp)
        state = snap.zone_control_state
        quality = snap.zone_control_quality
        if state == "unknown" or quality == "unknown":
            out.append(_unknown_sample(t))
            continue
        is_held = quality == "held"
        basis: EvidenceBasis = "held" if is_held else "directly_observed"
        eids = _filter_detector_ids(
            snap.evidence_ids, {"zone_control"}, detector_by_evidence_id
        )
        frames = _frame_tuple(snap)
        out.append(
            _Sample(
                time=t,
                state=state,
                quality=quality,
                basis=basis,
                evidence_ids=eids,
                source_frames=frames,
                detector_names=("zone_control",),
            )
        )
    return out


def _roster_samples(
    snapshots: Sequence[GameStateSnapshot],
    roster_points: Sequence[PlayerCountPoint],
    snap_by_time: dict[float, GameStateSnapshot],
) -> list[_Sample]:
    by_time: dict[float, PlayerCountPoint] = {}
    for pt in roster_points:
        by_time[float(pt.video_time)] = pt
    all_times = sorted(set(by_time) | {float(s.timestamp) for s in snapshots})
    out: list[_Sample] = []
    for t in all_times:
        pt = by_time.get(t)
        if pt is None or not pt.reliable:
            out.append(_unknown_sample(t))
            continue
        snap = snap_by_time.get(t)
        eids = (
            tuple(
                eid
                for eid in snap.evidence_ids
                if parse_detector_name(eid) == "player_count"
            )
            if snap is not None
            else ()
        )
        frames = _frame_tuple(snap) if snap is not None else ()
        out.append(
            _Sample(
                time=t,
                state=f"{pt.ally_alive_count}v{pt.opponent_alive_count}",
                quality="observed",
                basis="fused_deterministic",
                evidence_ids=eids,
                source_frames=frames,
                detector_names=("player_count",),
            )
        )
    return out


def _lifecycle_samples(
    snapshots: Sequence[GameStateSnapshot],
    detector_by_evidence_id: dict[str, str],
) -> list[_Sample]:
    dets = {"death", "respawn", "active_gameplay"}
    out: list[_Sample] = []
    for snap in snapshots:
        t = float(snap.timestamp)
        if snap.player_lifecycle == "unknown":
            out.append(_unknown_sample(t))
            continue
        eids = _filter_detector_ids(snap.evidence_ids, dets, detector_by_evidence_id)
        out.append(
            _Sample(
                time=t,
                state=snap.player_lifecycle,
                quality=snap.quality,
                basis="fused_deterministic",
                evidence_ids=eids,
                source_frames=_frame_tuple(snap),
                detector_names=("active_gameplay", "death", "respawn"),
            )
        )
    return out


def _special_samples(readings: Sequence[SpecialReading]) -> list[_Sample]:
    ordered = sorted(
        readings, key=lambda r: (float(r.video_time), r.observation_id or "")
    )
    out: list[_Sample] = []
    for r in ordered:
        t = float(r.video_time)
        if not r.visible:
            out.append(_unknown_sample(t))
            continue
        is_ready = (
            r.fill_fraction >= 1.0 if r.fill_fraction is not None else bool(r.ready)
        )
        state = "ready" if is_ready else "not_ready"
        eids = (r.observation_id,) if r.observation_id else ()
        out.append(
            _Sample(
                time=t,
                state=state,
                quality="observed",
                basis="directly_observed",
                evidence_ids=eids,
                source_frames=(),
                detector_names=("special_gauge",),
            )
        )
    return out


def _simple_snapshot_samples(
    snapshots: Sequence[GameStateSnapshot],
    attr: str,
    detector: str,
) -> list[_Sample]:
    out: list[_Sample] = []
    for snap in snapshots:
        t = float(snap.timestamp)
        state = str(getattr(snap, attr, "unknown"))
        if state == "unknown":
            out.append(_unknown_sample(t))
            continue
        out.append(
            _Sample(
                time=t,
                state=state,
                quality=None,
                basis="fused_deterministic",
                evidence_ids=tuple(snap.evidence_ids),
                source_frames=_frame_tuple(snap),
                detector_names=(detector,),
            )
        )
    return out


def _unknown_sample(t: float) -> _Sample:
    return _Sample(
        time=t,
        state="unknown",
        quality="unknown",
        basis="unavailable",
        evidence_ids=(),
        source_frames=(),
        detector_names=(),
        is_unknown=True,
    )


def _segment_runs(
    samples: Sequence[_Sample],
    continuous_max_gap_s: float,
    internal_gap_max_s: float,
    allow_internal_gaps: bool,
    match_end: float | None,
) -> list[_Run]:
    """Split sorted samples into gap-aware, basis-consistent runs."""
    runs: list[_Run] = []
    cur: list[_Sample] = []
    gaps: list[CoverageGap] = []
    start_cert: BoundaryCertainty = "uncertain"
    saw_unknown_before = False
    unknown_gap_start: float | None = None

    def flush(
        end_reason: IntervalEndReason,
        end_cert: BoundaryCertainty,
        end_observed: bool,
    ) -> None:
        nonlocal cur, gaps
        if not cur:
            return
        runs.append(
            _Run(
                samples=tuple(cur),
                gaps=tuple(gaps),
                start_certainty=start_cert,
                end_certainty=end_cert,
                end_reason=end_reason,
                end_time_observed=end_observed,
            )
        )
        cur = []
        gaps = []

    for sample in samples:
        if sample.is_unknown:
            if cur and unknown_gap_start is None:
                unknown_gap_start = cur[-1].time
            saw_unknown_before = True
            # Explicit unknown reading terminates the run if not bridgeable;
            # per §3.4 unknown interrupts an interval cleanly rather than
            # silently assuming the old state held through the unknown sample.
            if cur:
                flush("unknown_state", "uncertain", False)
            continue

        if not cur:
            start_cert = "uncertain" if (saw_unknown_before or not runs) else start_cert
            saw_unknown_before = False
            unknown_gap_start = None
            cur = [sample]
            gaps = []
            continue

        prev = cur[-1]
        dt = round(sample.time - prev.time, 6)
        if sample.state != prev.state:
            cert = _transition_certainty(dt, continuous_max_gap_s, internal_gap_max_s)
            flush("state_change", cert, cert == "exact")
            start_cert = cert
            cur = [sample]
            gaps = []
            continue

        if sample.basis != prev.basis or sample.quality != prev.quality:
            cert = _transition_certainty(dt, continuous_max_gap_s, internal_gap_max_s)
            flush("quality_change", cert, cert == "exact")
            start_cert = cert
            cur = [sample]
            gaps = []
            continue

        max_bridge = internal_gap_max_s if allow_internal_gaps else continuous_max_gap_s
        if dt > max_bridge:
            flush("coverage_gap", "uncertain", False)
            start_cert = "uncertain"
            cur = [sample]
            gaps = []
            continue

        if dt > continuous_max_gap_s:
            gaps.append(
                CoverageGap(
                    start_video_time=prev.time,
                    end_video_time=sample.time,
                    duration=dt,
                    reason="observation_gap",
                )
            )
        cur.append(sample)

    if cur:
        if (
            match_end is not None
            and 0.0 <= round(match_end - cur[-1].time, 6) <= continuous_max_gap_s
        ):
            flush("match_end", "uncertain", False)
        else:
            flush("end_of_stream", "uncertain", False)
    return runs


def _transition_certainty(
    dt: float, continuous_max_gap_s: float, internal_gap_max_s: float
) -> BoundaryCertainty:
    if dt <= continuous_max_gap_s:
        return "exact"
    if dt <= internal_gap_max_s:
        return "bounded"
    return "uncertain"


def _materialize_dimension(
    dimension: TimelineDimension,
    samples: Sequence[_Sample],
    *,
    authorized: bool,
    analysis_id: str,
    events: Sequence[GameEvent],
    game_flow_segments: Sequence[GameFlowSegment],
    coverage_index: CoverageIndex,
    policy: CoveragePolicy,
    is_splat_zones: bool,
    match_end: float | None,
) -> list[ExtractedInterval]:
    dim_policy = policy.for_dimension(dimension)
    runs = _segment_runs(
        samples,
        dim_policy.continuous_max_gap_s,
        dim_policy.internal_gap_max_s,
        dim_policy.allow_internal_gaps,
        match_end,
    )
    out: list[ExtractedInterval] = []
    for run in runs:
        first, last = run.samples[0], run.samples[-1]
        start_t = first.time
        end_t = (
            max(start_t, float(match_end))
            if run.end_reason == "match_end" and match_end is not None
            else last.time
        )
        duration = round(max(0.0, end_t - start_t), 3)
        is_held = first.basis == "held"
        primary_cov = evaluate_dimension_coverage(
            dimension, start_t, end_t, coverage_index, policy, is_held=is_held
        )
        if not is_held and run.gaps and primary_cov.status == "continuous":
            primary_cov = primary_cov.model_copy(
                update={
                    "status": "partial",
                    "gap_count": max(primary_cov.gap_count, len(run.gaps)),
                    "note": "Interval contains internal observation gap(s).",
                }
            )
        obs, companion = compute_interval_observations(
            start_t, end_t, events, coverage_index, policy, is_splat_zones=is_splat_zones
        )
        coverage: dict[str, DimensionCoverage] = {**companion, dimension: primary_cov}
        # Never report ownership_changes=0 on a held or partial zone_control interval.
        if dimension == "zone_control" and primary_cov.status != "continuous":
            if obs.ownership_changes == 0:
                obs = obs.model_copy(update={"ownership_changes": None})
        note = _interval_note(dimension, is_held, run.gaps, primary_cov)
        interval_id = make_stable_interval_id(
            analysis_id, dimension, first.state, start_t, end_t, first.basis
        )
        interval = ContinuityInterval(
            id=interval_id,
            dimension=dimension,
            state=first.state,
            start_video_time=start_t,
            end_video_time=end_t,
            duration=duration,
            evidence_basis=first.basis,
            quality=first.quality,
            end_reason=run.end_reason,
            end_time_observed=run.end_time_observed,
            start_boundary_certainty=run.start_certainty,
            end_boundary_certainty=run.end_certainty,
            sample_count=len(run.samples),
            coverage_gaps=list(run.gaps),
            coverage=coverage,
            observations=obs,
            authorized=authorized,
            note=note,
        )
        bundle = RawProvenanceBundle(
            evidence_ids={eid for s in run.samples for eid in s.evidence_ids},
            snapshot_times={s.time for s in run.samples},
            source_frames={f for s in run.samples for f in s.source_frames},
            detector_names={d for s in run.samples for d in s.detector_names},
            game_flow_segment_refs=_matching_segment_refs(
                dimension, first.state, start_t, end_t, game_flow_segments
            ),
            observed_times={s.time for s in run.samples},
        )
        out.append(ExtractedInterval(interval=interval, provenance=bundle))
    return out


def _event_span_intervals(
    dimension: TimelineDimension,
    event_type: GameEventType,
    state: str,
    *,
    analysis_id: str,
    events: Sequence[GameEvent],
    game_flow_segments: Sequence[GameFlowSegment],
    coverage_index: CoverageIndex,
    policy: CoveragePolicy,
    is_splat_zones: bool,
    match_end: float | None,
    detector_by_evidence_id: dict[str, str],
) -> list[ExtractedInterval]:
    out: list[ExtractedInterval] = []
    for ev in events:
        if ev.event_type is not event_type:
            continue
        start_t = float(ev.start_time)
        if ev.end_time is not None:
            raw_end = float(ev.end_time)
            if match_end is not None and raw_end >= match_end:
                end_t = float(match_end)
                end_reason: IntervalEndReason = "match_end"
                end_obs = False
                end_cert: BoundaryCertainty = "uncertain"
            else:
                end_t = max(start_t, raw_end)
                end_reason = "event_closed"
                end_obs = True
                end_cert = "exact"
        else:
            end_t = start_t
            end_reason = "end_of_stream"
            end_obs = False
            end_cert = "uncertain"
        duration = round(max(0.0, end_t - start_t), 3)
        primary_cov = evaluate_dimension_coverage(
            dimension, start_t, end_t, coverage_index, policy
        )
        obs, companion = compute_interval_observations(
            start_t, end_t, events, coverage_index, policy, is_splat_zones=is_splat_zones
        )
        coverage = {**companion, dimension: primary_cov}
        interval_id = make_stable_interval_id(
            analysis_id, dimension, state, start_t, end_t, "directly_observed"
        )
        ev_key = canonical_event_key(ev)
        dets = {
            det
            for eid in ev.evidence_ids
            if (det := detector_by_evidence_id.get(eid) or parse_detector_name(eid))
        } or {dimension}
        interval = ContinuityInterval(
            id=interval_id,
            dimension=dimension,
            state=state,
            start_video_time=start_t,
            end_video_time=end_t,
            duration=duration,
            evidence_basis="directly_observed",
            quality="observed",
            end_reason=end_reason,
            end_time_observed=end_obs,
            start_boundary_certainty="exact",
            end_boundary_certainty=end_cert,
            sample_count=1 if end_t == start_t else 2,
            coverage=coverage,
            observations=obs,
            authorized=True,
        )
        bundle = RawProvenanceBundle(
            evidence_ids=set(ev.evidence_ids),
            event_keys={ev_key},
            snapshot_times={start_t, end_t} if end_obs else {start_t},
            source_frames={sf.frame_id for sf in ev.source_frames if sf.frame_id},
            detector_names=dets,
            game_flow_segment_refs=_matching_segment_refs(
                dimension, state, start_t, end_t, game_flow_segments
            ),
            observed_times={start_t, end_t} if end_obs else {start_t},
        )
        out.append(ExtractedInterval(interval=interval, provenance=bundle))
    return out


def _matching_segment_refs(
    dimension: str,
    state: str,
    start_t: float,
    end_t: float,
    segments: Sequence[GameFlowSegment],
) -> set[str]:
    refs: set[str] = set()
    for seg in segments:
        if seg.track != dimension:
            continue
        if seg.state != state:
            continue
        if seg.end.latest < start_t - 1e-6 or seg.start.earliest > end_t + 1e-6:
            continue
        refs.add(
            f"{seg.track}:{seg.state}:{seg.start.earliest:.3f}..{seg.end.latest:.3f}"
        )
    return refs


def _filter_detector_ids(
    evidence_ids: Sequence[str],
    detectors: set[str],
    detector_by_evidence_id: dict[str, str],
) -> tuple[str, ...]:
    matched = [
        eid
        for eid in evidence_ids
        if (detector_by_evidence_id.get(eid) or parse_detector_name(eid)) in detectors
    ]
    return tuple(sorted(set(matched)))


def _frame_tuple(snap: GameStateSnapshot) -> tuple[str, ...]:
    if snap.source_frame is not None and snap.source_frame.frame_id:
        return (snap.source_frame.frame_id,)
    return ()


def _interval_note(
    dimension: str,
    is_held: bool,
    gaps: Sequence[CoverageGap],
    primary_cov: DimensionCoverage,
) -> str | None:
    if is_held:
        return "Held by fusion without fresh direct observation; not directly observed."
    if gaps:
        total = round(sum(g.duration for g in gaps), 2)
        return f"Contains {len(gaps)} internal observation gap(s) totaling {total}s."
    if primary_cov.status == "not_run":
        return f"Detector for {dimension} was not enabled in this analysis."
    return None
