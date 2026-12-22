"""Compact deterministic LLM-facing coaching payload compiler (``timeline_v1``).

Converts a server-side ``MatchTimeline`` into a ``CompactTimelinePayload``
containing only chronological Significant Events, Continuity Intervals, compact
``E*`` aliases, observation basis, coverage, gated observations, linked
scenarios, knowledge, and limitations.

Never truncates events arbitrarily, never omits evidence silently, never emits
raw SHA-256 ``evidence_ids`` or integer index pools, and never expands
citations automatically.
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from splatoon3_ai_coach.analysis.timeline.models import (
    CompactTimelineEntry,
    CompactTimelinePayload,
    ContinuityInterval,
    EvidenceLink,
    MatchTimeline,
    SignificantEvent,
    TimelineLimitation,
)

# Canonical detector result IDs contain a 64-hex prefix + ":result:".
_RAW_EVIDENCE_ID_RE = re.compile(r"[0-9a-f]{64}:result:")

# Raw low-level bookkeeping keys that must never leak through scenario dicts.
_FORBIDDEN_SCENARIO_KEYS: frozenset[str] = frozenset(
    {
        "evidence_ids",
        "evidence_id_pool",
        "evidence_id_refs",
        "evidence_indexes",
        "source_frames",
        "snapshot_times",
        "event_keys",
        "provenance",
    }
)

_EVENT_LINKAGE_FIELDS: tuple[str, ...] = (
    "event_type",
    "category",
    "video_time",
    "state_before",
    "state_after",
    "basis",
    "reason",
    "scenario_id",
    "clock",
    "clock_seconds_remaining",
)

_INTERVAL_LINKAGE_FIELDS: tuple[str, ...] = (
    "dimension",
    "state",
    "start_video_time",
    "end_video_time",
    "duration",
    "quality",
    "basis",
    "coverage_status",
    "coverage_gaps",
    "coverage_summary",
    "end_reason",
    "end_time_observed",
    "start_certainty",
    "end_certainty",
    "start_clock",
    "start_clock_seconds_remaining",
    "end_clock",
    "end_clock_seconds_remaining",
    "observations",
)


class TimelinePayloadError(ValueError):
    """A timeline payload failed linkage or integrity verification."""


@dataclass(frozen=True)
class PayloadBudgetReport:
    """Section-by-section byte breakdown (and optional token estimate)."""

    total_bytes: int
    estimated_tokens: int
    tokenizer_method: str
    section_bytes: dict[str, int]
    entry_count: int
    event_count: int
    interval_count: int
    exceeds_budget: bool
    target_bytes: int | None
    notes: list[str]


def compile_timeline_payload(
    timeline: MatchTimeline,
    *,
    scenarios: Sequence[dict[str, Any]] = (),
    knowledge: Sequence[dict[str, Any]] = (),
    extra_limitations: Sequence[TimelineLimitation] = (),
) -> CompactTimelinePayload:
    """Compile an authorized, chronological ``CompactTimelinePayload``."""
    raw_entries: list[tuple[float, int, str, CompactTimelineEntry]] = []
    for ev in timeline.events:
        if not ev.authorized:
            continue
        raw_entries.append((ev.video_time, 0, ev.evidence_alias, _compact_event(ev)))
    for iv in timeline.intervals:
        if not iv.authorized:
            continue
        raw_entries.append(
            (iv.start_video_time, 1, iv.evidence_alias, _compact_interval(iv))
        )
    raw_entries.sort(key=lambda row: (row[0], row[1], row[2]))

    limitations = _merge_limitations(timeline.limitations, extra_limitations)
    ordered_scenarios = sorted(
        (copy.deepcopy(dict(item)) for item in scenarios),
        key=lambda item: str(item.get("scenario_id", "")),
    )
    _assert_no_forbidden_keys(ordered_scenarios, _FORBIDDEN_SCENARIO_KEYS, "scenarios")
    ordered_knowledge = sorted(
        (copy.deepcopy(dict(item)) for item in knowledge),
        key=lambda item: str(item.get("id", "")),
    )
    return CompactTimelinePayload(
        analysis_id=timeline.analysis_id,
        battle_mode_id=timeline.battle_mode_id,
        stage_id=timeline.stage_id,
        domain_start=timeline.domain_start,
        domain_end=timeline.domain_end,
        domain_end_reason=timeline.domain_end_reason,
        entries=[row[3] for row in raw_entries],
        scenarios=ordered_scenarios,
        knowledge=ordered_knowledge,
        limitations=limitations,
    )


def serialize_timeline_payload(payload: CompactTimelinePayload) -> str:
    """Serialize ``CompactTimelinePayload`` as compact canonical UTF-8 JSON.

    Omits ``None`` fields and empty lists/dicts on individual entries to avoid
    emitting null bookkeeping keys for event-only fields on intervals (and vice
    versa), while keeping top-level match keys and arrays intact.
    """
    data = payload.model_dump(mode="json", exclude_none=False)
    _assert_no_forbidden_keys(data["scenarios"], _FORBIDDEN_SCENARIO_KEYS, "scenarios")
    compact_entries: list[dict[str, Any]] = []
    for entry in data["entries"]:
        pruned = {k: v for k, v in entry.items() if v is not None and v != [] and v != {}}
        compact_entries.append(pruned)
    data["entries"] = compact_entries
    text = (
        json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"
    )
    if _RAW_EVIDENCE_ID_RE.search(text):
        raise TimelinePayloadError(
            "compiled timeline payload leaked a raw detector evidence_id"
        )
    return text


def resolve_alias(timeline: MatchTimeline, alias: str) -> EvidenceLink:
    """Deterministically resolve one model-facing alias to server-side evidence."""
    link = timeline.evidence_map.get(alias)
    if link is None:
        raise TimelinePayloadError(f"unknown timeline alias: {alias!r}")
    return link


def verify_evidence_linkage(
    payload: CompactTimelinePayload, timeline: MatchTimeline
) -> tuple[int, int]:
    """Verify every payload alias resolves 1:1 and matches its server-side record.

    Checks alias uniqueness, presence in ``timeline.evidence_map``, matching
    record kind and ``evidence_basis``, record authorization, and equality of
    substantive payload fields against the authoritative event or interval.
    Returns ``(resolved_count, total_count)``; raises ``TimelinePayloadError``
    naming the mismatching alias and field on any discrepancy.
    """
    events_by_id = {ev.id: ev for ev in timeline.events}
    intervals_by_id = {iv.id: iv for iv in timeline.intervals}
    seen: set[str] = set()
    for entry in payload.entries:
        if entry.alias in seen:
            raise TimelinePayloadError(f"duplicate alias in payload: {entry.alias!r}")
        seen.add(entry.alias)
        link = resolve_alias(timeline, entry.alias)
        if link.record_kind != entry.kind:
            raise TimelinePayloadError(
                f"alias {entry.alias!r} field 'kind' mismatch: "
                f"payload={entry.kind!r}, evidence_map={link.record_kind!r}"
            )
        if link.evidence_basis != entry.basis:
            raise TimelinePayloadError(
                f"alias {entry.alias!r} field 'basis' mismatch: "
                f"payload={entry.basis!r}, evidence_map={link.evidence_basis!r}"
            )
        _verify_entry_against_record(entry, link, events_by_id, intervals_by_id)
    return len(seen), len(payload.entries)


def _verify_entry_against_record(
    entry: CompactTimelineEntry,
    link: EvidenceLink,
    events_by_id: dict[str, SignificantEvent],
    intervals_by_id: dict[str, ContinuityInterval],
) -> None:
    if entry.kind == "event":
        record = events_by_id.get(link.record_id)
        if record is None:
            raise TimelinePayloadError(
                f"alias {entry.alias!r} references missing event "
                f"record_id={link.record_id!r}"
            )
        expected = _compact_event(record)
        fields = _EVENT_LINKAGE_FIELDS
    else:
        record_iv = intervals_by_id.get(link.record_id)
        if record_iv is None:
            raise TimelinePayloadError(
                f"alias {entry.alias!r} references missing interval "
                f"record_id={link.record_id!r}"
            )
        record = record_iv
        expected = _compact_interval(record_iv)
        fields = _INTERVAL_LINKAGE_FIELDS

    if not record.authorized:
        raise TimelinePayloadError(
            f"alias {entry.alias!r} field 'authorized' mismatch: "
            f"authoritative record {link.record_id!r} is unauthorized"
        )
    if record.evidence_alias != entry.alias:
        raise TimelinePayloadError(
            f"alias {entry.alias!r} field 'alias' mismatch: "
            f"authoritative record has {record.evidence_alias!r}"
        )
    _assert_entry_fields_match(entry, expected, fields)


def _assert_entry_fields_match(
    entry: CompactTimelineEntry,
    expected: CompactTimelineEntry,
    fields: tuple[str, ...],
) -> None:
    for field in fields:
        actual = getattr(entry, field)
        auth = getattr(expected, field)
        if actual != auth:
            raise TimelinePayloadError(
                f"alias {entry.alias!r} field {field!r} mismatch: "
                f"payload={actual!r}, authoritative={auth!r}"
            )


def _assert_no_forbidden_keys(
    value: Any, forbidden: frozenset[str], path: str
) -> None:
    """Reject raw low-level evidence bookkeeping keys anywhere inside ``value``."""
    if isinstance(value, Mapping):
        for key, child in value.items():
            key_str = str(key)
            child_path = f"{path}.{key_str}"
            if key_str in forbidden:
                raise TimelinePayloadError(
                    f"forbidden raw bookkeeping key in {child_path!r}"
                )
            _assert_no_forbidden_keys(child, forbidden, child_path)
    elif isinstance(value, list):
        for idx, child in enumerate(value):
            _assert_no_forbidden_keys(child, forbidden, f"{path}[{idx}]")


def estimate_tokens(text: str) -> tuple[int, str]:
    """Estimate token count using ``tiktoken`` ``o200k_base`` when installed."""
    try:
        import tiktoken  # type: ignore[import-not-found]

        enc = tiktoken.get_encoding("o200k_base")
        return len(enc.encode(text)), "tiktoken:o200k_base"
    except Exception:
        # Conservative fallback (~4 chars/token) explicitly labeled.
        return max(1, (len(text.encode("utf-8")) + 3) // 4), "utf8_bytes_div_4_estimate"


def analyze_payload_budget(
    payload: CompactTimelinePayload,
    *,
    target_bytes: int | None = None,
) -> PayloadBudgetReport:
    """Measure byte size by section without truncating any evidence."""
    serialized = serialize_timeline_payload(payload)
    total_bytes = len(serialized.encode("utf-8"))
    tokens, method = estimate_tokens(serialized)
    parsed = json.loads(serialized)
    section_bytes = {
        key: len(
            json.dumps(
                val, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode("utf-8")
        )
        for key, val in parsed.items()
    }
    event_count = sum(1 for e in payload.entries if e.kind == "event")
    interval_count = sum(1 for e in payload.entries if e.kind == "continuity_interval")
    exceeds = target_bytes is not None and total_bytes > target_bytes
    notes: list[str] = []
    if exceeds:
        top = sorted(section_bytes.items(), key=lambda kv: kv[1], reverse=True)[:3]
        summary = ", ".join(f"{k}={v}B" for k, v in top)
        notes.append(
            f"Payload ({total_bytes}B) exceeds target ({target_bytes}B). "
            f"Largest sections: {summary}. No evidence was truncated."
        )
    return PayloadBudgetReport(
        total_bytes=total_bytes,
        estimated_tokens=tokens,
        tokenizer_method=method,
        section_bytes=section_bytes,
        entry_count=len(payload.entries),
        event_count=event_count,
        interval_count=interval_count,
        exceeds_budget=exceeds,
        target_bytes=target_bytes,
        notes=notes,
    )


def _compact_event(ev: SignificantEvent) -> CompactTimelineEntry:
    clock = ev.game_clock
    return CompactTimelineEntry(
        kind="event",
        alias=ev.evidence_alias,
        basis=ev.evidence_basis,
        event_type=ev.event_type,
        category=ev.category,
        video_time=ev.video_time,
        clock=None if clock is None else clock.display,
        clock_seconds_remaining=None if clock is None else clock.seconds_remaining,
        state_before=ev.state_before,
        state_after=ev.state_after,
        reason=ev.reason,
        scenario_id=ev.scenario_id,
    )


def _compact_interval(iv: ContinuityInterval) -> CompactTimelineEntry:
    primary = iv.coverage.get(iv.dimension)
    cov_summary = {
        dim: cov.status for dim, cov in sorted(iv.coverage.items()) if dim != iv.dimension
    }
    obs_dump = iv.observations.model_dump(mode="json", exclude_none=True)
    return CompactTimelineEntry(
        kind="continuity_interval",
        alias=iv.evidence_alias,
        basis=iv.evidence_basis,
        dimension=iv.dimension,
        state=iv.state,
        start_video_time=iv.start_video_time,
        end_video_time=iv.end_video_time,
        duration=iv.duration,
        start_clock=None if iv.start_clock is None else iv.start_clock.display,
        start_clock_seconds_remaining=(
            None if iv.start_clock is None else iv.start_clock.seconds_remaining
        ),
        end_clock=None if iv.end_clock is None else iv.end_clock.display,
        end_clock_seconds_remaining=(
            None if iv.end_clock is None else iv.end_clock.seconds_remaining
        ),
        quality=iv.quality,
        end_reason=iv.end_reason,
        end_time_observed=iv.end_time_observed,
        start_certainty=iv.start_boundary_certainty,
        end_certainty=iv.end_boundary_certainty,
        coverage_status=None if primary is None else primary.status,
        coverage_gaps=list(iv.coverage_gaps),
        coverage_summary=cov_summary,
        observations=obs_dump,
        note=iv.note,
    )


def _merge_limitations(
    base: Sequence[TimelineLimitation],
    extra: Sequence[TimelineLimitation],
) -> list[TimelineLimitation]:
    by_code: dict[str, TimelineLimitation] = {}
    for item in (*base, *extra):
        if item.code not in by_code:
            by_code[item.code] = item
    return [by_code[code] for code in sorted(by_code)]
