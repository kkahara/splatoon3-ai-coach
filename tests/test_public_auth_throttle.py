"""Account login, forgot, and register refreshes are throttled before expensive work."""

from __future__ import annotations

import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from fastapi.testclient import TestClient
from public_site.accounts import AccountStore
from public_site.app import create_app
from public_site.errors import AUTH_RATE_LIMIT, BAD_LOGIN
from public_site.limits import RateLimiter
from public_site.media_probe import ProbeFacts
from public_site.settings import PublicSettings
from public_site.store import PublicStore
from public_site.tokens import hash_token

from splatoon3_ai_coach.config.paths import default_config_path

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
def accounts() -> AccountStore:
    store = AccountStore(_database_url())
    store.ensure_schema()
    store.clear()
    yield store
    store.clear()


def _client(tmp_path: Path, accounts: AccountStore, **overrides) -> TestClient:
    root = tmp_path / "public"
    root.mkdir(parents=True, exist_ok=True)
    values = {
        "root": root,
        "config_path": default_config_path(),
        "static_dir": tmp_path / "no-dist",
        "dev_mode": True,
        "worker_id": "worker-auth",
        "public_base_url": "http://coach.example",
        "max_video_bytes": 1000,
        "accounts_per_ip": 50,
        "auth_login_per_ip": 100,
        "auth_login_per_email": 3,
        "auth_forgot_per_ip": 100,
        "auth_forgot_per_email": 2,
        "auth_register_per_ip": 100,
        "auth_register_per_email": 2,
        "auth_reset_per_ip": 100,
        "auth_window_seconds": 3600,
    }
    values.update(overrides)
    settings = PublicSettings(**values)
    app = create_app(
        settings,
        accounts=accounts,
        verifier=lambda token: token == "ok",
        probe=lambda _path: ProbeFacts(12.0, 1920, 1080, "mp4"),
        run_command=lambda _argv: 0,
        start_worker=False,
    )
    return TestClient(app)


def _register(client: TestClient, email: str) -> None:
    response = client.post(
        "/api/auth/register",
        json={"name": "Rin", "email": email, "password": _PASSWORD},
    )
    assert response.status_code == 200, response.text


def _latest_account_token(root: Path, kind: str) -> str:
    paths = sorted(
        (root / "outbox").glob(f"account.{kind}.*.txt"),
        key=lambda path: path.stat().st_mtime,
    )
    assert paths, kind
    url = next(
        line.strip()
        for line in paths[-1].read_text().splitlines()
        if line.startswith("http")
    )
    return url.rstrip("/").split("/")[-1]


def _verify(client: TestClient, _email: str) -> None:
    token = _latest_account_token(client.app.state.settings.root, "verify")
    response = client.post("/api/auth/verify", json={"token": token})
    assert response.status_code == 200, response.text


def test_login_is_throttled_per_email(tmp_path: Path, accounts: AccountStore) -> None:
    client = _client(tmp_path, accounts, auth_login_per_email=2)
    _register(client, "player@example.com")
    _verify(client, "player@example.com")
    for _ in range(2):
        denied = client.post(
            "/api/auth/login",
            json={"email": "player@example.com", "password": "wrong-password"},
        )
        assert denied.status_code == 401
        assert denied.json()["detail"] == BAD_LOGIN
    limited = client.post(
        "/api/auth/login",
        json={"email": "player@example.com", "password": "wrong-password"},
    )
    assert limited.status_code == 429
    assert limited.json()["detail"] == AUTH_RATE_LIMIT
    # A different email is not blocked by the first email's bucket.
    other = client.post(
        "/api/auth/login",
        json={"email": "other@example.com", "password": "wrong-password"},
    )
    assert other.status_code == 401


def test_forgot_cooldown_keeps_prior_reset_link(
    tmp_path: Path, accounts: AccountStore
) -> None:
    client = _client(tmp_path, accounts, auth_forgot_per_email=2)
    _register(client, "player@example.com")
    _verify(client, "player@example.com")
    root = client.app.state.settings.root
    first = client.post("/api/auth/forgot", json={"email": "player@example.com"})
    assert first.status_code == 200 and first.json() == {"sent": True}
    first_token = _latest_account_token(root, "reset")
    second = client.post("/api/auth/forgot", json={"email": "player@example.com"})
    assert second.status_code == 200 and second.json() == {"sent": True}
    second_token = _latest_account_token(root, "reset")
    assert first_token != second_token
    limited = client.post("/api/auth/forgot", json={"email": "player@example.com"})
    assert limited.status_code == 429
    assert limited.json()["detail"] == AUTH_RATE_LIMIT
    assert len(list((root / "outbox").glob("account.reset.*.txt"))) == 2
    # The last issued token still works because the throttled call did not replace it.
    reset = client.post(
        "/api/auth/reset",
        json={"token": second_token, "password": "fresh-secret1"},
    )
    assert reset.status_code == 200, reset.text


def test_forgot_unknown_email_is_throttled_without_disclosure(
    tmp_path: Path, accounts: AccountStore
) -> None:
    client = _client(tmp_path, accounts, auth_forgot_per_email=2)
    for _ in range(2):
        response = client.post("/api/auth/forgot", json={"email": "missing@example.com"})
        assert response.status_code == 200
        assert response.json() == {"sent": True}
    limited = client.post("/api/auth/forgot", json={"email": "missing@example.com"})
    assert limited.status_code == 429
    assert limited.json()["detail"] == AUTH_RATE_LIMIT
    assert (
        list((client.app.state.settings.root / "outbox").glob("account.reset.*.txt"))
        == []
    )


def test_unverified_reregister_is_throttled(
    tmp_path: Path, accounts: AccountStore
) -> None:
    client = _client(tmp_path, accounts, auth_register_per_email=2)
    assert (
        client.post(
            "/api/auth/register",
            json={
                "name": "Rin",
                "email": "fresh@example.com",
                "password": _PASSWORD,
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/auth/register",
            json={
                "name": "Rin",
                "email": "fresh@example.com",
                "password": _PASSWORD,
            },
        ).status_code
        == 200
    )
    limited = client.post(
        "/api/auth/register",
        json={
            "name": "Rin",
            "email": "fresh@example.com",
            "password": _PASSWORD,
        },
    )
    assert limited.status_code == 429
    assert limited.json()["detail"] == AUTH_RATE_LIMIT
    # Lifetime signup quota is unchanged: a new email from the same IP still works.
    again = client.post(
        "/api/auth/register",
        json={
            "name": "Rin",
            "email": "another@example.com",
            "password": _PASSWORD,
        },
    )
    assert again.status_code == 200


def test_rate_limiter_allow_all_is_atomic_under_concurrency(tmp_path: Path) -> None:
    store = PublicStore(tmp_path / "public")
    limiter = RateLimiter(store, limit=20, window_seconds=3600)
    now = datetime.now(UTC)
    key = "auth-login-email:" + hash_token("race@example.com")
    barrier = threading.Barrier(20)
    outcomes: list[str | None] = []

    def attempt() -> str | None:
        barrier.wait(timeout=5)
        return limiter.allow_all([(key, 5)], now)

    with ThreadPoolExecutor(max_workers=20) as pool:
        futures = [pool.submit(attempt) for _ in range(20)]
        for future in as_completed(futures):
            outcomes.append(future.result())
    assert outcomes.count(None) == 5
    assert outcomes.count(key) == 15
    payload = store.read_rate()
    assert len(payload[key]) == 5


def test_concurrent_logins_do_not_exceed_email_budget(
    tmp_path: Path, accounts: AccountStore
) -> None:
    client = _client(tmp_path, accounts, auth_login_per_email=5, auth_login_per_ip=100)
    _register(client, "race@example.com")
    _verify(client, "race@example.com")
    barrier = threading.Barrier(20)

    def attempt() -> int:
        barrier.wait(timeout=5)
        response = client.post(
            "/api/auth/login",
            json={"email": "race@example.com", "password": "wrong-password"},
        )
        return response.status_code

    with ThreadPoolExecutor(max_workers=20) as pool:
        codes = [
            future.result()
            for future in as_completed([pool.submit(attempt) for _ in range(20)])
        ]
    assert codes.count(401) == 5
    assert codes.count(429) == 15
