"""Public submissions: token privacy, upload checks, worker, and notices."""

from __future__ import annotations

import hashlib
import json
import math
import subprocess
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from coach_artifact_helpers import index_entry, video_durations, write_prototype_unit
from fastapi.testclient import TestClient
from game_language_helpers import FAKE_DETECTED_LANGUAGE, analyze_detects
from loguru import logger
from public_site.app import create_app
from public_site.errors import (
    ANALYSIS_FAILED,
    CAPACITY,
    COACHING_FAILED,
    EXPIRED,
    GAME_LANGUAGE_UNDETERMINED,
    INTERRUPTED,
    PROBE_CONTAINER,
    PROBE_DIMENSIONS,
    PROBE_DURATION,
    PROBE_STREAM,
    RATE_LIMIT,
    UPLOAD_MISSING,
    UPLOAD_UNFINISHED,
)
from public_site.frames import extract_frames, ffmpeg_argv, frame_seek, moment_seek
from public_site.match_report_persist import MATCH_PROJECTION, is_match_envelope
from public_site.media_probe import ProbeFacts, ProbeRejected, interpret_probe
from public_site.models import Submission
from public_site.report_publisher import ReportPublisher
from public_site.results import load_result
from public_site.s3sign import presign
from public_site.settings import PublicSettings
from public_site.share_page import MATCH_COACHING, review_html
from public_site.storage import LocalStorage, R2Storage
from public_site.store import PublicStore, add_days, utc_now
from public_site.worker import PublicWorker, pin_coach_pipeline
from typer.testing import CliRunner

from splatoon3_ai_coach.cli.analyze import GAME_LANGUAGE_UNDETERMINED_EXIT_CODE
from splatoon3_ai_coach.cli.app import app as cli_app
from splatoon3_ai_coach.cli.coach_inputs import NO_COACHING_UNITS_EXIT_CODE
from splatoon3_ai_coach.coach.artifacts import (
    CoachingIndexEntry,
    PrototypeIndex,
    PrototypeIndexEntry,
    write_assessment_artifacts,
    write_prototype_index,
)
from splatoon3_ai_coach.coach.llm_client import CoachingAssessment
from splatoon3_ai_coach.coach.llm_runs import empty_coaching_assessment
from splatoon3_ai_coach.config.paths import default_config_path

STATEMENT = "No map overlay was observed before death."
_AWS_SIGNATURE = "aeeed9bbccd4d02ee5c0109b86d86835f995330da4c265957d157751f604d404"


def _settings(tmp_path: Path, **overrides) -> PublicSettings:
    root = tmp_path / "public"
    root.mkdir(parents=True, exist_ok=True)
    values = {
        "root": root,
        "config_path": default_config_path(),
        "static_dir": tmp_path / "no-dist",
        "dev_mode": True,
        "worker_id": "worker-test",
        "public_base_url": "http://coach.example",
        "max_video_bytes": 1000,
    }
    values.update(overrides)
    return PublicSettings(**values)


def _probe_ok(_path: Path) -> ProbeFacts:
    return ProbeFacts(12.0, 1920, 1080, "mp4")


def _client(tmp_path: Path, **kwargs) -> TestClient:
    probe = kwargs.pop("probe", _probe_ok)
    run_command = kwargs.pop("run_command", lambda _argv: 0)
    game_language = kwargs.pop("game_language", FAKE_DETECTED_LANGUAGE)
    if game_language is not None:
        run_command = analyze_detects(run_command, language=game_language)
    storage = kwargs.pop("storage", None)
    telemetry = kwargs.pop("telemetry", None)
    settings = _settings(tmp_path, **kwargs)
    store = PublicStore(settings.root)
    app = create_app(
        settings,
        store=store,
        storage=storage,
        verifier=lambda token: token == "ok",
        probe=probe,
        run_command=run_command,
        start_worker=False,
        telemetry=telemetry,
    )
    client = TestClient(app)
    client.app = app
    return client


def _create(client: TestClient, **extra) -> dict:
    body = {
        "turnstile_token": "ok",
        "filename": "match.mp4",
        "size_bytes": 8,
        "content_type": "video/mp4",
    }
    body.update(extra)
    response = client.post("/api/submissions", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def _put(client: TestClient, created: dict, content: bytes = b"12345678") -> str:
    upload = created["upload"]
    response = client.put(upload["url"], content=content, headers=upload["headers"])
    assert response.status_code == 200, response.text
    return created["token"]


def test_turnstile_failure_writes_nothing(tmp_path: Path) -> None:
    client = _client(tmp_path)
    response = client.post(
        "/api/submissions",
        json={
            "turnstile_token": "nope",
            "filename": "match.mp4",
            "size_bytes": 8,
            "content_type": "video/mp4",
            },
    )
    assert response.status_code == 400
    root = client.app.state.settings.root
    assert list((root / "submissions").glob("*.json")) == []
    assert not (root / "rate_limits.json").is_file()


def test_submission_needs_no_game_language_and_ignores_a_legacy_one(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    plain = _create(client)
    legacy = _create(client, language="ja")
    root = client.app.state.settings.root
    for path in (root / "submissions").glob("*.json"):
        assert "language" not in json.loads(path.read_text(encoding="utf-8"))
    assert plain["token"] and legacy["token"]


def test_old_submission_json_with_language_still_loads(tmp_path: Path) -> None:
    client = _client(tmp_path)
    _create(client)
    path = next((client.app.state.settings.root / "submissions").glob("*.json"))
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["language"] = "ja"
    path.write_text(json.dumps(raw), encoding="utf-8")
    stored = client.app.state.store.list_submissions()[0]
    assert stored.id == raw["id"]
    assert "language" not in stored.model_dump()


@pytest.mark.parametrize(
    ("submitted", "site_locale"),
    [(None, "ja"), ("ja", "en"), ("en", "ja")],
)
def test_analyze_never_receives_a_submitted_or_site_language(
    tmp_path: Path, submitted: str | None, site_locale: str
) -> None:
    calls: list[list[str]] = []
    client = _client(
        tmp_path, run_command=lambda argv: calls.append(argv) or 0
    )
    created = _create(client, **({"language": submitted} if submitted else {}))
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    assert client.get(f"/api/submissions/{token}?locale={site_locale}").status_code == 200
    client.app.state.worker.pump()
    client.app.state.worker.join()
    analyze = next(argv for argv in calls if "analyze" in argv)
    assert "--language" not in analyze
    assert not {"en", "ja"} & set(analyze)


def test_token_is_hashed_and_absent_from_json(tmp_path: Path) -> None:
    client = _client(tmp_path)
    created = _create(client, notify=True, email="player@example.com", display_name="Rin")
    token = created["token"]
    assert token not in created["upload"]["url"]
    root = client.app.state.settings.root
    blob = "\n".join(path.read_text() for path in root.rglob("*.json"))
    assert token not in blob
    assert "player@example.com" in blob
    stored = client.app.state.store.list_submissions()[0]
    assert stored.access_token_hash != token
    assert stored.input_type == "video"


def test_review_code_is_not_a_route_or_a_stored_input(tmp_path: Path) -> None:
    client = _client(tmp_path)
    created = _create(client, review_code="ABCD-1234", input_type="review_code")
    assert created["review_path"].endswith(created["token"])
    stored = client.app.state.store.list_submissions()[0]
    assert stored.input_type == "video"
    assert stored.source == "upload"
    paths = client.app.openapi()["paths"]
    assert not any("review_code" in path or "review-code" in path for path in paths)
    assert client.get("/api/submissions").status_code in {404, 405}
    assert client.get(f"/api/submissions/{stored.id}").status_code == 404


def test_rate_limit_and_queue_cap(tmp_path: Path) -> None:
    client = _client(tmp_path, max_queued=2)
    _create(client)
    _create(client)
    limited = client.post(
        "/api/submissions",
        json={
            "turnstile_token": "ok",
            "filename": "match.mp4",
            "size_bytes": 8,
            "content_type": "video/mp4",
            },
    )
    assert limited.status_code == 429
    assert limited.json()["detail"] == RATE_LIMIT
    rate = (client.app.state.settings.root / "rate_limits.json").read_text()
    assert "testclient" not in rate

    capped = _client(tmp_path / "cap", max_queued=1)
    _create(capped)
    again = capped.post(
        "/api/submissions",
        json={
            "turnstile_token": "ok",
            "filename": "other.mov",
            "size_bytes": 4,
            "content_type": "video/quicktime",
        },
    )
    assert again.status_code == 429
    assert again.json()["detail"] == CAPACITY


def test_confirm_checks_the_object_before_queueing(tmp_path: Path) -> None:
    client = _client(tmp_path)
    created = _create(client)
    missing = client.post(f"/api/submissions/{created['token']}/uploaded")
    assert missing.status_code == 400
    assert missing.json()["detail"] == UPLOAD_MISSING
    assert client.app.state.store.list_submissions()[0].status == "received"

    short = _put(client, created, content=b"1234")
    mismatch = client.post(f"/api/submissions/{short}/uploaded")
    assert mismatch.status_code == 400
    assert client.app.state.store.list_submissions()[0].status == "received"

    owned = _client(tmp_path / "owned")
    created = _create(owned)
    _put(owned, created)
    submission = owned.app.state.store.list_submissions()[0]
    video = owned.app.state.store.get_video(submission.id)
    video.object_key = "submissions/ffffffffffffffffffffffffffffffff/source.mp4"
    other = owned.app.state.settings.root / "objects" / video.object_key
    other.parent.mkdir(parents=True)
    other.write_bytes(b"12345678")
    owned.app.state.store.save_video(video)
    rejected = owned.post(f"/api/submissions/{created['token']}/uploaded")
    assert rejected.status_code == 400
    assert owned.app.state.store.list_submissions()[0].status == "received"


def test_probe_failure_does_not_take_a_slot(tmp_path: Path) -> None:
    def reject(_path: Path) -> ProbeFacts:
        raise ProbeRejected(PROBE_DURATION)

    client = _client(tmp_path, probe=reject)
    created = _create(client)
    token = _put(client, created)
    response = client.post(f"/api/submissions/{token}/uploaded")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "failed"
    assert body["error"] == PROBE_DURATION
    assert body["result"] is None
    submission = client.app.state.store.list_submissions()[0]
    video = client.app.state.store.get_video(submission.id)
    assert client.app.state.service.storage.head(video.object_key) is None


def test_public_view_hides_internal_fields(tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def run(argv: list[str]) -> int:
        calls.append(argv)
        if "coach-inputs" in argv:
            _write_coaching(Path(argv[argv.index("coach-inputs") + 1]))
        if "coach-prototype" in argv:
            _write_assessment(Path(argv[argv.index("coach-prototype") + 1]))
        return 0

    client = _client(tmp_path, run_command=run)
    created = _create(client, display_name="Rin")
    token = _put(client, created)
    queued = client.post(f"/api/submissions/{token}/uploaded")
    assert queued.json()["status"] == "queued"
    assert queued.json()["step"] == "queued"
    assert client.app.state.worker.pump() is True
    client.app.state.worker.join()
    response = client.get(f"/api/submissions/{token}")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "complete"
    assert body["display_name"] == "Rin"
    assert body["coaching_pipeline"] == "unit_v1"
    assert body["match_report"] is None
    moment = body["result"]["moments"][0]
    assert moment["statements"] == [STATEMENT]
    assert moment["video_time"] == 72.5
    assert moment["scenario_type"] == "death_episode"
    prose = "The player did not check the map overlay before death."
    assert moment["assessment"] == prose
    text = response.text
    for hidden in (
        "analysis_dir",
        "object_key",
        "worker_id",
        "access_token",
        "email",
        "user_prompt",
        "system_prompt",
        empty_coaching_assessment().assessment,
    ):
        assert hidden not in text
    assert calls[0][calls[0].index("analyze") + 0] == "analyze"
    assert "--call-llm" in calls[2]
    stored = client.app.state.store.list_submissions()[0]
    assert stored.worker_id == "worker-test"
    assert stored.processing_started_at


def test_startup_fails_in_flight_without_running_the_cli(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    store = PublicStore(settings.root)
    now = utc_now()
    processing = _record(
        status="processing",
        worker_id="old-worker",
        started=now,
        now=now,
    )
    validating = _record(status="validating", now=now)
    queued = _record(status="queued", now=now)
    for item in (processing, validating, queued):
        store.save_submission(item)
    calls: list[list[str]] = []
    PublicWorker(
        settings,
        store,
        create_app(
            settings,
            store=store,
            verifier=lambda _token: False,
            start_worker=False,
            run_command=lambda argv: calls.append(argv) or 0,
        ).state.service,
        run_command=lambda argv: calls.append(argv) or 0,
        start_thread=False,
    )
    assert store.get(processing.id).status == "failed"
    assert store.get(processing.id).error == INTERRUPTED
    assert store.get(processing.id).worker_id == "old-worker"
    assert store.get(validating.id).status == "failed"
    assert store.get(queued.id).status == "queued"
    assert calls == []


def test_analyze_failure_skips_later_stages(tmp_path: Path) -> None:
    calls: list[str] = []

    def run(argv: list[str]) -> int:
        if "analyze" in argv:
            calls.append("analyze")
            return 1
        calls.append(argv[1] if len(argv) > 1 else "")
        return 0

    client = _client(tmp_path, run_command=run)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    assert client.app.state.worker.pump() is True
    client.app.state.worker.join()
    stored = client.app.state.store.list_submissions()[0]
    assert stored.status == "failed"
    assert stored.error == ANALYSIS_FAILED
    assert calls == ["analyze"]


def test_undetermined_game_language_has_its_own_failure_message(tmp_path: Path) -> None:
    calls: list[str] = []

    def run(argv: list[str]) -> int:
        calls.append("analyze" if "analyze" in argv else argv[1])
        return GAME_LANGUAGE_UNDETERMINED_EXIT_CODE if "analyze" in argv else 0

    client = _client(tmp_path, run_command=run)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    assert client.app.state.worker.pump() is True
    client.app.state.worker.join()
    stored = client.app.state.store.list_submissions()[0]
    assert stored.status == "failed"
    assert stored.error == GAME_LANGUAGE_UNDETERMINED
    assert calls == ["analyze"]
    view = client.get(f"/api/submissions/{token}").json()
    assert view["error"] == "Game language could not be determined from the recording."
    assert view["error_key"] == "game_language_undetermined"


_LANGUAGE_EVENTS = ("game_language:", "completed")


def _language_run(tmp_path: Path, run, **kwargs) -> tuple[TestClient, _TelemetryRecorder]:
    telemetry = _TelemetryRecorder()
    body = kwargs.pop("body", {})
    client = _client(tmp_path, run_command=run, telemetry=telemetry, **kwargs)
    created = _create(client, **body)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    assert client.app.state.worker.pump() is True
    client.app.state.worker.join()
    return client, telemetry


def test_undetermined_language_is_a_failed_run_without_coaching(tmp_path: Path) -> None:
    stages: list[str] = []

    def run(argv: list[str]) -> int:
        stages.append(argv[argv.index("analyze")] if "analyze" in argv else argv[1])
        return GAME_LANGUAGE_UNDETERMINED_EXIT_CODE if "analyze" in argv else 0

    client, telemetry = _language_run(tmp_path, run, game_language=None)
    stored = client.app.state.store.list_submissions()[0]
    assert stored.status == "failed" and stored.outcome is None
    assert stages == ["analyze"]
    analysis = Path(stored.analysis_dir)
    assert not (analysis / "coach_inputs").exists()
    assert not (analysis / "coach_prototype").exists()
    worker_events = telemetry.events[telemetry.events.index("started") :]
    assert worker_events == [
        "started",
        "analyze:started",
        "analyze:finished",
        "failed:game_language_undetermined",
    ]
    assert not [e for e in telemetry.events if e.startswith(_LANGUAGE_EVENTS)]


def test_analyze_success_without_a_detected_language_never_reaches_coaching(
    tmp_path: Path,
) -> None:
    stages: list[str] = []

    def run(argv: list[str]) -> int:
        stages.append("analyze" if "analyze" in argv else argv[1])
        return 0

    client, telemetry = _language_run(tmp_path, run, game_language=None)
    stored = client.app.state.store.list_submissions()[0]
    assert stored.status == "failed"
    assert stored.error == ANALYSIS_FAILED
    assert stages == ["analyze"]
    assert "failed:analysis_failed" in telemetry.events
    assert not [e for e in telemetry.events if e.startswith(_LANGUAGE_EVENTS)]


@pytest.mark.parametrize("detected", ["en", "ja", "fr", "es"])
def test_completed_run_records_the_detected_language_not_the_submitted_one(
    tmp_path: Path, detected: str
) -> None:
    submitted = "ja" if detected == "en" else "en"
    client, telemetry = _language_run(
        tmp_path,
        _finish_coaching,
        game_language=detected,
        body={"language": submitted},
    )
    stored = client.app.state.store.list_submissions()[0]
    assert stored.status == "complete"
    assert f"game_language:{detected}" in telemetry.events
    assert telemetry.events[-1] == f"completed:{detected}"
    language_events = [e for e in telemetry.events if "language" in e or "completed" in e]
    assert not any(e.endswith(f":{submitted}") for e in language_events)


def test_undetermined_game_language_has_its_own_telemetry_code() -> None:
    from public_site.telemetry import Diagnostic, ErrorCode, classify_error

    assert classify_error(GAME_LANGUAGE_UNDETERMINED) == (
        ErrorCode.GAME_LANGUAGE_UNDETERMINED,
        Diagnostic.NONZERO_EXIT,
    )
    assert classify_error(ANALYSIS_FAILED)[0] is ErrorCode.ANALYSIS_FAILED


def test_llm_failure_is_not_reported_as_coaching_success(tmp_path: Path) -> None:
    def run(argv: list[str]) -> int:
        if "coach-inputs" in argv:
            _write_coaching(Path(argv[argv.index("coach-inputs") + 1]))
            return 0
        if "coach-prototype" in argv:
            return 1
        return 0

    client = _client(tmp_path, run_command=run)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    client.app.state.worker.pump()
    client.app.state.worker.join()
    body = client.get(f"/api/submissions/{token}").json()
    assert body["status"] == "failed"
    assert body["result"] is None


def test_notices_keep_the_token_out_of_the_subject_and_logs(tmp_path: Path) -> None:
    client = _client(tmp_path)
    created = _create(client, notify=True, email="player@example.com")
    token = _put(client, created)
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(str(message)))
    try:
        client.post(f"/api/submissions/{token}/uploaded")
    finally:
        logger.remove(sink)
    root = client.app.state.settings.root
    outbox = list((root / "outbox").glob("*.txt"))
    assert len(outbox) == 1
    submission_id = client.app.state.store.list_submissions()[0].id
    assert outbox[0].name == f"{submission_id}.received.txt"
    mail = outbox[0].read_text().splitlines()
    assert mail[1] == "Subject: We received your Splatoon 3 match"
    assert token not in mail[1]
    assert "View your review" in outbox[0].read_text()
    assert all(token not in line for line in lines)
    assert any("notice received sent" in line for line in lines)


def test_expiry_deletes_media_and_email(tmp_path: Path) -> None:
    client = _client(tmp_path)
    created = _create(client, notify=True, email="player@example.com", display_name="Rin")
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    later = datetime.now(UTC) + timedelta(days=31)
    client.app.state.service.maintain(later)
    stored = client.app.state.store.list_submissions()[0]
    assert stored.status == "expired"
    assert stored.email is None
    assert stored.display_name is None
    assert stored.access_token_hash
    video = client.app.state.store.get_video(stored.id)
    assert video.object_key == ""
    body = client.get(f"/api/submissions/{token}").json()
    assert body["status"] == "expired"
    assert body["error"] == EXPIRED
    assert "player@example.com" not in client.get(f"/api/submissions/{token}").text


def test_expiry_clears_identity_even_when_analysis_deletion_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from public_site import service as service_module

    client = _client(tmp_path)
    created = _create(client, notify=True, email="player@example.com", display_name="Rin")
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    store = client.app.state.store
    stored = store.list_submissions()[0]
    analysis = tmp_path / "analysis" / stored.id
    analysis.mkdir(parents=True)
    (analysis / "report.json").write_text("{}", encoding="utf-8")
    stored.analysis_dir = str(analysis)
    store.save_submission(stored)
    real_remove = service_module._remove_tree
    attempts = 0

    def fail_once(path: Path) -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise OSError("injected")
        real_remove(path)

    monkeypatch.setattr(service_module, "_remove_tree", fail_once)
    later = datetime.now(UTC) + timedelta(days=31)
    client.app.state.service.maintain(later)
    failed = store.get(stored.id)
    assert failed.status == "expired"
    assert failed.email is None and failed.display_name is None
    assert failed.analysis_dir == str(analysis) and analysis.exists()
    assert client.get(f"/api/submissions/{token}").json()["result"] is None
    client.app.state.service.maintain(later + timedelta(seconds=1))
    assert store.get(stored.id).analysis_dir is None
    assert not analysis.exists()


def test_abandoned_upload_releases_the_queue(tmp_path: Path) -> None:
    client = _client(tmp_path, upload_url_seconds=60)
    _create(client)
    later = datetime.now(UTC) + timedelta(minutes=5)
    client.app.state.service.maintain(later)
    stored = client.app.state.store.list_submissions()[0]
    assert stored.status == "failed"
    assert stored.error == UPLOAD_UNFINISHED


def test_r2_mode_has_no_dev_upload_route(tmp_path: Path) -> None:
    storage = R2Storage(
        account_id="account",
        access_key_id="key",
        secret_access_key="secret",
        bucket="bucket",
    )
    client = _client(tmp_path, storage=storage)
    assert "/api/dev-upload/{grant_id}" not in client.app.openapi()["paths"]
    assert client.put("/api/dev-upload/abcdefghijklmnop").status_code == 404


def test_interpret_probe_accepts_a_normal_mp4_and_rejects_limits(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    payload = {
        "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2", "duration": "90.5"},
        "streams": [
            {
                "codec_type": "video",
                "width": 1920,
                "height": 1080,
                "codec_name": "av1",
            }
        ],
    }
    facts = interpret_probe(payload, settings)
    assert facts.duration_seconds == 90.5
    payload["format"]["duration"] = "1801"
    _raises(payload, settings, PROBE_DURATION)
    payload["format"]["duration"] = "10"
    payload["streams"][0]["width"] = 100
    _raises(payload, settings, PROBE_DIMENSIONS)
    payload["streams"] = [{"codec_type": "audio"}]
    _raises(payload, settings, PROBE_STREAM)
    payload["streams"] = [{"codec_type": "video", "width": 1280, "height": 720}]
    payload["format"]["format_name"] = "matroska"
    _raises(payload, settings, PROBE_CONTAINER)


def test_complete_deletes_the_source_video_outside_dev_mode(
    tmp_path: Path, monkeypatch
) -> None:
    # These storage lifecycle tests use fake source bytes; clips are tested separately.
    monkeypatch.setattr("public_site.service.missing_clips", lambda _analysis: False)
    client = _client(tmp_path, dev_mode=False, run_command=_finish_coaching)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    assert client.app.state.worker.pump() is True
    client.app.state.worker.join()
    stored = client.app.state.store.list_submissions()[0]
    video = client.app.state.store.get_video(stored.id)
    assert stored.status == "complete"
    assert video.object_key == ""
    assert client.app.state.service.storage.head(
        f"submissions/{stored.id}/source.mp4"
    ) is None
    assert client.get(f"/api/submissions/{token}").json()["status"] == "complete"


def test_dev_mode_keeps_the_source_video(tmp_path: Path) -> None:
    client = _client(tmp_path, run_command=_finish_coaching)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    client.app.state.worker.pump()
    client.app.state.worker.join()
    stored = client.app.state.store.list_submissions()[0]
    video = client.app.state.store.get_video(stored.id)
    assert video.object_key.endswith("source.mp4")
    assert client.app.state.service.storage.head(video.object_key) is not None


def test_failed_analysis_keeps_the_source_video(tmp_path: Path) -> None:
    def fail_analyze(argv: list[str]) -> int:
        return 1 if "analyze" in argv else 0

    client = _client(tmp_path, dev_mode=False, run_command=fail_analyze)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    client.app.state.worker.pump()
    client.app.state.worker.join()
    stored = client.app.state.store.list_submissions()[0]
    video = client.app.state.store.get_video(stored.id)
    assert stored.status == "failed"
    assert video.object_key.endswith("source.mp4")
    assert client.app.state.service.storage.head(video.object_key) is not None


def test_no_deaths_completes_with_an_empty_outcome(tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def no_units(argv: list[str]) -> int:
        calls.append(argv)
        return NO_COACHING_UNITS_EXIT_CODE if "coach-inputs" in argv else 0

    client = _client(tmp_path, dev_mode=False, run_command=no_units)
    created = _create(client, notify=True, email="player@example.com")
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    client.app.state.worker.pump()
    client.app.state.worker.join()
    stored = client.app.state.store.list_submissions()[0]
    assert stored.status == "complete"
    assert stored.outcome == "no_deaths"
    assert stored.error is None
    assert "no_moments" in stored.notices_sent
    assert not any("coach-prototype" in argv for argv in calls)
    view = client.get(f"/api/submissions/{token}").json()
    assert view["status"] == "complete"
    assert view["outcome"] == "no_deaths"
    assert view["error"] is None
    assert view["result"] is None


def test_unselected_deaths_complete_with_a_soft_empty_report(tmp_path: Path) -> None:
    """Deaths that score zero finish as ``no_moments``, not ``no_deaths`` or failure."""
    calls: list[list[str]] = []

    def unscored_units(argv: list[str]) -> int:
        calls.append(argv)
        if "coach-inputs" in argv:
            _write_unselected_coaching(Path(argv[argv.index("coach-inputs") + 1]))
            return 0
        return 0

    client = _client(tmp_path, dev_mode=False, run_command=unscored_units)
    created = _create(client, notify=True, email="player@example.com")
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    client.app.state.worker.pump()
    client.app.state.worker.join()
    stored = client.app.state.store.list_submissions()[0]
    assert stored.status == "complete"
    assert stored.outcome == "no_moments"
    assert stored.error is None
    assert "no_moments" in stored.notices_sent
    assert not any("coach-prototype" in argv for argv in calls)
    view = client.get(f"/api/submissions/{token}").json()
    assert view["status"] == "complete"
    assert view["outcome"] == "no_moments"
    assert view["result"] is None


def test_coached_submission_records_coached_outcome(tmp_path: Path) -> None:
    client = _client(tmp_path, run_command=_finish_coaching)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    client.app.state.worker.pump()
    client.app.state.worker.join()
    stored = client.app.state.store.list_submissions()[0]
    assert stored.status == "complete"
    assert stored.outcome == "coached"


def _pipeline_commands(calls: list[list[str]]) -> list[str]:
    """Coaching commands in invocation order. One argv contributes one name."""
    names = ("analyze", "coach-inputs", "coach-prototype", "coach-match")
    found: list[str] = []
    for argv in calls:
        found.extend(name for name in names if name in argv)
    return found


def _match_execution(
    *,
    outcome: str = "success",
    call_count: int = 1,
    **metadata: object,
) -> dict[str, object]:
    execution: dict[str, object] = {
        "prompt_version": "coach_match_system.txt",
        "prompt_hashes": None,
        "model": None,
        "call_count": call_count,
        "outcome": outcome,
    }
    execution.update(metadata)
    return execution


def _valid_match_report() -> dict[str, object]:
    return {
        "report_schema_version": "m4d-1",
        "match_summary": "Summary.",
        "key_moments": [],
        "strengths": [],
        "improvement_opportunity": None,
        "supporting_evidence": [],
        "next_match_advice": [],
        "knowledge_ids": [],
        "knowledge_grounding": "none",
        "limitations": [],
        "lens": "holistic",
    }


def _coach_match_run(
    calls: list[list[str]],
    *,
    code: int = 0,
    execution: dict[str, object] | None = None,
    report: bool = False,
) -> Callable[[list[str]], int]:
    """Record every argv and, on coach-match, plant the requested artifacts."""

    def run(argv: list[str]) -> int:
        calls.append(argv)
        if "coach-match" not in argv:
            return 0
        analysis = Path(argv[argv.index("coach-match") + 1])
        folder = analysis / "coach_match"
        folder.mkdir(parents=True, exist_ok=True)
        if execution is not None:
            (folder / "execution.json").write_text(
                json.dumps(execution), encoding="utf-8"
            )
        if report:
            (folder / "report.json").write_text(
                json.dumps(_valid_match_report()), encoding="utf-8"
            )
            (folder / "context.json").write_text(
                json.dumps(_valid_match_context()), encoding="utf-8"
            )
            (analysis / "game_flow.json").write_text("{}", encoding="utf-8")
        return code

    return run


def _valid_match_context() -> dict[str, object]:
    return {
        "analysis_id": "test",
        "battle_mode_id": "rainmaker",
        "stage_id": None,
        "game_flow_sha256": "abc",
        "match": {},
        "evidence": [],
    }


def _drive(client: TestClient) -> Submission:
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    client.app.state.worker.pump()
    client.app.state.worker.join()
    stored = client.app.state.store.list_submissions()[0]
    assert stored.analysis_dir
    return stored


def test_unit_v1_runs_inputs_then_prototype_and_never_coach_match(
    tmp_path: Path,
) -> None:
    calls: list[list[str]] = []

    def run(argv: list[str]) -> int:
        calls.append(argv)
        return _finish_coaching(argv)

    client = _client(tmp_path, run_command=run)
    stored = _drive(client)
    assert stored.status == "complete"
    assert stored.outcome == "coached"
    assert _pipeline_commands(calls) == [
        "analyze",
        "coach-inputs",
        "coach-prototype",
    ]
    prototype = next(argv for argv in calls if "coach-prototype" in argv)
    assert "--call-llm" in prototype
    assert "--config" in prototype


def test_match_v2_runs_one_coach_match_and_skips_v1_coaching(tmp_path: Path) -> None:
    calls: list[list[str]] = []
    client = _client(
        tmp_path,
        coach_pipeline="match_v2",
        llm_provider="cursor",
        run_command=_coach_match_run(
            calls,
            execution=_match_execution(),
            report=True,
        ),
    )
    stored = _drive(client)
    assert stored.status == "complete"
    assert _pipeline_commands(calls) == ["analyze", "coach-match"]
    match = next(argv for argv in calls if "coach-match" in argv)
    assert match.count("coach-match") == 1
    config_at = match.index("--config")
    assert match[config_at + 1] == str(client.app.state.settings.config_path)
    assert match[config_at + 2 :] == [
        "--call-llm",
        "--provider",
        "cursor",
        "--no-local-diagnostics",
    ]


def test_match_v2_report_invalid_fails_even_with_a_report(tmp_path: Path) -> None:
    calls: list[list[str]] = []
    client = _client(
        tmp_path,
        coach_pipeline="match_v2",
        run_command=_coach_match_run(
            calls,
            execution=_match_execution(outcome="report_invalid"),
            report=True,
        ),
    )
    stored = _drive(client)
    assert stored.status == "failed"
    assert stored.error == COACHING_FAILED
    assert stored.outcome is None
    assert _pipeline_commands(calls) == ["analyze", "coach-match"]
    assert (Path(stored.analysis_dir) / "coach_match" / "report.json").is_file()


def test_match_v2_partial_report_completes_with_normalized_metadata(
    tmp_path: Path,
) -> None:
    calls: list[list[str]] = []
    client = _client(
        tmp_path,
        coach_pipeline="match_v2",
        run_command=_coach_match_run(
            calls,
            execution=_match_execution(
                outcome="report_partial",
                accepted_claim_count=2,
                rejected_claim_count=1,
                report_sha256=hashlib.sha256(
                    json.dumps(_valid_match_report()).encode("utf-8")
                ).hexdigest(),
            ),
            report=True,
        ),
    )
    stored = _drive(client)
    assert stored.status == "complete"
    assert stored.outcome == "coached"


def test_match_v2_partial_report_rejects_a_stale_report_hash(tmp_path: Path) -> None:
    calls: list[list[str]] = []
    client = _client(
        tmp_path,
        coach_pipeline="match_v2",
        run_command=_coach_match_run(
            calls,
            execution=_match_execution(
                outcome="report_partial",
                accepted_claim_count=2,
                rejected_claim_count=1,
                report_sha256="a" * 64,
            ),
            report=True,
        ),
    )
    stored = _drive(client)
    assert stored.status == "failed"
    assert stored.error == COACHING_FAILED


def test_match_v2_success_completes_without_v1_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []

    def forbid_load(*_args, **_kwargs) -> None:
        raise AssertionError("load_result")

    def forbid_publish(*_args, **_kwargs) -> bool:
        raise AssertionError("publish")

    monkeypatch.setattr("public_site.results.load_result", forbid_load)
    monkeypatch.setattr(PublicWorker, "_publish_ready", forbid_publish)
    monkeypatch.setattr(ReportPublisher, "publish_now", forbid_publish)
    client = _client(
        tmp_path,
        coach_pipeline="match_v2",
        run_command=_coach_match_run(
            calls,
            execution=_match_execution(),
            report=True,
        ),
    )
    stored = _drive(client)
    analysis = Path(stored.analysis_dir)
    assert stored.status == "complete"
    assert stored.outcome == "coached"
    assert stored.step == "ready"
    assert stored.error is None
    assert _pipeline_commands(calls) == ["analyze", "coach-match"]
    assert "--provider" not in next(argv for argv in calls if "coach-match" in argv)
    assert not (analysis / ".pipeline_ready.json").is_file()
    assert not (analysis / "coach_inputs").exists()
    assert not (analysis / "coach_prototype").exists()


@pytest.mark.parametrize(
    ("execution", "report", "code"),
    [
        (None, True, 0),
        (_match_execution(), False, 0),
        (_match_execution(), True, 1),
        (_match_execution(call_count=0), True, 0),
        (_match_execution(call_count=2), True, 0),
        (_match_execution(outcome="provider_error"), True, 0),
        (_match_execution(outcome="prompt_version_mismatch"), True, 0),
    ],
)
def test_match_v2_rejects_an_unsuccessful_execution(
    tmp_path: Path,
    execution: dict[str, object] | None,
    report: bool,
    code: int,
) -> None:
    calls: list[list[str]] = []
    client = _client(
        tmp_path,
        coach_pipeline="match_v2",
        run_command=_coach_match_run(
            calls, code=code, execution=execution, report=report
        ),
    )
    stored = _drive(client)
    assert stored.status == "failed"
    assert stored.error == COACHING_FAILED
    assert stored.outcome is None
    assert _pipeline_commands(calls) == ["analyze", "coach-match"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, "unit_v1"),
        ("unit_v1", "unit_v1"),
        ("match_v2", "match_v2"),
        ("match-v2", "unit_v1"),
        ("", "unit_v1"),
    ],
)
def test_pin_coach_pipeline_fails_closed(
    raw: str | None, expected: str
) -> None:
    assert pin_coach_pipeline(raw) == expected


def test_execution_pins_pipeline_and_survives_setting_change(
    tmp_path: Path,
) -> None:
    calls: list[list[str]] = []
    planted = _coach_match_run(
        calls, execution=_match_execution(), report=True
    )
    client = _client(tmp_path, coach_pipeline="match_v2", run_command=planted)

    def flip_settings(argv: list[str]) -> int:
        code = planted(argv)
        if "analyze" in argv:
            # Pin already happened before analyze; flipping settings must not switch.
            object.__setattr__(client.app.state.settings, "coach_pipeline", "unit_v1")
        return code

    client.app.state.worker._run = analyze_detects(  # type: ignore[method-assign]
        flip_settings, language=FAKE_DETECTED_LANGUAGE
    )
    stored = _drive(client)
    assert stored.status == "complete"
    assert stored.coaching_pipeline == "match_v2"
    assert client.app.state.settings.coach_pipeline == "unit_v1"
    assert _pipeline_commands(calls) == ["analyze", "coach-match"]


def test_default_execution_pins_unit_v1(tmp_path: Path) -> None:
    client = _client(tmp_path, run_command=_finish_coaching)
    stored = _drive(client)
    assert stored.status == "complete"
    assert stored.coaching_pipeline == "unit_v1"


def test_requeue_clears_pipeline_and_repins_from_settings(tmp_path: Path) -> None:
    first_calls: list[list[str]] = []
    second_calls: list[list[str]] = []

    def fail_match(argv: list[str]) -> int:
        first_calls.append(argv)
        return 1 if "coach-match" in argv else 0

    client = _client(tmp_path, coach_pipeline="match_v2", run_command=fail_match)
    stored = _drive(client)
    assert stored.status == "failed"
    assert stored.coaching_pipeline == "match_v2"
    assert stored.analysis_dir is not None
    assert _pipeline_commands(first_calls) == ["analyze", "coach-match"]

    object.__setattr__(client.app.state.settings, "coach_pipeline", "unit_v1")
    queued = client.app.state.store.requeue_failed(stored.id, utc_now())
    assert queued is not None
    assert queued.status == "queued"
    assert queued.coaching_pipeline is None
    assert queued.outcome is None
    assert queued.analysis_dir is None

    def second_run(argv: list[str]) -> int:
        second_calls.append(argv)
        return _finish_coaching(argv)

    client.app.state.worker._run = analyze_detects(  # type: ignore[method-assign]
        second_run, language=FAKE_DETECTED_LANGUAGE
    )
    client.app.state.worker.pump()
    client.app.state.worker.join()
    again = client.app.state.store.get(stored.id)
    assert again is not None
    assert again.status == "complete"
    assert again.coaching_pipeline == "unit_v1"
    assert _pipeline_commands(second_calls) == [
        "analyze",
        "coach-inputs",
        "coach-prototype",
    ]


class _FakeMatchReportStore:
    """In-memory ReportStore stand-in for match durable-commit worker tests."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.commits = 0
        self.r2_uploads = 0
        self.row: dict[str, object] | None = None
        self.generation = 0

    def ensure_match_pending(self, submission_id: str, **_kwargs):
        self.row = {
            "submission_id": submission_id,
            "publication_state": "pending",
            "storage_provider": "postgres",
            "bucket": None,
            "bundle_key": None,
            "bundle_sha256": None,
            "result_json": None,
            "attempt_run_id": None,
            "attempt_generation": self.generation,
        }
        return self._as_report()

    def lease_attempt(self, submission_id: str, attempt_run_id: str, lease_until, now):
        from public_site.report_store import LeaseGrant

        self.generation += 1
        assert self.row is not None
        self.row["attempt_run_id"] = attempt_run_id
        self.row["attempt_generation"] = self.generation
        self.row["attempt_lease_until"] = lease_until
        self.row["publication_state"] = "publishing"
        return LeaseGrant(
            attempt_run_id=attempt_run_id,
            generation=self.generation,
            lease_until=lease_until,
        )

    def commit_match_verified(self, submission_id: str, **kwargs):
        self.commits += 1
        if self.fail:
            raise RuntimeError("postgres unavailable")
        assert self.row is not None
        assert kwargs["run_id"] == self.row["attempt_run_id"]
        assert kwargs["generation"] == self.row["attempt_generation"]
        assert kwargs["moment_count"] == 0
        assert is_match_envelope(kwargs["result_json"])
        self.row.update(
            {
                "active_run_id": kwargs["run_id"],
                "attempt_run_id": None,
                "attempt_lease_until": None,
                "storage_provider": "postgres",
                "bucket": None,
                "bundle_key": None,
                "bundle_sha256": None,
                "outcome": kwargs["outcome"],
                "moment_count": 0,
                "result_json": dict(kwargs["result_json"]),
                "publication_state": "verified",
            }
        )
        return self._as_report()

    def get(self, submission_id: str):
        if self.row is None or self.row["submission_id"] != submission_id:
            return None
        return self._as_report()

    def list_active_media_assets(self, submission_id: str):
        return []

    def media_asset(self, submission_id: str, asset_type: str, moment_index: int):
        return None

    def register_match_media_assets(self, submission_id: str, **_kwargs) -> None:
        return None

    def _as_report(self):
        from types import SimpleNamespace

        assert self.row is not None
        return SimpleNamespace(**self.row)


def test_match_v2_completes_after_durable_commit(tmp_path: Path) -> None:
    calls: list[list[str]] = []
    store = _FakeMatchReportStore()
    client = _client(
        tmp_path,
        coach_pipeline="match_v2",
        run_command=_coach_match_run(
            calls, execution=_match_execution(), report=True
        ),
    )
    client.app.state.service.report_store = store
    stored = _drive(client)
    assert stored.status == "complete"
    assert stored.outcome == "coached"
    assert store.commits == 1
    assert store.r2_uploads == 0
    assert store.row is not None
    assert store.row["storage_provider"] == "postgres"
    assert store.row["bucket"] is None
    assert store.row["bundle_key"] is None
    assert is_match_envelope(store.row["result_json"])
    assert store.row["result_json"]["projection"] == MATCH_PROJECTION
    video = client.app.state.store.get_video(stored.id)
    assert video is not None
    # Dev mode keeps the source; completion still released ownership normally.
    assert stored.status == "complete"


def test_match_v2_commit_failure_does_not_complete_or_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []
    notices: list[str] = []
    releases: list[str] = []
    store = _FakeMatchReportStore(fail=True)
    client = _client(
        tmp_path,
        coach_pipeline="match_v2",
        run_command=_coach_match_run(
            calls, execution=_match_execution(), report=True
        ),
    )
    client.app.state.service.report_store = store
    monkeypatch.setattr(
        client.app.state.service,
        "note_terminal",
        lambda submission, kind: notices.append(kind),
    )
    monkeypatch.setattr(
        client.app.state.service,
        "release_source_video",
        lambda submission: releases.append(submission.id),
    )
    stored = _drive(client)
    assert stored.status == "failed"
    assert stored.error == COACHING_FAILED
    assert stored.outcome is None
    assert store.commits == 1
    assert "ready" not in notices
    assert releases == []


_NO_PUBLISHED = object()


def _project_match_submission(
    tmp_path: Path,
    *,
    pipeline: str | None,
    report_store=None,
    analysis_dir: Path | None = None,
    result_json: object = _NO_PUBLISHED,
    publication_state: str = "verified",
):
    """Build a complete coached submission and return ``service.project`` output."""
    from public_site.models import Submission
    from public_site.notices import NoticeSender
    from public_site.service import SubmissionService
    from public_site.storage import LocalStorage

    root = tmp_path / "public"
    root.mkdir(parents=True, exist_ok=True)
    store = PublicStore(root)
    stamp = utc_now()
    submission = Submission(
        id="a" * 32,
        access_token_hash="b" * 64,
        created_at=stamp,
        updated_at=stamp,
        expires_at=add_days(stamp, 7),
        status="complete",
        step="ready",
        outcome="coached",
        coaching_pipeline=pipeline,  # type: ignore[arg-type]
        analysis_dir=str(analysis_dir) if analysis_dir is not None else None,
    )
    store.save_submission(submission)
    settings = _settings(tmp_path)
    service = SubmissionService(
        settings, store, LocalStorage(root / "objects"), NoticeSender(settings)
    )
    if report_store is not None:
        service.report_store = report_store
    elif result_json is not _NO_PUBLISHED:
        if isinstance(result_json, dict) or result_json is None:
            payload = result_json
        else:
            payload = None
        service.report_store = _StaticPublishedStore(
            result_json=payload, publication_state=publication_state
        )
    return service.project(submission, "en"), submission, service


class _StaticPublishedStore:
    """Minimal published-report stand-in for projection tests."""

    def __init__(
        self,
        *,
        result_json: dict | None,
        publication_state: str = "verified",
        localized_cache: dict | None = None,
    ) -> None:
        self.result_json = result_json
        self.publication_state = publication_state
        self.localized_cache = localized_cache if localized_cache is not None else {}
        self.merged: list[dict] = []

    def get(self, submission_id: str):
        from types import SimpleNamespace

        return SimpleNamespace(
            submission_id=submission_id,
            publication_state=self.publication_state,
            result_json=self.result_json,
            localized_cache=self.localized_cache,
        )

    def merge_localized_cache(self, submission_id: str, entries: dict, now) -> None:
        self.merged.append(dict(entries))
        for locale, fragment in entries.items():
            existing = self.localized_cache.get(locale)
            if not isinstance(existing, dict):
                existing = {"entries": {}}
            current = dict(existing.get("entries") or {})
            incoming = fragment.get("entries") if isinstance(fragment, dict) else {}
            if isinstance(incoming, dict):
                current.update(incoming)
            stored: dict[str, object] = {"entries": current}
            rules = fragment.get("rules") if isinstance(fragment, dict) else None
            if not isinstance(rules, str) and isinstance(existing, dict):
                rules = existing.get("rules")
            if isinstance(rules, str):
                stored["rules"] = rules
            self.localized_cache[locale] = stored

    def list_active_media_assets(self, submission_id: str):
        return []

    def media_asset(self, submission_id: str, asset_type: str, moment_index: int):
        return None


def test_match_v2_api_localizes_body_and_caches_without_rewriting_envelope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = {
        **_valid_match_report(),
        "match_summary": "Hold mid and rotate.",
        "limitations": ["match_result_unavailable"],
        "supporting_evidence": ["E1"],
    }
    envelope = {"projection": MATCH_PROJECTION, "report": report}
    monkeypatch.setattr(
        "public_site.results.load_result",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("load_result")),
    )
    monkeypatch.setattr(
        "public_site.report_lifecycle.deserialize_result_projection",
        lambda *_a, **_k: (_ for _ in ()).throw(
            AssertionError("deserialize_result_projection")
        ),
    )

    class _BodyTranslator:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def __call__(self, text: str, locale: str = "ja") -> str:
            self.calls.append(text)
            return f"（訳）{text}"

    translator = _BodyTranslator()
    store = _StaticPublishedStore(result_json=envelope)
    view, submission, service = _project_match_submission(
        tmp_path,
        pipeline="match_v2",
        report_store=store,
    )
    service.translator = translator
    japanese = service.project(submission, "ja")
    assert japanese.match_report is not None
    assert japanese.match_report.match_summary == "（訳）Hold mid and rotate."
    assert japanese.match_report.limitations == [
        "この録画からは試合結果を確認できません。"
    ]
    assert "match_result_unavailable" not in str(japanese.match_report.model_dump())
    assert "E1" not in str(japanese.match_report.model_dump())
    assert store.merged
    assert "Hold mid and rotate." in translator.calls
    unavailable = "The match result is not available from this recording."
    assert unavailable not in translator.calls
    # Durable envelope stays English.
    assert store.result_json["report"]["match_summary"] == "Hold mid and rotate."
    # Cache hit avoids the translator.
    translator.calls.clear()
    again = service.project(submission, "ja")
    assert again.match_report is not None
    assert again.match_report.match_summary == "（訳）Hold mid and rotate."
    assert translator.calls == []


def test_match_v2_api_fills_japanese_sentences_missing_from_the_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    summary = "Hold mid and rotate."
    moment = "The team reached an advantage with four players against three."
    report = {
        **_valid_match_report(),
        "match_summary": summary,
        "supporting_evidence": ["E1"],
        "key_moments": [
            {"text": moment, "role": "observation", "evidence_aliases": ["E1"]},
        ],
    }
    envelope = {"projection": MATCH_PROJECTION, "report": report}
    monkeypatch.setattr(
        "public_site.results.load_result",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("load_result")),
    )
    monkeypatch.setattr(
        "public_site.report_lifecycle.deserialize_result_projection",
        lambda *_a, **_k: (_ for _ in ()).throw(
            AssertionError("deserialize_result_projection")
        ),
    )
    from public_site.match_localize import _entry_key

    from splatoon3_ai_coach.coach.localization_ja import rules_identity

    class _BodyTranslator:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def __call__(self, text: str, locale: str = "ja") -> str:
            self.calls.append(text)
            return f"（訳）{text}"

    translator = _BodyTranslator()
    store = _StaticPublishedStore(
        result_json=envelope,
        localized_cache={
            "ja": {
                "rules": rules_identity(),
                "entries": {
                    _entry_key(summary, "ja"): {
                        "en": summary,
                        "ja": f"（訳）{summary}",
                    }
                },
            }
        },
    )
    _view, submission, service = _project_match_submission(
        tmp_path,
        pipeline="match_v2",
        report_store=store,
    )
    service.translator = translator
    japanese = service.project(submission, "ja")
    assert japanese.match_report is not None
    assert japanese.match_report.match_summary == f"（訳）{summary}"
    assert japanese.match_report.key_moments[0].text == f"（訳）{moment}"
    assert japanese.match_report.prose_shows_english_original is False
    assert translator.calls == [moment]
    translator.calls.clear()
    again = service.project(submission, "ja")
    assert again.match_report is not None
    assert again.match_report.key_moments[0].text == f"（訳）{moment}"
    assert translator.calls == []


def test_match_v2_api_withholds_aliases_and_maps_limitation_codes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = {
        **_valid_match_report(),
        "match_summary": "Hold after E20.",
        "key_moments": [
            {
                "text": "You contested the zone.",
                "role": "observation",
                "evidence_aliases": ["E20"],
            },
            {
                "text": "Then E298 flipped.",
                "role": "interpretation",
                "evidence_aliases": ["E298"],
            },
        ],
        "limitations": ["match_result_unavailable"],
        "supporting_evidence": ["E20", "E298"],
    }
    envelope = {"projection": MATCH_PROJECTION, "report": report}
    monkeypatch.setattr(
        "public_site.results.load_result",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("load_result")),
    )
    monkeypatch.setattr(
        "public_site.report_lifecycle.deserialize_result_projection",
        lambda *_a, **_k: (_ for _ in ()).throw(
            AssertionError("deserialize_result_projection")
        ),
    )
    view, _, _ = _project_match_submission(
        tmp_path,
        pipeline="match_v2",
        result_json=envelope,
    )
    assert view.match_report is not None
    payload = view.match_report.model_dump(mode="json")
    assert payload["match_summary"] == ""
    assert payload["key_moments"] == [
        {
            "text": "You contested the zone.",
            "role": "observation",
            "frame": False,
            "clip": False,
            "video_time": None,
        }
    ]
    assert payload["limitations"] == [
        "The match result is not available from this recording."
    ]
    serialized = str(payload)
    assert "E20" not in serialized
    assert "E298" not in serialized
    assert "match_result_unavailable" not in serialized
    assert "supporting_evidence" not in payload


def test_match_v2_api_serves_durable_report_after_analysis_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = _valid_match_report()
    envelope = {"projection": MATCH_PROJECTION, "report": report}
    analysis = tmp_path / "analysis" / ("a" * 32)
    analysis.mkdir(parents=True)
    (analysis / "coach_match").mkdir()
    # Poison disk so a fallback would fail or diverge.
    (analysis / "coach_match" / "report.json").write_text(
        '{"report_schema_version":"m4d-1"}', encoding="utf-8"
    )
    monkeypatch.setattr(
        "public_site.results.load_result",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("load_result")),
    )
    monkeypatch.setattr(
        "public_site.report_lifecycle.deserialize_result_projection",
        lambda *_a, **_k: (_ for _ in ()).throw(
            AssertionError("deserialize_result_projection")
        ),
    )
    _view, submission, service = _project_match_submission(
        tmp_path,
        pipeline="match_v2",
        result_json=envelope,
        analysis_dir=analysis,
    )
    # Clear analysis so the project must use the durable store only.
    submission.analysis_dir = None
    view = service.project(submission, "en")
    assert view.coaching_pipeline == "match_v2"
    assert view.result is None
    assert view.match_report is not None
    # Player projection omits internal alias/knowledge fields.
    assert view.match_report.model_dump(mode="json") == {
        "report_schema_version": "m4d-1",
        "match_summary": "Summary.",
        "key_moments": [],
        "strengths": [],
        "improvement_opportunity": None,
        "next_match_advice": [],
        "limitations": [],
        "lens": "holistic",
        "prose_shows_english_original": False,
            "report_quality": "full",
            "partial_notice": None,
    }
    assert view.status == "complete"
    assert view.outcome == "coached"


def test_match_v2_api_fail_closed_cases(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "public_site.results.load_result",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("load_result")),
    )
    monkeypatch.setattr(
        "public_site.report_lifecycle.deserialize_result_projection",
        lambda *_a, **_k: (_ for _ in ()).throw(
            AssertionError("deserialize_result_projection")
        ),
    )
    class _MissingStore:
        def get(self, _submission_id: str):
            return None

    cases: list[dict] = [
        {"report_store": _MissingStore()},
        {"result_json": None, "publication_state": "verified"},
        {
            "result_json": {
                "projection": MATCH_PROJECTION,
                "report": _valid_match_report(),
            },
            "publication_state": "publishing",
        },
        {"result_json": {"moments": []}, "publication_state": "verified"},
        {
            "result_json": {"projection": MATCH_PROJECTION, "report": "nope"},
            "publication_state": "verified",
        },
        {
            "result_json": {
                "projection": MATCH_PROJECTION,
                "report": {"report_schema_version": "m4d-1"},
            },
            "publication_state": "verified",
        },
    ]
    for index, kwargs in enumerate(cases):
        view, submission, _ = _project_match_submission(
            tmp_path / f"case-{index}",
            pipeline="match_v2",
            **kwargs,
        )
        assert view.result is None, kwargs
        assert view.match_report is None, kwargs
        assert view.status == "complete"
        assert view.outcome == "coached"
        assert view.coaching_pipeline == "match_v2"
        assert submission.status == "complete"


def test_match_v2_dev_disk_path_and_missing_analysis(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "public_site.results.load_result",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("load_result")),
    )
    analysis = tmp_path / "analysis" / "disk"
    folder = analysis / "coach_match"
    folder.mkdir(parents=True)
    (folder / "report.json").write_text(
        json.dumps(_valid_match_report()), encoding="utf-8"
    )
    view, _, service = _project_match_submission(
        tmp_path,
        pipeline="match_v2",
        report_store=None,
        analysis_dir=analysis,
    )
    # Explicitly no report store (dev path).
    service.report_store = None
    view = service.project(
        service.store.get("a" * 32),  # type: ignore[arg-type]
        "en",
    )
    assert view.coaching_pipeline == "match_v2"
    assert view.result is None
    assert view.match_report is not None
    assert view.match_report.match_summary == "Summary."

    missing, _, service2 = _project_match_submission(
        tmp_path / "missing",
        pipeline="match_v2",
        report_store=None,
        analysis_dir=None,
    )
    service2.report_store = None
    missing = service2.project(service2.store.get("a" * 32), "en")  # type: ignore[arg-type]
    assert missing.result is None
    assert missing.match_report is None

    bad = tmp_path / "bad"
    (bad / "coach_match").mkdir(parents=True)
    (bad / "coach_match" / "report.json").write_text("{}\n", encoding="utf-8")
    invalid, _, service3 = _project_match_submission(
        tmp_path / "invalid",
        pipeline="match_v2",
        report_store=None,
        analysis_dir=bad,
    )
    service3.report_store = None
    invalid = service3.project(service3.store.get("a" * 32), "en")  # type: ignore[arg-type]
    assert invalid.result is None
    assert invalid.match_report is None


def test_null_pipeline_pin_is_unit_v1_even_with_match_envelope(
    tmp_path: Path,
) -> None:
    envelope = {
        "projection": MATCH_PROJECTION,
        "report": _valid_match_report(),
    }
    view, _, _ = _project_match_submission(
        tmp_path,
        pipeline=None,
        result_json=envelope,
    )
    assert view.coaching_pipeline == "unit_v1"
    assert view.match_report is None
    # Envelope is not a v1 moments payload; unit deserializer yields an empty shell.
    assert view.result is not None
    assert view.result.moments == []


def test_unit_v1_never_exposes_match_report(tmp_path: Path) -> None:
    client = _client(tmp_path, run_command=_finish_coaching)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    client.app.state.worker.pump()
    client.app.state.worker.join()
    body = client.get(f"/api/submissions/{token}").json()
    assert body["coaching_pipeline"] == "unit_v1"
    assert body["match_report"] is None
    assert body["result"] is not None
    assert body["result"]["moments"]


def test_coach_inputs_crash_stays_coaching_failed(tmp_path: Path) -> None:
    def crash(argv: list[str]) -> int:
        return 1 if "coach-inputs" in argv else 0

    client = _client(tmp_path, dev_mode=False, run_command=crash)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    client.app.state.worker.pump()
    client.app.state.worker.join()
    stored = client.app.state.store.list_submissions()[0]
    assert stored.error == COACHING_FAILED


def test_prototype_nonzero_exit_cannot_complete_coaching(tmp_path: Path) -> None:
    def fail_prototype(argv: list[str]) -> int:
        if "coach-inputs" in argv:
            _write_coaching(Path(argv[argv.index("coach-inputs") + 1]))
        if "coach-prototype" in argv:
            analysis = Path(argv[argv.index("coach-prototype") + 1])
            _write_assessment(analysis)
            return 1
        return 0

    client = _client(tmp_path, dev_mode=False, run_command=fail_prototype)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    client.app.state.worker.pump()
    client.app.state.worker.join()
    stored = client.app.state.store.list_submissions()[0]
    assert stored.status == "failed"
    assert stored.error == COACHING_FAILED
    assert stored.outcome is None


def test_partial_prototype_output_cannot_complete_coaching(tmp_path: Path) -> None:
    def omit_output(argv: list[str]) -> int:
        if "coach-inputs" in argv:
            _write_coaching(Path(argv[argv.index("coach-inputs") + 1]))
        return 0

    client = _client(tmp_path, dev_mode=False, run_command=omit_output)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    client.app.state.worker.pump()
    client.app.state.worker.join()
    stored = client.app.state.store.list_submissions()[0]
    assert stored.status == "failed"
    assert stored.error == COACHING_FAILED
    assert stored.outcome is None


def test_failed_video_delete_keeps_the_review(tmp_path: Path, monkeypatch) -> None:
    # These storage lifecycle tests use fake source bytes; clips are tested separately.
    monkeypatch.setattr("public_site.service.missing_clips", lambda _analysis: False)
    settings = _settings(tmp_path, dev_mode=False)
    storage = _StickyStorage(settings.root)
    app = create_app(
        settings,
        storage=storage,
        verifier=lambda token: token == "ok",
        probe=_probe_ok,
        run_command=analyze_detects(_finish_coaching, language=FAKE_DETECTED_LANGUAGE),
        start_worker=False,
    )
    client = TestClient(app)
    created = _create(client, notify=True, email="player@example.com")
    token = _put(client, created)
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(str(message)))
    try:
        client.post(f"/api/submissions/{token}/uploaded")
        assert app.state.worker.pump() is True
        app.state.worker.join()
    finally:
        logger.remove(sink)
    stored = app.state.store.list_submissions()[0]
    video = app.state.store.get_video(stored.id)
    body = client.get(f"/api/submissions/{token}").json()
    assert body["status"] == "complete"
    assert body["result"]["moments"]
    assert video.object_key.endswith("source.mp4")
    assert storage.head(video.object_key) is not None
    assert any("source video delete failed" in line for line in lines)
    assert token not in "\n".join(lines)
    storage.fail = False
    app.state.service.maintain(datetime.now(UTC) + timedelta(days=31))
    expired = app.state.store.get_video(stored.id)
    assert expired.object_key == ""
    assert storage.head(f"submissions/{stored.id}/source.mp4") is None


class _StickyStorage(LocalStorage):
    """Delete fails until ``fail`` is cleared, as a transient object store would."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.fail = True

    def delete(self, key: str) -> None:
        if self.fail:
            raise OSError("unavailable")
        super().delete(key)


def _finish_coaching(argv: list[str]) -> int:
    if "coach-inputs" in argv:
        _write_coaching(Path(argv[argv.index("coach-inputs") + 1]))
    if "coach-prototype" in argv:
        _write_assessment(Path(argv[argv.index("coach-prototype") + 1]))
    return 0


class _TelemetryRecorder:
    def __init__(self) -> None:
        self.events: list[str] = []

    def _record(self, name: str) -> bool:
        self.events.append(name)
        return True

    def open_initial_run(self, *_args, **_kwargs) -> str:
        self._record("submitted")
        return "run"

    def upload_confirmed(self, *_args, **_kwargs) -> bool:
        return self._record("upload_confirmed")

    def validation_started(self, *_args, **_kwargs) -> bool:
        return self._record("validation_started")

    def queued(self, *_args, **_kwargs) -> bool:
        return self._record("queued")

    def ensure_queued_run(self, *_args, **_kwargs) -> str | None:
        # First-pass runs are already queued in telemetry before claim.
        return "run"

    def started(self, *_args, **_kwargs) -> bool:
        return self._record("started")

    def stage_started(self, _submission_id, stage) -> bool:
        return self._record(f"{stage.value}:started")

    def stage_finished(self, _submission_id, stage, **_kwargs) -> bool:
        return self._record(f"{stage.value}:finished")

    def game_language_detected(self, _submission_id, game_language) -> bool:
        return self._record(f"game_language:{game_language}")

    def update_artifacts(self, *_args, **_kwargs) -> bool:
        return True

    def completed(self, _submission_id, *, game_language, **_kwargs) -> bool:
        return self._record(f"completed:{game_language}")

    def failed(self, *_args, error_code=None, **_kwargs) -> bool:
        return self._record(f"failed:{error_code}")

    def interrupted(self, *_args, **_kwargs) -> bool:
        return self._record("interrupted")

    def unlink_user(self, *_args, **_kwargs) -> bool:
        return self._record("expired")


def test_worker_top_level_telemetry_is_serial_and_frames_finish_first(
    tmp_path: Path,
) -> None:
    telemetry = _TelemetryRecorder()
    client = _client(
        tmp_path,
        run_command=_finish_coaching,
        telemetry=telemetry,
    )
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    assert client.app.state.worker.pump() is True
    client.app.state.worker.join()

    worker_events = telemetry.events[telemetry.events.index("started") :]
    assert worker_events == [
        "started",
        "analyze:started",
        "analyze:finished",
        "game_language:en",
        "coach_inputs:started",
        "coach_inputs:finished",
        "coach_prototype:started",
        "coach_prototype:finished",
        "frames:started",
        "frames:finished",
        "completed:en",
    ]


class _ClaimabilityAtQueued(_TelemetryRecorder):
    def __init__(self) -> None:
        super().__init__()
        self.store: PublicStore | None = None
        self.status_at_queued: str | None = None

    def queued(self, submission_id, **_kwargs) -> bool:
        self.status_at_queued = self.store.get(submission_id).status
        return super().queued(submission_id)


def test_run_is_queued_before_the_worker_can_claim_the_submission(tmp_path: Path) -> None:
    telemetry = _ClaimabilityAtQueued()
    client = _client(tmp_path, run_command=_finish_coaching, telemetry=telemetry)
    telemetry.store = client.app.state.store
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")

    assert telemetry.status_at_queued == "validating"
    assert client.app.state.store.list_submissions()[0].status == "queued"
    assert client.app.state.worker.pump() is True
    client.app.state.worker.join()
    assert telemetry.events.index("queued") < telemetry.events.index("started")


def test_prototype_llm_can_select_a_provider(tmp_path: Path) -> None:
    from public_site.worker import prototype_extra

    plain = _settings(tmp_path)
    assert prototype_extra(plain) == ["--call-llm"]
    nvidia = _settings(tmp_path / "nvidia", llm_provider="nvidia")
    assert prototype_extra(nvidia) == ["--call-llm", "--provider", "nvidia"]
    from public_site.worker import match_coach_extra

    assert match_coach_extra(plain) == ["--call-llm", "--no-local-diagnostics"]
    assert match_coach_extra(nvidia) == [
        "--call-llm",
        "--provider",
        "nvidia",
        "--no-local-diagnostics",
    ]


def test_presign_matches_the_aws_query_string_example() -> None:
    url = presign(
        method="GET",
        host="examplebucket.s3.amazonaws.com",
        canonical_uri="/test.txt",
        access_key="AKIAIOSFODNN7EXAMPLE",
        secret="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
        region="us-east-1",
        service="s3",
        now=datetime(2013, 5, 24, tzinfo=UTC),
        expires=86400,
        signed_headers={},
    )
    assert _AWS_SIGNATURE in url


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, "unit_v1"),
        ("unit_v1", "unit_v1"),
        ("match_v2", "match_v2"),
        ("match-v2", "unit_v1"),
        ("", "unit_v1"),
        ("   ", "unit_v1"),
    ],
)
def test_coach_pipeline_env_fails_closed_to_unit_v1(
    monkeypatch, tmp_path: Path, raw: str | None, expected: str
) -> None:
    monkeypatch.setenv("PUBLIC_ROOT", str(tmp_path))
    if raw is None:
        monkeypatch.delenv("PUBLIC_COACH_PIPELINE", raising=False)
    else:
        monkeypatch.setenv("PUBLIC_COACH_PIPELINE", raw)
    assert PublicSettings.from_env().coach_pipeline == expected


def test_dev_mode_keeps_regular_upload_limits(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PUBLIC_DEV_MODE", "1")
    monkeypatch.setenv("PUBLIC_ROOT", str(tmp_path))
    monkeypatch.delenv("PUBLIC_MAX_VIDEO_BYTES", raising=False)
    monkeypatch.delenv("PUBLIC_COACH_PIPELINE", raising=False)
    monkeypatch.delenv("PUBLIC_VIDEO_PER_HOUR", raising=False)
    monkeypatch.delenv("PUBLIC_VIDEO_WINDOW_SECONDS", raising=False)
    for name in (
        "PUBLIC_GUEST_VIDEO_PER_HOUR",
        "PUBLIC_ACCOUNT_VIDEO_PER_HOUR",
        "PUBLIC_ACCOUNTS_PER_IP",
    ):
        monkeypatch.delenv(name, raising=False)
    settings = PublicSettings.from_env()
    assert settings.max_video_bytes == 750 * 1024 * 1024
    assert settings.submissions_per_hour == 6
    assert settings.guest_submissions_per_hour == 2
    assert settings.account_submissions_per_hour == 5
    assert settings.submission_window_seconds == 3600
    assert settings.accounts_per_ip == 50
    assert settings.coach_pipeline == "unit_v1"
    monkeypatch.delenv("PUBLIC_DEV_MODE", raising=False)
    production = PublicSettings.from_env()
    assert production.max_video_bytes == 750 * 1024 * 1024
    assert production.submissions_per_hour == 6
    assert production.guest_submissions_per_hour == 2
    assert production.account_submissions_per_hour == 5
    assert production.submission_window_seconds == 3600
    assert production.accounts_per_ip == 3


def test_healthz_is_ok_in_dev_mode(tmp_path: Path) -> None:
    client = _client(tmp_path, dev_mode=True)
    response = client.get("/api/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_healthz_fails_closed_when_production_invariants_break(tmp_path: Path) -> None:
    client = _client(tmp_path, dev_mode=False)
    response = client.get("/api/healthz")
    assert response.status_code == 503
    assert "PUBLIC_STORAGE" in response.json()["detail"]


def test_public_site_refuses_to_start_without_turnstile(monkeypatch) -> None:
    import public_site.app as public_app
    import uvicorn

    launched: list[str] = []
    monkeypatch.setattr(public_app, "create_app", lambda *a, **k: launched.append("app"))
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: launched.append("server"))
    monkeypatch.setenv("PUBLIC_DATABASE_URL", "postgresql://coach@127.0.0.1:5432/coach")
    monkeypatch.delenv("PUBLIC_TURNSTILE_SECRET", raising=False)
    monkeypatch.delenv("PUBLIC_DEV_MODE", raising=False)
    result = CliRunner().invoke(cli_app, ["public-site", "--no-open"])
    assert result.exit_code != 0
    assert "TURNSTILE" in result.output
    assert launched == []


def _raises(payload: dict, settings: PublicSettings, detail: str) -> None:
    try:
        interpret_probe(payload, settings)
    except ProbeRejected as exc:
        assert exc.detail == detail
        return
    raise AssertionError(detail)


def _record(
    status: str,
    now: str,
    worker_id: str | None = None,
    started: str | None = None,
) -> Submission:
    return Submission(
        id=uuid.uuid4().hex,
        access_token_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        status=status,  # type: ignore[arg-type]
        created_at=now,
        updated_at=now,
        expires_at=add_days(now, 30),
        worker_id=worker_id,
        processing_started_at=started,
    )


def _write_coaching(analysis: Path) -> None:
    inputs = analysis / "coach_inputs"
    inputs.mkdir(parents=True, exist_ok=True)
    (inputs / "coaching_index.json").write_text(
        json.dumps(
            [
                index_entry(
                    "death_episode_72.5",
                    video_time=72.5,
                    rank=1,
                    selected_for_llm=True,
                )
            ]
        ),
        encoding="utf-8",
    )
    (inputs / "death_episode_72.5.coaching.json").write_text(
        json.dumps(
            {
                "factors": [
                    {"active": True, "statement_player": STATEMENT},
                    {"active": False, "statement_player": "should not appear"},
                ]
            }
        ),
        encoding="utf-8",
    )


def _write_unselected_coaching(analysis: Path) -> None:
    """Coach-inputs with death units present but none selected for the LLM."""
    inputs = analysis / "coach_inputs"
    inputs.mkdir(parents=True, exist_ok=True)
    (inputs / "coaching_index.json").write_text(
        json.dumps(
            [
                index_entry(
                    "death_episode_71.0",
                    video_time=71.0,
                    rank=1,
                    selected_for_llm=False,
                ),
                index_entry(
                    "death_episode_105.0",
                    video_time=105.0,
                    rank=2,
                    selected_for_llm=False,
                ),
            ]
        ),
        encoding="utf-8",
    )


def _write_assessment(analysis: Path) -> None:
    index = write_prototype_unit(
        analysis / "coach_prototype",
        "death_episode_72.5",
        {
            "model": "The player did not check the map overlay before death.",
            "zz-baseline": empty_coaching_assessment().assessment,
        },
        primary_model="model",
    )
    index.entries[0].selected_for_llm = True
    write_prototype_index(analysis / "coach_prototype", index)


def test_moment_jpeg_remains_after_the_source_video_is_deleted(tmp_path: Path) -> None:
    video = _sample_video(tmp_path / "clip.mp4")
    entry = _moment_entry("death_episode_1.0", 1.0, 1)
    client, token = _finish_video(tmp_path, video, [entry], dev_mode=False)
    stored = client.app.state.store.list_submissions()[0]
    video_row = client.app.state.store.get_video(stored.id)
    jpeg = Path(stored.analysis_dir) / "public_frames" / "death_episode_1.0.jpg"
    assert video_row.object_key == ""
    assert jpeg.is_file()
    assert jpeg.read_bytes()[:2] == b"\xff\xd8"
    body = client.get(f"/api/submissions/{token}").json()
    moment = body["result"]["moments"][0]
    blob = json.dumps(moment)
    assert moment["frame"] is True
    assert moment["statements"] == [STATEMENT]
    assert "public_frames" not in blob
    assert "source.mp4" not in blob
    assert "http" not in blob
    frame = client.get(_frame_url(token, 0))
    assert frame.status_code == 200
    assert frame.headers["content-type"].startswith("image/jpeg")
    assert frame.content == jpeg.read_bytes()
    wrong = client.get(_frame_url("not-the-review-token", 0))
    assert wrong.status_code == 404


def test_frame_seek_clamps_a_moment_near_the_start(tmp_path: Path) -> None:
    assert frame_seek(0.2) == 0.0
    video = tmp_path / "clip.mp4"
    _sample_video(video)
    analysis = tmp_path / "analysis"
    _write_index(analysis, [_moment_entry("death_episode_0.2", 0.2, 1)])
    seen: list[list[str]] = []

    def run(argv: list[str]) -> int:
        seen.append(argv)
        completed = subprocess.run(argv, capture_output=True, check=False)
        return int(completed.returncode)

    extract_frames(analysis, video, run=run)
    argv = seen[0]
    seek = argv[argv.index("-ss") + 1]
    assert argv.index("-ss") > argv.index("-i")
    assert seek == "0.000"
    assert float(seek) == 0.0
    jpeg = analysis / "public_frames" / "death_episode_0.2.jpg"
    assert jpeg.read_bytes()[:2] == b"\xff\xd8"
    direct = ffmpeg_argv(video, tmp_path / "at-zero.jpg", 0.0)
    assert direct[direct.index("-ss") + 1] == seek


def test_death_frame_uses_the_latest_cue_before_the_death(tmp_path: Path) -> None:
    analysis = tmp_path / "analysis"
    death = 80.0
    both = _indexed_death(analysis, "both", death)
    _write_cues(analysis, both, low_ink=[74.0], special=[77.0])
    assert moment_seek(analysis, both) == 77.0
    _write_cues(analysis, both, low_ink=[77.0], special=[74.0])
    assert moment_seek(analysis, both) == 77.0
    ink = _indexed_death(analysis, "ink", death)
    _write_cues(analysis, ink, low_ink=[74.0], special=[])
    assert moment_seek(analysis, ink) == 74.0
    gauge = _indexed_death(analysis, "gauge", death)
    _write_cues(analysis, gauge, low_ink=[], special=[77.0])
    assert moment_seek(analysis, gauge) == 77.0
    quiet = _indexed_death(analysis, "quiet", death)
    _write_cues(analysis, quiet, low_ink=[], special=[])
    assert moment_seek(analysis, quiet) == 79.5
    late = _indexed_death(analysis, "late", death)
    _write_cues(analysis, late, low_ink=[80.0, 81.0], special=[80.0])
    assert moment_seek(analysis, late) == 79.5
    invalid = _indexed_death(analysis, "invalid", death)
    _write_special(analysis, invalid, video_time=77.0, coaching_valid=False)
    assert moment_seek(analysis, invalid) == 79.5
    other = CoachingIndexEntry.model_validate(
        index_entry("splat_80.0", video_time=death, rank=1, candidate_type="splat")
    )
    _write_cues(analysis, other, low_ink=[77.0], special=[76.0])
    assert moment_seek(analysis, other) == 79.5


def test_death_frame_lookback_includes_the_eighth_second(tmp_path: Path) -> None:
    analysis = tmp_path / "analysis"
    death = 80.0
    edge = death - 8.0
    older = math.nextafter(edge, 0.0)
    on_edge = _indexed_death(analysis, "edge", death)
    _write_cues(analysis, on_edge, low_ink=[edge], special=[])
    assert moment_seek(analysis, on_edge) == edge
    just_older = _indexed_death(analysis, "older", death)
    _write_cues(analysis, just_older, low_ink=[older], special=[])
    assert moment_seek(analysis, just_older) == 79.5
    gauge_edge = _indexed_death(analysis, "gauge_edge", death)
    _write_cues(analysis, gauge_edge, low_ink=[], special=[edge])
    assert moment_seek(analysis, gauge_edge) == edge
    gauge_older = _indexed_death(analysis, "gauge_older", death)
    _write_cues(analysis, gauge_older, low_ink=[], special=[older])
    assert moment_seek(analysis, gauge_older) == 79.5


def test_malformed_cue_file_keeps_the_half_second_still(tmp_path: Path) -> None:
    video = tmp_path / "clip.mp4"
    _sample_video(video)
    analysis = tmp_path / "analysis"
    death = 2.0
    entry = _moment_entry("death_episode_2.0", death, 1)
    _write_index(analysis, [entry])
    (analysis / "vision_manifest.json").write_text("{", encoding="utf-8")
    coach = analysis / "coach_inputs" / "death_episode_2.0.coach_input.json"
    coach.write_text("{", encoding="utf-8")
    seen: list[list[str]] = []

    def run(argv: list[str]) -> int:
        seen.append(argv)
        completed = subprocess.run(argv, capture_output=True, check=False)
        return int(completed.returncode)

    extract_frames(analysis, video, run=run)
    argv = seen[0]
    assert argv[argv.index("-ss") + 1] == "1.500"
    jpeg = analysis / "public_frames" / "death_episode_2.0.jpg"
    assert jpeg.read_bytes()[:2] == b"\xff\xd8"


def test_frame_urls_follow_result_moment_order(tmp_path: Path) -> None:
    video = _sample_video(tmp_path / "clip.mp4")
    early = _moment_entry("early_0.5", 0.5, 2)
    late = _moment_entry("late_2.0", 2.0, 1)
    client, token = _finish_video(tmp_path, video, [early, late])
    body = client.get(f"/api/submissions/{token}").json()
    moments = body["result"]["moments"]
    assert [item["video_time"] for item in moments] == [0.5, 2.0]
    stored = client.app.state.store.list_submissions()[0]
    root = Path(stored.analysis_dir) / "public_frames"
    first = client.get(_frame_url(token, 0))
    second = client.get(_frame_url(token, 1))
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.content == (root / "early_0.5.jpg").read_bytes()
    assert second.content == (root / "late_2.0.jpg").read_bytes()
    assert first.content != second.content
    assert client.get(_frame_url(token, 2)).status_code == 404


def test_failed_grab_still_completes_without_an_image(
    tmp_path: Path,
    monkeypatch,
) -> None:
    def boom(*_args, **_kwargs) -> None:
        raise OSError("ffmpeg")

    monkeypatch.setattr("public_site.worker.extract_frames", boom)
    client = _client(tmp_path, dev_mode=False, run_command=_finish_coaching)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    assert client.app.state.worker.pump() is True
    client.app.state.worker.join()
    stored = client.app.state.store.list_submissions()[0]
    video_row = client.app.state.store.get_video(stored.id)
    body = client.get(f"/api/submissions/{token}").json()
    moment = body["result"]["moments"][0]
    assert stored.status == "complete"
    assert video_row.object_key  # Retained because the clip also could not be generated.
    assert moment["frame"] is False
    assert moment["statements"] == [STATEMENT]
    assert "public_frames" not in json.dumps(moment)
    assert client.get(_frame_url(token, 0)).status_code == 404


def test_stored_source_fills_a_missing_still_on_first_view(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "public_site.worker.extract_frames",
        lambda *_args, **_kwargs: None,
    )
    video = _sample_video(tmp_path / "clip.mp4")
    entry = _moment_entry("death_episode_1.0", 1.0, 1)
    client, token = _finish_video(tmp_path, video, [entry], dev_mode=True)
    body = client.get(f"/api/submissions/{token}").json()
    assert body["result"]["moments"][0]["frame"] is True
    frame = client.get(_frame_url(token, 0))
    assert frame.status_code == 200
    assert frame.content[:2] == b"\xff\xd8"


def _finish_video(
    tmp_path: Path,
    video: bytes,
    entries: list[dict],
    **kwargs,
) -> tuple[TestClient, str]:
    client = _client(
        tmp_path,
        max_video_bytes=len(video),
        run_command=_coaching_command(entries),
        **kwargs,
    )
    created = _create(client, size_bytes=len(video))
    token = _put(client, created, content=video)
    uploaded = client.post(f"/api/submissions/{token}/uploaded")
    assert uploaded.status_code == 200
    assert client.app.state.worker.pump() is True
    client.app.state.worker.join()
    return client, token


def _coaching_command(entries: list[dict]) -> Callable[[list[str]], int]:
    def run(argv: list[str]) -> int:
        if "coach-inputs" in argv:
            folder = Path(argv[argv.index("coach-inputs") + 1])
            _write_index(folder, entries)
        elif "coach-prototype" in argv:
            _write_prototype(Path(argv[argv.index("coach-prototype") + 1]), entries)
        return 0

    return run


def _write_index(analysis: Path, entries: list[dict]) -> None:
    inputs = analysis / "coach_inputs"
    inputs.mkdir(parents=True, exist_ok=True)
    (inputs / "coaching_index.json").write_text(json.dumps(entries), encoding="utf-8")
    for entry in entries:
        name = str(entry["coaching_json"])
        (inputs / name).write_text(
            json.dumps(
                {"factors": [{"active": True, "statement_player": STATEMENT}]}
            ),
            encoding="utf-8",
        )


def _moment_entry(safe_id: str, video_time: float, rank: int) -> dict:
    return index_entry(
        safe_id, video_time=video_time, rank=rank, selected_for_llm=True
    )


def _write_prototype(analysis: Path, entries: list[dict]) -> None:
    prototype_dir = analysis / "coach_prototype"
    prototype_dir.mkdir(parents=True, exist_ok=True)
    prototype_entries = []
    for row in entries:
        fields = {
            key: value
            for key, value in row.items()
            if key in PrototypeIndexEntry.model_fields
        }
        safe_id = str(row["safe_id"])
        output = write_assessment_artifacts(
            out_dir=prototype_dir,
            safe_id=safe_id,
            model_label="test-model",
            assessment=CoachingAssessment(assessment="Test coaching assessment."),
            raw_text="Test coaching assessment.",
            flags={"hit_count": 0},
            skipped_llm=False,
        )
        prototype_entries.append(
            PrototypeIndexEntry(
                **fields,
                outputs=[output],
                primary_output_json=output.output_json,
            )
        )
    write_prototype_index(
        prototype_dir,
        PrototypeIndex(primary_model="test-model", entries=prototype_entries),
    )


def _indexed_death(analysis: Path, safe_id: str, video_time: float) -> CoachingIndexEntry:
    analysis.mkdir(parents=True, exist_ok=True)
    return CoachingIndexEntry.model_validate(
        index_entry(safe_id, video_time=video_time, rank=1)
    )


def _write_cues(
    analysis: Path,
    entry: CoachingIndexEntry,
    *,
    low_ink: list[float],
    special: list[float],
) -> None:
    events = [
        {"event_type": "low_ink", "start_time": start, "confidence": 1.0}
        for start in low_ink
    ]
    (analysis / "vision_manifest.json").write_text(
        json.dumps({"game_events": events}),
        encoding="utf-8",
    )
    observations = [_ready_reading(time) for time in special]
    _write_observations(analysis, entry, observations)


def _write_special(
    analysis: Path,
    entry: CoachingIndexEntry,
    *,
    video_time: float,
    coaching_valid: bool,
) -> None:
    (analysis / "vision_manifest.json").write_text(
        json.dumps({"game_events": []}),
        encoding="utf-8",
    )
    reading = _ready_reading(video_time)
    reading["coaching_valid"] = coaching_valid
    _write_observations(analysis, entry, [reading])


def _ready_reading(video_time: float) -> dict:
    return {
        "video_time": video_time,
        "visible": True,
        "ready": True,
        "coaching_valid": True,
    }


def _write_observations(
    analysis: Path,
    entry: CoachingIndexEntry,
    observations: list[dict],
) -> None:
    folder = analysis / "coach_inputs"
    folder.mkdir(parents=True, exist_ok=True)
    document = {"primary_context": {"special": {"observations": observations}}}
    (folder / entry.coach_input_json).write_text(
        json.dumps(document),
        encoding="utf-8",
    )


def _sample_video(path: Path) -> bytes:
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=red:s=320x180:d=1:r=10",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=320x180:d=2:r=10",
            "-filter_complex",
            "[0:v][1:v]concat=n=2:v=1:a=0",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            "libx264",
            str(path),
        ],
        check=True,
        capture_output=True,
    )
    return path.read_bytes()


def _frame_url(token: str, index: int) -> str:
    return f"/api/submissions/{token}/moments/{index}/frame"


def test_review_html_describes_the_finished_coaching(tmp_path: Path) -> None:
    video = _sample_video(tmp_path / "clip.mp4")
    entry = _moment_entry("death_episode_1.0", 1.0, 1)
    client, token = _finish_video(tmp_path, video, [entry], dev_mode=True)
    body = client.get(f"/api/submissions/{token}").json()
    assert body["match_seconds"] == 12
    html = review_html(
        client.app.state.service,
        client.app.state.settings,
        "<html><head><title>old</title></head><body></body></html>",
        token,
    )
    assert html is not None
    assert "Splatoon 3 Coaching Review" in html
    assert "1 coaching moment · 0:12 match" in html
    assert f"http://coach.example/review/{token}" in html
    assert f"/api/submissions/{token}/moments/0/frame" in html
    assert 'name="twitter:card" content="summary_large_image"' in html
    assert review_html(
        client.app.state.service,
        client.app.state.settings,
        "<head></head>",
        "missing-token",
    ) is None


def test_review_html_match_v2_uses_summary_without_moment_image() -> None:
    from unittest.mock import MagicMock

    from public_site.models import PublicMatchReport, PublicSubmissionResponse

    stamp = utc_now()
    report = PublicMatchReport(
        match_summary="Rotate with the special gauge.",
    )
    view = PublicSubmissionResponse(
        status="complete",
        step="ready",
        created_at=stamp,
        expires_at=add_days(stamp, 7),
        outcome="coached",
        coaching_pipeline="match_v2",
        match_report=report,
        result=None,
        match_seconds=200,
    )
    service = MagicMock()
    service.view.return_value = view
    settings = MagicMock()
    settings.public_base_url = "http://coach.example"
    html = review_html(
        service,
        settings,
        "<html><head><title>old</title></head><body></body></html>",
        "tok",
    )
    assert html is not None
    assert "Rotate with the special gauge." in html
    assert "coaching moment" not in html
    assert "/moments/" not in html
    assert 'name="twitter:card" content="summary"' in html
    assert 'property="og:image"' not in html


def test_history_items_expose_coaching_pipeline(tmp_path: Path) -> None:
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from public_site.app import _history_items
    from public_site.models import HistoryItem
    from public_site.notices import NoticeSender
    from public_site.service import SubmissionService
    from public_site.storage import LocalStorage

    stamp = utc_now()
    root = tmp_path / "public"
    root.mkdir()
    store = PublicStore(root)
    legacy = Submission(
        id="c" * 32,
        access_token_hash="d" * 64,
        created_at=stamp,
        updated_at=stamp,
        expires_at=add_days(stamp, 7),
        status="complete",
        step="ready",
        outcome="coached",
        coaching_pipeline=None,
        user_id="user-1",
    )
    match = Submission(
        id="e" * 32,
        access_token_hash="f" * 64,
        created_at=stamp,
        updated_at=stamp,
        expires_at=add_days(stamp, 7),
        status="complete",
        step="ready",
        outcome="coached",
        coaching_pipeline="match_v2",
        user_id="user-1",
    )
    store.save_submission(legacy)
    store.save_submission(match)
    settings = _settings(tmp_path)
    service = SubmissionService(
        settings, store, LocalStorage(root / "objects"), NoticeSender(settings)
    )
    service.report_store = None
    accounts = MagicMock()
    accounts.list_history.return_value = [
        SimpleNamespace(submission_id=legacy.id),
        SimpleNamespace(submission_id=match.id),
    ]
    items = _history_items(accounts, service, "user-1")
    by_id = {item["id"]: HistoryItem.model_validate(item) for item in items}
    assert by_id[legacy.id].coaching_pipeline == "unit_v1"
    assert by_id[match.id].coaching_pipeline == "match_v2"


def test_review_html_match_v2_falls_back_without_report_or_summary() -> None:
    from unittest.mock import MagicMock

    from public_site.models import PublicSubmissionResponse

    stamp = utc_now()
    view = PublicSubmissionResponse(
        status="complete",
        step="ready",
        created_at=stamp,
        expires_at=add_days(stamp, 7),
        outcome="coached",
        coaching_pipeline="match_v2",
        match_report=None,
        result=None,
    )
    service = MagicMock()
    service.view.return_value = view
    settings = MagicMock()
    settings.public_base_url = "http://coach.example"
    html = review_html(
        service,
        settings,
        "<html><head><title>old</title></head><body></body></html>",
        "tok",
    )
    assert html is not None
    assert MATCH_COACHING in html
    assert "0 coaching moments" not in html
    assert "/moments/" not in html


def test_death_episode_review_projects_existing_lifecycle(tmp_path: Path) -> None:
    analysis = tmp_path / "analysis"
    inputs = analysis / "coach_inputs"
    inputs.mkdir(parents=True)
    entries = [
        _indexed("late", "death_episode", 200.0, 1),
        _indexed("engage", "engagement", 120.0, 9),
        _indexed("early", "death_episode", 100.0, 3),
        _indexed("mid", "death_episode", 160.0, 2),
    ]
    (inputs / "coaching_index.json").write_text(json.dumps(entries), encoding="utf-8")
    _write_episode(
        inputs,
        "early",
        death={
            **_clocked_death(),
            "map_check_before_death": True,
            "seconds_since_map_check": 61.5,
            "map_checked_while_dead": True,
        },
        special_ready=True,
        roster=(2, 4),
        factors=[
            _factor("death_special_ready", "Your special gauge was ready."),
            _factor("death_map_overlay_before_false", STATEMENT),
            _factor("death_final_30s", "Death occurred during the final 30 seconds."),
            _factor("hidden", "should not appear", active=False),
        ],
    )
    _write_episode(
        inputs,
        "mid",
        death={
            "death_time": 160.0,
            "map_check_before_death": False,
            "map_checked_while_dead": False,
        },
        samples=[_sample("death", 140)],
        factors=[_factor("death_map_overlay_before_false", STATEMENT)],
    )
    _write_episode(
        inputs,
        "late",
        death={
            "death_time": 50.0,
            "respawn_time": 50.0,
            "death_to_respawn": 0.0,
            "map_check_before_death": None,
        },
        samples=[_sample("death", None)],
        factors=[],
    )
    _write_coaching_file(
        inputs, "engage.coaching.json", [_factor("splat", "Observed splats.")]
    )
    _write_named_assessment(analysis, "early", "Keep the high ground.")
    _write_named_assessment(analysis, "late", "A note.")
    _write_events(
        analysis,
        [
            ("death", 50.0),
            ("death", 160.0),
            ("splat", 165.0),
            ("splat", 170.0),
            ("map_overlay", 191.5),
            ("splat", 200.0),
            ("death", 206.5),
            ("map_overlay", 207.5),
            ("splat", 208.0),
            ("map_overlay", 211.0),
            ("respawn", 214.0),
            ("active_again", 215.5),
            ("special_used", 218.0),
            ("low_ink", 218.5),
            ("splat", 219.0),
            ("death", 250.0),
            ("splat", 260.0),
        ],
    )

    moments = [item.model_dump() for item in load_result(analysis).moments]
    assert [item["video_time"] for item in moments] == [100.0, 120.0, 160.0, 200.0]

    early, engage, mid, late = moments
    assert early["heading"] == "Death — 1:24 remaining"
    assert "1:40" not in early["heading"]
    assert "3:26" not in early["heading"]
    assert [mark["title"] for mark in early["marks"]] == [
        "Map check",
        "Splat",
        "Death",
        "Splat",
        "Splat",
    ]
    assert [mark["clock"] for mark in early["marks"]] == [
        "3:11.5",
        "3:20.0",
        "3:26.5",
        "3:28.0",
        "3:39.0",
    ]
    assert "2:50.0" not in [mark["clock"] for mark in early["marks"]]
    assert [mark["offset_label"] for mark in early["marks"]] == [
        "15.0s before",
        "6.5s before",
        None,
        "1.5s after",
        "12.5s after",
    ]
    assert [mark["anchor"] for mark in early["marks"]] == [
        False,
        False,
        True,
        False,
        False,
    ]
    assert "Respawn" not in [mark["title"] for mark in early["marks"]]
    assert "2:45.0" not in [mark["clock"] for mark in early["marks"]]
    assert "3:27.5" not in [mark["clock"] for mark in early["marks"]]
    assert "3:31.0" not in [mark["clock"] for mark in early["marks"]]
    assert "4:20.0" not in [mark["clock"] for mark in early["marks"]]
    assert early["gaps"] == []
    assert early["until_active_again"] == "9.0s out of play"
    assert early["recovery_context"] == "The player checked the map during recovery."
    assert early["recording_times"] == []
    assert "Last observed map check: 61.5s before death" in early["context"]
    assert "No map check observed before death" not in early["context"]
    assert "Special was ready." in early["context"]
    assert "Your special gauge was ready." not in early["context"]
    assert STATEMENT not in early["context"]
    assert "Death occurred during the final 30 seconds." in early["context"]
    assert "Roster at death: 2v4." in early["context"]
    assert "should not appear" not in early["context"]
    assert early["assessment"] == "Keep the high ground."

    assert engage["heading"] is None
    assert engage["marks"] == []
    assert engage["statements"] == ["Observed splats."]
    assert engage["assessment"] is None

    assert mid["heading"] == "Death — 2:20 remaining"
    assert "2:40" not in mid["heading"]
    assert [mark["title"] for mark in mid["marks"]] == ["Death", "Splat", "Splat"]
    assert [mark["clock"] for mark in mid["marks"]] == ["2:40.0", "2:45.0", "2:50.0"]
    assert mid["gaps"] == []
    assert mid["until_active_again"] is None
    assert mid["recovery_context"] is None
    assert "No map check observed before death" in mid["context"]
    assert "Last observed map check" not in " ".join(mid["context"])
    assert not any(line.startswith("Special") for line in mid["context"])
    assert "No roster information was available." in mid["context"]
    assert mid["assessment"] is None
    assert mid["coaching_state"] == "not_reviewed"
    assert mid["recording_times"] == []

    assert late["heading"] == "Death"
    assert "remaining" not in late["heading"]
    assert [mark["title"] for mark in late["marks"]] == ["Death"]
    assert [mark["clock"] for mark in late["marks"]] == ["0:50.0"]
    assert late["marks"][0]["anchor"] is True
    assert late["until_active_again"] == "0.0s until respawn"
    assert late["recovery_context"] is None
    assert late["gaps"] == []
    assert "Map-check evidence was unavailable for this video." in late["context"]
    assert not any("No map check" in line for line in late["context"])
    assert late["assessment"] == "A note."


def test_timeline_clusters_nearby_map_checks(tmp_path: Path) -> None:
    analysis = tmp_path / "analysis"
    inputs = analysis / "coach_inputs"
    inputs.mkdir(parents=True)
    entries = [
        _indexed("first", "death_episode", 170.0, 1),
        _indexed("second", "death_episode", 300.0, 2),
    ]
    (inputs / "coaching_index.json").write_text(json.dumps(entries), encoding="utf-8")
    _write_episode(
        inputs,
        "first",
        death={
            "death_time": 170.0,
            "map_check_before_death": True,
            "seconds_since_map_check": 10.5,
        },
        factors=[],
    )
    _write_episode(
        inputs,
        "second",
        death={
            "death_time": 300.0,
            "active_again_time": 305.0,
            "death_to_active_again": 5.0,
            "map_check_before_death": True,
            "seconds_since_map_check": 2.0,
            "map_checked_while_dead": True,
        },
        factors=[],
    )
    raw = [
        ("map_overlay", 130.0),
        ("map_overlay", 152.5),
        ("splat", 153.0),
        ("map_overlay", 154.5),
        ("map_overlay", 159.5),
        ("death", 170.0),
        ("map_overlay", 270.0),
        ("map_overlay", 278.0),
        ("map_overlay", 286.0),
        ("map_overlay", 298.0),
        ("death", 300.0),
        ("map_overlay", 301.0),
        ("map_overlay", 303.0),
        ("map_overlay", 307.0),
        ("map_overlay", 309.0),
        ("splat", 312.0),
    ]
    _write_events(analysis, raw)

    first, second = [item.model_dump() for item in load_result(analysis).moments]

    assert [(mark["title"], mark["clock"]) for mark in first["marks"]] == [
        ("Map check", "2:39.5"),
        ("Death", "2:50.0"),
    ]
    assert first["recovery_context"] is None

    assert [(mark["title"], mark["clock"]) for mark in second["marks"]] == [
        ("Map check", "4:46.0"),
        ("Map check", "4:58.0"),
        ("Death", "5:00.0"),
        ("Map check", "5:07.0"),
        ("Splat", "5:12.0"),
    ]
    clocks = [mark["clock"] for mark in second["marks"]]
    for hidden in ("4:30.0", "4:38.0", "5:01.0", "5:03.0", "5:09.0"):
        assert hidden not in clocks
    assert second["recovery_context"] == "The player checked the map during recovery."

    manifest = json.loads((analysis / "vision_manifest.json").read_text())
    assert [
        (row["event_type"], row["start_time"]) for row in manifest["game_events"]
    ] == raw


def test_public_context_marks_time_bounded(tmp_path: Path) -> None:
    """Context marks stay within 15 video seconds; offsets use the duration clock."""
    analysis = tmp_path / "analysis"
    inputs = analysis / "coach_inputs"
    inputs.mkdir(parents=True)
    entries = [_indexed("replay", "death_episode", 100.0, 1)]
    (inputs / "coaching_index.json").write_text(json.dumps(entries), encoding="utf-8")
    _write_episode(inputs, "replay", death={"death_time": 100.0}, factors=[])
    path = inputs / "replay.coach_input.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["playback_clock"] = {
        "status": "rate_mismatch",
        "game_seconds_per_video_second": 1.5,
        "video_seconds_per_game_second": 1 / 1.5,
        "rate_spread": 0.0,
        "reason": "test",
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    _write_events(
        analysis,
        [
            ("splat", 70.0),
            ("map_overlay", 84.9),
            ("splat", 85.0),
            ("splat", 92.0),
            ("death", 100.0),
            ("splat", 115.0),
            ("splat", 115.1),
        ],
    )

    (moment,) = [item.model_dump() for item in load_result(analysis).moments]
    marks = moment["marks"]
    times = [mark["video_time"] for mark in marks]
    assert times == [85.0, 92.0, 100.0, 115.0]
    for mark in marks:
        assert abs(mark["video_time"] - 100.0) <= 15.0
    context = [mark for mark in marks if not mark["anchor"]]
    assert [mark["offset_clock"] for mark in context] == ["game"] * 3
    assert [mark["offset_seconds"] for mark in context] == [22.5, 12.0, 22.5]
    assert [mark["offset_label"] for mark in context] == [
        "22s before (game clock)",
        "12s before (game clock)",
        "22s after (game clock)",
    ]
    for mark in context:
        assert "led to" not in mark["offset_label"]
        assert "because" not in mark["offset_label"]


def test_only_the_death_mark_carries_the_observed_game_clock(tmp_path: Path) -> None:
    analysis = tmp_path / "analysis"
    inputs = analysis / "coach_inputs"
    inputs.mkdir(parents=True)
    entries = [
        _indexed("timed", "death_episode", 100.0, 1),
        _indexed("untimed", "death_episode", 200.0, 2),
    ]
    (inputs / "coaching_index.json").write_text(json.dumps(entries), encoding="utf-8")
    for safe_id, death_time, seconds in (("timed", 100.0, 207), ("untimed", 200.0, None)):
        _write_episode(
            inputs,
            safe_id,
            death={"death_time": death_time},
            samples=[_sample("death", seconds)],
            factors=[],
        )
    _write_events(
        analysis, [("splat", 94.5), ("death", 100.0), ("splat", 196.0), ("death", 200.0)]
    )

    timed, untimed = [item.model_dump() for item in load_result(analysis).moments]

    assert [(m["title"], m["seconds_remaining"]) for m in timed["marks"]] == [
        ("Splat", None),
        ("Death", 207),
    ]
    assert [(m["title"], m["seconds_remaining"]) for m in untimed["marks"]] == [
        ("Splat", None),
        ("Death", None),
    ]


def _indexed(safe_id: str, candidate_type: str, video_time: float, rank: int) -> dict:
    return index_entry(
        safe_id, candidate_type=candidate_type, video_time=video_time, rank=rank
    )


def _clocked_death() -> dict:
    return {
        "death_time": 206.5,
        "respawn_time": 214.0,
        "active_again_time": 215.5,
        "death_to_respawn": 7.5,
        "respawn_to_active_again": 1.5,
        "death_to_active_again": 9.0,
    }


def _write_episode(
    inputs: Path,
    safe_id: str,
    *,
    death: dict,
    factors: list[dict],
    samples: list[dict] | None = None,
    special_ready: bool | None = None,
    roster: tuple[int, int] | None = None,
) -> None:
    skipped = {
        "map_check_before_death",
        "map_checked_while_dead",
        "seconds_since_map_check",
    }
    episode = {key: value for key, value in death.items() if key not in skipped}
    primary: dict = {"death_episode": episode}
    map_fields = {}
    if "map_check_before_death" in death:
        flag = death["map_check_before_death"]
        map_fields["map_check_before_death"] = flag
        map_fields["map_check_status"] = {
            True: "observed",
            False: "not_observed",
            None: "unknown",
        }[flag]
        map_fields["seconds_since_map_check_before_death"] = death.get(
            "seconds_since_map_check"
        )
    if "map_checked_while_dead" in death:
        map_fields["map_checked_while_dead"] = death["map_checked_while_dead"]
    if map_fields:
        primary["map"] = map_fields
    if special_ready is not None:
        primary["special"] = {
            "nearest_before_anchor": {"visible": True, "ready": special_ready}
        }
    if roster is not None:
        primary["players"] = {
            "at_death": {"ally_alive_count": roster[0], "opponent_alive_count": roster[1]}
        }
    payload = {
        "primary_context": primary,
        "game_clock_samples": samples
        if samples is not None
        else [
            _sample("death", 84),
            _sample("respawn", 76),
            _sample("active_again", 75),
        ],
        "playback_clock": {
            "status": "normal",
            "game_seconds_per_video_second": 1.0,
            "video_seconds_per_game_second": 1.0,
            "reason": "test",
        },
        "durations": video_durations(
            death_to_respawn=death.get("death_to_respawn"),
            death_to_active_again=death.get("death_to_active_again"),
        ).model_dump(mode="json"),
    }
    (inputs / f"{safe_id}.coach_input.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )
    _write_coaching_file(inputs, f"{safe_id}.coaching.json", factors)


def _sample(label: str, seconds: int | None) -> dict:
    observation = None if seconds is None else {"seconds_remaining": seconds}
    return {"label": label, "observation": observation}


def _factor(factor_id: str, statement: str, *, active: bool = True) -> dict:
    return {
        "factor_id": factor_id,
        "active": active,
        "statement_player": statement,
    }


def _write_coaching_file(inputs: Path, name: str, factors: list[dict]) -> None:
    (inputs / name).write_text(json.dumps({"factors": factors}), encoding="utf-8")


def _write_events(analysis: Path, events: list[tuple[str, float]]) -> None:
    rows = [
        {"event_type": kind, "start_time": when} for kind, when in events
    ]
    (analysis / "vision_manifest.json").write_text(
        json.dumps({"game_events": rows}), encoding="utf-8"
    )


def _write_named_assessment(analysis: Path, safe_id: str, assessment: str) -> None:
    prototype = analysis / "coach_prototype"
    prototype.mkdir(parents=True, exist_ok=True)
    (prototype / f"{safe_id}.model.output.json").write_text(
        json.dumps({"assessment": assessment}),
        encoding="utf-8",
    )



def test_special_line_keeps_not_observed_distinct_from_not_ready() -> None:
    from public_site.evidence_text import render_evidence
    from public_site.results import _special_line

    def line(special: dict, active: frozenset[str] = frozenset()) -> str | None:
        built = _special_line({"primary_context": {"special": special}}, set(active))
        return None if built is None else render_evidence(built, "en")

    ready = {"nearest_before_anchor": {"visible": True, "ready": True}}
    not_ready = {"nearest_before_anchor": {"visible": True, "ready": False}}
    hidden = {"nearest_before_anchor": {"visible": False, "ready": False}}
    assert line(ready, frozenset({"death_special_ready"})) == "Special was ready."
    assert line(not_ready) == "Special was not ready just before the death."
    assert line(hidden) == "The special gauge was not visible just before the death."
    assert line({**hidden, "state_at_anchor": "not_observed"}) == line(hidden)
    assert line({}) is None


def test_special_line_requires_confirmed_ready_and_valid_reading() -> None:
    from public_site.evidence_text import render_evidence
    from public_site.results import _special_line

    def text(special: dict, active: set[str]) -> str | None:
        built = _special_line({"primary_context": {"special": special}}, active)
        return None if built is None else render_evidence(built, "en")

    ready = {"nearest_before_anchor": {"visible": True, "ready": True}}
    single = text(ready, set())
    assert single == "Special readiness just before the death was not confirmed."
    invalid = {
        "state_at_anchor": "ready",
        "nearest_before_anchor": {
            "visible": True, "ready": True, "coaching_valid": False,
        },
    }
    confirmed = {"death_special_ready"}
    assert text(invalid, confirmed) == (
        "The special gauge was not visible just before the death."
    )
