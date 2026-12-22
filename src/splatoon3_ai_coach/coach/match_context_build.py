"""Deterministic M4A projection from persisted analysis artifacts."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from splatoon3_ai_coach.analysis.game_flow.models import GameFlow
from splatoon3_ai_coach.analysis.match_bounds import before_match_end, match_end_time
from splatoon3_ai_coach.coach.game_clock import GameClock, build_game_clock
from splatoon3_ai_coach.coach.knowledge_pack import (
    KnowledgePackError,
    select_knowledge,
)
from splatoon3_ai_coach.coach.match_context import (
    CONTEXT_SCHEMA_VERSION,
    PROMPT_VERSION,
    EvidenceGameClock,
    EvidenceRef,
    MatchCoachingContext,
)
from splatoon3_ai_coach.exceptions import ManifestError
from splatoon3_ai_coach.media.vision_manifest import load_vision_manifest

GAME_FLOW_FILENAME = "game_flow.json"
SCENARIO_CONTEXTS_FILENAME = "scenario_contexts.json"

_INCLUDED_TRACKS = {
    "player_lifecycle",
    "roster",
    "special_gauge",
    "low_ink",
    "map_overlay",
}
_ZONES_TRACKS = {"zone_control", "objective_progress"}
_UNAUTHORIZED_TRACKS = {"tower_control", "rainmaker_possession", "clam_basket"}
_INCLUDED_SEQUENCE_KINDS = {"death_recovery", "splat_cluster"}
_SOURCE_RANK = {"segment": 0, "situation": 1, "sequence": 2, "scenario": 3}
_SCENARIO_DEATH_FIELDS = (
    "end_reason",
    "death_time",
    "respawn_time",
    "active_again_time",
    "death_to_respawn",
    "death_to_active_again",
    "numbers_state_at_death",
    "is_first_death",
    "time_since_previous_splat",
    "seconds_since_roster_change",
)
_RELATION_FIELDS = (
    "leads_to_death_episode_id",
    "follows_death_episode_id",
    "preceded_by_engagement_id",
    "next_engagement_id",
)


class MatchContextBuildError(ValueError):
    """Persisted artifacts cannot produce a valid M4A context."""


def canonical_json_bytes(value: Any) -> bytes:
    """Canonical UTF-8 JSON with the Game Flow serialization settings."""
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        + "\n"
    ).encode("utf-8")


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise MatchContextBuildError(f"{path.name} is not valid UTF-8 JSON") from exc


def _usable_timestamp(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def _canonical_record(record: dict[str, Any]) -> str:
    return canonical_json_bytes(record).decode("utf-8")


def _validate_timestamp_types(payload: dict[str, Any]) -> None:
    """Reject JSON booleans/strings where the Game Flow schema expects times."""
    collections = (
        ("segments", "start", "earliest"),
        ("situations", None, "anchor_time"),
        ("sequences", None, "anchor_time"),
    )
    for collection, parent, field in collections:
        rows = payload.get(collection)
        if not isinstance(rows, list):
            continue  # GameFlow validation below reports the malformed collection.
        for item in rows:
            if not isinstance(item, dict):
                continue  # GameFlow validation below reports the malformed record.
            timestamp_owner = item.get(parent) if parent else item
            if not isinstance(timestamp_owner, dict):
                continue  # GameFlow validation below reports the malformed edge.
            value = timestamp_owner.get(field)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise MatchContextBuildError(
                    f"game_flow.json has a nonnumeric {collection} timestamp"
                )


def _provenance(record: dict[str, Any]) -> dict[str, Any]:
    value = record.get("provenance")
    return value if isinstance(value, dict) else {}


def _project_provenance(
    provenance: dict[str, Any],
    *,
    event_keys: set[str],
    snapshot_times: set[float],
    evidence_ids: set[str],
    scenario_ids: set[str],
) -> dict[str, Any]:
    projected = {
        "event_keys": [v for v in provenance.get("event_keys", []) if v in event_keys],
        "snapshot_times": [
            v for v in provenance.get("snapshot_times", []) if v in snapshot_times
        ],
        "evidence_ids": [
            v for v in provenance.get("evidence_ids", []) if v in evidence_ids
        ],
    }
    scenario_id = provenance.get("scenario_id")
    projected["scenario_id"] = scenario_id if scenario_id in scenario_ids else None
    return projected


def _scenario_projection(raw: dict[str, Any], scenario_id: str) -> dict[str, Any]:
    death = raw.get("death_episode")
    death = death if isinstance(death, dict) else {}
    relations = raw.get("relations")
    relations = relations if isinstance(relations, dict) else {}
    return {
        "scenario_id": scenario_id,
        "death_episode": {
            key: death[key] for key in _SCENARIO_DEATH_FIELDS if key in death
        }
        if raw.get("death_episode") is not None
        else None,
        "relations": {
            key: relations[key] for key in _RELATION_FIELDS if key in relations
        },
        "preceded_by_trade_candidate": (
            death.get("preceded_by_trade_candidate")
            if "preceded_by_trade_candidate" in death
            else None
        ),
    }


def _resolve_clock_settings(
    *,
    min_usable_confidence: float | None,
    game_clock_max_lookup_gap_seconds: float | None,
) -> tuple[float, float]:
    """Resolve timer confidence and lookup gap from the loaded AppConfig."""
    if (
        min_usable_confidence is not None
        and game_clock_max_lookup_gap_seconds is not None
    ):
        return min_usable_confidence, game_clock_max_lookup_gap_seconds
    from splatoon3_ai_coach.config import load_config
    from splatoon3_ai_coach.config.paths import default_config_path

    app_config = load_config(default_config_path())
    confidence = (
        min_usable_confidence
        if min_usable_confidence is not None
        else app_config.vision.timer.min_usable_confidence
    )
    gap = (
        game_clock_max_lookup_gap_seconds
        if game_clock_max_lookup_gap_seconds is not None
        else app_config.coach.game_clock_max_lookup_gap_seconds
    )
    return confidence, gap


def _load_match_game_clock(
    analysis_dir: Path, *, min_usable_confidence: float
) -> GameClock:
    """Build a MATCH_END-truncated GameClock from the stored vision manifest.

    Raises ``MatchContextBuildError`` when the manifest is missing or invalid.
    """
    try:
        manifest = load_vision_manifest(analysis_dir)
    except ManifestError as exc:
        raise MatchContextBuildError(str(exc)) from exc
    match_end = match_end_time(manifest.game_events)
    return build_game_clock(
        before_match_end(
            manifest.frame_results, lambda item: item.timestamp, match_end
        ),
        min_usable_confidence=min_usable_confidence,
    )


def _attach_game_clock(
    ref: EvidenceRef,
    clock: GameClock,
    *,
    max_gap_seconds: float,
) -> EvidenceRef:
    """Attach optional observed game clock via ``GameClock.at`` only.

    Lookup uses ``anchor_time`` when set, else ``start_earliest``. Missing
    lookup time or a null ``at`` result leaves ``game_clock`` as None. Never
    invents remaining time from video timestamps.
    """
    if ref.anchor_time is not None:
        lookup = float(ref.anchor_time)
    elif ref.start_earliest is not None:
        lookup = float(ref.start_earliest)
    else:
        return ref
    observation = clock.at(lookup, max_gap_seconds=max_gap_seconds)
    if observation is None:
        return ref
    return ref.model_copy(
        update={
            "game_clock": EvidenceGameClock(
                seconds_remaining=observation.seconds_remaining,
                display=observation.display,
                observation_video_time=observation.video_time,
                gap_seconds=abs(observation.video_time - lookup),
                source="timer_detection",
            )
        }
    )


def build_match_coaching_context(
    analysis_dir: Path,
    *,
    knowledge_pack: Path | None = None,
    min_usable_confidence: float | None = None,
    game_clock_max_lookup_gap_seconds: float | None = None,
) -> MatchCoachingContext:
    """Build the match context from stored analysis and the Rainmaker pack.

    No detector, fusion, LLM call, or scenario recomputation is performed here.
    A missing default knowledge pack selects no entries. Timer confidence and
    lookup gap resolve through the loaded AppConfig (same boundary as unit_v1).
    """
    analysis_dir = Path(analysis_dir)
    confidence, max_gap = _resolve_clock_settings(
        min_usable_confidence=min_usable_confidence,
        game_clock_max_lookup_gap_seconds=game_clock_max_lookup_gap_seconds,
    )
    clock = _load_match_game_clock(
        analysis_dir, min_usable_confidence=confidence
    )
    flow_path = analysis_dir / GAME_FLOW_FILENAME
    contexts_path = analysis_dir / SCENARIO_CONTEXTS_FILENAME
    flow_bytes = flow_path.read_bytes()
    try:
        flow_payload = json.loads(flow_bytes.decode("utf-8"))
        if not isinstance(flow_payload, dict):
            raise MatchContextBuildError("game_flow.json must contain an object")
        _validate_timestamp_types(flow_payload)
        flow = GameFlow.model_validate(flow_payload)
    except (UnicodeDecodeError, json.JSONDecodeError, ValidationError) as exc:
        raise MatchContextBuildError("game_flow.json is invalid") from exc
    if not flow.analysis_id or not flow.analysis_id.strip():
        raise MatchContextBuildError("game_flow.json has no analysis_id")

    scenario_payload = _read_json(contexts_path)
    if not isinstance(scenario_payload, list):
        raise MatchContextBuildError("scenario_contexts.json must contain a list")
    scenario_by_id: dict[str, dict[str, Any]] = {}
    for item in scenario_payload:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("scenario_id"), str)
            or not item["scenario_id"].strip()
        ):
            raise MatchContextBuildError("scenario context has no valid scenario_id")
        scenario_id = item["scenario_id"]
        if scenario_id in scenario_by_id:
            raise MatchContextBuildError(
                f"scenario_contexts.json contains duplicate scenario_id {scenario_id!r}"
            )
        scenario_by_id[scenario_id] = item

    mode = flow.match.battle_mode_id
    is_zones = mode == "splat_zones"

    segments: list[dict[str, Any]] = []
    unauthorized_tracks: set[str] = set()
    for segment in flow.segments:
        track = segment.track
        if track in _UNAUTHORIZED_TRACKS:
            unauthorized_tracks.add(track)
            continue
        if track in _INCLUDED_TRACKS or (is_zones and track in _ZONES_TRACKS):
            segments.append(segment.model_dump(mode="json", exclude_none=False))

    sequences: list[dict[str, Any]] = []
    scenario_projections: list[tuple[dict[str, Any], float | None]] = []
    for sequence in flow.sequences:
        if sequence.kind not in _INCLUDED_SEQUENCE_KINDS:
            continue
        projected = sequence.model_dump(mode="json", exclude_none=False)
        sequences.append(projected)
        if sequence.scenario_id is not None:
            raw = scenario_by_id.get(sequence.scenario_id)
            if raw is None:
                raise MatchContextBuildError(
                    f"Game Flow sequence references missing scenario_id "
                    f"{sequence.scenario_id!r}"
                )
            scenario_projections.append(
                (_scenario_projection(raw, sequence.scenario_id), sequence.anchor_time)
            )

    situations: list[dict[str, Any]] = []
    for situation in flow.situations:
        projected = situation.model_dump(mode="json", exclude_none=False)
        facets = projected["facets"]
        if not is_zones:
            facets["zone_control"] = "unknown"
            facets["zone_control_quality"] = "unknown"
            facets["remaining_count_differential"] = None
            facets["progress"] = "unknown"
        situations.append(projected)

    # The contract only authorizes score availability when a Splat Zones
    # situation already carries a differential. Never derive or recompute it.
    score_available = is_zones and any(
        item["facets"].get("remaining_count_differential") is not None
        for item in situations
    )
    availability = []
    if score_available:
        availability = [
            row.model_dump(mode="json", exclude_none=False)
            for row in flow.availability
            if row.kind == "score"
        ]

    # Provenance is retained only when its referenced evidence survives the
    # authorized projection.
    all_records: list[tuple[str, dict[str, Any], float | None]] = []
    for item in segments:
        timestamp = _usable_timestamp(item.get("start", {}).get("earliest"))
        all_records.append(("segment", item, timestamp))
    for item in situations:
        timestamp = _usable_timestamp(item.get("anchor_time"))
        all_records.append(("situation", item, timestamp))
    for item in sequences:
        timestamp = _usable_timestamp(item.get("anchor_time"))
        all_records.append(("sequence", item, timestamp))
    for item, anchor in scenario_projections:
        all_records.append(("scenario", item, _usable_timestamp(anchor)))

    event_keys: set[str] = set()
    snapshot_times: set[float] = set()
    evidence_ids: set[str] = set()
    scenario_ids = {
        item.get("scenario_id")
        for source, item, _timestamp in all_records
        if source == "sequence" and item.get("scenario_id") is not None
    }
    for _, item, _ in all_records:
        prov = _provenance(item)
        event_keys.update(v for v in prov.get("event_keys", []) if isinstance(v, str))
        snapshot_times.update(
            v for v in prov.get("snapshot_times", []) if isinstance(v, (int, float))
        )
        evidence_ids.update(v for v in prov.get("evidence_ids", []) if isinstance(v, str))
    # Sequence and scenario projections have a direct scenario reference even
    # if Game Flow provenance does not repeat it.
    for _, item, _ in all_records:
        prov = _provenance(item)
        if prov:
            item["provenance"] = _project_provenance(
                prov,
                event_keys=event_keys,
                snapshot_times=snapshot_times,
                evidence_ids=evidence_ids,
                scenario_ids=scenario_ids,
            )

    # Sort by the timestamp defined for each source, then source rank, then
    # canonical JSON. Missing/non-finite timestamps sort after all finite ones.
    scenario_anchor_by_identity = {
        id(item): anchor for item, anchor in scenario_projections
    }
    sortable: list[tuple[float | None, int, str, str, dict[str, Any], float | None]] = []
    for source, record, timestamp in all_records:
        scenario_anchor = (
            scenario_anchor_by_identity[id(record)] if source == "scenario" else None
        )
        sortable.append(
            (
                timestamp,
                _SOURCE_RANK[source],
                _canonical_record(record),
                source,
                record,
                scenario_anchor,
            )
        )
    sortable.sort(
        key=lambda row: (
            row[0] is None,
            row[0] if row[0] is not None else 0.0,
            row[1],
            row[2],
        )
    )

    # Keep each projected collection in the same deterministic order as the
    # evidence alias sequence; input file order must not affect context bytes.
    segments = [row[4] for row in sortable if row[3] == "segment"]
    situations = [row[4] for row in sortable if row[3] == "situation"]
    sequences = [row[4] for row in sortable if row[3] == "sequence"]
    scenario_records = [row[4] for row in sortable if row[3] == "scenario"]

    evidence: list[EvidenceRef] = []
    for index, row in enumerate(sortable, start=1):
        source, record = row[3], row[4]
        prov = _provenance(record)
        track = record.get("track") if source == "segment" else None
        evidence_ref = EvidenceRef(
            alias=f"E{index}",
            source=source,
            track=track,
            anchor_time=(
                record.get("anchor_time")
                if source in {"situation", "sequence"}
                else row[5]
                if source == "scenario"
                else None
            ),
            start_earliest=(
                record.get("start", {}).get("earliest") if source == "segment" else None
            ),
            end_latest=(
                record.get("end", {}).get("latest") if source == "segment" else None
            ),
            state=record.get("state") if source == "segment" else None,
            scenario_id=record.get("scenario_id") or prov.get("scenario_id"),
            event_keys=list(prov.get("event_keys", [])),
            snapshot_times=list(prov.get("snapshot_times", [])),
            evidence_ids=list(prov.get("evidence_ids", [])),
        )
        if not (
            evidence_ref.event_keys
            or evidence_ref.scenario_id
            or evidence_ref.snapshot_times
            or evidence_ref.evidence_ids
        ):
            raise MatchContextBuildError(
                f"{source} evidence record has no primary provenance reference"
            )
        evidence.append(
            _attach_game_clock(
                evidence_ref, clock, max_gap_seconds=max_gap
            )
        )

    limitations: list[dict[str, str]] = [
        {
            "code": "match_result_unavailable",
            "note": "Match result is not present in the source artifacts.",
        },
        {"code": "phases_unavailable", "note": "Game Flow phases are empty."},
    ]
    try:
        knowledge, knowledge_pack_sha256 = select_knowledge(mode, knowledge_pack)
    except KnowledgePackError as exc:
        raise MatchContextBuildError(str(exc)) from exc
    if not knowledge:
        limitations.append(
            {
                "code": "knowledge_pack_empty",
                "note": "No accepted knowledge entry was selected.",
            }
        )
    if all(row.coaching_allowed is None for row in flow.availability):
        limitations.append(
            {
                "code": "coaching_allowed_unset",
                "note": "Game Flow availability authorization flags are null.",
            }
        )
    progress_unknown = all(
        item["facets"].get("progress") == "unknown" for item in situations
    )
    has_progress_segment = any(item["track"] == "objective_progress" for item in segments)
    if progress_unknown and not has_progress_segment:
        limitations.append(
            {
                "code": "progress_not_supplied",
                "note": "Progress observations were not supplied.",
            }
        )
    if unauthorized_tracks:
        limitations.append(
            {
                "code": "track_not_authorized",
                "note": "Omitted tracks: " + ", ".join(sorted(unauthorized_tracks)),
            }
        )
    if any(
        isinstance(item.get("map"), dict)
        and isinstance(item["map"].get("ink"), dict)
        and (
            bool(item["map"]["ink"].get("observations"))
            or item["map"]["ink"].get("nearest_before_anchor") is not None
        )
        for item in scenario_payload
    ):
        limitations.append(
            {
                "code": "map_ink_not_in_context",
                "note": "Map ink observations are deliberately excluded.",
            }
        )
    if mode is None:
        limitations.append({"code": "mode_unresolved", "note": "battle_mode_id is null."})
    if flow.match.domain_end is None:
        limitations.append(
            {"code": "domain_end_unobserved", "note": "domain_end is null."}
        )

    context = MatchCoachingContext(
        context_schema_version=CONTEXT_SCHEMA_VERSION,
        analysis_id=flow.analysis_id,
        battle_mode_id=mode,
        stage_id=flow.match.stage_id,
        game_flow_sha256=hashlib.sha256(flow_bytes).hexdigest(),
        knowledge_pack_sha256=knowledge_pack_sha256,
        prompt_version=PROMPT_VERSION,
        match=flow.match.model_dump(mode="json", exclude_none=False),
        availability=availability,
        segments=segments,
        sequences=sequences,
        situations=situations,
        scenarios=scenario_records,
        evidence=evidence,
        knowledge=knowledge,
        limitations=limitations,
    )
    return context


def serialize_match_coaching_context(context: MatchCoachingContext) -> str:
    """Serialize context in canonical JSON form, with one trailing newline."""
    payload = context.model_dump(mode="json", exclude_none=False)
    return canonical_json_bytes(payload).decode("utf-8")
