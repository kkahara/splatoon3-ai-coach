"""S8 F5 guest read-only share mint and F6 share/legacy expiry."""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from fastapi.testclient import TestClient
from public_site.accounts import AccountStore
from public_site.app import create_app
from public_site.errors import SHARE_EXPIRED
from public_site.media_probe import ProbeFacts
from public_site.payments import PaymentStore
from public_site.settings import PublicSettings
from public_site.store import add_days, parse_utc, utc_now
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


def _client(tmp_path: Path, accounts: AccountStore, payments: PaymentStore) -> TestClient:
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
    )
    checkout = FakeCheckout()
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
    return TestClient(app)


def _register_and_verify(client: TestClient) -> None:
    assert (
        client.post(
            "/api/auth/register",
            json={"name": "Rin", "email": "rin@example.com", "password": _PASSWORD},
        ).status_code
        == 200
    )
    paths = sorted(
        (client.app.state.settings.root / "outbox").glob("account.verify.*.txt"),
        key=lambda path: path.stat().st_mtime,
    )
    urls = [
        line.strip()
        for line in paths[-1].read_text().splitlines()
        if line.startswith("http")
    ]
    token = urls[0].rstrip("/").split("/")[-1]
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


def _expire(client: TestClient, submission_id: str) -> None:
    store = client.app.state.store
    submission = store.get(submission_id)
    assert submission is not None
    past = add_days(utc_now(), -1)

    def mutate(item) -> None:
        item.status = "expired"
        item.error = "This review has expired."
        item.expires_at = past
        item.updated_at = utc_now()

    store.update(submission_id, mutate)


def test_guest_share_mints_read_only_never_primary(
    tmp_path: Path, accounts: AccountStore, payments: PaymentStore
) -> None:
    client = _client(tmp_path, accounts, payments)
    _register_and_verify(client)
    submission_id, primary = _create_video(client)

    minted = client.post(f"/api/submissions/{primary}/share")
    assert minted.status_code == 200, minted.text
    path = minted.json()["review_path"]
    share = path.rsplit("/", 1)[-1]
    assert share != primary
    assert primary not in path
    stored = client.app.state.store.get(submission_id)
    assert hash_token(share) != stored.access_token_hash
    share_path = client.app.state.settings.root / "by_share_token" / hash_token(share)
    assert share_path.is_file()
    assert not (client.app.state.settings.root / "by_token" / hash_token(share)).exists()

    guest = TestClient(client.app)
    assert guest.get(f"/api/submissions/{share}").status_code == 200
    denied = guest.post(f"/api/submissions/{share}/feedback", json={"body": "x"})
    assert denied.status_code == 404
    assert guest.post(f"/api/submissions/{share}/checkout").status_code == 404
    # Share token cannot mint further shares (not primary).
    assert guest.post(f"/api/submissions/{share}/share").status_code == 404
    allowed = guest.post(
        f"/api/submissions/{primary}/feedback", json={"body": "ok"}
    )
    assert allowed.status_code == 200


def test_owner_share_still_read_only(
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
    assert guest.post(f"/api/submissions/{share}/checkout").status_code == 404
    assert guest.post(f"/api/submissions/{primary}/checkout").status_code == 200


def test_expired_share_and_legacy_stop_resolving_with_message(
    tmp_path: Path, accounts: AccountStore, payments: PaymentStore
) -> None:
    client = _client(tmp_path, accounts, payments)
    _register_and_verify(client)
    submission_id, primary = _create_video(client)
    store = client.app.state.store

    share_resp = client.post(f"/api/submissions/{primary}/share")
    share = share_resp.json()["review_path"].rsplit("/", 1)[-1]
    legacy = new_token()
    store.remember_token(submission_id, hash_token(legacy))

    _expire(client, submission_id)
    guest = TestClient(client.app)

    denied_share = guest.get(f"/api/submissions/{share}")
    assert denied_share.status_code == 410, denied_share.text
    assert denied_share.json()["detail"] == SHARE_EXPIRED
    assert denied_share.json()["reason"] == "share_expired"

    denied_legacy = guest.get(f"/api/submissions/{legacy}")
    assert denied_legacy.status_code == 410, denied_legacy.text
    assert denied_legacy.json()["detail"] == SHARE_EXPIRED

    # Primary write token still projects the expired submission.
    primary_view = guest.get(f"/api/submissions/{primary}")
    assert primary_view.status_code == 200, primary_view.text
    assert primary_view.json()["status"] == "expired"
    assert parse_utc(primary_view.json()["expires_at"]) < parse_utc(utc_now())

    # Cannot mint new shares after expiry (guest primary or owner session).
    assert guest.post(f"/api/submissions/{primary}/share").status_code == 410
    assert client.post(f"/api/me/submissions/{submission_id}/share").status_code == 410


def test_invalid_share_token_rejected(
    tmp_path: Path, accounts: AccountStore, payments: PaymentStore
) -> None:
    client = _client(tmp_path, accounts, payments)
    assert client.get("/api/submissions/missing").status_code == 404
    assert client.post("/api/submissions/missing/share").status_code == 404
