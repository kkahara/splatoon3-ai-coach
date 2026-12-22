"""Extensible Significant Event registry and deterministic extractors.

The registry extracts directly from authoritative persisted artifacts
(``GameEvent``s, fused ``GameStateSnapshot``s, and visible
``SpecialGaugeReading``s). It is NOT a second fusion engine:
- ``player_active_again`` requires an authoritative ``GameEventType.ACTIVE_AGAIN``.
- Splat Zones flips normalize to a single ``zone_control_changed`` event with
  explicit ``state_before`` and ``state_after`` (no duplicate gain+lose pairs).
- ``special_activated``, ``special_gauge_reset``, and ``overtime_started`` are
  declared unobservable and never inferred.
- Unauthorized objective modes are declared ``unauthorized`` and kept out of
  the LLM-facing payload until their track allowlist changes.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from splatoon3_ai_coach.analysis.scenario_evidence import (
    PlayerCountPoint,
    SpecialReading,
)
from splatoon3_ai_coach.analysis.scenarios import event_id as canonical_event_key
from splatoon3_ai_coach.analysis.timeline.models import (
    EventCategory,
    EventSupportStatus,
    EvidenceTimeRange,
    SignificantEvent,
)
from splatoon3_ai_coach.vision.models import (
    GameEvent,
    GameEventReason,
    GameEventType,
    GameStateSnapshot,
)

SPLAT_ZONES_MODE = "splat_zones"
SPECIAL_THRESHOLDS: tuple[tuple[str, float], ...] = (
    ("special_gauge_crossed_80", 0.80),
    ("special_gauge_crossed_90", 0.90),
    ("special_gauge_reached_100", 1.00),
)
_ZONE_EVENT_TYPES = frozenset(
    {
        GameEventType.ZONE_CONTROL_CHANGED,
        GameEventType.ALLY_GAIN_CONTROL,
        GameEventType.ALLY_LOSE_CONTROL,
        GameEventType.OPPONENT_GAIN_CONTROL,
        GameEventType.OPPONENT_LOSE_CONTROL,
    }
)
_END_REASON_LABELS = {
    GameEventReason.CLOCK_ZERO: "clock_zero",
    GameEventReason.HUD_LOSS: "hud_loss",
}


@dataclass(frozen=True)
class EventDefinition:
    """Declarative specification for one Significant Event type."""

    event_type: str
    category: EventCategory
    support_status: EventSupportStatus
    modes: tuple[str, ...] | None = None  # None = all modes
    description: str = ""
    source_detectors: tuple[str, ...] = ()


@dataclass
class RawProvenanceBundle:
    """Mutable provenance accumulator paired with a candidate timeline record."""

    evidence_ids: set[str] = field(default_factory=set)
    event_keys: set[str] = field(default_factory=set)
    snapshot_times: set[float] = field(default_factory=set)
    source_frames: set[str] = field(default_factory=set)
    detector_names: set[str] = field(default_factory=set)
    game_flow_segment_refs: set[str] = field(default_factory=set)
    scenario_id: str | None = None
    observed_times: set[float] = field(default_factory=set)

    def merge(self, other: RawProvenanceBundle) -> None:
        """Merge ``other`` provenance into this bundle."""
        self.evidence_ids.update(other.evidence_ids)
        self.event_keys.update(other.event_keys)
        self.snapshot_times.update(other.snapshot_times)
        self.source_frames.update(other.source_frames)
        self.detector_names.update(other.detector_names)
        self.game_flow_segment_refs.update(other.game_flow_segment_refs)
        self.observed_times.update(other.observed_times)
        if self.scenario_id is None and other.scenario_id is not None:
            self.scenario_id = other.scenario_id

    def time_range(self, fallback_start: float, fallback_end: float) -> EvidenceTimeRange:
        """Return actual span of supporting observations."""
        times = self.observed_times | self.snapshot_times
        if not times:
            return EvidenceTimeRange(start=fallback_start, end=fallback_end)
        return EvidenceTimeRange(start=min(times), end=max(times))


@dataclass(frozen=True)
class ExtractedEvent:
    """One extracted ``SignificantEvent`` paired with its server-side provenance."""

    event: SignificantEvent
    provenance: RawProvenanceBundle


@dataclass(frozen=True)
class EventExtractionInput:
    """In-domain authoritative artifacts passed to registry extractors."""

    analysis_id: str
    battle_mode_id: str | None
    events: tuple[GameEvent, ...]
    match_end_event: GameEvent | None
    snapshots: tuple[GameStateSnapshot, ...]
    roster_points: tuple[PlayerCountPoint, ...]
    special_readings: tuple[SpecialReading, ...]
    event_key_to_scenario_id: dict[str, str]
    detector_by_evidence_id: dict[str, str]
    time_by_evidence_id: dict[str, float]


ExtractorFn = Callable[[EventExtractionInput], list[ExtractedEvent]]


class EventRegistry:
    """Extensible registry of Significant Event definitions and extractors."""

    def __init__(self) -> None:
        self._definitions: dict[str, EventDefinition] = {}
        self._extractors: list[ExtractorFn] = []

    def register_definition(self, definition: EventDefinition) -> None:
        """Register (or replace) one event definition."""
        self._definitions[definition.event_type] = definition

    def register_extractor(self, extractor: ExtractorFn) -> None:
        """Register one deterministic extractor function."""
        self._extractors.append(extractor)

    def get(self, event_type: str) -> EventDefinition | None:
        """Look up one registered event definition."""
        return self._definitions.get(event_type)

    def list_definitions(self) -> list[EventDefinition]:
        """Return all registered definitions in sorted ``event_type`` order."""
        return [self._definitions[key] for key in sorted(self._definitions)]

    def is_authorized(self, event_type: str, battle_mode_id: str | None) -> bool:
        """True only when registered as ``authorized`` and mode matches."""
        defn = self._definitions.get(event_type)
        if defn is None or defn.support_status != "authorized":
            return False
        if defn.modes is None:
            return True
        return battle_mode_id in defn.modes

    def extract_all(self, data: EventExtractionInput) -> list[ExtractedEvent]:
        """Run all extractors, deduplicate by canonical key, and sort."""
        raw: list[ExtractedEvent] = []
        for extractor in self._extractors:
            raw.extend(extractor(data))
        deduped = _deduplicate_events(raw, data.analysis_id)
        deduped.sort(
            key=lambda item: (
                item.event.video_time,
                item.event.event_type,
                item.event.state_before or "",
                item.event.state_after or "",
                item.event.id,
            )
        )
        return deduped


def parse_detector_name(evidence_id: str) -> str | None:
    """Parse detector name from ``<hash>:result:<frame>:<det>:<ver>:<tag>``."""
    parts = evidence_id.split(":")
    if len(parts) >= 5 and parts[1] == "result" and parts[3]:
        return parts[3]
    return None


def make_stable_event_id(
    analysis_id: str,
    event_type: str,
    video_time: float,
    state_before: str | None,
    state_after: str | None,
    primary_refs: Sequence[str],
) -> str:
    """Return a deterministic stable event ID independent of input order."""
    key = "|".join(
        [
            analysis_id,
            event_type,
            f"{video_time:.3f}",
            state_before or "",
            state_after or "",
            ",".join(sorted(set(primary_refs))),
        ]
    )
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
    return f"evt_{digest}"


def _deduplicate_events(
    items: Sequence[ExtractedEvent], analysis_id: str
) -> list[ExtractedEvent]:
    """Merge duplicate events sharing ``(event_type, video_time, before, after)``."""
    merged: dict[tuple[str, float, str | None, str | None], ExtractedEvent] = {}
    for item in items:
        ev = item.event
        key = (ev.event_type, round(ev.video_time, 3), ev.state_before, ev.state_after)
        existing = merged.get(key)
        if existing is None:
            bundle = RawProvenanceBundle()
            bundle.merge(item.provenance)
            merged[key] = ExtractedEvent(
                event=ev.model_copy(deep=True), provenance=bundle
            )
            continue
        existing.provenance.merge(item.provenance)
        detectors = sorted(
            set(existing.event.source_detectors) | set(ev.source_detectors)
        )
        scenario_id = existing.event.scenario_id or ev.scenario_id
        confidence = _max_optional(existing.event.confidence, ev.confidence)
        existing.event.source_detectors = detectors
        existing.event.scenario_id = scenario_id
        existing.event.confidence = confidence
        refs = sorted(
            existing.provenance.event_keys
            | existing.provenance.evidence_ids
            | {f"{t:.3f}" for t in existing.provenance.snapshot_times}
        )
        existing.event.id = make_stable_event_id(
            analysis_id,
            ev.event_type,
            existing.event.video_time,
            ev.state_before,
            ev.state_after,
            refs,
        )
    return list(merged.values())


def _max_optional(a: float | None, b: float | None) -> float | None:
    if a is None:
        return b
    if b is None:
        return a
    return max(a, b)


def _provenance_for_game_event(
    ev: GameEvent,
    data: EventExtractionInput,
    *,
    timestamp: float | None = None,
) -> tuple[str, RawProvenanceBundle]:
    ev_key = canonical_event_key(ev)
    t = float(ev.start_time if timestamp is None else timestamp)
    detectors: set[str] = set()
    obs_times: set[float] = {t}
    for eid in ev.evidence_ids:
        det = data.detector_by_evidence_id.get(eid) or parse_detector_name(eid)
        if det:
            detectors.add(det)
        et = data.time_by_evidence_id.get(eid)
        if et is not None:
            obs_times.add(et)
    frames = {sf.frame_id for sf in ev.source_frames if sf.frame_id}
    scenario_id = data.event_key_to_scenario_id.get(ev_key)
    bundle = RawProvenanceBundle(
        evidence_ids=set(ev.evidence_ids),
        event_keys={ev_key},
        snapshot_times={t},
        source_frames=frames,
        detector_names=detectors,
        scenario_id=scenario_id,
        observed_times=obs_times,
    )
    return ev_key, bundle


def _extract_lifecycle_and_combat(data: EventExtractionInput) -> list[ExtractedEvent]:
    """Extract DEATH, RESPAWN, ACTIVE_AGAIN, SPLAT strictly from GameEvents."""
    mapping: dict[GameEventType, str] = {
        GameEventType.DEATH: "player_eliminated",
        GameEventType.RESPAWN: "player_respawned",
        GameEventType.ACTIVE_AGAIN: "player_active_again",
        GameEventType.SPLAT: "player_splat",
    }
    out: list[ExtractedEvent] = []
    for ev in data.events:
        event_type = mapping.get(ev.event_type)
        if event_type is None:
            continue
        ev_key, bundle = _provenance_for_game_event(ev, data)
        before = ev.from_lifecycle if ev.event_type is not GameEventType.SPLAT else None
        after = ev.to_lifecycle if ev.event_type is not GameEventType.SPLAT else None
        t = float(ev.start_time)
        out.append(
            ExtractedEvent(
                event=SignificantEvent(
                    id=make_stable_event_id(
                        data.analysis_id, event_type, t, before, after, [ev_key]
                    ),
                    event_type=event_type,
                    category="player",
                    battle_mode_id=data.battle_mode_id,
                    video_time=t,
                    state_before=before,
                    state_after=after,
                    evidence_basis="fused_deterministic",
                    confidence=float(ev.confidence),
                    observability="observed",
                    source_detectors=sorted(bundle.detector_names),
                    scenario_id=bundle.scenario_id,
                    authorized=True,
                    reason=ev.reason.value if ev.reason is not None else None,
                ),
                provenance=bundle,
            )
        )
    return out


def _extract_span_events(data: EventExtractionInput) -> list[ExtractedEvent]:
    """Extract start/end transitions for LOW_INK and MAP_OVERLAY events."""
    specs: dict[GameEventType, tuple[EventCategory, str, str, str, str]] = {
        GameEventType.LOW_INK: (
            "ink",
            "ink_depleted",
            "ink_recovered",
            "normal",
            "low_ink",
        ),
        GameEventType.MAP_OVERLAY: (
            "map",
            "map_overlay_opened",
            "map_overlay_closed",
            "closed",
            "open",
        ),
    }
    out: list[ExtractedEvent] = []
    for ev in data.events:
        spec = specs.get(ev.event_type)
        if spec is None:
            continue
        category, open_type, close_type, off_state, on_state = spec
        start_t = float(ev.start_time)
        ev_key, start_bundle = _provenance_for_game_event(ev, data, timestamp=start_t)
        out.append(
            ExtractedEvent(
                event=SignificantEvent(
                    id=make_stable_event_id(
                        data.analysis_id,
                        open_type,
                        start_t,
                        off_state,
                        on_state,
                        [ev_key],
                    ),
                    event_type=open_type,
                    category=category,
                    battle_mode_id=data.battle_mode_id,
                    video_time=start_t,
                    state_before=off_state,
                    state_after=on_state,
                    evidence_basis="directly_observed",
                    confidence=float(ev.confidence),
                    observability="observed",
                    source_detectors=sorted(start_bundle.detector_names),
                    scenario_id=start_bundle.scenario_id,
                    authorized=True,
                    reason=ev.reason.value if ev.reason is not None else None,
                ),
                provenance=start_bundle,
            )
        )
        match_end = (
            None
            if data.match_end_event is None
            else float(data.match_end_event.start_time)
        )
        if ev.end_time is not None and float(ev.end_time) >= start_t:
            end_t = float(ev.end_time)
            if match_end is not None and end_t >= match_end:
                continue
            _, end_bundle = _provenance_for_game_event(ev, data, timestamp=end_t)
            out.append(
                ExtractedEvent(
                    event=SignificantEvent(
                        id=make_stable_event_id(
                            data.analysis_id,
                            close_type,
                            end_t,
                            on_state,
                            off_state,
                            [ev_key, "end"],
                        ),
                        event_type=close_type,
                        category=category,
                        battle_mode_id=data.battle_mode_id,
                        video_time=end_t,
                        state_before=on_state,
                        state_after=off_state,
                        evidence_basis="directly_observed",
                        confidence=float(ev.confidence),
                        observability="observed",
                        source_detectors=sorted(end_bundle.detector_names),
                        scenario_id=end_bundle.scenario_id,
                        authorized=True,
                        reason=ev.reason.value if ev.reason is not None else None,
                    ),
                    provenance=end_bundle,
                )
            )
    return out


def _extract_zone_control(data: EventExtractionInput) -> list[ExtractedEvent]:
    """Normalize Splat Zones flips into one ``zone_control_changed`` event."""
    is_zones = data.battle_mode_id == SPLAT_ZONES_MODE
    out: list[ExtractedEvent] = []
    for ev in data.events:
        if ev.event_type not in _ZONE_EVENT_TYPES:
            continue
        ev_key, bundle = _provenance_for_game_event(ev, data)
        before, after = _zone_states_from_event(ev)
        t = float(ev.start_time)
        out.append(
            ExtractedEvent(
                event=SignificantEvent(
                    id=make_stable_event_id(
                        data.analysis_id,
                        "zone_control_changed",
                        t,
                        before,
                        after,
                        [ev_key],
                    ),
                    event_type="zone_control_changed",
                    category="objective",
                    battle_mode_id=data.battle_mode_id,
                    video_time=t,
                    state_before=before,
                    state_after=after,
                    evidence_basis="fused_deterministic",
                    confidence=float(ev.confidence),
                    observability="observed",
                    source_detectors=sorted(bundle.detector_names),
                    authorized=is_zones,
                    reason=ev.reason.value if ev.reason is not None else None,
                    details={"source_event_type": ev.event_type.value},
                ),
                provenance=bundle,
            )
        )
    return out


def _zone_states_from_event(ev: GameEvent) -> tuple[str | None, str | None]:
    if ev.from_zone_control is not None or ev.to_zone_control is not None:
        return ev.from_zone_control, ev.to_zone_control
    if ev.event_type is GameEventType.ALLY_GAIN_CONTROL:
        return "neutral", "ally_control"
    if ev.event_type is GameEventType.ALLY_LOSE_CONTROL:
        return "ally_control", "neutral"
    if ev.event_type is GameEventType.OPPONENT_GAIN_CONTROL:
        return "neutral", "opponent_control"
    if ev.event_type is GameEventType.OPPONENT_LOSE_CONTROL:
        return "opponent_control", "neutral"
    return None, None


def _extract_roster_changes(data: EventExtractionInput) -> list[ExtractedEvent]:
    """Emit ``player_count_changed`` on transitions between reliable roster states."""
    reliable = sorted(
        (pt for pt in data.roster_points if pt.reliable),
        key=lambda pt: (
            float(pt.video_time),
            pt.ally_alive_count,
            pt.opponent_alive_count,
        ),
    )
    if len(reliable) < 2:
        return []
    snap_by_time = {float(s.timestamp): s for s in data.snapshots}
    out: list[ExtractedEvent] = []
    prev_state = f"{reliable[0].ally_alive_count}v{reliable[0].opponent_alive_count}"
    for pt in reliable[1:]:
        state = f"{pt.ally_alive_count}v{pt.opponent_alive_count}"
        if state == prev_state:
            continue
        t = float(pt.video_time)
        snap = snap_by_time.get(t)
        eids = set(snap.evidence_ids) if snap is not None else set()
        frames = (
            {snap.source_frame.frame_id}
            if snap is not None
            and snap.source_frame is not None
            and snap.source_frame.frame_id
            else set()
        )
        bundle = RawProvenanceBundle(
            evidence_ids=eids,
            snapshot_times={t},
            source_frames=frames,
            detector_names={"player_count"},
            observed_times={t},
        )
        out.append(
            ExtractedEvent(
                event=SignificantEvent(
                    id=make_stable_event_id(
                        data.analysis_id,
                        "player_count_changed",
                        t,
                        prev_state,
                        state,
                        [f"roster:{t:.3f}"],
                    ),
                    event_type="player_count_changed",
                    category="player",
                    battle_mode_id=data.battle_mode_id,
                    video_time=t,
                    state_before=prev_state,
                    state_after=state,
                    evidence_basis="fused_deterministic",
                    confidence=None,
                    observability="observed",
                    source_detectors=["player_count"],
                    authorized=True,
                ),
                provenance=bundle,
            )
        )
        prev_state = state
    return out


def _extract_special_thresholds(data: EventExtractionInput) -> list[ExtractedEvent]:
    """Emit upward threshold crossings (80%, 90%, 100%) on visible gauge readings.

    Never emits ``SPECIAL_READY`` or ``SPECIAL_USED`` GameEvents and never
    infers ``special_activated`` from a drop.
    """
    ordered = sorted(
        data.special_readings,
        key=lambda r: (float(r.video_time), r.observation_id or ""),
    )
    armed: dict[str, bool] = {name: True for name, _ in SPECIAL_THRESHOLDS}
    has_seen_visible = False
    prev_fill: float | None = None
    out: list[ExtractedEvent] = []

    for reading in ordered:
        if not reading.visible:
            continue
        t = float(reading.video_time)
        fill = reading.fill_fraction
        # On the very first visible reading, arm thresholds that are currently
        # below the reading so we only fire on genuine upward crossings (unless
        # the reading already crossed from an earlier below-threshold reading).
        for name, threshold in SPECIAL_THRESHOLDS:
            reached = _threshold_reached(reading, threshold)
            if reached is None:
                continue
            if not reached:
                armed[name] = True
                continue
            if not armed[name]:
                continue
            if not has_seen_visible:
                # Starting already above threshold without a prior below sample:
                # disarm without firing a spurious crossing event.
                armed[name] = False
                continue
            armed[name] = False
            before = f"{prev_fill:.2f}" if prev_fill is not None else "below_threshold"
            after = (
                "ready"
                if threshold >= 1.0 and reading.ready
                else f"{(fill if fill is not None else threshold):.2f}"
            )
            eids = {reading.observation_id} if reading.observation_id else set()
            bundle = RawProvenanceBundle(
                evidence_ids=eids,
                snapshot_times={t},
                detector_names={"special_gauge"},
                observed_times={t},
            )
            refs = [reading.observation_id] if reading.observation_id else [f"sg:{t:.3f}"]
            out.append(
                ExtractedEvent(
                    event=SignificantEvent(
                        id=make_stable_event_id(
                            data.analysis_id, name, t, before, after, refs
                        ),
                        event_type=name,
                        category="special",
                        battle_mode_id=data.battle_mode_id,
                        video_time=t,
                        state_before=before,
                        state_after=after,
                        evidence_basis="directly_observed",
                        confidence=None,
                        observability="observed",
                        source_detectors=["special_gauge"],
                        authorized=True,
                        details={"threshold": threshold, "ready": bool(reading.ready)},
                    ),
                    provenance=bundle,
                )
            )
        has_seen_visible = True
        if fill is not None:
            prev_fill = fill
    return out


def _threshold_reached(reading: SpecialReading, threshold: float) -> bool | None:
    if threshold >= 1.0:
        if reading.fill_fraction is not None:
            return reading.fill_fraction >= 1.0
        return bool(reading.ready)
    if reading.fill_fraction is None:
        return None
    return reading.fill_fraction >= threshold


def _extract_match_boundaries(data: EventExtractionInput) -> list[ExtractedEvent]:
    """Emit ``match_started`` (first ``in_match`` snapshot) and ``match_ended``."""
    out: list[ExtractedEvent] = []
    in_match = sorted(
        (s for s in data.snapshots if s.match_phase == "in_match"),
        key=lambda s: float(s.timestamp),
    )
    if in_match:
        first = in_match[0]
        t = float(first.timestamp)
        detectors = {
            det
            for eid in first.evidence_ids
            if (det := data.detector_by_evidence_id.get(eid) or parse_detector_name(eid))
        }
        frames = (
            {first.source_frame.frame_id}
            if first.source_frame is not None and first.source_frame.frame_id
            else set()
        )
        bundle = RawProvenanceBundle(
            evidence_ids=set(first.evidence_ids),
            snapshot_times={t},
            source_frames=frames,
            detector_names=detectors or {"match_phase"},
            observed_times={t},
        )
        out.append(
            ExtractedEvent(
                event=SignificantEvent(
                    id=make_stable_event_id(
                        data.analysis_id,
                        "match_started",
                        t,
                        "opening_countdown",
                        "in_match",
                        [f"start:{t:.3f}"],
                    ),
                    event_type="match_started",
                    category="match",
                    battle_mode_id=data.battle_mode_id,
                    video_time=t,
                    state_before="opening_countdown",
                    state_after="in_match",
                    evidence_basis="fused_deterministic",
                    observability="observed",
                    source_detectors=sorted(bundle.detector_names),
                    authorized=True,
                ),
                provenance=bundle,
            )
        )
    if data.match_end_event is not None:
        ev = data.match_end_event
        t = float(ev.start_time)
        ev_key, bundle = _provenance_for_game_event(ev, data, timestamp=t)
        if not bundle.detector_names and ev.reason in {
            GameEventReason.CLOCK_ZERO,
            GameEventReason.HUD_LOSS,
        }:
            bundle.detector_names.add("timer")
        reason = _END_REASON_LABELS.get(ev.reason) if ev.reason is not None else None
        out.append(
            ExtractedEvent(
                event=SignificantEvent(
                    id=make_stable_event_id(
                        data.analysis_id,
                        "match_ended",
                        t,
                        "in_match",
                        "post_match",
                        [ev_key],
                    ),
                    event_type="match_ended",
                    category="match",
                    battle_mode_id=data.battle_mode_id,
                    video_time=t,
                    state_before="in_match",
                    state_after="post_match",
                    evidence_basis="fused_deterministic",
                    confidence=float(ev.confidence),
                    observability="observed",
                    source_detectors=sorted(bundle.detector_names),
                    authorized=True,
                    reason=reason,
                ),
                provenance=bundle,
            )
        )
    return out


def build_default_registry() -> EventRegistry:
    """Create the default authoritative Significant Event registry."""
    registry = EventRegistry()
    definitions = (
        EventDefinition(
            "player_eliminated", "player", "authorized", source_detectors=("death",)
        ),
        EventDefinition(
            "player_respawned", "player", "authorized", source_detectors=("respawn",)
        ),
        EventDefinition(
            "player_active_again",
            "player",
            "authorized",
            source_detectors=("active_gameplay",),
        ),
        EventDefinition(
            "player_splat", "player", "authorized", source_detectors=("splat",)
        ),
        EventDefinition(
            "player_count_changed",
            "player",
            "authorized",
            source_detectors=("player_count",),
        ),
        EventDefinition(
            "ink_depleted", "ink", "authorized", source_detectors=("low_ink",)
        ),
        EventDefinition(
            "ink_recovered", "ink", "authorized", source_detectors=("low_ink",)
        ),
        EventDefinition(
            "special_gauge_crossed_80",
            "special",
            "authorized",
            source_detectors=("special_gauge",),
        ),
        EventDefinition(
            "special_gauge_crossed_90",
            "special",
            "authorized",
            source_detectors=("special_gauge",),
        ),
        EventDefinition(
            "special_gauge_reached_100",
            "special",
            "authorized",
            source_detectors=("special_gauge",),
        ),
        EventDefinition(
            "special_activated",
            "special",
            "unobservable",
            description=(
                "No special-activation detector exists; fill drops are not SPECIAL_USED."
            ),
        ),
        EventDefinition(
            "special_gauge_reset",
            "special",
            "unobservable",
            description="No detector distinguishes activation reset from death penalty.",
        ),
        EventDefinition(
            "map_overlay_opened", "map", "authorized", source_detectors=("map_overlay",)
        ),
        EventDefinition(
            "map_overlay_closed", "map", "authorized", source_detectors=("map_overlay",)
        ),
        EventDefinition(
            "zone_control_changed",
            "objective",
            "authorized",
            modes=(SPLAT_ZONES_MODE,),
            description=(
                "Single canonical Splat Zones ownership transition with from/to state."
            ),
            source_detectors=("zone_control",),
        ),
        # Extensible placeholders for modes not yet coaching-authorized.
        EventDefinition(
            "tower_control_changed", "objective", "unauthorized", modes=("tower_control",)
        ),
        EventDefinition(
            "tower_checkpoint_reached",
            "objective",
            "unauthorized",
            modes=("tower_control",),
        ),
        EventDefinition(
            "rainmaker_possession_changed",
            "objective",
            "unauthorized",
            modes=("rainmaker",),
        ),
        EventDefinition(
            "rainmaker_checkpoint_reached",
            "objective",
            "unauthorized",
            modes=("rainmaker",),
        ),
        EventDefinition(
            "clam_basket_changed", "objective", "unauthorized", modes=("clam_blitz",)
        ),
        EventDefinition(
            "power_clam_created", "objective", "unobservable", modes=("clam_blitz",)
        ),
        EventDefinition("match_started", "match", "authorized"),
        EventDefinition("match_ended", "match", "authorized"),
        EventDefinition(
            "overtime_started",
            "match",
            "unobservable",
            description="No overtime banner detector exists.",
        ),
    )
    for defn in definitions:
        registry.register_definition(defn)
    registry.register_extractor(_extract_lifecycle_and_combat)
    registry.register_extractor(_extract_span_events)
    registry.register_extractor(_extract_zone_control)
    registry.register_extractor(_extract_roster_changes)
    registry.register_extractor(_extract_special_thresholds)
    registry.register_extractor(_extract_match_boundaries)
    return registry
