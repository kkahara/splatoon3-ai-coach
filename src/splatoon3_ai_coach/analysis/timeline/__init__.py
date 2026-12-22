"""Deterministic Significant Events & Continuity timeline subsystem.

Lives under ``analysis/`` to preserve the one-way dependency boundary
``media -> vision -> analysis -> coach``. Must never import ``coach/``.
"""

from splatoon3_ai_coach.analysis.timeline.models import (
    TIMELINE_SCHEMA_VERSION,
    CompactTimelinePayload,
    ContinuityInterval,
    CoverageGap,
    DimensionCoverage,
    EvidenceLink,
    EvidenceTimeRange,
    MatchTimeline,
    RawEvidenceStats,
    SignificantEvent,
    TimelineClock,
    TimelineLimitation,
)

__all__ = [
    "TIMELINE_SCHEMA_VERSION",
    "CompactTimelinePayload",
    "ContinuityInterval",
    "CoverageGap",
    "DimensionCoverage",
    "EvidenceLink",
    "EvidenceTimeRange",
    "MatchTimeline",
    "RawEvidenceStats",
    "SignificantEvent",
    "TimelineClock",
    "TimelineLimitation",
]
