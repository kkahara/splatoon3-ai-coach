"""Canonical chronological MatchTimeline builder and evidence linker.

Pure deterministic compilation over stored artifacts. Never decodes video,
never calls an LLM, and never imports ``coach/``.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from splatoon3_ai_coach.analysis.game_flow.models import GameFlow, GameFlowSegment
from splatoon3_ai_coach.analysis.match_bounds import before_match_end, match_end_time
from splatoon3_ai_coach.analysis.pipeline import extract_special_readings
from splatoon3_ai_coach.analysis.scenario_evidence import (
    PlayerCountPoint,
    SpecialReading,
)
from splatoon3_ai_coach.analysis.scenarios import event_id as canonical_event_key
from splatoon3_ai_coach.analysis.timeline.coverage import (
    CoverageIndex,
    CoveragePolicy,
    estimate_cadence,
)
from splatoon3_ai_coach.analysis.timeline.intervals import (
    ExtractedInterval,
    build_all_intervals,
)
from splatoon3_ai_coach.analysis.timeline.models import (
    EvidenceLink,
    MatchTimeline,
    RawEvidenceStats,
    TimelineClock,
    TimelineLimitation,
)
from splatoon3_ai_coach.analysis.timeline.registry import (
    EventExtractionInput,
    EventRegistry,
    ExtractedEvent,
    RawProvenanceBundle,
    build_default_registry,
    parse_detector_name,
)
from splatoon3_ai_coach.media.vision_manifest import load_vision_manifest
from splatoon3_ai_coach.vision.canonical import canonical_json
from splatoon3_ai_coach.vision.models import (
    GameEvent,
    GameEventReason,
    GameEventType,
    GameStateSnapshot,
    MatchIntroReading,
    VisionFrameResult,
)

ClockLookup = Callable[[float], TimelineClock | None]

_END_REASONS = {
    GameEventReason.CLOCK_ZERO: "clock_zero",
    GameEventReason.HUD_LOSS: "hud_loss",
}


class TimelineBuildError(ValueError):
    """Stored artifacts cannot produce a valid MatchTimeline."""


@dataclass(frozen=True)
class TimelineSources:
    """In-memory stored artifacts for deterministic timeline compilation."""

    analysis_id: str
    snapshots: Sequence[GameStateSnapshot] = ()
    events: Sequence[GameEvent] = ()
    frame_results: Sequence[VisionFrameResult] = ()
    intro: MatchIntroReading | None = None
    battle_mode_id: str | None = None
    stage_id: str | None = None
    enabled_detectors: frozenset[str] = frozenset()
    roster_points: Sequence[PlayerCountPoint] | None = None
    special_readings: Sequence[SpecialReading] | None = None
    game_flow_segments: Sequence[GameFlowSegment] = ()
    game_flow_sha256: str | None = None
    event_key_to_scenario_id: dict[str, str] = field(default_factory=dict)


def compile_match_timeline(
    sources: TimelineSources,
    *,
    registry: EventRegistry | None = None,
    policy: CoveragePolicy | None = None,
    clock_lookup: ClockLookup | None = None,
) -> MatchTimeline:
    """Compile one deterministic, evidence-linked ``MatchTimeline``."""
    active_registry = registry or build_default_registry()
    active_policy = policy or CoveragePolicy()

    end_time = match_end_time(sources.events)
    match_end_event = _first_match_end(sources.events)

    snapshots = tuple(
        before_match_end(sources.snapshots, lambda s: s.timestamp, end_time)
    )
    events = tuple(before_match_end(sources.events, lambda e: e.start_time, end_time))
    frames = tuple(
        before_match_end(sources.frame_results, lambda f: f.timestamp, end_time)
    )

    det_by_id, time_by_id, total_raw_dets = _index_detections(frames)
    in_match_times = [
        float(s.timestamp) for s in snapshots if s.match_phase == "in_match"
    ]
    domain_start = min(in_match_times) if in_match_times else None
    if domain_start is not None:
        snapshots = tuple(s for s in snapshots if float(s.timestamp) >= domain_start)
        events = tuple(e for e in events if float(e.start_time) >= domain_start)
        frames = tuple(f for f in frames if float(f.timestamp) >= domain_start)

    roster_points = _resolve_roster_points(sources, snapshots, end_time)
    special_readings = _resolve_special_readings(sources, frames, end_time)
    if domain_start is not None:
        roster_points = tuple(
            p for p in roster_points if float(p.video_time) >= domain_start
        )
        special_readings = tuple(
            r for r in special_readings if float(r.video_time) >= domain_start
        )

    mode = sources.battle_mode_id or (
        sources.intro.battle_mode_id if sources.intro is not None else None
    )
    stage = sources.stage_id or (
        sources.intro.stage_id if sources.intro is not None else None
    )

    extraction_input = EventExtractionInput(
        analysis_id=sources.analysis_id,
        battle_mode_id=mode,
        events=events,
        match_end_event=match_end_event,
        snapshots=snapshots,
        roster_points=roster_points,
        special_readings=special_readings,
        event_key_to_scenario_id=dict(sources.event_key_to_scenario_id),
        detector_by_evidence_id=det_by_id,
        time_by_evidence_id=time_by_id,
    )
    extracted_events = active_registry.extract_all(extraction_input)

    coverage_index = _build_coverage_index(
        sources.enabled_detectors, snapshots, roster_points, special_readings, frames
    )
    extracted_intervals, unauthorized_dims = build_all_intervals(
        analysis_id=sources.analysis_id,
        battle_mode_id=mode,
        snapshots=snapshots,
        events=events,
        roster_points=roster_points,
        special_readings=special_readings,
        game_flow_segments=sources.game_flow_segments,
        coverage_index=coverage_index,
        policy=active_policy,
        match_end=end_time,
        detector_by_evidence_id=det_by_id,
    )

    # Attach optional observed HUD clocks (strictly via injected lookup).
    if clock_lookup is not None:
        _attach_event_clocks(extracted_events, clock_lookup, end_time)
        _attach_interval_clocks(extracted_intervals, clock_lookup, end_time)

    # Assign deterministic chronological aliases E1, E2, ... across all records.
    final_events, final_intervals, evidence_map = _assign_aliases(
        extracted_events, extracted_intervals, det_by_id
    )

    end_reason = (
        _END_REASONS.get(match_end_event.reason)
        if match_end_event is not None and match_end_event.reason is not None
        else None
    )

    limitations = _build_limitations(
        mode=mode,
        domain_end=end_time,
        unauthorized_dims=unauthorized_dims,
        enabled_detectors=sources.enabled_detectors,
    )
    stats = _compute_raw_stats(
        total_raw_dets=total_raw_dets,
        total_snapshots=len(snapshots),
        total_game_events=len(events) + (1 if match_end_event is not None else 0),
        evidence_map=evidence_map,
        authorized_aliases={
            *(ev.evidence_alias for ev in final_events if ev.authorized),
            *(iv.evidence_alias for iv in final_intervals if iv.authorized),
        },
    )

    return MatchTimeline(
        analysis_id=sources.analysis_id,
        battle_mode_id=mode,
        stage_id=stage,
        game_flow_sha256=sources.game_flow_sha256,
        domain_start=domain_start,
        domain_end=end_time,
        domain_end_reason=end_reason,
        events=final_events,
        intervals=final_intervals,
        evidence_map=evidence_map,
        limitations=limitations,
        raw_evidence_stats=stats,
    )


def build_match_timeline_from_dir(
    analysis_dir: Path,
    *,
    registry: EventRegistry | None = None,
    policy: CoveragePolicy | None = None,
    clock_lookup: ClockLookup | None = None,
) -> MatchTimeline:
    """Load persisted analysis artifacts from ``analysis_dir`` and compile timeline."""
    analysis_dir = Path(analysis_dir)
    manifest = load_vision_manifest(analysis_dir)
    analysis_id = manifest.analysis.analysis_id
    if not analysis_id or not analysis_id.strip():
        raise TimelineBuildError("vision_manifest.json is missing analysis_id")

    flow_path = analysis_dir / "game_flow.json"
    flow_segments: list[GameFlowSegment] = []
    flow_sha256: str | None = None
    mode: str | None = None
    stage: str | None = None
    event_key_to_scenario: dict[str, str] = {}
    if flow_path.is_file():
        flow_bytes = flow_path.read_bytes()
        flow_sha256 = hashlib.sha256(flow_bytes).hexdigest()
        flow = GameFlow.model_validate(json.loads(flow_bytes.decode("utf-8")))
        flow_segments = list(flow.segments)
        mode = flow.match.battle_mode_id
        stage = flow.match.stage_id
        for seq in flow.sequences:
            if seq.scenario_id:
                for ek in seq.event_keys:
                    event_key_to_scenario[ek] = seq.scenario_id

    identity_path = analysis_dir / "match_identity.json"
    if (mode is None or stage is None) and identity_path.is_file():
        ident = json.loads(identity_path.read_text(encoding="utf-8"))
        mode = mode or ident.get("battle_mode_id")
        stage = stage or ident.get("stage_id")

    scenarios_path = analysis_dir / "scenarios.json"
    if scenarios_path.is_file():
        raw_scenarios: Any = json.loads(scenarios_path.read_text(encoding="utf-8"))
        if isinstance(raw_scenarios, list):
            for sc in raw_scenarios:
                sid = sc.get("scenario_id") if isinstance(sc, dict) else None
                if sid:
                    for eid in sc.get("event_ids", []):
                        event_key_to_scenario.setdefault(str(eid), str(sid))

    enabled = frozenset(manifest.analysis.detector_versions.keys())
    sources = TimelineSources(
        analysis_id=analysis_id,
        snapshots=manifest.state_snapshots,
        events=manifest.game_events,
        frame_results=manifest.frame_results,
        battle_mode_id=mode,
        stage_id=stage,
        enabled_detectors=enabled,
        game_flow_segments=flow_segments,
        game_flow_sha256=flow_sha256,
        event_key_to_scenario_id=event_key_to_scenario,
    )
    return compile_match_timeline(
        sources, registry=registry, policy=policy, clock_lookup=clock_lookup
    )


def serialize_match_timeline(timeline: MatchTimeline) -> str:
    """Serialize ``MatchTimeline`` as canonical UTF-8 JSON with trailing newline."""
    payload = timeline.model_dump(mode="json", exclude_none=False)
    return canonical_json(payload)


def _first_match_end(events: Sequence[GameEvent]) -> GameEvent | None:
    found = [ev for ev in events if ev.event_type is GameEventType.MATCH_END]
    if not found:
        return None
    return min(found, key=lambda ev: (float(ev.start_time), canonical_event_key(ev)))


def _index_detections(
    frames: Sequence[VisionFrameResult],
) -> tuple[dict[str, str], dict[str, float], int]:
    det_by_id: dict[str, str] = {}
    time_by_id: dict[str, float] = {}
    total = 0
    for frame in frames:
        ts = float(frame.timestamp)
        for det in frame.detections:
            total += 1
            did = str(det.id)
            det_by_id[did] = str(det.detector_name)
            time_by_id[did] = ts
    return det_by_id, time_by_id, total


def _resolve_roster_points(
    sources: TimelineSources,
    snapshots: Sequence[GameStateSnapshot],
    end_time: float | None,
) -> tuple[PlayerCountPoint, ...]:
    if sources.roster_points is not None:
        return tuple(
            before_match_end(sources.roster_points, lambda p: p.video_time, end_time)
        )
    return tuple(
        PlayerCountPoint(
            video_time=float(s.timestamp),
            ally_alive_count=int(s.ally_alive_count),
            opponent_alive_count=int(s.opponent_alive_count),
            reliable=True,
        )
        for s in snapshots
        if s.ally_alive_count is not None and s.opponent_alive_count is not None
    )


def _resolve_special_readings(
    sources: TimelineSources,
    frames: Sequence[VisionFrameResult],
    end_time: float | None,
) -> tuple[SpecialReading, ...]:
    if sources.special_readings is not None:
        return tuple(
            before_match_end(sources.special_readings, lambda r: r.video_time, end_time)
        )
    return tuple(
        before_match_end(
            extract_special_readings(list(frames)), lambda r: r.video_time, end_time
        )
    )


def _build_coverage_index(
    enabled_detectors: frozenset[str],
    snapshots: Sequence[GameStateSnapshot],
    roster_points: Sequence[PlayerCountPoint],
    special_readings: Sequence[SpecialReading],
    frames: Sequence[VisionFrameResult],
) -> CoverageIndex:
    snap_times = tuple(sorted({float(s.timestamp) for s in snapshots}))
    zone_obs = tuple(
        sorted(
            {
                float(s.timestamp)
                for s in snapshots
                if s.zone_control_state != "unknown"
                and s.zone_control_quality == "observed"
            }
        )
    )
    roster_times = tuple(
        sorted({float(p.video_time) for p in roster_points if p.reliable})
    )
    special_vis = tuple(
        sorted({float(r.video_time) for r in special_readings if r.visible})
    )
    det_times_map: dict[str, set[float]] = {}
    for frame in frames:
        ts = float(frame.timestamp)
        for det in frame.detections:
            det_times_map.setdefault(str(det.detector_name), set()).add(ts)
    return CoverageIndex(
        enabled_detectors=enabled_detectors,
        snapshot_times=snap_times,
        cadence_seconds=estimate_cadence(snap_times),
        zone_observed_times=zone_obs,
        roster_times=roster_times,
        special_visible_times=special_vis,
        detector_times={k: tuple(sorted(v)) for k, v in det_times_map.items()},
    )


def _safe_clock(
    t: float, clock_lookup: ClockLookup, match_end: float | None
) -> TimelineClock | None:
    if match_end is not None and t >= match_end:
        return None
    clock = clock_lookup(t)
    if clock is None:
        return None
    if match_end is not None and clock.observation_video_time >= match_end:
        return None
    return clock


def _attach_event_clocks(
    items: Sequence[ExtractedEvent],
    clock_lookup: ClockLookup,
    match_end: float | None,
) -> None:
    for item in items:
        item.event.game_clock = _safe_clock(
            item.event.video_time, clock_lookup, match_end
        )


def _attach_interval_clocks(
    items: Sequence[ExtractedInterval],
    clock_lookup: ClockLookup,
    match_end: float | None,
) -> None:
    for item in items:
        iv = item.interval
        iv.start_clock = _safe_clock(iv.start_video_time, clock_lookup, match_end)
        if iv.end_video_time == iv.start_video_time:
            iv.end_clock = iv.start_clock
        else:
            iv.end_clock = _safe_clock(iv.end_video_time, clock_lookup, match_end)


def _assign_aliases(
    events: Sequence[ExtractedEvent],
    intervals: Sequence[ExtractedInterval],
    det_by_id: dict[str, str],
) -> tuple[list[Any], list[Any], dict[str, EvidenceLink]]:
    combined: list[tuple[float, int, str, str, ExtractedEvent | ExtractedInterval]] = []
    for item in events:
        combined.append(
            (item.event.video_time, 0, item.event.event_type, item.event.id, item)
        )
    for item in intervals:
        combined.append(
            (
                item.interval.start_video_time,
                1,
                f"{item.interval.dimension}:{item.interval.state}",
                item.interval.id,
                item,
            )
        )
    combined.sort(key=lambda row: (row[0], row[1], row[2], row[3]))

    evidence_map: dict[str, EvidenceLink] = {}
    final_events: list[Any] = []
    final_intervals: list[Any] = []

    for index, row in enumerate(combined, start=1):
        alias = f"E{index}"
        entry = row[4]
        if isinstance(entry, ExtractedEvent):
            ev = entry.event.model_copy(update={"evidence_alias": alias})
            link = _make_evidence_link(
                alias=alias,
                record_id=ev.id,
                record_kind="event",
                basis=ev.evidence_basis,
                bundle=entry.provenance,
                fallback_start=ev.video_time,
                fallback_end=ev.video_time,
                det_by_id=det_by_id,
            )
            final_events.append(ev)
        else:
            iv = entry.interval.model_copy(update={"evidence_alias": alias})
            link = _make_evidence_link(
                alias=alias,
                record_id=iv.id,
                record_kind="continuity_interval",
                basis=iv.evidence_basis,
                bundle=entry.provenance,
                fallback_start=iv.start_video_time,
                fallback_end=iv.end_video_time,
                det_by_id=det_by_id,
            )
            final_intervals.append(iv)
        evidence_map[alias] = link

    return final_events, final_intervals, evidence_map


def _make_evidence_link(
    *,
    alias: str,
    record_id: str,
    record_kind: str,
    basis: str,
    bundle: RawProvenanceBundle,
    fallback_start: float,
    fallback_end: float,
    det_by_id: dict[str, str],
) -> EvidenceLink:
    detectors = set(bundle.detector_names)
    for eid in bundle.evidence_ids:
        det = det_by_id.get(eid) or parse_detector_name(eid)
        if det:
            detectors.add(det)
    snap_times = sorted(bundle.snapshot_times)
    if not (bundle.evidence_ids or bundle.event_keys or snap_times or bundle.scenario_id):
        snap_times = sorted({fallback_start, fallback_end})
    return EvidenceLink(
        alias=alias,
        record_id=record_id,
        record_kind=record_kind,  # type: ignore[arg-type]
        evidence_basis=basis,  # type: ignore[arg-type]
        evidence_ids=sorted(bundle.evidence_ids),
        event_keys=sorted(bundle.event_keys),
        snapshot_times=snap_times,
        game_flow_segment_refs=sorted(bundle.game_flow_segment_refs),
        source_frames=sorted(bundle.source_frames),
        scenario_id=bundle.scenario_id,
        detector_names=sorted(detectors),
        evidence_time_range=bundle.time_range(fallback_start, fallback_end),
    )


def _build_limitations(
    *,
    mode: str | None,
    domain_end: float | None,
    unauthorized_dims: set[str],
    enabled_detectors: frozenset[str],
) -> list[TimelineLimitation]:
    out = [
        TimelineLimitation(
            code="match_result_unavailable",
            note="Match result is not observable from the stored artifacts.",
        ),
        TimelineLimitation(
            code="special_activation_unobservable",
            note=(
                "No special-activation detector exists; gauge drops are not activations."
            ),
        ),
        TimelineLimitation(
            code="overtime_unobservable",
            note="No overtime banner detector exists.",
        ),
    ]
    if mode is None:
        out.append(
            TimelineLimitation(code="mode_unresolved", note="battle_mode_id is null.")
        )
    if domain_end is None:
        out.append(
            TimelineLimitation(
                code="domain_end_unobserved",
                note="No authoritative MATCH_END (0:00) was observed.",
            )
        )
    if unauthorized_dims:
        out.append(
            TimelineLimitation(
                code="track_not_authorized",
                note="Omitted unauthorized tracks: "
                + ", ".join(sorted(unauthorized_dims)),
            )
        )
    if not enabled_detectors:
        out.append(
            TimelineLimitation(
                code="detector_versions_missing",
                note=(
                    "Enabled detector metadata unavailable; absence claims are withheld."
                ),
            )
        )
    return out


def _compute_raw_stats(
    *,
    total_raw_dets: int,
    total_snapshots: int,
    total_game_events: int,
    evidence_map: dict[str, EvidenceLink],
    authorized_aliases: set[str],
) -> RawEvidenceStats:
    all_ids: set[str] = set()
    auth_ids: set[str] = set()
    for alias, link in evidence_map.items():
        all_ids.update(link.evidence_ids)
        if alias in authorized_aliases:
            auth_ids.update(link.evidence_ids)
    return RawEvidenceStats(
        total_raw_detector_results=total_raw_dets,
        total_snapshots=total_snapshots,
        total_game_events=total_game_events,
        unique_evidence_ids_in_timeline=len(all_ids),
        unique_evidence_ids_in_authorized_payload=len(auth_ids),
    )
