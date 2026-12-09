"""Expired submissions lose the same identity fields on every cleanup path."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from public_site.accounts import AccountStore
from public_site.payments import PaymentStore
from public_site.telemetry import TelemetryStore
from public_site.tokens import hash_token
from test_public_payments import FakeCheckout, _client, _create, _event, _put, _webhook
from test_public_site import _client as _free_client

_PASSWORD = "correct-horse"


def _database_url() -> str:
    url = os.environ.get("PUBLIC_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("PUBLIC_DATABASE_URL is not set")
    parts = urlsplit(url)
    admin = urlunsplit((parts.scheme, parts.netloc, "/postgres", parts.query, ""))
    test_url = urlunsplit((parts.scheme, parts.netloc, "/coach_test", parts.query, ""))
    with psycopg.connect(admin, autocommit=True) as conn:
        found = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s",
            ("coach_test",),
        ).fetchone()
        if found is None:
            conn.execute("CREATE DATABASE coach_test")
    return test_url


@pytest.fixture
def payments() -> PaymentStore:
    url = _database_url()
    accounts = AccountStore(url)
    accounts.ensure_schema()
    accounts.clear()
    store = PaymentStore(url)
    store.ensure_schema()
    store.clear()
    store.set_price(199)
    yield store
    store.clear()
    accounts.clear()


def _user(accounts: AccountStore) -> str:
    now = datetime.now(UTC)
    token = accounts.register(
        name="Rin", email="rin@example.com", password=_PASSWORD, now=now
    )
    account, _session = accounts.verify(token, now)
    return account.id


def _stamp(client: TestClient, token: str, user_id: str | None = None):
    store = client.app.state.store
    submission = store.get_by_hash(hash_token(token))
    assert submission is not None
    submission.email = "player@example.com"
    submission.display_name = "Rin"
    submission.user_id = user_id
    store.save_submission(submission)
    video = store.get_video(submission.id)
    assert video is not None
    video.original_filename = "match.mp4"
    store.save_video(video)
    client.app.state.service.notices.seal(submission.id, token)
    return submission


def _age_gate(payments: PaymentStore, submission_id: str) -> None:
    with psycopg.connect(payments.database_url) as conn:
        conn.execute(
            "UPDATE submission_gates SET expires_at = %s WHERE submission_id = %s",
            (datetime.now(UTC) - timedelta(minutes=1), submission_id),
        )


def _identity(client: TestClient, submission_id: str) -> dict[str, str | None]:
    store = client.app.state.store
    submission = store.get(submission_id)
    video = store.get_video(submission_id)
    assert submission is not None and video is not None
    return {
        "email": submission.email,
        "display_name": submission.display_name,
        "user_id": submission.user_id,
        "filename": video.original_filename,
        "sealed": client.app.state.service.notices.read_sealed(submission_id),
        "status": submission.status,
    }


def test_unpaid_expiry_clears_every_identity_field(
    tmp_path: Path, payments: PaymentStore
) -> None:
    accounts = AccountStore(payments.database_url)
    client = _client(tmp_path, payments, FakeCheckout(), accounts=accounts)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    user_id = _user(accounts)
    submission = _stamp(client, token, user_id)
    accounts.record_history(
        user_id, submission.id, submission.created_at, submission.expires_at
    )
    _age_gate(payments, submission.id)
    client.app.state.service.maintain(datetime.now(UTC))
    cleared = _identity(client, submission.id)
    assert cleared == {
        "email": None,
        "display_name": None,
        "user_id": None,
        "filename": "",
        "sealed": None,
        "status": "expired",
    }
    assert accounts.list_history(user_id) == []
    video = client.app.state.store.get_video(submission.id)
    assert video is not None
    assert client.app.state.service.storage.head(video.object_key) is None
    gate = payments.get(submission.id)
    assert gate is not None
    assert gate.status == "expired"
    assert gate.payment_state == "unpaid"


def test_ordinary_expiry_clears_the_same_fields(tmp_path: Path) -> None:
    client = _free_client(tmp_path)
    created = _client_create(client)
    token = _client_put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    submission = _stamp(client, token, "11111111-1111-1111-1111-111111111111")
    client.app.state.service.maintain(datetime.now(UTC) + timedelta(days=31))
    assert _identity(client, submission.id) == {
        "email": None,
        "display_name": None,
        "user_id": None,
        "filename": "",
        "sealed": None,
        "status": "expired",
    }
    video = client.app.state.store.get_video(submission.id)
    assert video is not None and video.object_key == ""


def test_cleanup_can_be_repeated(tmp_path: Path, payments: PaymentStore) -> None:
    accounts = AccountStore(payments.database_url)
    telemetry = TelemetryStore(payments.database_url)
    telemetry.ensure_schema()
    client = _client(tmp_path, payments, FakeCheckout(), accounts=accounts)
    submission = _uploaded(client)
    user_id = _user(accounts)
    submission.user_id = user_id
    client.app.state.store.save_submission(submission)
    client.app.state.service.telemetry = telemetry
    assert telemetry.open_initial_run(submission.id, user_id=user_id)
    _age_gate(payments, submission.id)
    service = client.app.state.service
    service.maintain(datetime.now(UTC))
    after_first = _telemetry(payments.database_url, submission.id)
    assert after_first[0] is None
    assert after_first[2].count("expired") == 1
    current = client.app.state.store.get(submission.id)
    assert current is not None
    service._clear_expired_identity(current)
    service._clear_expired_identity(client.app.state.store.get(submission.id))
    service.maintain(datetime.now(UTC))
    assert _identity(client, submission.id)["email"] is None
    assert _identity(client, submission.id)["filename"] == ""
    after_repeat = _telemetry(payments.database_url, submission.id)
    assert after_repeat[0] is None
    assert after_repeat[2].count("expired") == 1
    failed = [row for row in payments.event_counts() if row.kind == "analysis_failed"]
    assert len(failed) == 1 and failed[0].count == 1


def test_already_expired_row_does_not_keep_identity(
    tmp_path: Path, payments: PaymentStore
) -> None:
    client = _client(tmp_path, payments, FakeCheckout())
    submission = _uploaded(client)
    store = client.app.state.store
    video = store.get_video(submission.id)
    assert video is not None
    client.app.state.service.storage.delete(video.object_key)
    video.object_key = ""
    video.upload_state = "rejected"
    store.save_video(video)
    submission.status = "expired"
    submission.email = "player@example.com"
    submission.display_name = "Rin"
    submission.user_id = "11111111-1111-1111-1111-111111111111"
    store.save_submission(submission)
    client.app.state.service.notices.seal(submission.id, "sealed-token")
    client.app.state.service.maintain(datetime.now(UTC))
    assert _identity(client, submission.id) == {
        "email": None,
        "display_name": None,
        "user_id": None,
        "filename": "",
        "sealed": None,
        "status": "expired",
    }
    assert client.app.state.service.storage.head(video.object_key) is None
    gate = payments.get(submission.id)
    assert gate is not None and gate.payment_state == "unpaid"
    assert gate.status == "received"


def test_paid_submission_keeps_its_video_and_identity(
    tmp_path: Path, payments: PaymentStore
) -> None:
    payments.set_price(199)
    checkout = FakeCheckout()
    client = _client(tmp_path, payments, checkout)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    client.post(f"/api/submissions/{token}/checkout")
    _pay(client, checkout)
    submission = _stamp(client, token)
    with psycopg.connect(payments.database_url) as conn:
        conn.execute(
            """
            UPDATE submission_gates
            SET status = 'received', expires_at = %s
            WHERE submission_id = %s
            """,
            (datetime.now(UTC) - timedelta(minutes=1), submission.id),
        )
    assert payments.claim_unpaid_expiry(submission.id, datetime.now(UTC)) is False
    client.app.state.service.maintain(datetime.now(UTC))
    kept = _identity(client, submission.id)
    assert kept["email"] == "player@example.com"
    assert kept["display_name"] == "Rin"
    assert kept["filename"] == "match.mp4"
    assert kept["status"] != "expired"
    video = client.app.state.store.get_video(submission.id)
    assert video is not None
    assert client.app.state.service.storage.head(video.object_key) is not None
    assert payments.get(submission.id).payment_state == "paid"


def test_feedback_and_telemetry_remain_after_unpaid_expiry(
    tmp_path: Path, payments: PaymentStore
) -> None:
    accounts = AccountStore(payments.database_url)
    telemetry = TelemetryStore(payments.database_url)
    telemetry.ensure_schema()
    client = _client(tmp_path, payments, FakeCheckout(), accounts=accounts)
    submission = _uploaded(client)
    user_id = _user(accounts)
    submission.user_id = user_id
    client.app.state.store.save_submission(submission)
    client.app.state.service.telemetry = telemetry
    accounts.add_feedback(
        submission.id, user_id, "The coaching was useful.", datetime.now(UTC)
    )
    accounts.record_history(
        user_id, submission.id, submission.created_at, submission.expires_at
    )
    run_id = telemetry.open_initial_run(submission.id, user_id=user_id)
    before = _telemetry(payments.database_url, submission.id)
    assert before[0] == user_id
    assert "expired" not in before[2]
    _age_gate(payments, submission.id)
    client.app.state.service.maintain(datetime.now(UTC))
    after = _telemetry(payments.database_url, submission.id)
    assert run_id
    assert after[0] is None
    assert after[1] == before[1]
    assert after[2].count("expired") == 1
    assert "submitted" in after[2]
    with psycopg.connect(payments.database_url, row_factory=dict_row) as conn:
        feedback = conn.execute(
            "SELECT body, user_id::text FROM feedback WHERE submission_id = %s",
            (submission.id,),
        ).fetchone()
        runs = conn.execute(
            "SELECT run_id::text FROM job_runs WHERE submission_id = %s",
            (submission.id,),
        ).fetchall()
    assert feedback is not None
    assert feedback["body"] == "The coaching was useful."
    assert feedback["user_id"] == user_id
    assert [row["run_id"] for row in runs] == [run_id]


def test_a_partial_cleanup_failure_finishes_on_retry(
    tmp_path: Path, payments: PaymentStore
) -> None:
    accounts = AccountStore(payments.database_url)
    client = _client(tmp_path, payments, FakeCheckout(), accounts=accounts)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    user_id = _user(accounts)
    submission = _stamp(client, token, user_id)
    accounts.record_history(
        user_id, submission.id, submission.created_at, submission.expires_at
    )
    _age_gate(payments, submission.id)
    service = client.app.state.service
    real = service.notices.clear_sealed
    failed = {"once": False}

    def fail_once(submission_id: str) -> None:
        if not failed["once"]:
            failed["once"] = True
            raise OSError("injected")
        real(submission_id)

    service.notices.clear_sealed = fail_once  # type: ignore[method-assign]
    with pytest.raises(OSError, match="injected"):
        service.maintain(datetime.now(UTC))
    partial = _identity(client, submission.id)
    assert partial["filename"] == ""
    assert partial["email"] == "player@example.com"
    assert partial["display_name"] == "Rin"
    assert partial["user_id"] == user_id
    assert partial["sealed"] == token
    assert accounts.list_history(user_id)
    video = client.app.state.store.get_video(submission.id)
    assert video is not None
    assert service.storage.head(video.object_key) is None
    service.maintain(datetime.now(UTC))
    assert _identity(client, submission.id) == {
        "email": None,
        "display_name": None,
        "user_id": None,
        "filename": "",
        "sealed": None,
        "status": "expired",
    }
    assert accounts.list_history(user_id) == []
    service._clear_expired_identity(client.app.state.store.get(submission.id))
    assert _identity(client, submission.id)["email"] is None
    failed_events = [
        row for row in payments.event_counts() if row.kind == "analysis_failed"
    ]
    assert len(failed_events) == 1 and failed_events[0].count == 1
    gate = payments.get(submission.id)
    assert gate is not None
    assert (gate.status, gate.payment_state) == ("expired", "unpaid")


def _uploaded(client: TestClient):
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    submission = client.app.state.store.get_by_hash(hash_token(token))
    assert submission is not None
    submission.email = "player@example.com"
    submission.display_name = "Rin"
    client.app.state.store.save_submission(submission)
    client.app.state.service.notices.seal(submission.id, token)
    return submission


def _telemetry(url: str, submission_id: str) -> tuple[str | None, str, list[str]]:
    with psycopg.connect(url, row_factory=dict_row) as conn:
        run = conn.execute(
            """
            SELECT user_id::text, status FROM job_runs
            WHERE submission_id = %s
            """,
            (submission_id,),
        ).fetchone()
        events = conn.execute(
            """
            SELECT job_events.kind
            FROM job_events
            JOIN job_runs ON job_runs.run_id = job_events.run_id
            WHERE job_runs.submission_id = %s
            ORDER BY job_events.kind
            """,
            (submission_id,),
        ).fetchall()
    assert run is not None
    return run["user_id"], run["status"], [row["kind"] for row in events]


def _client_create(client: TestClient) -> dict:
    response = client.post(
        "/api/submissions",
        json={
            "turnstile_token": "ok",
            "filename": "match.mp4",
            "size_bytes": 8,
            "content_type": "video/mp4",
            "notify": True,
            "email": "player@example.com",
            "display_name": "Rin",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def _client_put(client: TestClient, created: dict) -> str:
    upload = created["upload"]
    response = client.put(upload["url"], content=b"12345678", headers=upload["headers"])
    assert response.status_code == 200, response.text
    return created["token"]


def _pay(client: TestClient, checkout: FakeCheckout) -> None:
    _webhook(client, _event(checkout.created[0]))
