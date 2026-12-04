"""Coordinate local submission requeue with telemetry attempt creation.

The filesystem submission store and PostgreSQL telemetry do not share a
transaction. Callers must open (or reuse) the next telemetry run **before**
waking the worker so stage events attach to attempt N+1 rather than a
terminal failed attempt.
"""

from __future__ import annotations

from public_site.models import Submission
from public_site.store import PublicStore
from public_site.telemetry import TelemetryStore


def requeue_failed_analysis(
    store: PublicStore,
    submission_id: str,
    now: str,
    *,
    telemetry: TelemetryStore | None = None,
) -> tuple[Submission | None, str | None]:
    """Open telemetry attempt N+1 when needed, then requeue a failed submission.

    Order:

    1. ``telemetry.open_next_run`` (idempotent; no-op when an in-flight attempt
       already exists; ``None`` when there is no retriable latest run).
    2. ``store.requeue_failed`` (no-op unless the local record is still
       ``failed``).

    Recovery when the steps diverge:

    - Telemetry opened, store already queued: the open run stays the latest
      in-flight attempt; a later wake is safe.
    - Store requeued, telemetry missing/unavailable: the worker calls
      ``open_next_run`` again via ``ensure_queued_run`` before ``started``.
    """
    run_id: str | None = None
    if telemetry is not None:
        run_id = telemetry.open_next_run(submission_id)
    updated = store.requeue_failed(submission_id, now)
    return updated, run_id
