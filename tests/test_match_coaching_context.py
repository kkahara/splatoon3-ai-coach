"""M4A deterministic match-coaching context tests."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import pytest
from pydantic import ValidationError

from splatoon3_ai_coach.analysis.game_flow.models import (
    AvailabilityRow,
    FacetVector,
    GameFlow,
    GameFlowProvenance,
    GameFlowSegment,
    GameFlowSequence,
    GameFlowSituation,
    IntervalEdge,
    MatchDomain,
)
from splatoon3_ai_coach.coach.match_context import ContextLimitation
from splatoon3_ai_coach.coach.match_context_build import (
    MatchContextBuildError,
    build_match_coaching_context,
    serialize_match_coaching_context,
)
from splatoon3_ai_coach.vision.models import AnalysisIdentity, VisionManifest


def _prov(**kwargs):
    return GameFlowProvenance(**kwargs)


def _flow(*, mode="rainmaker", sequences=None, situations=None, segments=None):
    return GameFlow(
        analysis_id="m4a-test",
        match=MatchDomain(
            domain_start=1.0,
            domain_end=100.0,
            domain_end_reason="clock_zero",
            battle_mode_id=mode,
            stage_id="stage-a",
        ),
        availability=[AvailabilityRow(kind="score", coaching_allowed=None)],
        segments=segments
        if segments is not None
        else [
            GameFlowSegment(
                track="player_lifecycle",
                state="alive",
                start=IntervalEdge(earliest=4.0, latest=4.0),
                end=IntervalEdge(earliest=8.0, latest=8.0),
                provenance=_prov(snapshot_times=[4.0], evidence_ids=["life-4"]),
            ),
            GameFlowSegment(
                track="player_lifecycle",
                state="dead",
                start=IntervalEdge(earliest=11.0, latest=11.0),
                end=IntervalEdge(earliest=12.0, latest=12.0),
                provenance=_prov(event_keys=["life-event-11"]),
            ),
            GameFlowSegment(
                track="rainmaker_possession",
                state="ally",
                start=IntervalEdge(earliest=2.0, latest=2.0),
                end=IntervalEdge(earliest=3.0, latest=3.0),
                provenance=_prov(event_keys=["objective-event"]),
            ),
        ],
        sequences=sequences
        if sequences is not None
        else [
            GameFlowSequence(
                kind="death_recovery",
                anchor_time=10.0,
                scenario_id="death-1",
                event_keys=["death-event-1"],
                provenance=_prov(event_keys=["death-event-1"], scenario_id="death-1"),
            ),
            GameFlowSequence(
                kind="splat_cluster",
                anchor_time=13.0,
                scenario_id="death-2",
                event_keys=["death-event-2"],
                provenance=_prov(event_keys=["death-event-2"], scenario_id="death-2"),
            ),
        ],
        situations=situations
        if situations is not None
        else [
            GameFlowSituation(
                anchor_time=5.0,
                facets=FacetVector(lifecycle="alive"),
                provenance=_prov(snapshot_times=[5.0], evidence_ids=["snap-5"]),
            ),
            GameFlowSituation(
                anchor_time=12.0,
                facets=FacetVector(lifecycle="dead"),
                provenance=_prov(snapshot_times=[12.0], evidence_ids=["snap-12"]),
            ),
        ],
    )


def _scenario(scenario_id: str, *, ink=None):
    return {
        "scenario_id": scenario_id,
        "death_episode": {
            "end_reason": "active_again",
            "death_time": 10.0,
            "respawn_time": 20.0,
            "active_again_time": 25.0,
            "death_to_respawn": 10.0,
            "death_to_active_again": 15.0,
            "numbers_state_at_death": "even",
            "is_first_death": True,
            "time_since_previous_splat": None,
            "seconds_since_roster_change": None,
            "preceded_by_trade_candidate": False,
        },
        "relations": {
            "leads_to_death_episode_id": None,
            "follows_death_episode_id": None,
            "preceded_by_engagement_id": None,
            "next_engagement_id": None,
        },
        "map": {"ink": ink or {"observations": [], "nearest_before_anchor": None}},
        # Inspection-only fields must never leak into the M4 context.
        "objective": {"secret": "must-not-copy"},
        "special": {"coaching_valid": False},
    }


def _empty_vision_manifest(analysis_id: str = "m4a-test") -> VisionManifest:
    return VisionManifest(
        analysis=AnalysisIdentity(
            analysis_id=analysis_id,
            package_version="test",
            vision_config_sha256="config-hash",
            video_identity="video-identity",
            language="en",
        ),
        video_identity="video-identity",
    )


def _write_case(
    directory: Path,
    flow: GameFlow,
    contexts=None,
    *,
    flow_bytes: bytes | None = None,
) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "game_flow.json").write_bytes(
        flow_bytes
        if flow_bytes is not None
        else json.dumps(
            flow.model_dump(mode="json", exclude_none=False),
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    )
    (directory / "scenario_contexts.json").write_text(
        json.dumps(
            contexts
            if contexts is not None
            else [_scenario("death-1"), _scenario("death-2")],
            ensure_ascii=False,
            separators=(",", ":"),
        ),
        encoding="utf-8",
    )
    (directory / "vision_manifest.json").write_text(
        _empty_vision_manifest(flow.analysis_id).model_dump_json(),
        encoding="utf-8",
    )


def _codes(context):
    return {item.code for item in context.limitations}


def test_identical_input_file_bytes_produce_identical_context_bytes(tmp_path):
    flow = _flow()
    first_dir, second_dir = tmp_path / "first", tmp_path / "second"
    _write_case(first_dir, flow)
    _write_case(second_dir, flow)

    first_bytes = serialize_match_coaching_context(
        build_match_coaching_context(first_dir)
    ).encode("utf-8")
    second_bytes = serialize_match_coaching_context(
        build_match_coaching_context(second_dir)
    ).encode("utf-8")

    assert (first_dir / "game_flow.json").read_bytes() == (
        second_dir / "game_flow.json"
    ).read_bytes()
    assert (first_dir / "scenario_contexts.json").read_bytes() == (
        second_dir / "scenario_contexts.json"
    ).read_bytes()
    assert first_bytes == second_bytes


def test_reversing_sequence_array_preserves_aliases_and_projected_order(tmp_path):
    first_flow = _flow()
    reversed_flow = first_flow.model_copy(
        update={"sequences": list(reversed(first_flow.sequences))}
    )
    first_dir, second_dir = tmp_path / "first", tmp_path / "reversed"
    _write_case(first_dir, first_flow)
    _write_case(second_dir, reversed_flow)

    first = build_match_coaching_context(first_dir)
    second = build_match_coaching_context(second_dir)

    assert [item.model_dump(mode="json") for item in first.evidence] == [
        item.model_dump(mode="json") for item in second.evidence
    ]
    assert first.segments == second.segments
    assert first.situations == second.situations
    assert first.sequences == second.sequences
    assert first.scenarios == second.scenarios
    assert (
        first.game_flow_sha256
        == hashlib.sha256((first_dir / "game_flow.json").read_bytes()).hexdigest()
    )
    assert (
        second.game_flow_sha256
        == hashlib.sha256((second_dir / "game_flow.json").read_bytes()).hexdigest()
    )
    assert first.game_flow_sha256 != second.game_flow_sha256
    assert serialize_match_coaching_context(first) != serialize_match_coaching_context(
        second
    )


def test_evidence_alias_order_uses_timestamp_then_source_rank(tmp_path):
    _write_case(tmp_path, _flow())
    context = build_match_coaching_context(tmp_path)

    assert [item.alias for item in context.evidence] == [f"E{i}" for i in range(1, 9)]
    assert [item.source for item in context.evidence] == [
        "segment",
        "situation",
        "sequence",
        "scenario",
        "segment",
        "situation",
        "sequence",
        "scenario",
    ]
    scenario_anchors = [
        item.anchor_time for item in context.evidence if item.source == "scenario"
    ]
    assert scenario_anchors == [10.0, 13.0]
    assert [item["scenario_id"] for item in context.scenarios] == ["death-1", "death-2"]


def test_two_sequences_for_same_scenario_produce_two_scenario_records(tmp_path):
    flow = _flow()
    duplicate_sequence = flow.sequences[0].model_copy(update={"anchor_time": 15.0})
    flow = flow.model_copy(
        update={"sequences": [flow.sequences[0], flow.sequences[1], duplicate_sequence]}
    )
    _write_case(tmp_path, flow)

    context = build_match_coaching_context(tmp_path)
    duplicate_scenarios = [
        item for item in context.scenarios if item["scenario_id"] == "death-1"
    ]
    duplicate_refs = [
        item
        for item in context.evidence
        if item.source == "scenario" and item.scenario_id == "death-1"
    ]
    assert len(duplicate_scenarios) == 2
    assert [item.anchor_time for item in duplicate_refs] == [10.0, 15.0]


def test_dangling_scenario_id_fails_context_build(tmp_path):
    _write_case(tmp_path, _flow(), contexts=[])
    with pytest.raises(MatchContextBuildError, match="missing scenario_id"):
        build_match_coaching_context(tmp_path)


def test_duplicate_scenario_context_ids_fail_instead_of_overwriting(tmp_path):
    _write_case(
        tmp_path,
        _flow(),
        contexts=[_scenario("death-1"), _scenario("death-1"), _scenario("death-2")],
    )
    with pytest.raises(MatchContextBuildError, match="duplicate scenario_id"):
        build_match_coaching_context(tmp_path)


def test_unauthorized_track_is_omitted_and_reported(tmp_path):
    _write_case(tmp_path, _flow())
    context = build_match_coaching_context(tmp_path)

    assert all(item["track"] != "rainmaker_possession" for item in context.segments)
    limitation = next(
        item for item in context.limitations if item.code == "track_not_authorized"
    )
    assert "rainmaker_possession" in limitation.note


def test_non_zones_resets_facets_for_omitted_objective_tracks(tmp_path):
    flow = _flow(
        situations=[
            GameFlowSituation(
                anchor_time=5.0,
                facets=FacetVector(
                    zone_control="ally_control",
                    zone_control_quality="observed",
                    remaining_count_differential=2,
                    progress="progress",
                ),
                provenance=_prov(snapshot_times=[5.0], evidence_ids=["snap-5"]),
            )
        ]
    )
    _write_case(tmp_path, flow)
    context = build_match_coaching_context(tmp_path)

    facets = context.situations[0]["facets"]
    assert facets["zone_control"] == "unknown"
    assert facets["zone_control_quality"] == "unknown"
    assert facets["remaining_count_differential"] is None
    assert facets["progress"] == "unknown"


def test_splat_zones_preserves_allowed_progress_facets_without_segment(tmp_path):
    flow = _flow(
        mode="splat_zones",
        situations=[
            GameFlowSituation(
                anchor_time=5.0,
                facets=FacetVector(progress="progress"),
                provenance=_prov(snapshot_times=[5.0], evidence_ids=["snap-5"]),
            )
        ],
    )
    _write_case(tmp_path, flow)
    context = build_match_coaching_context(tmp_path)

    assert context.situations[0]["facets"]["progress"] == "progress"
    assert "progress_not_supplied" not in _codes(context)


def test_progress_not_supplied_when_all_included_facets_are_unknown(tmp_path):
    _write_case(tmp_path, _flow(mode="splat_zones"))
    context = build_match_coaching_context(tmp_path)
    assert "progress_not_supplied" in _codes(context)


def test_score_availability_requires_zones_and_a_differential(tmp_path):
    flow = _flow(
        mode="splat_zones",
        situations=[
            GameFlowSituation(
                anchor_time=5.0,
                facets=FacetVector(remaining_count_differential=1),
                provenance=_prov(snapshot_times=[5.0], evidence_ids=["score-5"]),
            )
        ],
    )
    _write_case(tmp_path, flow)
    context = build_match_coaching_context(tmp_path)
    assert [row["kind"] for row in context.availability] == ["score"]

    non_zones_dir = tmp_path / "non-zones"
    _write_case(
        non_zones_dir,
        flow.model_copy(
            update={
                "match": flow.match.model_copy(update={"battle_mode_id": "rainmaker"})
            }
        ),
    )
    non_zones = build_match_coaching_context(non_zones_dir)
    assert non_zones.availability == []


def test_map_ink_is_only_reported_as_a_limitation_and_never_copied(tmp_path):
    contexts = [
        _scenario(
            "death-1",
            ink={
                "observations": [{"video_time": 9.0, "ink_fraction": 0.5}],
                "nearest_before_anchor": None,
            },
        ),
        _scenario("death-2"),
    ]
    _write_case(tmp_path, _flow(), contexts=contexts)
    context = build_match_coaching_context(tmp_path)

    assert "map_ink_not_in_context" in _codes(context)
    assert all(
        "map" not in item and "objective" not in item and "special" not in item
        for item in context.scenarios
    )


def test_context_requires_nonempty_analysis_id(tmp_path):
    flow = _flow().model_copy(update={"analysis_id": " "})
    _write_case(tmp_path, flow)
    with pytest.raises(MatchContextBuildError, match="no analysis_id"):
        build_match_coaching_context(tmp_path)


def test_evidence_reference_requires_primary_provenance():
    with pytest.raises(ValidationError):
        from splatoon3_ai_coach.coach.match_context import EvidenceRef

        EvidenceRef(alias="E1", source="segment")


def test_limitation_codes_are_closed():
    with pytest.raises(ValidationError):
        ContextLimitation(code="invented_code", note="not allowed")


def test_nonfinite_segment_timestamp_sorts_after_all_finite_evidence(tmp_path):
    finite_segment = GameFlowSegment(
        track="player_lifecycle",
        state="alive",
        start=IntervalEdge(earliest=4.0, latest=4.0),
        end=IntervalEdge(earliest=8.0, latest=8.0),
        provenance=_prov(snapshot_times=[4.0], evidence_ids=["finite"]),
    )
    nonfinite_segment = GameFlowSegment(
        track="player_lifecycle",
        state="unknown",
        start=IntervalEdge(earliest=math.inf, latest=math.inf),
        end=IntervalEdge(earliest=math.inf, latest=math.inf),
        provenance=_prov(event_keys=["nonfinite"]),
    )
    flow = _flow(segments=[finite_segment, nonfinite_segment])
    _write_case(tmp_path, flow)

    context = build_match_coaching_context(tmp_path)
    assert context.evidence[-1].source == "segment"
    assert context.evidence[-1].start_earliest == math.inf
    assert [item["state"] for item in context.segments] == ["alive", "unknown"]


def test_missing_evidence_limitations_are_reported_without_filling_values(tmp_path):
    flow = _flow().model_copy(
        update={
            "match": MatchDomain(
                domain_start=None,
                domain_end=None,
                domain_end_reason=None,
                battle_mode_id=None,
                stage_id=None,
            ),
            "availability": [AvailabilityRow(kind="score", coaching_allowed=None)],
        }
    )
    _write_case(tmp_path, flow)
    context = build_match_coaching_context(tmp_path)

    codes = _codes(context)
    assert {
        "match_result_unavailable",
        "phases_unavailable",
        "coaching_allowed_unset",
        "knowledge_pack_empty",
        "progress_not_supplied",
        "mode_unresolved",
        "domain_end_unobserved",
    }.issubset(codes)
    assert context.battle_mode_id is None
    assert context.stage_id is None
    assert context.match["domain_end"] is None
    assert context.knowledge == []
    assert context.knowledge_pack_sha256 is None


def test_coaching_allowed_unset_is_not_reported_when_a_flag_is_set(tmp_path):
    flow = _flow().model_copy(
        update={"availability": [AvailabilityRow(kind="score", coaching_allowed=False)]}
    )
    _write_case(tmp_path, flow)
    context = build_match_coaching_context(tmp_path)
    assert "coaching_allowed_unset" not in _codes(context)


def test_same_timestamp_uses_source_rank_then_canonical_record(tmp_path):
    segments = [
        GameFlowSegment(
            track="player_lifecycle",
            state="zebra",
            start=IntervalEdge(earliest=10.0, latest=10.0),
            end=IntervalEdge(earliest=10.0, latest=10.0),
            provenance=_prov(event_keys=["z"]),
        ),
        GameFlowSegment(
            track="player_lifecycle",
            state="alpha",
            start=IntervalEdge(earliest=10.0, latest=10.0),
            end=IntervalEdge(earliest=10.0, latest=10.0),
            provenance=_prov(event_keys=["a"]),
        ),
    ]
    flow = _flow(
        segments=segments,
        situations=[
            GameFlowSituation(
                anchor_time=10.0,
                facets=FacetVector(),
                provenance=_prov(snapshot_times=[10.0]),
            )
        ],
        sequences=[
            GameFlowSequence(
                kind="death_recovery",
                anchor_time=10.0,
                scenario_id="death-1",
                event_keys=["death"],
                provenance=_prov(event_keys=["death"], scenario_id="death-1"),
            )
        ],
    )
    _write_case(tmp_path, flow)

    context = build_match_coaching_context(tmp_path)
    assert [item.source for item in context.evidence] == [
        "segment",
        "segment",
        "situation",
        "sequence",
        "scenario",
    ]
    assert [item["state"] for item in context.segments] == ["alpha", "zebra"]


def test_objective_exchange_sequence_is_not_projected(tmp_path):
    flow = _flow(
        sequences=[
            GameFlowSequence(
                kind="objective_exchange",
                anchor_time=7.0,
                scenario_id=None,
                event_keys=["exchange"],
                provenance=_prov(event_keys=["exchange"]),
            )
        ]
    )
    _write_case(tmp_path, flow)

    context = build_match_coaching_context(tmp_path)
    assert context.sequences == []
    assert all(item.source != "sequence" for item in context.evidence)
    assert all(item.source != "scenario" for item in context.evidence)
