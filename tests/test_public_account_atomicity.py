"""Verification, password changes, and token use commit as one database change."""

from __future__ import annotations

import os
import threading
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from psycopg.rows import dict_row
from public_site import accounts as accounts_module
from public_site.accounts import AccountStore
from public_site.errors import BAD_LINK, EMAIL_TAKEN, RequestRejected

_PASSWORD = "correct-horse"
_REPLACEMENT = "fresh-secret"
_OTHER = "other-secret"


def _database_url() -> str:
    url = os.environ.get("PUBLIC_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("PUBLIC_DATABASE_URL is not set")
    parts = urlsplit(url)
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


@pytest.fixture
def accounts() -> AccountStore:
    store = AccountStore(_database_url())
    store.ensure_schema()
    store.clear()
    yield store
    store.clear()


def _register(accounts: AccountStore, email: str = "rin@example.com") -> str:
    return accounts.register(
        name="Rin",
        email=email,
        password=_PASSWORD,
        now=datetime.now(UTC),
    )


def _count(url: str, query: str) -> int:
    with psycopg.connect(url) as conn:
        row = conn.execute(query).fetchone()
    assert row is not None
    return int(row[0])


def test_one_verify_link_opens_one_session(accounts: AccountStore) -> None:
    token = _register(accounts)
    now = datetime.now(UTC)
    barrier = threading.Barrier(2)
    results: list[str] = []

    def once() -> None:
        barrier.wait()
        try:
            accounts.verify(token, now)
            results.append("ok")
        except RequestRejected as exc:
            results.append(exc.detail)

    threads = [threading.Thread(target=once) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results.count("ok") == 1
    assert results.count(BAD_LINK) == 1
    assert _count(accounts.database_url, "SELECT count(*) FROM sessions") == 1
    with pytest.raises(RequestRejected) as raised:
        accounts.verify(token, now)
    assert raised.value.detail == BAD_LINK
    assert _count(accounts.database_url, "SELECT count(*) FROM sessions") == 1


def test_verified_account_keeps_its_password_if_reregister_read_is_stale(
    accounts: AccountStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    token = accounts.register(
        name="Rin", email="rin@example.com", password=_PASSWORD, now=now
    )
    accounts.verify(token, now)
    real = accounts_module._user_by_email
    seen = {"reads": 0}

    def stale(conn, email: str):
        row = real(conn, email)
        seen["reads"] += 1
        if seen["reads"] == 1 and row is not None:
            copied = dict(row)
            copied["verified_at"] = None
            return copied
        return row

    monkeypatch.setattr(accounts_module, "_user_by_email", stale)
    with pytest.raises(RequestRejected) as raised:
        accounts.register(
            name="Rin",
            email="rin@example.com",
            password=_REPLACEMENT,
            now=now,
        )
    assert raised.value.detail == EMAIL_TAKEN
    logged, _session = accounts.login(
        email="rin@example.com", password=_PASSWORD, now=now
    )
    assert logged.email == "rin@example.com"


def test_one_reset_link_changes_the_password_once(accounts: AccountStore) -> None:
    now = datetime.now(UTC)
    token = _register(accounts)
    accounts.verify(token, now)
    reset = accounts.request_reset("rin@example.com", now)
    assert reset is not None
    barrier = threading.Barrier(2)
    results: list[str] = []

    def once(password: str) -> None:
        barrier.wait()
        try:
            accounts.reset_password(reset, password, now)
            results.append(password)
        except RequestRejected as exc:
            results.append(exc.detail)

    threads = [
        threading.Thread(target=once, args=(_REPLACEMENT,)),
        threading.Thread(target=once, args=(_OTHER,)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results.count(BAD_LINK) == 1
    winner = next(item for item in results if item != BAD_LINK)
    assert _count(accounts.database_url, "SELECT count(*) FROM sessions") == 1
    accounts.login(email="rin@example.com", password=winner, now=now)
    with pytest.raises(RequestRejected):
        accounts.login(
            email="rin@example.com",
            password=_REPLACEMENT if winner == _OTHER else _OTHER,
            now=now,
        )


def test_expired_reset_link_stays_unused_and_a_new_link_works(
    accounts: AccountStore,
) -> None:
    now = datetime.now(UTC)
    token = _register(accounts)
    accounts.verify(token, now)
    reset = accounts.request_reset("rin@example.com", now)
    assert reset is not None
    later = now + timedelta(hours=2)
    with pytest.raises(RequestRejected) as raised:
        accounts.reset_password(reset, _REPLACEMENT, later)
    assert raised.value.detail == BAD_LINK
    with psycopg.connect(accounts.database_url, row_factory=dict_row) as conn:
        row = conn.execute(
            "SELECT used_at FROM email_tokens WHERE purpose = 'reset'"
        ).fetchone()
    assert row is not None and row["used_at"] is None
    again = accounts.request_reset("rin@example.com", later)
    assert again is not None
    accounts.reset_password(again, _REPLACEMENT, later)
    accounts.login(email="rin@example.com", password=_REPLACEMENT, now=later)


def test_concurrent_registration_creates_one_account(accounts: AccountStore) -> None:
    barrier = threading.Barrier(2)
    results: list[str] = []
    now = datetime.now(UTC)

    def once() -> None:
        barrier.wait()
        try:
            accounts.register(
                name="Rin",
                email="rin@example.com",
                password=_PASSWORD,
                now=now,
            )
            results.append("ok")
        except RequestRejected as exc:
            results.append(exc.detail)
        except Exception as exc:
            results.append(type(exc).__name__)

    threads = [threading.Thread(target=once) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results.count("ok") == 1
    assert results.count(EMAIL_TAKEN) == 1
    assert _count(accounts.database_url, "SELECT count(*) FROM users") == 1
