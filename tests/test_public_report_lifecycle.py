"""Publication cleanup races: source DELETE vs outstanding presigned PUT."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fake_s3_helpers import fake_s3
from public_site.models import Submission
from public_site.notices import NoticeSender
from public_site.report_lifecycle import (
    UPLOAD_SETTLE_GRACE_SECONDS,
    cleanup_source_object,
    reconcile_verified_cleanup,
    upload_window_open,
)
from public_site.report_store import PublishedReport
from public_site.service import SubmissionService
from public_site.settings import PublicSettings
from public_site.storage import LocalStorage, R2Storage
from public_site.store import PublicStore

from tests.test_public_storage import _file, _r2


def test_upload_window_stays_open_through_grace() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    expires = now - timedelta(seconds=30)
    assert upload_window_open(
        now=now,
        source_upload_expires_at=expires,
        attempt_lease_until=None,
        grace_seconds=UPLOAD_SETTLE_GRACE_SECONDS,
    )
    assert not upload_window_open(
        now=now + timedelta(seconds=UPLOAD_SETTLE_GRACE_SECONDS),
        source_upload_expires_at=expires,
        attempt_lease_until=None,
        grace_seconds=UPLOAD_SETTLE_GRACE_SECONDS,
    )


def test_source_cleanup_pending_settle_while_put_url_live(tmp_path: Path) -> None:
    key = "submissions/abc/source.mp4"
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    with fake_s3() as state:
        r2 = _r2(state)
        r2.put_file(key, _file(tmp_path, "source.mp4", b"video-bytes"), "video/mp4")
        result = cleanup_source_object(
            r2,
            key,
            now=now,
            source_upload_expires_at=now + timedelta(minutes=5),
        )
    assert result.state == "pending_settle"
    assert result.object_gone
    assert state.objects.get(key) is None


def test_outstanding_presigned_put_can_recreate_after_delete(tmp_path: Path) -> None:
    key = "submissions/abc/source.mp4"
    body = b"original-source"
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    clock = {"t": now}

    def advance(seconds: int) -> datetime:
        clock["t"] = clock["t"] + timedelta(seconds=seconds)
        return clock["t"]

    with fake_s3() as state:
        state.check_presign_expiry = True
        state.clock = lambda: clock["t"]
        r2 = R2Storage(
            account_id="account",
            access_key_id=state.access_key,
            secret_access_key=state.secret,
            bucket=state.bucket,
            endpoint=state.endpoint,
            url_seconds=900,
        )
        r2.put_file(key, _file(tmp_path, "source.mp4", body), "video/mp4")
        upload = r2.presign_put(key, "video/mp4", len(body), issued_at=now)
        first = cleanup_source_object(
            r2,
            key,
            now=clock["t"],
            source_upload_expires_at=now + timedelta(seconds=900),
        )
        assert first.state == "pending_settle"
        assert r2.head(key) is None

        # Outstanding PUT still authorized: recreates the object (replay).
        import urllib.error
        import urllib.request

        request = urllib.request.Request(
            upload.url,
            data=body,
            method="PUT",
            headers=upload.headers,
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            assert response.status == 200
        assert r2.head(key) is not None

        # Still inside the PUT window → settle, do not declare completed.
        mid = cleanup_source_object(
            r2,
            key,
            now=advance(10),
            source_upload_expires_at=now + timedelta(seconds=900),
        )
        assert mid.state == "pending_settle"

        # After expiry + grace, DELETE sticks and cleanup completes.
        done = cleanup_source_object(
            r2,
            key,
            now=advance(900 + UPLOAD_SETTLE_GRACE_SECONDS),
            source_upload_expires_at=now + timedelta(seconds=900),
        )
        assert done.state == "completed"
        assert done.object_gone
        assert r2.head(key) is None

        # Expired PUT must not revive the object.
        with pytest.raises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(request, timeout=10)
        assert raised.value.code == 403
        assert r2.head(key) is None


class _Memory:
    """In-memory object store for retention-hold tests."""

    def __init__(self) -> None:
        self.keys = {"submissions/abc/source.mp4"}
        self.deleted: list[str] = []

    def delete(self, key: str) -> None:
        self.deleted.append(key)
        self.keys.discard(key)

    def head(self, key: str) -> str | None:
        return key if key in self.keys else None


class _Reports:
    def __init__(self, report: PublishedReport) -> None:
        self.report = report

    def get(self, submission_id: str) -> PublishedReport | None:
        if self.report.submission_id == submission_id:
            return self.report
        return None

    def has_active_lease(self, submission_id: str, now: datetime) -> bool:
        del submission_id, now
        return False

    def set_cleanup_states(self, submission_id: str, **kwargs: object) -> PublishedReport:
        del submission_id
        fields = (
            "source_cleanup_state",
            "local_cleanup_state",
            "cleanup_completed_at",
        )
        updates = {
            key: kwargs[key] for key in fields if kwargs.get(key) is not None
        }
        if kwargs.get("source_object_key") is not ...:
            updates["source_object_key"] = kwargs["source_object_key"]
        self.report = replace(self.report, **updates, updated_at=kwargs["now"])
        return self.report


def _published(now: datetime) -> PublishedReport:
    return PublishedReport(
        submission_id="a" * 32,
        active_run_id=None,
        attempt_run_id=None,
        attempt_lease_until=None,
        attempt_generation=1,
        storage_provider="postgres",
        bucket=None,
        bundle_key=None,
        bundle_sha256=None,
        outcome="coached",
        battle_mode_id=None,
        stage_id=None,
        moment_count=0,
        result_json=None,
        localized_cache={},
        publication_state="verified",
        source_object_key="submissions/abc/source.mp4",
        source_upload_expires_at=now - timedelta(hours=2),
        source_cleanup_state="pending",
        local_cleanup_state="pending",
        published_at=now,
        expires_at=now + timedelta(days=30),
        cleanup_completed_at=None,
        delete_empty_at=None,
        updated_at=now,
    )


def test_source_video_retention_skips_delete() -> None:
    now = datetime(2026, 12, 17, 16, 0, tzinfo=UTC)
    storage = _Memory()
    result = cleanup_source_object(
        storage,
        "submissions/abc/source.mp4",
        now=now,
        source_upload_expires_at=now - timedelta(hours=2),
        retain_until=now + timedelta(days=2),
    )
    assert result.state == "pending"
    assert result.reason == "source_video_retained"
    assert storage.deleted == []
    assert storage.head("submissions/abc/source.mp4") == "submissions/abc/source.mp4"


def test_reconcile_holds_source_and_incomplete_evidence(tmp_path: Path) -> None:
    now = datetime(2026, 12, 17, 16, 0, tzinfo=UTC)
    analysis = tmp_path / "analysis"
    analysis.mkdir()
    (analysis / "game_flow.json").write_text("flow", encoding="utf-8")
    storage = _Memory()
    reports = _Reports(_published(now))
    result = reconcile_verified_cleanup(
        reports,  # type: ignore[arg-type]
        submission_id="a" * 32,
        generation=1,
        source_storage=storage,
        analysis_dir=analysis,
        clear_analysis_dir=True,
        now=now,
        source_retain_until=now + timedelta(days=2),
        local_hold_reason="evidence_pack_incomplete",
    )
    assert result is not None
    assert result.source_cleanup_state == "pending"
    assert result.local_cleanup_state == "pending"
    assert storage.deleted == []
    assert (analysis / "game_flow.json").is_file()


_SUBMISSION_ID = "a" * 32
_FINISHED_AT = "2026-12-17T16:05:00Z"


class _FinishDuringCleanup(_Reports):
    """Save a finished job while reconcile is still updating cleanup state."""

    def __init__(
        self, report: PublishedReport, store: PublicStore, replacement: str | None
    ) -> None:
        super().__init__(report)
        self.store = store
        self.replacement = replacement

    def list_incomplete_cleanup(self) -> list[PublishedReport]:
        return [self.report]

    def list_active_media_assets(self, submission_id: str) -> list[object]:
        del submission_id
        return []

    def set_cleanup_states(self, submission_id: str, **kwargs: object) -> PublishedReport:
        self.store.update(submission_id, self._finish)
        return super().set_cleanup_states(submission_id, **kwargs)

    def _finish(self, current: Submission) -> None:
        current.status = "complete"
        current.step = "ready"
        current.outcome = "coached"
        current.error = None
        current.worker_id = "finishing-worker"
        current.updated_at = _FINISHED_AT
        current.notices_sent = ["ready"]
        if self.replacement is not None:
            current.analysis_dir = self.replacement


def _cleanup_service(tmp_path: Path, analysis: Path) -> SubmissionService:
    """A processing job whose analysis directory cleanup is about to finish."""
    root = tmp_path / "public"
    root.mkdir()
    store = PublicStore(root)
    stamp = "2026-12-17T16:00:00Z"
    store.save_submission(
        Submission(
            id=_SUBMISSION_ID,
            access_token_hash="b" * 64,
            status="processing",
            step="coaching",
            created_at=stamp,
            updated_at=stamp,
            expires_at="2027-01-16T16:00:00Z",
            analysis_dir=str(analysis),
            worker_id="old-worker",
            coaching_pipeline="match_v2",
        )
    )
    settings = PublicSettings(
        root=root,
        config_path=tmp_path / "config.yaml",
        static_dir=tmp_path / "static",
        dev_mode=True,
        worker_id="worker-test",
        public_base_url="http://coach.example",
    )
    return SubmissionService(
        settings, store, LocalStorage(root / "objects"), NoticeSender(settings)
    )


def _run_cleanup(
    service: SubmissionService, now: datetime, replacement: str | None
) -> None:
    report = replace(_published(now), source_object_key=None)
    service.report_store = _FinishDuringCleanup(  # type: ignore[assignment]
        report, service.store, replacement
    )
    service._reconcile_report_cleanup(now)


def test_cleanup_keeps_finish_saved_during_reconcile(tmp_path: Path) -> None:
    analysis = tmp_path / "analysis"
    analysis.mkdir()
    now = datetime(2026, 12, 17, 16, 0, tzinfo=UTC)
    service = _cleanup_service(tmp_path, analysis)
    _run_cleanup(service, now, None)
    stored = service.store.get(_SUBMISSION_ID)
    assert stored is not None
    assert (stored.status, stored.step, stored.outcome) == (
        "complete",
        "ready",
        "coached",
    )
    assert stored.analysis_dir is None
    assert stored.worker_id == "finishing-worker"
    assert stored.updated_at == _FINISHED_AT
    assert stored.notices_sent == ["ready"]
    assert not analysis.exists()


def test_cleanup_leaves_a_replaced_analysis_path(tmp_path: Path) -> None:
    analysis = tmp_path / "analysis"
    analysis.mkdir()
    replacement = str(tmp_path / "next-analysis")
    now = datetime(2026, 12, 17, 16, 0, tzinfo=UTC)
    service = _cleanup_service(tmp_path, analysis)
    _run_cleanup(service, now, replacement)
    stored = service.store.get(_SUBMISSION_ID)
    assert stored is not None
    assert (stored.status, stored.step, stored.outcome) == (
        "complete",
        "ready",
        "coached",
    )
    assert stored.analysis_dir == replacement
    assert stored.worker_id == "finishing-worker"
    assert not analysis.exists()
