"""Run queued submissions through the existing s3-coach CLI.

This worker is not ``vmv_site.jobs.JobRunner``. A submission found in
``processing`` or ``validating`` at startup is failed and is not resumed.
"""

from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

from loguru import logger

from public_site.clips import extract_clips
from public_site.errors import (
    ANALYSIS_FAILED,
    COACHING_FAILED,
    GAME_LANGUAGE_UNDETERMINED,
    INTERRUPTED,
    REVIEW_CODE_INTERRUPTED,
)
from public_site.evidence_retention import RetentionRecord, SourceVideoSeal
from public_site.frames import extract_frames
from public_site.models import (
    EMPTY_COACHING_OUTCOMES,
    SUCCESSFUL_COACHING_OUTCOMES,
    CoachingOutcome,
    CoachingPipeline,
    Submission,
)
from public_site.recording_publish import MISMATCH, downloaded_matches
from public_site.service import SubmissionService, _remove_tree
from public_site.settings import (
    COACH_PIPELINES,
    DEFAULT_COACH_PIPELINE,
    PublicSettings,
)
from public_site.store import PublicStore, copy_lifecycle, utc_now
from public_site.telemetry import CoachingOutcome as TelemetryOutcome
from public_site.telemetry import (
    Diagnostic,
    GameLanguage,
    Stage,
    best_effort,
    classify_error,
)
from splatoon3_ai_coach.cli.analyze import GAME_LANGUAGE_UNDETERMINED_EXIT_CODE
from splatoon3_ai_coach.cli.coach_inputs import NO_COACHING_UNITS_EXIT_CODE
from splatoon3_ai_coach.coach.artifacts import (
    ArtifactError,
    CoachingIndexEntry,
    coach_inputs_dir,
    coach_prototype_dir,
    coaching_index_path,
    load_required_assessment,
    read_coaching_index,
    read_prototype_index,
)
from splatoon3_ai_coach.coach.match_shadow import (
    COACH_MATCH_DIRNAME,
    EXECUTION_FILENAME,
    REPORT_FILENAME,
    MatchExecutionRecord,
)
from splatoon3_ai_coach.media.vision_manifest import VISION_MANIFEST_FILENAME

Command = Callable[[list[str]], int]
Capacity = Callable[[], int]

# Exit code recorded for stage_finished when a deadline kills the process group.
STAGE_TIMEOUT_EXIT_CODE = 124
_TERM_GRACE_SECONDS = 5.0


class StageTimeout(Exception):
    """A CLI stage exceeded its configured deadline."""

    def __init__(self, stage: Stage | None = None) -> None:
        self.stage = stage
        super().__init__(stage.value if stage is not None else "stage")


def cli_launch() -> list[str]:
    """How to invoke s3-coach from this environment."""
    script = Path(sys.executable).with_name("s3-coach")
    if script.is_file():
        return [str(script)]
    boot = "from splatoon3_ai_coach.cli.app import app; app()"
    return [sys.executable, "-c", boot]


def analyze_argv(settings: PublicSettings, video: Path, out: Path) -> list[str]:
    """Arguments for ``s3-coach analyze``. The game language is detected from the video."""
    return [
        *cli_launch(),
        "analyze",
        str(video),
        "--out",
        str(out),
        "--config",
        str(settings.config_path),
    ]


def detected_game_language(analysis: Path) -> GameLanguage | None:
    """Detected game language recorded by a successful analyze, else None.

    Read from the vision manifest's ``game_language`` result, never from the
    submission or request.
    """
    path = analysis / VISION_MANIFEST_FILENAME
    try:
        result = json.loads(path.read_text(encoding="utf-8"))["game_language"]
        return GameLanguage(result["language"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def coach_argv(
    settings: PublicSettings,
    analysis_dir: Path,
    subcommand: str,
    extra: list[str] | None = None,
) -> list[str]:
    """Arguments for one coaching subcommand, including its config path."""
    return [
        *cli_launch(),
        subcommand,
        str(analysis_dir),
        "--config",
        str(settings.config_path),
        *(extra or []),
    ]


def prototype_extra(settings: PublicSettings) -> list[str]:
    """coach-prototype flags. The provider name is not a secret; the API key stays in the environment."""
    extra = ["--call-llm"]
    if settings.llm_provider:
        extra.extend(["--provider", settings.llm_provider])
    return extra


def match_coach_extra(settings: PublicSettings) -> list[str]:
    """coach-match flags. Public-site runs never write local diagnostic files."""
    extra = prototype_extra(settings)
    extra.append("--no-local-diagnostics")
    return extra


def pin_coach_pipeline(value: str | None) -> CoachingPipeline:
    """Normalize a deployment coaching path; unknown values fail closed to unit_v1."""
    if value in COACH_PIPELINES:
        return value  # type: ignore[return-value]
    return DEFAULT_COACH_PIPELINE


def subprocess_run(argv: list[str], *, timeout: float) -> int:
    """Run one CLI stage in its own process group with a hard deadline.

    On expiry the whole group is SIGTERM'd, then SIGKILL'd if needed, reaped,
    and ``StageTimeout`` is raised so the worker records the interrupted outcome.
    """
    if timeout <= 0:
        raise ValueError("stage timeout must be positive")
    proc = subprocess.Popen(argv, start_new_session=True)
    try:
        return int(proc.wait(timeout=timeout))
    except subprocess.TimeoutExpired as exc:
        _terminate_process_group(proc)
        raise StageTimeout() from exc


def _terminate_process_group(proc: subprocess.Popen) -> None:
    """SIGTERM the process group, then SIGKILL, and wait until reaped."""
    if proc.poll() is not None:
        return
    pid = proc.pid
    if pid is None:
        return
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        proc.wait(timeout=_TERM_GRACE_SECONDS)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        return
    try:
        proc.wait(timeout=_TERM_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        logger.warning("process group {} did not exit after SIGKILL", pid)


class PublicWorker:
    """Runs up to this worker's capacity of analyses at once.

    Capacity belongs to this worker (``worker_key``), not to the whole site.
    The lease fields are an audit marker, not a resume cursor.
    """

    def __init__(
        self,
        settings: PublicSettings,
        store: PublicStore,
        service: SubmissionService,
        *,
        run_command: Command = subprocess_run,
        start_thread: bool = True,
        capacity: Capacity | None = None,
    ) -> None:
        self.settings = settings
        self.store = store
        self.service = service
        self.telemetry = service.telemetry
        self.worker_id = settings.worker_id
        self.worker_key = settings.worker_key
        self._run = run_command
        self._capacity = capacity or (lambda: settings.max_concurrent_jobs)
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._jobs: dict[str, threading.Thread] = {}
        self._jobs_lock = threading.Lock()
        self._stage_seconds: dict[str, dict[str, float]] = {}
        self.recover()
        if start_thread:
            self._thread = threading.Thread(target=self._loop, name="public-submissions", daemon=True)
            self._thread.start()

    @property
    def active_jobs(self) -> int:
        """Analyses this worker is running now."""
        with self._jobs_lock:
            return len(self._jobs)

    def is_running(self, submission_id: str) -> bool:
        """True while a job thread of this worker still owns ``submission_id``.

        A thread leaves ``_jobs`` only after its source cleanup has run, so a
        submission that is not running here has no cleanup left to happen.
        """
        with self._jobs_lock:
            return submission_id in self._jobs

    def capacity(self) -> int:
        """This worker's current capacity, read fresh for every claim."""
        try:
            return max(1, int(self._capacity()))
        except Exception:
            logger.exception("worker capacity read failed; using the configured value")
            return max(1, self.settings.max_concurrent_jobs)

    def wake(self) -> None:
        """Ask the loop to look for queued submissions."""
        self._wake.set()

    def stop(self) -> None:
        """Stop the background loop."""
        self._stop.set()
        self._wake.set()

    def join(self, timeout: float | None = None) -> None:
        """Wait until every job thread started so far has finished."""
        while True:
            with self._jobs_lock:
                threads = list(self._jobs.values())
            if not threads:
                return
            for thread in threads:
                thread.join(timeout)
                if timeout is not None and thread.is_alive():
                    return

    def recover(self) -> list[Submission]:
        """Resume finished work; fail other in-flight work.

        Resume order for ``processing``:

        1. ``.pipeline_ready.json`` — vision/coaching finished; publish without
           re-running LLM stages.
        2. A local ``verified`` publication with a successful ``outcome`` already
           on the submission — publication finished before ``complete`` stuck;
           finish handoff without re-analysis.

        Other validating/processing orphans are failed as before.
        """
        from public_site.report_lifecycle import read_pipeline_ready

        for submission in self.store.list_submissions():
            if submission.status != "processing":
                continue
            ready = read_pipeline_ready(
                Path(submission.analysis_dir) if submission.analysis_dir else None
            )
            if ready is not None:
                try:
                    self._complete(
                        submission,
                        ready["outcome"],  # type: ignore[arg-type]
                        ready["game_language"],  # type: ignore[arg-type]
                    )
                except Exception:
                    logger.exception(
                        "pipeline_ready recovery failed for submission {}",
                        submission.id,
                    )
                continue
            try:
                self._resume_verified_publication(submission)
            except Exception:
                logger.exception(
                    "verified publication recovery failed for submission {}",
                    submission.id,
                )
        failed = self.store.fail_in_flight(
            INTERRUPTED, utc_now(), review_code_message=REVIEW_CODE_INTERRUPTED
        )
        for submission in failed:
            self._capture_terminal(submission)
            if self.telemetry is not None:
                best_effort(
                    "interrupted",
                    self.telemetry.interrupted,
                    submission.id,
                )
            self.service.note_analysis_failed(submission.id, "processing")
            self.service.note_terminal(submission, "failed")
        return failed

    def _resume_verified_publication(self, submission: Submission) -> bool:
        """Finish a run whose report is already verified but status never stuck.

        Requires a successful ``outcome`` already written before publication. Does
        not re-run analyze or invent a game language. Idempotent with handoff and
        terminal notices.
        """
        from public_site.report_publications import load_verified_publication

        if load_verified_publication(self.service.settings.root, submission.id) is None:
            return False
        if submission.outcome not in SUCCESSFUL_COACHING_OUTCOMES:
            return False
        submission.status = "complete"
        submission.error = None
        submission.step = "ready"
        submission.updated_at = utc_now()
        self._save(submission)
        self.service.note_analysis_completed(submission.id)
        if submission.input_type == "review_code":
            self._hand_off_recording(submission)
        notice = (
            "no_moments" if submission.outcome in EMPTY_COACHING_OUTCOMES else "ready"
        )
        self.service.note_terminal(submission, notice)
        self.service.release_source_video(submission)
        return True

    def tick(self) -> bool:
        """Expire old work, then start queued submissions into free slots."""
        self.service.maintain(datetime.now(UTC))
        return self.pump()

    def pump(self) -> bool:
        """Claim queued submissions while ``active_jobs < capacity``. Does not wait for them.

        Lowering capacity never stops a running job; claims resume once the
        active count is below the new value.
        """
        started = False
        while not self._stop.is_set():
            with self._jobs_lock:
                if len(self._jobs) >= self.capacity():
                    break
                submission = self.store.claim_oldest_queued(
                    self.worker_id, utc_now(), admit=self._admit_review_code
                )
                if submission is None:
                    break
                self._stage_seconds[submission.id] = {}
                thread = threading.Thread(
                    target=self._run_job,
                    args=(submission,),
                    name=f"public-job-{submission.id[:8]}",
                    daemon=True,
                )
                self._jobs[submission.id] = thread
                thread.start()
            started = True
        return started

    def _admit_review_code(self, submission: Submission) -> bool:
        """Only a verified, queued review-code recording; never without the feature."""
        recordings = self.service.recordings
        return recordings is not None and recordings.intake.admits(submission)

    def _hand_off_recording(self, submission: Submission) -> None:
        """Hand off an accepted review-code recording; reconcile retries a failure."""
        recordings = self.service.recordings
        if recordings is not None:
            recordings.hand_off(submission)

    def _run_job(self, submission: Submission) -> None:
        """Run one claimed submission. The slot is released on every path."""
        try:
            if self.telemetry is not None:
                # Recover when the store was requeued without open_next_run.
                best_effort(
                    "ensure_queued_run",
                    self.telemetry.ensure_queued_run,
                    submission.id,
                )
                best_effort("started", self.telemetry.started, submission.id)
            self._execute(submission)
        except Exception:
            logger.exception("public job failed unexpectedly for submission {}", submission.id)
            self._fail_unexpected(submission)
        finally:
            self._stage_seconds.pop(submission.id, None)
            with self._jobs_lock:
                self._jobs.pop(submission.id, None)
            self._wake.set()

    def _fail_unexpected(self, submission: Submission) -> None:
        """Fail a job that raised, unless it already reached a terminal status."""
        try:
            current = self.store.get(submission.id)
            if current is None or current.status != "processing":
                return
            self._fail(current, ANALYSIS_FAILED, stage=None, diagnostic=Diagnostic.UNKNOWN)
        except Exception:
            logger.exception("could not record the failure of submission {}", submission.id)

    def _save(self, submission: Submission) -> None:
        """Write this job's status fields without overwriting notice fields."""
        self.store.update(submission.id, lambda current: copy_lifecycle(submission, current))

    def _execute(self, submission: Submission) -> None:
        video = self.store.get_video(submission.id)
        if video is None or not video.object_key:
            self._fail(
                submission,
                ANALYSIS_FAILED,
                stage=Stage.ANALYZE,
                diagnostic=Diagnostic.SOURCE_MISSING,
            )
            return
        analysis = self.settings.root / "analysis" / submission.id
        try:
            _remove_tree(analysis)
        except OSError:
            logger.exception("stale analysis cleanup failed for submission {}", submission.id)
            self._fail(submission, ANALYSIS_FAILED, stage=Stage.ANALYZE)
            return
        analysis.mkdir(parents=True, exist_ok=True)
        submission.analysis_dir = str(analysis)
        # Pin once per execution before any coaching branch. Requeue clears it.
        submission.coaching_pipeline = pin_coach_pipeline(self.settings.coach_pipeline)
        self._save(submission)
        dest = analysis / Path(video.object_key).name
        try:
            path, temporary = self.service.storage.local_file(video.object_key, dest)
        except FileNotFoundError:
            self._fail(
                submission,
                ANALYSIS_FAILED,
                stage=Stage.ANALYZE,
                diagnostic=Diagnostic.SOURCE_MISSING,
            )
            return
        if not downloaded_matches(path, video.sha256):
            self._fail(
                submission,
                MISMATCH,
                stage=Stage.ANALYZE,
                diagnostic=Diagnostic.SOURCE_MISSING,
            )
            if temporary and path.is_file():
                path.unlink()
            return
        try:
            self._stages(submission, analysis, path)
        finally:
            if temporary and path.is_file():
                path.unlink()

    def _stages(self, submission: Submission, analysis: Path, video: Path) -> None:
        try:
            self._run_pipeline_stages(submission, analysis, video)
        except StageTimeout as exc:
            self._fail(
                submission,
                INTERRUPTED,
                stage=exc.stage,
                diagnostic=Diagnostic.INTERRUPTED,
            )

    def _run_pipeline_stages(
        self, submission: Submission, analysis: Path, video: Path
    ) -> None:
        code = self._stage(
            submission, Stage.ANALYZE, analyze_argv(self.settings, video, analysis)
        )
        if code == GAME_LANGUAGE_UNDETERMINED_EXIT_CODE:
            self._fail(submission, GAME_LANGUAGE_UNDETERMINED, stage=Stage.ANALYZE)
            return
        if code:
            self._fail(submission, ANALYSIS_FAILED, stage=Stage.ANALYZE)
            return
        game_language = detected_game_language(analysis)
        if game_language is None:
            self._fail(
                submission,
                ANALYSIS_FAILED,
                stage=Stage.ANALYZE,
                diagnostic=Diagnostic.MISSING_ARTIFACT,
            )
            return
        if self.telemetry is not None:
            best_effort(
                "game_language_detected",
                self.telemetry.game_language_detected,
                submission.id,
                game_language,
            )
        self._capture_trace(submission, analysis)
        submission.step = "coaching"
        submission.updated_at = utc_now()
        self._save(submission)
        if submission.coaching_pipeline == "match_v2":
            self._run_match_pipeline(submission, analysis, video, game_language)
            return
        inputs = coach_argv(self.settings, analysis, "coach-inputs")
        code = self._stage(submission, Stage.COACH_INPUTS, inputs)
        if code == NO_COACHING_UNITS_EXIT_CODE:
            self._capture_trace(submission, analysis)
            # No DEATH_EPISODE candidates were built.
            self._complete(submission, "no_deaths", game_language)
            return
        if code:
            self._fail(submission, COACHING_FAILED, stage=Stage.COACH_INPUTS)
            return
        self._capture_trace(submission, analysis)
        selected = _selected_coaching_units(analysis)
        if selected is None:
            self._fail(
                submission,
                COACHING_FAILED,
                stage=Stage.COACH_INPUTS,
                diagnostic=Diagnostic.MISSING_ARTIFACT,
            )
            return
        if not selected:
            # Soft empty: units exist, but importance ranking selected none.
            self._complete(submission, "no_moments", game_language)
            return
        prototype = coach_argv(
            self.settings,
            analysis,
            "coach-prototype",
            prototype_extra(self.settings),
        )
        index = coaching_index_path(analysis)
        prototype_code = self._stage(submission, Stage.COACH_PROTOTYPE, prototype)
        if prototype_code:
            self._fail(submission, COACHING_FAILED, stage=Stage.COACH_PROTOTYPE)
            return
        if not index.is_file():
            self._fail(submission, COACHING_FAILED, stage=Stage.COACH_PROTOTYPE)
            return
        valid_outputs, output_problem = _required_coaching_outputs_valid(analysis)
        if not valid_outputs:
            logger.error(
                "submission {} coach-prototype output validation failed: {}",
                submission.id,
                output_problem,
            )
            self._fail(
                submission,
                COACHING_FAILED,
                stage=Stage.COACH_PROTOTYPE,
                diagnostic=(
                    Diagnostic.MISSING_ARTIFACT
                    if output_problem and "missing" in output_problem.lower()
                    else Diagnostic.UNKNOWN
                ),
            )
            return
        self._capture_trace(submission, analysis)
        self._frames(submission, analysis, video)
        self._capture_trace(submission, analysis)
        self._complete(submission, "coached", game_language)

    def _run_match_pipeline(
        self,
        submission: Submission,
        analysis: Path,
        video: Path,
        game_language: GameLanguage,
    ) -> None:
        """Run one ``coach-match --call-llm`` and accept only that call's record."""
        code = self._stage(
            submission,
            Stage.COACH_MATCH,
            coach_argv(
                self.settings,
                analysis,
                "coach-match",
                match_coach_extra(self.settings),
            ),
        )
        if code:
            self._fail(submission, COACHING_FAILED, stage=Stage.COACH_MATCH)
            return
        diagnostic = _match_execution_diagnostic(analysis)
        if diagnostic is not None:
            self._fail(
                submission,
                COACHING_FAILED,
                stage=Stage.COACH_MATCH,
                diagnostic=diagnostic,
            )
            return
        self._capture_trace(submission, analysis)
        self._match_frames(submission, analysis, video)
        self._capture_trace(submission, analysis)
        self._complete_match(submission, game_language)

    def _match_frames(
        self, submission: Submission, analysis: Path, video: Path
    ) -> None:
        """Extract match key-moment stills/clips before source release."""
        from public_site.match_media import extract_match_media

        started = perf_counter()
        if self.telemetry is not None:
            best_effort(
                "frames_started",
                self.telemetry.stage_started,
                submission.id,
                Stage.FRAMES,
            )
        exit_code = 0
        try:
            extract_match_media(analysis, video, submission_id=submission.id)
        except Exception:
            exit_code = 1
            logger.exception(
                "match frame extract failed for submission {}", submission.id
            )
        finally:
            seconds = perf_counter() - started
            self._stage_seconds.setdefault(submission.id, {})[Stage.FRAMES.value] = (
                seconds
            )
            if self.telemetry is not None:
                best_effort(
                    "frames_finished",
                    self.telemetry.stage_finished,
                    submission.id,
                    Stage.FRAMES,
                    exit_code=exit_code,
                    seconds=seconds,
                )

    def _complete_match(
        self, submission: Submission, game_language: GameLanguage
    ) -> None:
        """Finish a validated match report without v1 moment publication.

        When ``ReportStore`` is configured, PostgreSQL must verify the match
        envelope before ``complete``. Media-only R2 assets are registered after
        the text commit when a report writer is available. Local/dev without a
        report store keeps ``coach_match/report.json`` as the report source.
        Never uses the v1 ``publish_now`` / R2 bundle path.
        """
        if self.service.report_store is not None:
            if not self._persist_match_report(submission):
                return
            self._publish_match_media(submission)
        submission.outcome = "coached"
        submission.step = "ready"
        submission.error = None
        submission.updated_at = utc_now()
        self._save(submission)
        submission.status = "complete"
        submission.updated_at = utc_now()
        self._save(submission)
        if self.telemetry is not None:
            best_effort(
                "completed",
                self.telemetry.completed,
                submission.id,
                game_language=game_language,
                outcome=TelemetryOutcome.COACHED,
            )
        self.service.note_analysis_completed(submission.id)
        if submission.input_type == "review_code":
            self._hand_off_recording(submission)
        self.service.note_terminal(submission, "ready")
        self.service.release_source_video(submission)
        self._stage_seconds.pop(submission.id, None)

    def _publish_match_media(self, submission: Submission) -> None:
        """Best-effort media-only R2 registration after the match text commit."""
        from public_site.match_media_publish import publish_match_media

        reports = self.service.reports
        store = self.service.report_store
        analysis = self._analysis_dir(submission)
        if analysis is None:
            return
        if store is None or reports is None or reports.writer is None or not reports.bucket:
            self._record_match_media_gap(submission.id, analysis, 0)
            return
        published = store.get(submission.id)
        if published is None or published.publication_state != "verified":
            return
        try:
            stored = publish_match_media(
                store,
                writer=reports.writer,
                bucket=reports.bucket,
                published=published,
                analysis_dir=analysis,
            )
        except Exception:
            logger.exception(
                "match media publish failed for submission {}", submission.id
            )
            return
        self._record_match_media_gap(submission.id, analysis, stored)

    def _record_match_media_gap(self, submission_id: str, analysis: Path, stored: int) -> None:
        """Log when indexed stills or clips were not all verified in storage."""
        from public_site.match_media_publish import required_match_media_count

        required = required_match_media_count(analysis)
        if required == 0 or stored == required:
            return
        logger.error(
            "match media publication incomplete for submission {} stored={} required={}",
            submission_id,
            stored,
            required,
        )

    def _persist_match_report(self, submission: Submission) -> bool:
        """Seal the evidence pack, then commit the match envelope.

        Preservation runs before publication. When the deployment requires it,
        a pack that cannot be verified fails the job and leaves the report
        unpublished. The analysis directory stays in place.
        """
        analysis = self._analysis_dir(submission)
        if analysis is None:
            self._fail(
                submission,
                COACHING_FAILED,
                stage=Stage.COACH_MATCH,
                diagnostic=Diagnostic.MISSING_ARTIFACT,
            )
            return False
        record = self._seal_match_evidence(submission, analysis)
        if record is None:
            return False
        if not self._commit_match_report(submission, analysis):
            return False
        self._mark_evidence_verified(record)
        return True

    def _seal_match_evidence(
        self, submission: Submission, analysis: Path
    ) -> RetentionRecord | None:
        """Copy and verify the evidence pack. None means the job was failed."""
        from datetime import UTC, datetime

        from public_site.evidence_retention import (
            EvidencePreservationError,
            preserve_match_evidence,
        )
        from public_site.retention_policy import retention_policy

        try:
            return preserve_match_evidence(
                self.service.settings.root,
                submission_id=submission.id,
                analysis_dir=analysis,
                policy=retention_policy(self.service.settings),
                now=datetime.now(UTC),
                source_video=self._source_video_seal(submission.id),
            )
        except EvidencePreservationError:
            logger.warning(
                "evidence preservation failed for submission {}",
                submission.id,
            )
            self._fail(
                submission,
                COACHING_FAILED,
                stage=Stage.COACH_MATCH,
                diagnostic=Diagnostic.MISSING_ARTIFACT,
            )
            return None

    def _source_video_seal(self, submission_id: str) -> SourceVideoSeal:
        """Intake hash of the source object while it is still stored."""
        video = self.store.get_video(submission_id)
        if video is None or not video.object_key or not video.sha256:
            return SourceVideoSeal(0, None, False)
        try:
            present = self.service.storage.head(video.object_key) is not None
        except OSError:
            present = False
        return SourceVideoSeal(video.size_bytes, video.sha256, present)

    def _mark_evidence_verified(self, record: RetentionRecord) -> None:
        """Record publication time on the sealed execution."""
        from datetime import UTC, datetime

        from public_site.evidence_retention import mark_publication_verified

        mark_publication_verified(
            self.service.settings.root,
            record.submission_id,
            record.execution_id,
            datetime.now(UTC),
        )

    def _commit_match_report(self, submission: Submission, analysis: Path) -> bool:
        """Commit the match envelope to PostgreSQL. False leaves the job failed."""
        from datetime import UTC, datetime

        from public_site.match_report_persist import (
            MatchPersistError,
            persist_match_report,
        )
        from public_site.report_store import StaleAttemptError

        video = self.store.get_video(submission.id)
        source_key = None
        source_expires = None
        if video is not None:
            source_key = video.object_key or None
            if video.upload_expires_at:
                try:
                    parsed = datetime.fromisoformat(video.upload_expires_at)
                except ValueError:
                    parsed = None
                if parsed is not None and parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=UTC)
                source_expires = parsed
        try:
            persist_match_report(
                self.service.report_store,
                submission=submission,
                analysis_dir=analysis,
                source_object_key=source_key,
                source_upload_expires_at=source_expires,
                now=datetime.now(UTC),
            )
        except (MatchPersistError, StaleAttemptError):
            logger.exception(
                "match report durable commit failed for submission {}",
                submission.id,
            )
            self._fail(
                submission,
                COACHING_FAILED,
                stage=Stage.COACH_MATCH,
                diagnostic=Diagnostic.MISSING_ARTIFACT,
            )
            return False
        return True

    def _complete(
        self,
        submission: Submission,
        outcome: CoachingOutcome,
        game_language: GameLanguage,
    ) -> None:
        """Finish successfully. Empty outcomes are soft successes, not failures.

        ``no_deaths`` means no death episodes. ``no_moments`` means units
        existed but none were selected for the LLM. Writes
        ``.pipeline_ready.json`` then runs synchronous fenced publication when
        reporting is enabled, before marking the submission ``complete``.
        """
        analysis = self._analysis_dir(submission)
        if analysis is not None:
            from public_site.report_lifecycle import write_pipeline_ready

            write_pipeline_ready(
                analysis, outcome=outcome, game_language=game_language
            )
        submission.outcome = outcome
        submission.step = "ready"
        submission.error = None
        submission.updated_at = utc_now()
        # Stay ``processing`` until publication verifies (or publishing is off).
        self._save(submission)
        sync = (
            self.service.reports is not None
            and self.service.reports.writer is not None
            and self.service.report_store is not None
        )
        published = self._publish_ready(submission) if sync else False
        if sync and not published:
            # Leave processing so recover/startup can resume without re-LLM.
            logger.warning(
                "report publish not verified yet; leaving processing: submission={}",
                submission.id,
            )
            return
        submission.status = "complete"
        submission.updated_at = utc_now()
        self._save(submission)
        if self.telemetry is not None:
            best_effort(
                "completed",
                self.telemetry.completed,
                submission.id,
                game_language=game_language,
                outcome=TelemetryOutcome(outcome),
            )
        notice = "no_moments" if outcome in EMPTY_COACHING_OUTCOMES else "ready"
        self.service.note_analysis_completed(submission.id)
        if not published:
            self.service.note_report_completed(submission.id)
        if submission.input_type == "review_code":
            self._hand_off_recording(submission)
        self.service.note_terminal(submission, notice)
        self.service.release_source_video(submission)
        self._stage_seconds.pop(submission.id, None)

    def _publish_ready(self, submission: Submission) -> bool:
        """Synchronously publish when PostgreSQL report authority is configured."""
        reports = self.service.reports
        if reports is None or reports.writer is None:
            return False
        return reports.publish_now(submission.id)

    def _frames(self, submission: Submission, analysis: Path, video: Path) -> None:
        """Create presentation media before source cleanup. Failure stays non-fatal."""
        started = perf_counter()
        if self.telemetry is not None:
            best_effort(
                "frames_started",
                self.telemetry.stage_started,
                submission.id,
                Stage.FRAMES,
            )
        exit_code = 0
        try:
            extract_clips(analysis, video, submission_id=submission.id)
            extract_frames(analysis, video, submission_id=submission.id)
        except Exception:
            exit_code = 1
            logger.exception("moment frame extract failed for submission {}", submission.id)
        finally:
            seconds = perf_counter() - started
            self._stage_seconds.setdefault(submission.id, {})[Stage.FRAMES.value] = seconds
            if self.telemetry is not None:
                best_effort(
                    "frames_finished",
                    self.telemetry.stage_finished,
                    submission.id,
                    Stage.FRAMES,
                    exit_code=exit_code,
                    seconds=seconds,
                )

    def _stage(self, submission: Submission, stage: Stage, argv: list[str]) -> int:
        """Run one CLI stage and return its exit code (0 on success)."""
        started = perf_counter()
        if self.telemetry is not None:
            best_effort(
                "stage_started",
                self.telemetry.stage_started,
                submission.id,
                stage,
            )
        try:
            code = self._invoke(argv, timeout=self._timeout_for(stage))
        except StageTimeout:
            seconds = perf_counter() - started
            self._stage_seconds.setdefault(submission.id, {})[stage.value] = seconds
            if self.telemetry is not None:
                best_effort(
                    "stage_finished",
                    self.telemetry.stage_finished,
                    submission.id,
                    stage,
                    exit_code=STAGE_TIMEOUT_EXIT_CODE,
                    seconds=seconds,
                )
            logger.warning(
                "submission {} stage {} exceeded deadline",
                submission.id,
                stage.value,
            )
            raise StageTimeout(stage) from None
        seconds = perf_counter() - started
        self._stage_seconds.setdefault(submission.id, {})[stage.value] = seconds
        if self.telemetry is not None:
            best_effort(
                "stage_finished",
                self.telemetry.stage_finished,
                submission.id,
                stage,
                exit_code=code,
                seconds=seconds,
            )
        logger.info("submission {} stage {} exit {}", submission.id, stage.value, code)
        return code

    def _timeout_for(self, stage: Stage) -> float:
        """Configured hard deadline for one CLI stage."""
        if stage == Stage.ANALYZE:
            return self.settings.analyze_timeout_seconds
        if stage == Stage.COACH_INPUTS:
            return self.settings.coach_inputs_timeout_seconds
        if stage in {Stage.COACH_PROTOTYPE, Stage.COACH_MATCH}:
            return self.settings.coach_prototype_timeout_seconds
        raise ValueError(f"no deadline configured for stage {stage.value}")

    def _invoke(self, argv: list[str], *, timeout: float) -> int:
        """Run a stage command. Test doubles take argv only; production gets a deadline."""
        if self._run is subprocess_run:
            return subprocess_run(argv, timeout=timeout)
        return self._run(argv)

    def _fail(
        self,
        submission: Submission,
        detail: str,
        *,
        stage: Stage | None,
        diagnostic: Diagnostic | None = None,
    ) -> None:
        submission.status = "failed"
        submission.error = detail
        submission.updated_at = utc_now()
        self._save(submission)
        self._capture_terminal(submission)
        if self.telemetry is not None:
            code, default_diagnostic = classify_error(detail)
            best_effort(
                "failed",
                self.telemetry.failed,
                submission.id,
                stage=stage,
                error_code=code,
                diagnostic=diagnostic or default_diagnostic,
            )
        self.service.note_analysis_failed(submission.id, "processing")
        self.service.note_terminal(submission, "failed")
        self._stage_seconds.pop(submission.id, None)

    def _capture_trace(self, submission: Submission, analysis: Path) -> None:
        """Read safe artifact summaries without making coaching depend on telemetry."""
        if self.telemetry is None:
            return
        best_effort(
            "artifact_trace",
            self._write_trace,
            submission.id,
            analysis,
        )

    def _capture_terminal(self, submission: Submission) -> None:
        """Save the best trace that already exists before a terminal status."""
        analysis = self._analysis_dir(submission)
        if analysis is not None:
            self._capture_trace(submission, analysis)

    def _analysis_dir(self, submission: Submission) -> Path | None:
        if submission.analysis_dir:
            path = Path(submission.analysis_dir)
            return path if path.is_dir() else None
        candidate = self.settings.root / "analysis" / submission.id
        return candidate if candidate.is_dir() else None

    def _write_trace(self, submission_id: str, analysis: Path) -> None:
        from public_site.coaching_metrics import read_coaching_metrics
        from public_site.job_trace import (
            TopLevelTiming,
            read_job_trace,
            read_llm_calls,
            scalar_provenance,
        )
        from splatoon3_ai_coach.coach.artifacts import coach_prototype_dir

        measured = self._stage_seconds.get(submission_id, {})
        top_level = TopLevelTiming(
            **{
                name: measured[name]
                for name in TopLevelTiming.model_fields
                if name in measured
            }
        )
        trace = read_job_trace(analysis, top_level=top_level)
        calls = read_llm_calls(coach_prototype_dir(analysis) / "llm_metrics.jsonl")
        self.telemetry.update_artifacts(
            submission_id,
            stage_seconds=trace.timing,
            llm=trace.llm_metrics,
            provenance=trace.operational_provenance(),
            scalar=scalar_provenance(trace),
            llm_calls=calls,
            coaching=read_coaching_metrics(analysis),
            record_coaching=True,
        )

    def _loop(self) -> None:
        while not self._stop.is_set():
            worked = False
            try:
                worked = self.tick()
            except Exception:
                logger.exception("public worker iteration failed")
            if not worked:
                self._wake.wait(0.5)
                self._wake.clear()


def _match_execution_diagnostic(analysis: Path) -> Diagnostic | None:
    """Return why this coach-match call is not publishable, or None when it is.

    A full success or partial report requires one call and ``report.json``. A
    partial report additionally carries the normalized-report and claim-count
    metadata that proves it is not a stale or malformed leftover artifact.
    """
    directory = analysis / COACH_MATCH_DIRNAME
    execution_path = directory / EXECUTION_FILENAME
    report_path = directory / REPORT_FILENAME
    if not execution_path.is_file() or not report_path.is_file():
        return Diagnostic.MISSING_ARTIFACT
    try:
        record = MatchExecutionRecord.model_validate_json(
            execution_path.read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return Diagnostic.MISSING_ARTIFACT
    if record.outcome == "success" and record.call_count == 1:
        return None
    if (
        record.outcome == "report_partial"
        and record.call_count == 1
        and record.accepted_claim_count is not None
        and record.accepted_claim_count > 0
        and record.rejected_claim_count is not None
        and record.rejected_claim_count > 0
        and record.report_sha256 is not None
    ):
        try:
            actual_sha256 = hashlib.sha256(report_path.read_bytes()).hexdigest()
        except OSError:
            return Diagnostic.MISSING_ARTIFACT
        return None if actual_sha256 == record.report_sha256 else Diagnostic.UNKNOWN
    return Diagnostic.UNKNOWN


def _selected_coaching_units(analysis: Path) -> list[CoachingIndexEntry] | None:
    """Selected coach-inputs entries, or ``None`` when the index is unreadable."""
    try:
        index = read_coaching_index(coach_inputs_dir(analysis))
    except (ArtifactError, FileNotFoundError, OSError, ValueError):
        return None
    return [entry for entry in index.entries if entry.selected_for_llm]


def _required_coaching_outputs_valid(analysis: Path) -> tuple[bool, str | None]:
    """Require a valid, non-skipped LLM assessment for every selected unit."""
    try:
        required = _selected_coaching_units(analysis)
        if required is None:
            return False, "missing coach-inputs index"
        if not required:
            return False, "missing selected CoachInput units"
        prototype = read_prototype_index(coach_prototype_dir(analysis))
        if prototype is None:
            return False, "missing coach-prototype coaching index"
        for input_entry in required:
            output_entry = prototype.by_safe_id(input_entry.safe_id)
            if output_entry is None:
                return False, f"missing prototype entry for {input_entry.scenario_id}"
            if not output_entry.selected_for_llm:
                return False, f"missing selected status for {input_entry.scenario_id}"
            output = output_entry.primary_output()
            if output is None or output.skipped_llm is not False:
                return False, f"missing required LLM output for {input_entry.scenario_id}"
            load_required_assessment(
                coach_prototype_dir(analysis) / output.output_json
            )
        return True, None
    except (ArtifactError, FileNotFoundError, OSError, ValueError) as exc:
        return False, f"invalid coaching artifacts: {exc}"
