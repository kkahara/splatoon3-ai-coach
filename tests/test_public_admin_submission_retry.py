"""Administrator resume for failed uploads that already have vision output."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from game_language_helpers import FAKE_DETECTED_LANGUAGE, analyze_detects
from public_site.accounts import AccountStore
from public_site.app import SESSION_COOKIE, create_app
from public_site.errors import ANALYSIS_FAILED
from public_site.media_probe import ProbeFacts
from public_site.settings import PublicSettings
from public_site.store import PublicStore
from public_site.telemetry import TelemetryStore
from splatoon3_ai_coach.config.paths import default_config_path
from test_public_admin import _database_url, _session
from test_public_site import _create, _put, _write_assessment, _write_coaching


class _Pipeline:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.fail_coach_inputs = True

    def run(self, argv: list[str]) -> int:
        self.calls.append(list(argv))
        base = analyze_detects(lambda _a: 0, language=FAKE_DETECTED_LANGUAGE)
        code = base(argv)
        if self.fail_coach_inputs and "coach-inputs" in argv:
            return 1
        if "coach-inputs" in argv:
            analysis = Path(argv[argv.index("coach-inputs") + 1])
            _write_coaching(analysis)
        if "coach-prototype" in argv:
            _write_assessment(Path(argv[argv.index("coach-prototype") + 1]))
        return code


def _probe_ok(_path: Path) -> ProbeFacts:
    return ProbeFacts(12.0, 1920, 1080, "mp4")


def _app(
    tmp_path: Path,
    pipeline: _Pipeline,
    url: str,
    accounts: AccountStore,
    telemetry: TelemetryStore,
) -> TestClient:
    settings = PublicSettings(
        root=tmp_path / "public",
        config_path=default_config_path(),
        static_dir=tmp_path / "no-dist",
        database_url=url,
        dev_mode=True,
        max_video_bytes=1000,
    )
    store = PublicStore(settings.root)
    app = create_app(
        settings,
        store=store,
        accounts=accounts,
        telemetry=telemetry,
        verifier=lambda _t: True,
        probe=_probe_ok,
        run_command=pipeline.run,
        start_worker=False,
    )
    client = TestClient(app)
    client.pipeline = pipeline  # type: ignore[attr-defined]
    return client


def _submission_id(client: TestClient) -> str:
    items = client.app.state.store.list_submissions()
    assert len(items) == 1
    return items[0].id


def _run_to_failure(client: TestClient) -> str:
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    client.app.state.worker.pump()
    client.app.state.worker.join()
    submission_id = _submission_id(client)
    failed = client.app.state.store.get(submission_id)
    pipeline: _Pipeline = client.pipeline  # type: ignore[attr-defined]
    assert failed is not None
    assert failed.status == "failed" and failed.error == ANALYSIS_FAILED
    assert any("analyze" in call for call in pipeline.calls)
    return submission_id


@pytest.fixture
def retry_site(tmp_path: Path):
    url = _database_url()
    accounts = AccountStore(url)
    accounts.ensure_schema()
    accounts.clear()
    telemetry = TelemetryStore(url)
    telemetry.ensure_schema()
    pipeline = _Pipeline()
    client = _app(tmp_path, pipeline, url, accounts, telemetry)
    yield client, accounts, pipeline
    accounts.clear()


def test_worker_skips_analyze_when_vision_manifest_is_preserved(retry_site) -> None:
    client, _accounts, pipeline = retry_site
    submission_id = _run_to_failure(client)
    pipeline.calls.clear()
    pipeline.fail_coach_inputs = False
    store = client.app.state.store
    analysis_dir = str(client.app.state.settings.root / "analysis" / submission_id)
    queued = store.requeue_failed_preserve_analysis(submission_id, analysis_dir, "2026-11-28T00:00:00Z")
    assert queued is not None and queued.status == "queued"
    client.app.state.worker.pump()
    client.app.state.worker.join()
    assert client.app.state.store.get(submission_id).status == "complete"
    assert not any("analyze" in call for call in pipeline.calls)
    assert any("coach-inputs" in call for call in pipeline.calls)


def test_admin_retry_resumes_without_rerunning_analyze(retry_site) -> None:
    client, accounts, pipeline = retry_site
    submission_id = _run_to_failure(client)
    session = _session(accounts, "retry-admin@example.test", "admin")
    client.cookies.set(SESSION_COOKIE, session)
    pipeline.calls.clear()
    pipeline.fail_coach_inputs = False
    response = client.post(
        f"/api/admin/requests/{submission_id}/retry",
        json={"note": "Resume after site restart."},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["submission"]["resume_vision"] is False
    assert body["submission"]["status"] == "queued"
    client.app.state.worker.pump()
    client.app.state.worker.join()
    assert client.app.state.store.get(submission_id).status == "complete"
    assert not any("analyze" in call for call in pipeline.calls)


def test_admin_retry_is_refused_without_a_vision_manifest(retry_site) -> None:
    client, accounts, _pipeline = retry_site
    created = _create(client)
    submission_id = _submission_id(client)
    store = client.app.state.store

    def mark_failed(item):
        item.status = "failed"
        item.error = ANALYSIS_FAILED
        item.processing_started_at = "2026-11-28T00:00:00Z"

    store.update(submission_id, mark_failed)
    session = _session(accounts, "retry-deny@example.test", "admin")
    client.cookies.set(SESSION_COOKIE, session)
    response = client.post(
        f"/api/admin/requests/{submission_id}/retry",
        json={"note": "Should not queue."},
    )
    assert response.status_code == 409
    assert store.get(submission_id).status == "failed"
    del created