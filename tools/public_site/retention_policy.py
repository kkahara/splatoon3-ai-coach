"""Environment retention clocks for published artifacts.

The coaching pipeline does not read these values. A deployment sets them with
``PUBLIC_RETENTION_DAYS``, ``PUBLIC_EVIDENCE_PACK_DAYS``,
``PUBLIC_SOURCE_VIDEO_DAYS``, ``PUBLIC_VISION_MANIFEST_DAYS``, and
``PUBLIC_EVIDENCE_PRESERVATION_REQUIRED``.

Production defaults are 30 days for the guest published report and the evidence
pack, 2 days (48 hours) for the source video, and 7 days for the vision
manifest. Preservation is required before publication. Account report lifetime
stays on ``PUBLIC_ACCOUNT_RETENTION_DAYS``.

QA sets evidence to 14 days, the vision manifest to 2 days, and
``PUBLIC_EVIDENCE_PRESERVATION_REQUIRED=0``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from public_site.settings import PublicSettings


@dataclass(frozen=True)
class RetentionPolicy:
    """One deployment's artifact lifetimes."""

    published_report_days: int
    evidence_pack_days: int
    source_video_days: int
    vision_manifest_days: int
    evidence_preservation_required: bool

    def expires_at(self, moment: datetime, days: int) -> datetime:
        """Return ``moment`` plus ``days`` on the same clock."""
        return moment + timedelta(days=days)


def retention_policy(settings: PublicSettings) -> RetentionPolicy:
    """Read the artifact clocks from public-site settings."""
    return RetentionPolicy(
        published_report_days=settings.retention_days,
        evidence_pack_days=settings.evidence_pack_days,
        source_video_days=settings.source_video_days,
        vision_manifest_days=settings.vision_manifest_days,
        evidence_preservation_required=settings.evidence_preservation_required,
    )
