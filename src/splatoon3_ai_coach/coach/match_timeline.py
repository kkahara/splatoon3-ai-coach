"""Coach-layer bridge for the opt-in ``timeline_v1`` payload format.

Injects ``GameClock.at`` and ``MatchCoachingContext`` metadata into
``analysis/timeline/`` (keeping the one-way ``analysis -> coach`` boundary)
and constructs the strict server-side validation context so
``match_report.py`` and ``match_report_time.py`` verify every cited alias,
HUD clock, ``end_clock``, and continuity-interval duration without relaxation.
"""

from __future__ import annotations

from pathlib import Path

from splatoon3_ai_coach.analysis.match_bounds import before_match_end, match_end_time
from splatoon3_ai_coach.analysis.timeline.build import (
    ClockLookup,
    build_match_timeline_from_dir,
)
from splatoon3_ai_coach.analysis.timeline.models import (
    CompactTimelinePayload,
    MatchTimeline,
    TimelineClock,
    TimelineLimitation,
)
from splatoon3_ai_coach.analysis.timeline.payload_compiler import (
    compile_timeline_payload,
    verify_evidence_linkage,
)
from splatoon3_ai_coach.coach.game_clock import build_game_clock
from splatoon3_ai_coach.coach.match_context import (
    EvidenceGameClock,
    EvidenceRef,
    MatchCoachingContext,
)
from splatoon3_ai_coach.coach.match_context_build import _resolve_clock_settings
from splatoon3_ai_coach.media.vision_manifest import load_vision_manifest

TIMELINE_FILENAME = "timeline.json"
TIMELINE_PROMPT_VERSION = "coach_match_timeline_system.txt"


def make_game_clock_lookup(
    analysis_dir: Path,
    *,
    min_usable_confidence: float | None = None,
    game_clock_max_lookup_gap_seconds: float | None = None,
) -> ClockLookup:
    """Build a ``MATCH_END``-truncated ``ClockLookup`` backed by ``GameClock.at``."""
    confidence, max_gap = _resolve_clock_settings(
        min_usable_confidence=min_usable_confidence,
        game_clock_max_lookup_gap_seconds=game_clock_max_lookup_gap_seconds,
    )
    manifest = load_vision_manifest(Path(analysis_dir))
    end_time = match_end_time(manifest.game_events)
    clock = build_game_clock(
        before_match_end(manifest.frame_results, lambda f: f.timestamp, end_time),
        min_usable_confidence=confidence,
    )

    def lookup(video_time: float) -> TimelineClock | None:
        if end_time is not None and video_time >= end_time:
            return None
        obs = clock.at(video_time, max_gap_seconds=max_gap)
        if obs is None:
            return None
        if end_time is not None and obs.video_time >= end_time:
            return None
        return TimelineClock(
            seconds_remaining=obs.seconds_remaining,
            display=obs.display,
            observation_video_time=obs.video_time,
            gap_seconds=abs(obs.video_time - video_time),
            source="timer_detection",
        )

    return lookup


def build_match_timeline_with_context(
    analysis_dir: Path,
    context: MatchCoachingContext,
    *,
    min_usable_confidence: float | None = None,
    game_clock_max_lookup_gap_seconds: float | None = None,
) -> tuple[MatchTimeline, CompactTimelinePayload]:
    """Build server-side ``MatchTimeline`` and verified ``CompactTimelinePayload``."""
    clock_lookup = make_game_clock_lookup(
        analysis_dir,
        min_usable_confidence=min_usable_confidence,
        game_clock_max_lookup_gap_seconds=game_clock_max_lookup_gap_seconds,
    )
    timeline = build_match_timeline_from_dir(
        Path(analysis_dir), clock_lookup=clock_lookup
    )
    extra_limitations = [
        TimelineLimitation(code=item.code, note=item.note) for item in context.limitations
    ]
    knowledge = [entry.model_dump(mode="json") for entry in context.knowledge]
    payload = compile_timeline_payload(
        timeline,
        scenarios=context.scenarios,
        knowledge=knowledge,
        extra_limitations=extra_limitations,
    )
    verify_evidence_linkage(payload, timeline)
    return timeline, payload


def build_timeline_validation_context(
    timeline: MatchTimeline,
    context: MatchCoachingContext,
) -> tuple[
    MatchCoachingContext,
    dict[str, list[float]],
    dict[str, list[EvidenceGameClock]],
]:
    """Adapt ``MatchTimeline`` aliases onto a ``MatchCoachingContext`` for validation.

    Returns ``(validation_context, alias_durations, alias_end_clocks)``.
    Only ``authorized=True`` timeline records are exposed as valid aliases.
    """
    evidence_refs: list[EvidenceRef] = []
    alias_durations: dict[str, list[float]] = {}
    alias_end_clocks: dict[str, list[EvidenceGameClock]] = {}

    for ev in timeline.events:
        if not ev.authorized:
            continue
        link = timeline.evidence_map[ev.evidence_alias]
        evidence_refs.append(
            EvidenceRef(
                alias=ev.evidence_alias,
                source="sequence",
                track=ev.category,
                anchor_time=ev.video_time,
                state=ev.state_after,
                scenario_id=ev.scenario_id,
                event_keys=list(link.event_keys),
                snapshot_times=list(link.snapshot_times),
                evidence_ids=list(link.evidence_ids),
                game_clock=_to_evidence_clock(ev.game_clock),
            )
        )

    for iv in timeline.intervals:
        if not iv.authorized:
            continue
        link = timeline.evidence_map[iv.evidence_alias]
        evidence_refs.append(
            EvidenceRef(
                alias=iv.evidence_alias,
                source="segment",
                track=iv.dimension,
                start_earliest=iv.start_video_time,
                end_latest=iv.end_video_time,
                state=iv.state,
                scenario_id=link.scenario_id,
                event_keys=list(link.event_keys),
                snapshot_times=list(link.snapshot_times),
                evidence_ids=list(link.evidence_ids),
                game_clock=_to_evidence_clock(iv.start_clock),
            )
        )
        alias_durations[iv.evidence_alias] = [iv.duration]
        end_clock = _to_evidence_clock(iv.end_clock)
        if end_clock is not None:
            alias_end_clocks[iv.evidence_alias] = [end_clock]

    validation_context = context.model_copy(update={"evidence": evidence_refs})
    return validation_context, alias_durations, alias_end_clocks


def _to_evidence_clock(clock: TimelineClock | None) -> EvidenceGameClock | None:
    if clock is None:
        return None
    return EvidenceGameClock(
        seconds_remaining=clock.seconds_remaining,
        display=clock.display,
        observation_video_time=clock.observation_video_time,
        gap_seconds=clock.gap_seconds,
        source="timer_detection",
    )
