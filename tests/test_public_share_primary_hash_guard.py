"""S8-C4: primary-hash write authorization for by_token aliases."""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from fastapi.testclient import TestClient
from public_site.accounts import AccountStore
from public_site.app import create_app
from public_site.errors import RequestRejected
from public_site.legacy_share_migration import migrate
from public_site.media_probe import ProbeFacts
from public_site.payments import PaymentStore
from public_site.settings import PublicSettings
from public_site.store import PublicStore
from public_site.tokens import hash_token, new_token
from test_public_payments import FakeCheckout

from splatoon3_ai_coach.config.paths import default_config_path

_PASSWORD = "correct-horse"


def _database_url() -> str:
    url = os.environ.get("PUBLIC_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("PUBLIC_DATABASE_URL is not set")
    parts = urlsplit(url)
    if "coach_test" not in url:
        admin = urlunsplit((parts.scheme, parts.netloc, "/postgres", "", ""))
        test_url = urlunsplit((parts.scheme, parts.netloc, "/coach_test", "", ""))
        with psycopg.connect(admin, autocommit=True) as conn:
            found = conn.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s",
                ("coach_test",),
            ).fetchone()
            if found is None:
                conn.execute("CREATE DATABASE coach_test")
        return test_url
    return url


@pytest.fixture
def accounts() -> AccountStore:
    store = AccountStore(_database_url())
    store.ensure_schema()
    store.clear()
    yield store
    store.clear()


@pytest.fixture
def payments(accounts: AccountStore) -> PaymentStore:
    store = PaymentStore(_database_url())
    store.ensure_schema()
    store.clear()
    store.set_price(500)
    yield store
    store.clear()


def _probe_ok(_path: Path) -> ProbeFacts:
    return ProbeFacts(12.0, 1920, 1080, "mp4")


def _client(
    tmp_path: Path,
    accounts: AccountStore,
    payments: PaymentStore | None = None,
    *,
    review_codes: bool = False,
) -> TestClient:
    root = tmp_path / "public"
    root.mkdir(parents=True, exist_ok=True)
    settings = PublicSettings(
        root=root,
        config_path=default_config_path(),
        static_dir=tmp_path / "no-dist",
        dev_mode=True,
        worker_id="worker-test",
        public_base_url="http://coach.example",
        max_video_bytes=1000,
        review_codes_enabled=review_codes,
    )
    checkout = FakeCheckout() if payments is not None else None
    app = create_app(
        settings,
        accounts=accounts,
        payments=payments,
        checkout=checkout,
        verifier=lambda token: token == "ok",
        probe=_probe_ok,
        run_command=lambda _argv: 0,
        start_worker=False,
    )
    client = TestClient(app)
    client.fake_checkout = checkout
    return client


def _mail_link(root: Path, kind: str) -> str:
    paths = sorted(
        (root / "outbox").glob(f"account.{kind}.*.txt"),
        key=lambda path: path.stat().st_mtime,
    )
    assert paths, kind
    urls = [
        line.strip()
        for line in paths[-1].read_text().splitlines()
        if line.startswith("http")
    ]
    assert len(urls) == 1
    return urls[0]


def _register_and_verify(client: TestClient) -> None:
    assert (
        client.post(
            "/api/auth/register",
            json={"name": "Rin", "email": "rin@example.com", "password": _PASSWORD},
        ).status_code
        == 200
    )
    token = (
        _mail_link(client.app.state.settings.root, "verify").rstrip("/").split("/")[-1]
    )
    assert client.post("/api/auth/verify", json={"token": token}).status_code == 200


def _create_video(client: TestClient) -> tuple[str, str]:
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
    return client.app.state.store.list_submissions()[0].id, created.json()["token"]


def _plant_legacy_orphan(store: PublicStore, submission_id: str) -> str:
    raw = new_token()
    store.remember_token(submission_id, hash_token(raw))
    return raw


def _assert_writes_denied(client: TestClient, token: str) -> None:
    assert (
        client.post(
            f"/api/submissions/{token}/feedback",
            json={"body": "blocked"},
        ).status_code
        == 404
    )
    assert client.post(f"/api/submissions/{token}/uploaded").status_code == 404
    assert client.post(f"/api/submissions/{token}/checkout").status_code == 404
    assert client.post(f"/api/submissions/{token}/reconcile-payment").status_code == 404


def test_service_require_rejects_orphan_writes_keeps_reads(
    tmp_path: Path, accounts: AccountStore, payments: PaymentStore
) -> None:
    client = _client(tmp_path, accounts, payments)
    _register_and_verify(client)
    submission_id, primary = _create_video(client)
    orphan = _plant_legacy_orphan(client.app.state.store, submission_id)
    svc = client.app.state.service

    assert svc._require(primary, allow_share=False).id == submission_id
    assert svc._require(orphan, allow_share=True).id == submission_id
    with pytest.raises(RequestRejected) as denied:
        svc._require(orphan, allow_share=False)
    assert denied.value.status_code == 404
    with pytest.raises(RequestRejected):
        svc._require("missing-token", allow_share=False)


def test_unmigrated_orphan_http_is_read_only(
    tmp_path: Path, accounts: AccountStore, payments: PaymentStore
) -> None:
    client = _client(tmp_path, accounts, payments)
    _register_and_verify(client)
    submission_id, primary = _create_video(client)
    orphan = _plant_legacy_orphan(client.app.state.store, submission_id)
    guest = TestClient(client.app)

    assert guest.get(f"/api/submissions/{orphan}").status_code == 200
    _assert_writes_denied(guest, orphan)
    assert guest.get("/api/submissions/missing").status_code == 404
    missing = guest.post("/api/submissions/missing/feedback", json={"body": "x"})
    assert missing.status_code == 404

    assert guest.get(f"/api/submissions/{primary}").status_code == 200
    assert (
        guest.post(
            f"/api/submissions/{primary}/feedback",
            json={"body": "primary ok"},
        ).status_code
        == 200
    )
    assert guest.post(f"/api/submissions/{primary}/checkout").status_code == 200


def test_new_share_token_remains_read_only(
    tmp_path: Path, accounts: AccountStore, payments: PaymentStore
) -> None:
    client = _client(tmp_path, accounts, payments)
    _register_and_verify(client)
    submission_id, primary = _create_video(client)
    shared = client.post(f"/api/me/submissions/{submission_id}/share")
    assert shared.status_code == 200, shared.text
    share = shared.json()["review_path"].rsplit("/", 1)[-1]
    guest = TestClient(client.app)

    assert guest.get(f"/api/submissions/{share}").status_code == 200
    _assert_writes_denied(guest, share)
    assert (
        guest.post(
            f"/api/submissions/{primary}/feedback",
            json={"body": "still primary"},
        ).status_code
        == 200
    )


def test_migrated_legacy_share_stays_readable_and_read_only(
    tmp_path: Path, accounts: AccountStore, payments: PaymentStore
) -> None:
    client = _client(tmp_path, accounts, payments)
    _register_and_verify(client)
    submission_id, primary = _create_video(client)
    store = client.app.state.store
    legacy = _plant_legacy_orphan(store, submission_id)
    assert migrate(store.root, apply=True).migrated == 1
    guest = TestClient(client.app)

    assert guest.get(f"/api/submissions/{legacy}").status_code == 200
    _assert_writes_denied(guest, legacy)
    assert guest.post(f"/api/submissions/{primary}/checkout").status_code == 200


def test_unmigrated_orphan_cannot_mutate_review_code_contact(
    tmp_path: Path, accounts: AccountStore, payments: PaymentStore
) -> None:
    client = _client(tmp_path, accounts, payments, review_codes=True)
    assert "/api/submissions/{token}/verify-contact" in client.app.openapi()["paths"]
    created = client.post(
        "/api/review-code-submissions",
        json={
            "turnstile_token": "ok",
            "review_code": "abcd 1234 efgh 5678",
            "email": "player@example.com",
        },
    )
    assert created.status_code == 200, created.text
    primary = created.json()["token"]
    submission_id = created.json()["submission_id"]
    orphan = _plant_legacy_orphan(client.app.state.store, submission_id)
    guest = TestClient(client.app)

    assert guest.get(f"/api/submissions/{orphan}").status_code == 200
    assert guest.post(f"/api/submissions/{orphan}/verify-contact").status_code == 404
    assert (
        guest.post(
            f"/api/submissions/{orphan}/contact-email",
            json={"email": "new@example.com"},
        ).status_code
        == 404
    )
    assert guest.post(f"/api/submissions/{primary}/verify-contact").status_code == 200
