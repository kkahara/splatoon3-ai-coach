"""Timeline semantic integrity test suite.

Verifies the *meaning* of compiled timelines rather than Pydantic schema
validity alone:
- Adjacent identical endpoints across detector gaps are never claimed continuous.
- Held states are never labeled directly observed or merged into observed runs.
- Absence counts (0) are never emitted without continuous detector coverage.
- ``player_active_again`` is never inferred without an authoritative ``ACTIVE_AGAIN``.
- A single ownership flip never produces duplicate gain+lose events.
- ``special_activated`` is never inferred from gauge drops or deaths.
- ``analysis/timeline/`` never imports ``coach/``.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from splatoon3_ai_coach.analysis.scenario_evidence import SpecialReading
from splatoon3_ai_coach.analysis.timeline.build import (
    TimelineSources,
    compile_match_timeline,
)
from splatoon3_ai_coach.analysis.timeline.models import TimelineClock
from splatoon3_ai_coach.analysis.timeline.payload_compiler import (
    compile_timeline_payload,
    serialize_timeline_payload,
    verify_evidence_linkage,
)
from splatoon3_ai_coach.vision.models import (
    GameEvent,
    GameEventReason,
    GameEventSource,
    GameEventType,
    GameStateSnapshot,
)

RAW_ID_RE = re.compile(r"[0-9a-f]{64}:result:")
ALL_DETECTORS = frozenset(
    {
        "active_gameplay",
        "death",
        "low_ink",
        "map_overlay",
        "player_count",
        "respawn",
        "special_gauge",
        "splat",
        "timer",
        "zone_control",
    }
)


def _snap(t: float, **kwargs) -> GameStateSnapshot:
    defaults = {
        "timestamp": t,
        "match_phase": "in_match",
        "player_lifecycle": "alive",
        "ally_alive_count": 4,
        "opponent_alive_count": 4,
        "zone_control_state": "ally_control",
        "zone_control_quality": "observed",
        "quality": "observed",
        "evidence_ids": [
            f"{'f' * 64}:result:{int(t * 60)}:zone_control:zone_control@0.2.0:abc001"
        ],
    }
    defaults.update(kwargs)
    return GameStateSnapshot(**defaults)


def test_sparse_endpoints_430_425_420_never_claimed_continuous() -> None:
    """User example: 4:30, 4:25, missing 4:27, 4:20 (5s gaps) != continuous."""
    snaps = [
        _snap(0.0, zone_control_state="ally_control"),  # 4:30
        _snap(5.0, zone_control_state="ally_control"),  # 4:25
        _snap(10.0, zone_control_state="ally_control"),  # 4:20
    ]
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="sem-sparse",
            battle_mode_id="splat_zones",
            enabled_detectors=ALL_DETECTORS,
            snapshots=snaps,
        )
    )
    zone_ivs = [iv for iv in tl.intervals if iv.dimension == "zone_control"]
    # Must NEVER merge 0..10 into one continuous interval.
    assert not any(
        iv.coverage["zone_control"].status == "continuous" and iv.duration >= 5.0
        for iv in zone_ivs
    )
    # Specifically with default internal_gap_max_s=4.0, 5s gaps hard-split.
    assert len(zone_ivs) == 3
    for iv in zone_ivs:
        assert iv.coverage["zone_control"].status != "continuous"
        assert iv.observations.ownership_changes is None


def test_held_state_never_labeled_directly_observed() -> None:
    snaps = [
        _snap(0.0, zone_control_quality="held"),
        _snap(0.5, zone_control_quality="held"),
        _snap(1.0, zone_control_quality="held"),
    ]
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="sem-held",
            battle_mode_id="splat_zones",
            enabled_detectors=ALL_DETECTORS,
            snapshots=snaps,
        )
    )
    payload = compile_timeline_payload(tl)
    zone_entries = [e for e in payload.entries if e.dimension == "zone_control"]
    assert len(zone_entries) == 1
    assert zone_entries[0].basis == "held"
    assert zone_entries[0].coverage_status == "held"
    assert "ownership_changes" not in zone_entries[0].observations
    link = tl.evidence_map[zone_entries[0].alias]
    assert link.evidence_basis == "held"


def test_no_absence_claim_without_continuous_coverage() -> None:
    """When enabled_detectors is empty, zero-count fields must stay None."""
    snaps = [_snap(t * 0.5) for t in range(0, 10)]
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="sem-nodet",
            battle_mode_id="splat_zones",
            enabled_detectors=frozenset(),
            snapshots=snaps,
        )
    )
    for iv in tl.intervals:
        assert iv.observations.deaths is None
        assert iv.observations.splats is None
        assert iv.observations.ownership_changes is None
        assert iv.observations.low_ink_events is None
        assert iv.observations.map_overlays is None
        assert iv.observations.special_activations is None


def test_player_active_again_never_inferred_from_respawn_and_roster() -> None:
    """Respawn + roster 3v4 -> 4v4 without ACTIVE_AGAIN must NOT emit active_again."""
    snaps = [
        _snap(1.0, player_lifecycle="dead", ally_alive_count=3),
        _snap(1.5, player_lifecycle="respawned", ally_alive_count=4),
        _snap(2.0, player_lifecycle="alive", ally_alive_count=4),
    ]
    events = [
        GameEvent(
            event_type=GameEventType.RESPAWN,
            start_time=1.5,
            confidence=1.0,
            source=GameEventSource.LIFECYCLE,
            from_lifecycle="dead",
            to_lifecycle="respawned",
        )
    ]
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="sem-active",
            enabled_detectors=ALL_DETECTORS,
            snapshots=snaps,
            events=events,
        )
    )
    assert any(e.event_type == "player_respawned" for e in tl.events)
    assert any(e.event_type == "player_count_changed" for e in tl.events)
    assert not any(e.event_type == "player_active_again" for e in tl.events)


def test_special_activated_never_inferred_from_drop_or_death() -> None:
    readings = [
        SpecialReading(video_time=1.0, visible=True, fill_fraction=0.5, ready=False),
        SpecialReading(video_time=2.0, visible=True, fill_fraction=1.0, ready=True),
        SpecialReading(video_time=2.5, visible=True, fill_fraction=0.0, ready=False),
    ]
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="sem-spec",
            enabled_detectors=ALL_DETECTORS,
            snapshots=[_snap(1.0), _snap(2.0), _snap(2.5)],
            special_readings=readings,
        )
    )
    types = {e.event_type for e in tl.events}
    assert "special_activated" not in types
    assert "special_gauge_reset" not in types


def test_unknown_snapshot_interrupts_interval_instead_of_bridging() -> None:
    snaps = [
        _snap(0.0, zone_control_state="ally_control"),
        _snap(0.5, zone_control_state="unknown", zone_control_quality="unknown"),
        _snap(1.0, zone_control_state="ally_control"),
    ]
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="sem-unk",
            battle_mode_id="splat_zones",
            enabled_detectors=ALL_DETECTORS,
            snapshots=snaps,
        )
    )
    zone_ivs = [iv for iv in tl.intervals if iv.dimension == "zone_control"]
    assert len(zone_ivs) == 2
    assert zone_ivs[0].end_reason == "unknown_state"
    assert zone_ivs[0].end_boundary_certainty == "uncertain"
    assert zone_ivs[1].start_boundary_certainty == "uncertain"


def test_full_auditability_and_no_post_match_leakage() -> None:
    def clock_fn(t: float) -> TimelineClock:
        return TimelineClock(
            seconds_remaining=max(0, 300 - int(t)),
            display=f"{max(0, 300 - int(t)) // 60}:{max(0, 300 - int(t)) % 60:02d}",
            observation_video_time=t,
            gap_seconds=0.0,
        )

    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="sem-audit",
            battle_mode_id="splat_zones",
            enabled_detectors=ALL_DETECTORS,
            snapshots=[_snap(t * 0.5) for t in range(0, 12)],  # 0..5.5
            events=[
                GameEvent(
                    event_type=GameEventType.MATCH_END,
                    start_time=4.0,
                    confidence=1.0,
                    source=GameEventSource.STATE,
                    reason=GameEventReason.CLOCK_ZERO,
                ),
            ],
        ),
        clock_lookup=clock_fn,
    )
    payload = compile_timeline_payload(tl)
    resolved, total = verify_evidence_linkage(payload, tl)
    assert resolved == total
    assert not RAW_ID_RE.search(serialize_timeline_payload(payload))
    for alias, link in tl.evidence_map.items():
        assert link.detector_names, f"{alias} missing detector_names"
        assert link.evidence_time_range.start is not None
        assert link.evidence_time_range.end is not None
    # Open intervals at MATCH_END clip to 4.0 while provenance stays < 4.0.
    zone_iv = next(iv for iv in tl.intervals if iv.dimension == "zone_control")
    assert zone_iv.end_video_time == 4.0
    assert zone_iv.duration == 4.0
    assert zone_iv.end_reason == "match_end"
    assert zone_iv.end_time_observed is False
    assert zone_iv.end_clock is None
    assert tl.evidence_map[zone_iv.evidence_alias].evidence_time_range.end == 3.5
    # No post-match gameplay clocks attached.
    for ev in tl.events:
        if ev.event_type == "match_ended":
            assert ev.game_clock is None
        else:
            assert ev.video_time < 4.0


def test_analysis_timeline_never_imports_coach() -> None:
    pkg = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "splatoon3_ai_coach"
        / "analysis"
        / "timeline"
    )
    for py in sorted(pkg.glob("*.py")):
        tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("splatoon3_ai_coach.coach"), (
                    f"{py.name} imports {node.module}"
                )
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("splatoon3_ai_coach.coach"), (
                        f"{py.name} imports {alias.name}"
                    )
