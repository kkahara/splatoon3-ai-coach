"""Unit tests for canonical timeline payload compilation and evidence linkage."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from splatoon3_ai_coach.analysis.game_flow.models import (
    GameFlow,
    GameFlowProvenance,
    GameFlowSequence,
    MatchDomain,
)
from splatoon3_ai_coach.analysis.timeline.build import (
    TimelineSources,
    compile_match_timeline,
)
from splatoon3_ai_coach.analysis.timeline.models import CoverageGap, TimelineClock
from splatoon3_ai_coach.analysis.timeline.payload_compiler import (
    TimelinePayloadError,
    analyze_payload_budget,
    compile_timeline_payload,
    resolve_alias,
    serialize_timeline_payload,
    verify_evidence_linkage,
)
from splatoon3_ai_coach.coach.match_context_build import build_match_coaching_context
from splatoon3_ai_coach.vision.models import (
    GameEvent,
    GameEventReason,
    GameEventSource,
    GameEventType,
    GameStateSnapshot,
)

RAW_ID_RE = re.compile(r"[0-9a-f]{64}:result:")
ALL_DETECTORS = frozenset({"death", "player_count", "zone_control", "timer"})


def _snap(t: float, zone: str = "ally_control", **kwargs) -> GameStateSnapshot:
    return GameStateSnapshot(
        timestamp=t,
        match_phase="in_match",
        player_lifecycle="alive",
        ally_alive_count=4,
        opponent_alive_count=4,
        zone_control_state=zone,  # type: ignore[arg-type]
        zone_control_quality="observed",
        quality="observed",
        evidence_ids=[
            f"{'c' * 64}:result:{int(t * 60)}:zone_control:zone_control@0.2.0:abcdef"
        ],
        **kwargs,
    )


def test_payload_strips_raw_evidence_ids_and_resolves_aliases() -> None:
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="cmp-1",
            battle_mode_id="splat_zones",
            enabled_detectors=ALL_DETECTORS,
            snapshots=[_snap(0.0), _snap(0.5), _snap(1.0)],
            events=[
                GameEvent(
                    event_type=GameEventType.DEATH,
                    start_time=0.5,
                    confidence=1.0,
                    source=GameEventSource.LIFECYCLE,
                    evidence_ids=[f"{'d' * 64}:result:30:death:death@0.2.0:123456"],
                )
            ],
        )
    )
    payload = compile_timeline_payload(tl)
    resolved, total = verify_evidence_linkage(payload, tl)
    assert resolved == total > 0
    raw_json = serialize_timeline_payload(payload)
    assert not RAW_ID_RE.search(raw_json)
    parsed = json.loads(raw_json)
    assert "evidence_id_pool" not in parsed
    assert "evidence_ids" not in raw_json

    for entry in payload.entries:
        link = resolve_alias(tl, entry.alias)
        assert link.record_kind == entry.kind
        assert link.evidence_time_range.start is not None
        assert link.evidence_basis == entry.basis


def test_payload_excludes_unauthorized_tracks_and_records_limitation() -> None:
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="unauth",
            battle_mode_id="tower_control",
            enabled_detectors=ALL_DETECTORS | {"tower_control"},
            snapshots=[_snap(0.0, zone="unknown", tower_control_state="ally_control")],
        )
    )
    payload = compile_timeline_payload(tl)
    dims = {e.dimension for e in payload.entries if e.kind == "continuity_interval"}
    assert "tower_control" not in dims
    assert "zone_control" not in dims
    assert any(lim.code == "track_not_authorized" for lim in payload.limitations)


def test_match_end_truncation_drops_post_match_evidence() -> None:
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="me",
            battle_mode_id="splat_zones",
            enabled_detectors=ALL_DETECTORS,
            snapshots=[_snap(1.0), _snap(2.0), _snap(10.0), _snap(11.0)],
            events=[
                GameEvent(
                    event_type=GameEventType.MATCH_END,
                    start_time=10.0,
                    confidence=1.0,
                    source=GameEventSource.STATE,
                    reason=GameEventReason.CLOCK_ZERO,
                ),
                GameEvent(
                    event_type=GameEventType.DEATH,
                    start_time=10.5,
                    confidence=1.0,
                    source=GameEventSource.LIFECYCLE,
                ),
            ],
        )
    )
    assert tl.domain_end == 10.0
    assert tl.domain_end_reason == "clock_zero"
    assert not any(e.event_type == "player_eliminated" for e in tl.events)
    assert all(iv.end_video_time < 10.0 for iv in tl.intervals)


def test_dual_clocks_attached_and_never_invented() -> None:
    def clock_fn(t: float) -> TimelineClock | None:
        if t == 1.0:
            return TimelineClock(
                seconds_remaining=240,
                display="4:00",
                observation_video_time=1.0,
                gap_seconds=0.0,
            )
        return None

    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="clk",
            battle_mode_id="splat_zones",
            enabled_detectors=ALL_DETECTORS,
            snapshots=[_snap(1.0), _snap(1.5)],
        ),
        clock_lookup=clock_fn,
    )
    iv = next(i for i in tl.intervals if i.dimension == "zone_control")
    assert iv.start_clock is not None and iv.start_clock.display == "4:00"
    assert iv.end_clock is None


def test_budget_report_never_truncates() -> None:
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="b",
            battle_mode_id="splat_zones",
            enabled_detectors=ALL_DETECTORS,
            snapshots=[_snap(t * 0.5) for t in range(0, 10)],
        )
    )
    payload = compile_timeline_payload(tl)
    report = analyze_payload_budget(payload, target_bytes=10)
    assert report.exceeds_budget is True
    assert report.entry_count == len(payload.entries)
    assert report.notes


def test_unknown_alias_raises() -> None:
    tl = compile_match_timeline(TimelineSources(analysis_id="x"))
    with pytest.raises(TimelinePayloadError):
        resolve_alias(tl, "E999")


def test_payload_leak_guard_rejects_raw_id_in_scenario() -> None:
    tl = compile_match_timeline(TimelineSources(analysis_id="leak"))
    payload = compile_timeline_payload(
        tl,
        scenarios=[{"scenario_id": f"{'e' * 64}:result:10:death:death@0.2.0:abc"}],
    )
    with pytest.raises(TimelinePayloadError, match="leaked"):
        serialize_timeline_payload(payload)


def _sample_timeline_and_payload():
    tl = compile_match_timeline(
        TimelineSources(
            analysis_id="tamper",
            battle_mode_id="splat_zones",
            enabled_detectors=ALL_DETECTORS,
            snapshots=[_snap(0.0), _snap(0.5), _snap(1.0)],
            events=[
                GameEvent(
                    event_type=GameEventType.ALLY_GAIN_CONTROL,
                    start_time=0.0,
                    confidence=1.0,
                    source=GameEventSource.STATE,
                    reason=GameEventReason.ZONE_CONTROL_TRANSITION,
                    from_zone_control="neutral",
                    to_zone_control="ally_control",
                    evidence_ids=[
                        f"{'d' * 64}:result:0:zone_control:zone_control@0.2.0:123456"
                    ],
                )
            ],
        )
    )
    return tl, compile_timeline_payload(tl)


@pytest.mark.parametrize(
    ("field", "bad_value"),
    [
        ("event_type", "player_eliminated"),
        ("video_time", 9.9),
        ("state_before", "opponent_control"),
        ("state_after", "contested"),
        ("basis", "held"),
        ("category", "player"),
    ],
)
def test_verify_evidence_linkage_rejects_tampered_event_field(
    field: str, bad_value: Any
) -> None:
    tl, payload = _sample_timeline_and_payload()
    idx = next(
        i
        for i, e in enumerate(payload.entries)
        if e.kind == "event" and e.event_type == "zone_control_changed"
    )
    target = payload.entries[idx]
    tampered = payload.model_copy(
        update={
            "entries": [
                target.model_copy(update={field: bad_value}) if i == idx else e
                for i, e in enumerate(payload.entries)
            ]
        }
    )
    with pytest.raises(TimelinePayloadError) as exc_info:
        verify_evidence_linkage(tampered, tl)
    msg = str(exc_info.value)
    assert target.alias in msg
    assert field in msg


@pytest.mark.parametrize(
    ("field", "bad_value"),
    [
        ("dimension", "roster"),
        ("state", "opponent_control"),
        ("start_video_time", 0.25),
        ("end_video_time", 2.0),
        ("duration", 99.0),
        ("quality", "held"),
        ("basis", "held"),
        ("coverage_status", "partial"),
        (
            "coverage_gaps",
            [CoverageGap(start_video_time=0.0, end_video_time=1.0, duration=1.0)],
        ),
        ("coverage_summary", {"death_detection": "not_run"}),
        ("end_reason", "match_end"),
        ("end_time_observed", True),
        ("observations", {"deaths": 9}),
    ],
)
def test_verify_evidence_linkage_rejects_tampered_interval_field(
    field: str, bad_value: Any
) -> None:
    tl, payload = _sample_timeline_and_payload()
    idx = next(
        i
        for i, e in enumerate(payload.entries)
        if e.kind == "continuity_interval" and e.dimension == "zone_control"
    )
    target = payload.entries[idx]
    tampered = payload.model_copy(
        update={
            "entries": [
                target.model_copy(update={field: bad_value}) if i == idx else e
                for i, e in enumerate(payload.entries)
            ]
        }
    )
    with pytest.raises(TimelinePayloadError) as exc_info:
        verify_evidence_linkage(tampered, tl)
    msg = str(exc_info.value)
    assert target.alias in msg
    assert field in msg


def test_verify_evidence_linkage_rejects_unauthorized_or_missing_record() -> None:
    tl, payload = _sample_timeline_and_payload()
    target = payload.entries[0]
    # Mark authoritative record unauthorized without recompiling payload.
    unauth_events = [
        ev.model_copy(update={"authorized": False})
        if ev.evidence_alias == target.alias
        else ev
        for ev in tl.events
    ]
    tl_unauth = tl.model_copy(update={"events": unauth_events})
    with pytest.raises(TimelinePayloadError, match=f"{target.alias}.*authorized"):
        verify_evidence_linkage(payload, tl_unauth)

    # Remove authoritative record while keeping evidence_map entry.
    tl_missing = tl.model_copy(
        update={"events": [ev for ev in tl.events if ev.evidence_alias != target.alias]}
    )
    with pytest.raises(TimelinePayloadError, match=f"{target.alias}.*missing"):
        verify_evidence_linkage(payload, tl_missing)


@pytest.mark.parametrize(
    "bad_scenario",
    [
        {"scenario_id": "s1", "evidence_ids": ["x"]},
        {"scenario_id": "s1", "evidence_id_pool": ["x"]},
        {"scenario_id": "s1", "evidence_indexes": [0, 1]},
        {"scenario_id": "s1", "source_frames": ["f1"]},
        {"scenario_id": "s1", "snapshot_times": [1.0]},
        {"scenario_id": "s1", "event_keys": ["k1"]},
        {"scenario_id": "s1", "provenance": {"evidence_ids": []}},
        {"scenario_id": "s1", "death_episode": {"evidence_ids": []}},
    ],
)
def test_compile_timeline_payload_rejects_raw_bookkeeping_in_scenarios(
    bad_scenario: dict[str, Any],
) -> None:
    tl = compile_match_timeline(TimelineSources(analysis_id="sc-guard"))
    with pytest.raises(TimelinePayloadError, match="forbidden raw bookkeeping key"):
        compile_timeline_payload(tl, scenarios=[bad_scenario])


def test_build_match_coaching_context_projects_scenarios_compactly(
    tmp_path: Path,
) -> None:
    """Scenario projection strips raw collections while keeping validation fields."""
    d = tmp_path / "run"
    d.mkdir()
    aid = "a" * 64
    manifest = {
        "schema_version": 1,
        "analysis": {
            "analysis_id": aid,
            "detector_versions": {},
            "vision_config_sha256": "v" * 64,
            "package_version": "0.2.0",
            "pipeline_version": "3.0.0",
            "git_sha": "0" * 7,
            "language": "en",
            "extraction_manifest_sha256": "",
            "video_identity": "b" * 64,
        },
        "extraction_manifest_path": "",
        "video_identity": "b" * 64,
        "video": {
            "analysis_height": 1080,
            "analysis_width": 1920,
            "original_height": 1080,
            "original_width": 1920,
            "source": "screen_capture",
            "source_determination": "default",
            "map_overlay_observability": "observable",
            "review_icon_detected": False,
        },
        "frame_results": [],
        "state_snapshots": [],
        "game_events": [],
    }
    (d / "vision_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    flow = GameFlow(
        analysis_id=aid,
        match=MatchDomain(
            domain_start=0.0,
            domain_end=None,
            battle_mode_id="splat_zones",
            stage_id="mahi_mahi_resort",
        ),
        sequences=[
            GameFlowSequence(
                kind="death_recovery",
                anchor_time=10.0,
                scenario_id="death_episode:10.000",
                event_keys=["death:10.000"],
                provenance=GameFlowProvenance(event_keys=["death:10.000"]),
            )
        ],
    )
    (d / "game_flow.json").write_text(flow.model_dump_json(), encoding="utf-8")
    raw_scenario_contexts = [
        {
            "scenario_id": "death_episode:10.000",
            "scenario_type": "death_episode",
            "evidence_ids": [f"{aid}:result:600:death:death@0.2.0:abc"],
            "source_frames": [f"{aid}:frame:600"],
            "snapshot_times": [10.0, 17.5, 20.0],
            "event_keys": ["death:10.000"],
            "timeline": [{"t": 10.0, "type": "DEATH"}],
            "players": {"samples": [{"t": 10.0, "ally": 4, "opp": 4}]},
            "special": {"readings": [{"t": 10.0, "fill": 0.5}]},
            "map": {"ink": {"observations": [{"t": 11.0}]}},
            "score": {"samples": []},
            "zone_control": {"samples": []},
            "death_episode": {
                "end_reason": "active_again",
                "death_time": 10.0,
                "respawn_time": 17.5,
                "active_again_time": 20.0,
                "death_to_respawn": 7.5,
                "death_to_active_again": 10.0,
                "numbers_state_at_death": "even",
                "is_first_death": True,
                "time_since_previous_splat": None,
                "seconds_since_roster_change": 2.0,
                "preceded_by_trade_candidate": False,
                "extra_unprojected_field": "must_be_dropped",
            },
            "relations": {
                "leads_to_death_episode_id": None,
                "follows_death_episode_id": None,
                "preceded_by_engagement_id": None,
                "next_engagement_id": "engagement:30.000",
                "extra_relation": "must_be_dropped",
            },
        }
    ]
    (d / "scenario_contexts.json").write_text(
        json.dumps(raw_scenario_contexts), encoding="utf-8"
    )
    ctx = build_match_coaching_context(
        d, min_usable_confidence=0.5, game_clock_max_lookup_gap_seconds=2.0
    )
    assert len(ctx.scenarios) == 1
    sc = ctx.scenarios[0]
    assert set(sc.keys()) == {
        "scenario_id",
        "death_episode",
        "relations",
        "preceded_by_trade_candidate",
    }
    assert sc["scenario_id"] == "death_episode:10.000"
    assert sc["death_episode"]["death_time"] == 10.0
    assert sc["death_episode"]["death_to_active_again"] == 10.0
    assert "extra_unprojected_field" not in sc["death_episode"]
    assert "extra_relation" not in sc["relations"]

    tl = compile_match_timeline(TimelineSources(analysis_id=aid))
    payload = compile_timeline_payload(tl, scenarios=ctx.scenarios)
    serialized = serialize_timeline_payload(payload)
    assert "evidence_ids" not in serialized
    assert "source_frames" not in serialized
    assert "snapshot_times" not in serialized
    assert "death_episode:10.000" in serialized
