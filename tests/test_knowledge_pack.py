"""M4B Rainmaker knowledge selection."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import yaml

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
from splatoon3_ai_coach.coach.match_context_build import (
    MatchContextBuildError,
    build_match_coaching_context,
    serialize_match_coaching_context,
)
from splatoon3_ai_coach.vision.models import AnalysisIdentity, VisionManifest


def _flow(mode: str = "rainmaker") -> GameFlow:
    provenance = GameFlowProvenance(event_keys=["death-1"], scenario_id="death-1")
    return GameFlow(
        analysis_id="m4b-test",
        match=MatchDomain(
            domain_start=1.0,
            domain_end=100.0,
            domain_end_reason="clock_zero",
            battle_mode_id=mode,
            stage_id="stage-a",
        ),
        availability=[AvailabilityRow(kind="score", coaching_allowed=None)],
        segments=[
            GameFlowSegment(
                track="player_lifecycle",
                state="alive",
                start=IntervalEdge(earliest=4.0, latest=4.0),
                end=IntervalEdge(earliest=8.0, latest=8.0),
                provenance=GameFlowProvenance(
                    snapshot_times=[4.0], evidence_ids=["life-4"]
                ),
            )
        ],
        sequences=[
            GameFlowSequence(
                kind="death_recovery",
                anchor_time=10.0,
                scenario_id="death-1",
                event_keys=["death-1"],
                provenance=provenance,
            )
        ],
        situations=[
            GameFlowSituation(
                anchor_time=5.0,
                facets=FacetVector(lifecycle="alive"),
                provenance=GameFlowProvenance(
                    snapshot_times=[5.0], evidence_ids=["snap-5"]
                ),
            )
        ],
    )


def _entry(**overrides: object) -> dict[str, object]:
    entry: dict[str, object] = {
        "id": "rainmaker.regroup",
        "title": "Regroup",
        "mode": "rainmaker",
        "status": "accepted",
        "principle": "Reset after a death before the next push.",
        "situation": "The local player has just died.",
        "sequence_or_transition": "death_recovery",
        "evidence_kinds": ["player_lifecycle", "roster"],
        "evidence_needed_to_apply": "A death sequence.",
        "cannot_be_concluded": "The death was caused by positioning.",
    }
    entry.update(overrides)
    return entry


def _write(directory: Path, pack: dict[str, object], *, mode: str = "rainmaker") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    flow = _flow(mode)
    (directory / "game_flow.json").write_text(
        flow.model_dump_json(),
        encoding="utf-8",
    )
    (directory / "scenario_contexts.json").write_text(
        '[{"scenario_id":"death-1","death_episode":{"end_reason":"active_again"},'
        '"relations":{}}]',
        encoding="utf-8",
    )
    (directory / "vision_manifest.json").write_text(
        VisionManifest(
            analysis=AnalysisIdentity(
                analysis_id=flow.analysis_id,
                package_version="test",
                vision_config_sha256="config-hash",
                video_identity="video-identity",
                language="en",
            ),
            video_identity="video-identity",
        ).model_dump_json(),
        encoding="utf-8",
    )
    pack_path = directory / "rainmaker.yaml"
    pack_path.write_text(yaml.safe_dump(pack), encoding="utf-8")
    return pack_path


def _ids(directory: Path, pack_path: Path) -> list[str]:
    context = build_match_coaching_context(directory, knowledge_pack=pack_path)
    return [item.id for item in context.knowledge]


def test_accepted_rainmaker_entry_is_selected_and_hashed(tmp_path: Path) -> None:
    pack_path = _write(tmp_path, {"entries": [_entry()]})
    context = build_match_coaching_context(tmp_path, knowledge_pack=pack_path)

    assert [item.id for item in context.knowledge] == ["rainmaker.regroup"]
    assert context.knowledge[0].evidence_kinds == ["player_lifecycle", "roster"]
    assert "contributors" not in context.knowledge[0].model_dump()
    assert (
        context.knowledge_pack_sha256
        == hashlib.sha256(pack_path.read_bytes()).hexdigest()
    )
    assert "knowledge_pack_empty" not in {item.code for item in context.limitations}


def test_non_accepted_and_other_modes_are_not_selected(tmp_path: Path) -> None:
    pack_path = _write(
        tmp_path,
        {
            "entries": [
                _entry(),
                _entry(id="rainmaker.blocked", status="blocked_on_evidence"),
                _entry(id="rainmaker.engineer", status="engineering_proposed"),
                _entry(id="splat_zones.hold", mode="splat_zones"),
            ]
        },
    )

    assert _ids(tmp_path, pack_path) == ["rainmaker.regroup"]


def test_all_mode_entry_is_selected_for_rainmaker(tmp_path: Path) -> None:
    pack_path = _write(
        tmp_path,
        {"entries": [_entry(id="all.reset", mode="all")]},
    )

    assert _ids(tmp_path, pack_path) == ["all.reset"]


def test_disallowed_evidence_kinds_are_not_selected(tmp_path: Path) -> None:
    pack_path = _write(
        tmp_path,
        {
            "entries": [
                _entry(
                    id="rainmaker.carry",
                    evidence_kinds=["player_lifecycle", "rainmaker_possession"],
                ),
                _entry(id="rainmaker.ink", evidence_kinds=["map_ink"]),
            ]
        },
    )
    context = build_match_coaching_context(tmp_path, knowledge_pack=pack_path)

    assert context.knowledge == []
    assert "knowledge_pack_empty" in {item.code for item in context.limitations}
    assert (
        context.knowledge_pack_sha256
        == hashlib.sha256(pack_path.read_bytes()).hexdigest()
    )


def test_injected_order_follows_id_while_file_bytes_change_the_hash(
    tmp_path: Path,
) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    entries = [
        _entry(id="rainmaker.b"),
        _entry(id="rainmaker.a"),
    ]
    first_pack = _write(first, {"entries": entries})
    second_pack = _write(second, {"entries": list(reversed(entries))})
    first_context = build_match_coaching_context(first, knowledge_pack=first_pack)
    second_context = build_match_coaching_context(second, knowledge_pack=second_pack)

    assert [item.id for item in first_context.knowledge] == [
        "rainmaker.a",
        "rainmaker.b",
    ]
    assert [item.id for item in second_context.knowledge] == [
        "rainmaker.a",
        "rainmaker.b",
    ]
    assert first_context.knowledge_pack_sha256 != second_context.knowledge_pack_sha256
    assert serialize_match_coaching_context(first_context) != (
        serialize_match_coaching_context(second_context)
    )


def test_zone_kind_is_selected_only_for_splat_zones(tmp_path: Path) -> None:
    entry = _entry(
        id="all.zone",
        mode="all",
        evidence_kinds=["zone_control"],
    )
    rainmaker = tmp_path / "rainmaker"
    zones = tmp_path / "zones"
    rainmaker_pack = _write(rainmaker, {"entries": [entry]})
    zones_pack = _write(zones, {"entries": [entry]}, mode="splat_zones")

    assert _ids(rainmaker, rainmaker_pack) == []
    assert _ids(zones, zones_pack) == ["all.zone"]


def test_duplicate_id_and_invalid_yaml_fail(tmp_path: Path) -> None:
    duplicate = _write(
        tmp_path / "duplicate",
        {"entries": [_entry(), _entry(title="Again")]},
    )
    invalid = tmp_path / "invalid"
    _write(invalid, {"entries": []})
    (invalid / "rainmaker.yaml").write_text("entries: [", encoding="utf-8")

    with pytest.raises(MatchContextBuildError, match="duplicate id"):
        build_match_coaching_context(tmp_path / "duplicate", knowledge_pack=duplicate)
    with pytest.raises(MatchContextBuildError, match="not valid UTF-8 YAML"):
        build_match_coaching_context(invalid, knowledge_pack=invalid / "rainmaker.yaml")


def test_missing_explicit_pack_fails_and_default_pack_is_empty(tmp_path: Path) -> None:
    _write(tmp_path, {"entries": []})
    with pytest.raises(MatchContextBuildError, match="knowledge pack is missing"):
        build_match_coaching_context(tmp_path, knowledge_pack=tmp_path / "absent.yaml")

    bare = tmp_path / "bare"
    _write(bare, {"entries": []})
    context = build_match_coaching_context(bare)
    assert context.knowledge == []
    assert context.knowledge_pack_sha256 is None
