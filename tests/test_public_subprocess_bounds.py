"""CLI stage deadlines terminate the whole process group and free the worker slot."""

from __future__ import annotations

import json
import os
import signal
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from game_language_helpers import FAKE_DETECTED_LANGUAGE, analyze_detects
from public_site.app import create_app
from public_site.errors import ANALYSIS_FAILED, INTERRUPTED
from public_site.media_probe import ProbeFacts
from public_site.settings import PublicSettings
from public_site.store import PublicStore
from public_site.telemetry import Stage
from public_site.worker import (
    STAGE_TIMEOUT_EXIT_CODE,
    PublicWorker,
    StageTimeout,
    subprocess_run,
)

from splatoon3_ai_coach.config.paths import default_config_path
from splatoon3_ai_coach.media.vision_manifest import VISION_MANIFEST_FILENAME

_WAIT = 8.0


def _settings(tmp_path: Path, **overrides) -> PublicSettings:
    root = tmp_path / "public"
    root.mkdir(parents=True, exist_ok=True)
    values = {
        "root": root,
        "config_path": default_config_path(),
        "static_dir": tmp_path / "no-dist",
        "dev_mode": True,
        "worker_id": "worker-timeout",
        "public_base_url": "http://coach.example",
        "max_video_bytes": 1000,
        "submissions_per_hour": 100,
        "guest_submissions_per_hour": 100,
        "max_queued": 100,
        "analyze_timeout_seconds": 0.4,
        "coach_inputs_timeout_seconds": 0.4,
        "coach_prototype_timeout_seconds": 0.4,
    }
    values.update(overrides)
    return PublicSettings(**values)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _reap(pid: int | None) -> None:
    if pid is None or not _alive(pid):
        return
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        return
    for _ in range(50):
        if not _alive(pid):
            return
        time.sleep(0.05)


def test_subprocess_run_returns_zero_on_success() -> None:
    code = subprocess_run([sys.executable, "-c", "raise SystemExit(0)"], timeout=5.0)
    assert code == 0


def test_subprocess_run_preserves_nonzero_exit() -> None:
    code = subprocess_run([sys.executable, "-c", "raise SystemExit(7)"], timeout=5.0)
    assert code == 7


def test_subprocess_run_raises_when_deadline_expires() -> None:
    started = time.perf_counter()
    with pytest.raises(StageTimeout):
        subprocess_run(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            timeout=0.3,
        )
    assert time.perf_counter() - started < 5.0


def test_deadline_terminates_orphaned_child_in_process_group(tmp_path: Path) -> None:
    child_pid_path = tmp_path / "child.pid"
    survived = tmp_path / "survived"
    script = f"""
import os, sys, time
child = os.fork()
if child == 0:
    open({str(child_pid_path)!r}, "w", encoding="utf-8").write(str(os.getpid()))
    time.sleep(60)
    open({str(survived)!r}, "w", encoding="utf-8").write("alive")
    os._exit(0)
time.sleep(60)
"""
    child_pid: int | None = None
    try:
        with pytest.raises(StageTimeout):
            subprocess_run([sys.executable, "-c", script], timeout=0.4)
        for _ in range(50):
            if child_pid_path.is_file():
                break
            time.sleep(0.05)
        assert child_pid_path.is_file()
        child_pid = int(child_pid_path.read_text(encoding="utf-8"))
        for _ in range(50):
            if not _alive(child_pid):
                break
            time.sleep(0.05)
        assert not _alive(child_pid)
        assert not survived.is_file()
    finally:
        _reap(child_pid)


def test_worker_timeout_records_interrupted_and_releases_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path)
    store = PublicStore(settings.root)
    app = create_app(
        settings,
        store=store,
        verifier=lambda token: token == "ok",
        probe=lambda _path: ProbeFacts(12.0, 1920, 1080, "mp4"),
        run_command=subprocess_run,
        start_worker=False,
    )
    client = TestClient(app)
    worker: PublicWorker = client.app.state.worker

    def sleepy_analyze(_settings, video: Path, out: Path) -> list[str]:
        return [sys.executable, "-c", "import time; time.sleep(30)"]

    monkeypatch.setattr("public_site.worker.analyze_argv", sleepy_analyze)
    created = client.post(
        "/api/submissions",
        json={
            "turnstile_token": "ok",
            "filename": "match.mp4",
            "size_bytes": 8,
            "content_type": "video/mp4",
        },
    )
    assert created.status_code == 200, created.text
    body = created.json()
    token = body["token"]
    upload = body["upload"]
    assert (
        client.put(
            upload["url"], content=b"12345678", headers=upload["headers"]
        ).status_code
        == 200
    )
    assert client.post(f"/api/submissions/{token}/uploaded").status_code == 200
    worker.pump()
    deadline = time.time() + _WAIT
    submission_id = None
    while time.time() < deadline:
        rows = store.list_submissions()
        assert len(rows) == 1
        submission_id = rows[0].id
        if rows[0].status == "failed":
            break
        time.sleep(0.05)
    assert submission_id is not None
    finished = store.get(submission_id)
    assert finished is not None
    assert finished.status == "failed"
    assert finished.error == INTERRUPTED
    assert worker.active_jobs == 0
    assert worker.is_running(submission_id) is False


def test_worker_timeout_cleans_temporary_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path)
    store = PublicStore(settings.root)
    app = create_app(
        settings,
        store=store,
        verifier=lambda token: token == "ok",
        probe=lambda _path: ProbeFacts(12.0, 1920, 1080, "mp4"),
        run_command=subprocess_run,
        start_worker=False,
    )
    client = TestClient(app)
    worker: PublicWorker = client.app.state.worker
    service = client.app.state.service
    temp_paths: list[Path] = []

    def sleepy_analyze(_settings, video: Path, out: Path) -> list[str]:
        return [sys.executable, "-c", "import time; time.sleep(30)"]

    monkeypatch.setattr("public_site.worker.analyze_argv", sleepy_analyze)
    created = client.post(
        "/api/submissions",
        json={
            "turnstile_token": "ok",
            "filename": "match.mp4",
            "size_bytes": 8,
            "content_type": "video/mp4",
        },
    )
    body = created.json()
    token = body["token"]
    upload = body["upload"]
    client.put(upload["url"], content=b"12345678", headers=upload["headers"])
    client.post(f"/api/submissions/{token}/uploaded")

    real_local = service.storage.local_file

    def temporary_local(object_key: str, dest: Path):
        path, _temporary = real_local(object_key, dest)
        scratch = dest.with_name(dest.name + ".scratch")
        scratch.parent.mkdir(parents=True, exist_ok=True)
        scratch.write_bytes(path.read_bytes())
        temp_paths.append(scratch)
        return scratch, True

    service.storage.local_file = temporary_local  # type: ignore[method-assign]
    worker.pump()
    deadline = time.time() + _WAIT
    while time.time() < deadline:
        row = store.list_submissions()[0]
        if row.status == "failed":
            break
        time.sleep(0.05)
    assert store.list_submissions()[0].error == INTERRUPTED
    assert temp_paths
    assert all(not path.exists() for path in temp_paths)
    assert worker.active_jobs == 0


def test_worker_nonzero_analyze_still_fails_as_analysis(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path, analyze_timeout_seconds=5.0)
    store = PublicStore(settings.root)
    app = create_app(
        settings,
        store=store,
        verifier=lambda token: token == "ok",
        probe=lambda _path: ProbeFacts(12.0, 1920, 1080, "mp4"),
        run_command=subprocess_run,
        start_worker=False,
    )
    client = TestClient(app)
    worker: PublicWorker = client.app.state.worker

    def fail_analyze(_settings, video: Path, out: Path) -> list[str]:
        return [sys.executable, "-c", "raise SystemExit(1)"]

    monkeypatch.setattr("public_site.worker.analyze_argv", fail_analyze)
    created = client.post(
        "/api/submissions",
        json={
            "turnstile_token": "ok",
            "filename": "match.mp4",
            "size_bytes": 8,
            "content_type": "video/mp4",
        },
    )
    body = created.json()
    token = body["token"]
    upload = body["upload"]
    client.put(upload["url"], content=b"12345678", headers=upload["headers"])
    client.post(f"/api/submissions/{token}/uploaded")
    worker.pump()
    deadline = time.time() + _WAIT
    while time.time() < deadline:
        row = store.list_submissions()[0]
        if row.status == "failed":
            break
        time.sleep(0.05)
    finished = store.list_submissions()[0]
    assert finished.status == "failed"
    assert finished.error == ANALYSIS_FAILED
    assert worker.active_jobs == 0


def test_coach_match_timeout_uses_prototype_deadline_and_skips_v1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(
        tmp_path,
        coach_pipeline="match_v2",
        analyze_timeout_seconds=30,
        coach_inputs_timeout_seconds=30,
        coach_prototype_timeout_seconds=0.4,
    )
    store = PublicStore(settings.root)
    app = create_app(
        settings,
        store=store,
        verifier=lambda token: token == "ok",
        probe=lambda _path: ProbeFacts(12.0, 1920, 1080, "mp4"),
        run_command=subprocess_run,
        start_worker=False,
    )
    client = TestClient(app)
    worker: PublicWorker = client.app.state.worker
    assert worker._timeout_for(Stage.COACH_MATCH) == 0.4
    assert worker._timeout_for(Stage.COACH_PROTOTYPE) == 0.4
    commands: list[str] = []

    def fast_analyze(_settings, _video: Path, out: Path) -> list[str]:
        out.mkdir(parents=True, exist_ok=True)
        (out / VISION_MANIFEST_FILENAME).write_text(
            json.dumps({"game_language": {"language": "en"}}),
            encoding="utf-8",
        )
        return [sys.executable, "-c", "raise SystemExit(0)"]

    def tracked_coach(
        _settings, _analysis: Path, subcommand: str, extra: list[str] | None = None
    ) -> list[str]:
        commands.append(subcommand)
        if subcommand == "coach-match":
            return [sys.executable, "-c", "import time; time.sleep(30)"]
        return [sys.executable, "-c", "raise SystemExit(9)"]

    monkeypatch.setattr("public_site.worker.analyze_argv", fast_analyze)
    monkeypatch.setattr("public_site.worker.coach_argv", tracked_coach)
    created = client.post(
        "/api/submissions",
        json={
            "turnstile_token": "ok",
            "filename": "match.mp4",
            "size_bytes": 8,
            "content_type": "video/mp4",
        },
    )
    body = created.json()
    token = body["token"]
    upload = body["upload"]
    assert (
        client.put(
            upload["url"], content=b"12345678", headers=upload["headers"]
        ).status_code
        == 200
    )
    assert client.post(f"/api/submissions/{token}/uploaded").status_code == 200
    started = time.perf_counter()
    worker.pump()
    deadline = time.time() + _WAIT
    while time.time() < deadline:
        row = store.list_submissions()[0]
        if row.status == "failed":
            break
        time.sleep(0.05)
    finished = store.list_submissions()[0]
    assert finished.status == "failed"
    assert finished.error == INTERRUPTED
    assert finished.outcome is None
    assert commands == ["coach-match"]
    assert time.perf_counter() - started < 5.0
    assert worker.active_jobs == 0
    assert worker.is_running(finished.id) is False


def test_injected_run_command_still_drives_coaching(tmp_path: Path) -> None:
    """Existing fake run_command path (no real subprocess) stays unchanged."""
    calls: list[list[str]] = []

    def run(argv: list[str]) -> int:
        calls.append(argv)
        if "coach-inputs" in argv:
            from splatoon3_ai_coach.cli.coach_inputs import NO_COACHING_UNITS_EXIT_CODE

            return NO_COACHING_UNITS_EXIT_CODE
        return 0

    settings = _settings(tmp_path, analyze_timeout_seconds=30.0)
    store = PublicStore(settings.root)
    app = create_app(
        settings,
        store=store,
        verifier=lambda token: token == "ok",
        probe=lambda _path: ProbeFacts(12.0, 1920, 1080, "mp4"),
        run_command=analyze_detects(run, language=FAKE_DETECTED_LANGUAGE),
        start_worker=False,
    )
    client = TestClient(app)
    worker: PublicWorker = client.app.state.worker
    created = client.post(
        "/api/submissions",
        json={
            "turnstile_token": "ok",
            "filename": "match.mp4",
            "size_bytes": 8,
            "content_type": "video/mp4",
        },
    )
    body = created.json()
    token = body["token"]
    upload = body["upload"]
    client.put(upload["url"], content=b"12345678", headers=upload["headers"])
    client.post(f"/api/submissions/{token}/uploaded")
    worker.pump()
    deadline = time.time() + _WAIT
    while time.time() < deadline:
        row = store.list_submissions()[0]
        if row.status == "complete":
            break
        time.sleep(0.05)
    finished = store.list_submissions()[0]
    assert finished.status == "complete"
    assert finished.outcome == "no_deaths"
    assert any("analyze" in argv for argv in calls)
    assert any("coach-inputs" in argv for argv in calls)
    assert STAGE_TIMEOUT_EXIT_CODE == 124
