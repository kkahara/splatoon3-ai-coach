"""S8-C2 legacy share-token inventory and migration regressions."""

from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from fastapi.testclient import TestClient
from public_site.accounts import AccountStore
from public_site.app import create_app
from public_site.legacy_share_migration import inventory, migrate, opaque_ref
from public_site.media_probe import ProbeFacts
from public_site.payments import PaymentStore
from public_site.settings import PublicSettings
from public_site.models import Submission
from public_site.store import PublicStore, add_days, utc_now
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


def _register(client: TestClient, email: str = "rin@example.com") -> None:
    response = client.post(
        "/api/auth/register",
        json={"name": "Rin", "email": email, "password": _PASSWORD},
    )
    assert response.status_code == 200, response.text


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


def _verify(client: TestClient) -> None:
    url = _mail_link(client.app.state.settings.root, "verify")
    token = url.rstrip("/").split("/")[-1]
    response = client.post("/api/auth/verify", json={"token": token})
    assert response.status_code == 200, response.text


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
    token = created.json()["token"]
    submission_id = client.app.state.store.list_submissions()[0].id
    return submission_id, token


def _plant_legacy_share(store: PublicStore, submission_id: str) -> str:
    """Simulate a pre-S8 share mint into by_token (write-capable orphan)."""
    raw = new_token()
    store.remember_token(submission_id, hash_token(raw))
    return raw


def test_inventory_classifies_primary_legacy_missing_ambiguous_and_duplicates(
    tmp_path: Path,
) -> None:
    root = tmp_path / "public"
    store = PublicStore(root)
    stamp = utc_now()
    primary = new_token()
    submission = Submission(
        id="a" * 32,
        access_token_hash=hash_token(primary),
        created_at=stamp,
        updated_at=stamp,
        expires_at=add_days(stamp, 7),
    )
    store.save_submission(submission)
    store.remember_token(submission.id, submission.access_token_hash)
    legacy = _plant_legacy_share(store, submission.id)

    missing_hash = hash_token(new_token())
    (root / "by_token" / missing_hash).write_text("b" * 32 + "\n", encoding="utf-8")

    bad_body = hash_token(new_token())
    (root / "by_token" / bad_body).write_text("not-an-id\n", encoding="utf-8")

    conflict_raw = new_token()
    conflict_hash = hash_token(conflict_raw)
    store.remember_token(submission.id, conflict_hash)
    store.remember_share_token("c" * 32, conflict_hash)

    (root / "by_token" / "not-a-hash").write_text(submission.id + "\n", encoding="utf-8")

    report = inventory(root)
    assert report.primary == 1
    assert report.legacy_share == 1
    assert report.missing_submission == 1
    assert report.ambiguous == 1
    assert report.duplicate_conflict == 1
    assert report.invalid == 1
    payload = json.dumps(report.to_public_dict())
    assert hash_token(legacy) not in payload
    assert hash_token(primary) not in payload
    assert conflict_hash not in payload
    assert opaque_ref(hash_token(legacy)) in payload


def test_migrate_moves_legacy_only_and_is_idempotent(tmp_path: Path) -> None:
    root = tmp_path / "public"
    store = PublicStore(root)
    stamp = utc_now()
    primary = new_token()
    submission = Submission(
        id="d" * 32,
        access_token_hash=hash_token(primary),
        created_at=stamp,
        updated_at=stamp,
        expires_at=add_days(stamp, 7),
    )
    store.save_submission(submission)
    store.remember_token(submission.id, submission.access_token_hash)
    legacy = _plant_legacy_share(store, submission.id)
    legacy_hash = hash_token(legacy)

    dry = migrate(root, apply=False)
    assert dry.legacy_share == 1
    assert dry.migrated == 0
    assert (root / "by_token" / legacy_hash).is_file()

    first = migrate(root, apply=True)
    assert first.migrated == 1
    assert first.primary == 1
    assert not (root / "by_token" / legacy_hash).is_file()
    assert (root / "by_share_token" / legacy_hash).is_file()
    assert (root / "by_token" / submission.access_token_hash).is_file()
    assert (
        (root / "by_share_token" / legacy_hash).read_text(encoding="utf-8").strip()
        == submission.id
    )

    second = migrate(root, apply=True)
    assert second.legacy_share == 0
    assert second.migrated == 0
    assert second.repaired == 0
    assert (root / "by_share_token" / legacy_hash).is_file()
    assert (root / "by_token" / submission.access_token_hash).is_file()


def test_interrupted_migrate_repairs_leftover_by_token(tmp_path: Path) -> None:
    root = tmp_path / "public"
    store = PublicStore(root)
    stamp = utc_now()
    primary = new_token()
    submission = Submission(
        id="e" * 32,
        access_token_hash=hash_token(primary),
        created_at=stamp,
        updated_at=stamp,
        expires_at=add_days(stamp, 7),
    )
    store.save_submission(submission)
    store.remember_token(submission.id, submission.access_token_hash)
    legacy = _plant_legacy_share(store, submission.id)
    legacy_hash = hash_token(legacy)
    # Simulate crash after share write, before by_token unlink.
    store.remember_share_token(submission.id, legacy_hash)
    assert (root / "by_token" / legacy_hash).is_file()

    report = migrate(root, apply=True)
    assert report.already_migrated == 1
    assert report.repaired == 1
    assert not (root / "by_token" / legacy_hash).is_file()
    assert (root / "by_share_token" / legacy_hash).is_file()


def test_ambiguous_and_missing_are_not_migrated(tmp_path: Path) -> None:
    root = tmp_path / "public"
    store = PublicStore(root)
    stamp = utc_now()
    primary = new_token()
    submission = Submission(
        id="f" * 32,
        access_token_hash=hash_token(primary),
        created_at=stamp,
        updated_at=stamp,
        expires_at=add_days(stamp, 7),
    )
    store.save_submission(submission)
    store.remember_token(submission.id, submission.access_token_hash)

    missing_hash = hash_token(new_token())
    (root / "by_token" / missing_hash).write_text("1" * 32 + "\n", encoding="utf-8")
    ambiguous_hash = hash_token(new_token())
    (root / "by_token" / ambiguous_hash).write_text("nope\n", encoding="utf-8")

    report = migrate(root, apply=True)
    assert report.migrated == 0
    assert report.missing_submission == 1
    assert report.ambiguous == 1
    assert (root / "by_token" / missing_hash).is_file()
    assert (root / "by_token" / ambiguous_hash).is_file()
    assert not (root / "by_share_token" / missing_hash).exists()
    assert not (root / "by_share_token" / ambiguous_hash).exists()


def test_migrated_legacy_share_is_read_only_primary_keeps_writes(
    tmp_path: Path, accounts: AccountStore, payments: PaymentStore
) -> None:
    client = _client(tmp_path, accounts, payments)
    _register(client)
    _verify(client)
    submission_id, primary = _create_video(client)
    store = client.app.state.store
    legacy = _plant_legacy_share(store, submission_id)
    legacy_hash = hash_token(legacy)

    # S8-C4: unmigrated orphans are already write-blocked in application code.
    guest = TestClient(client.app)
    before = guest.post(
        f"/api/submissions/{legacy}/feedback",
        json={"body": "before migrate"},
    )
    assert before.status_code == 404, before.text
    assert guest.get(f"/api/submissions/{legacy}").status_code == 200

    report = migrate(store.root, apply=True)
    assert report.migrated == 1
    assert not (store.root / "by_token" / legacy_hash).is_file()

    opened = guest.get(f"/api/submissions/{legacy}")
    assert opened.status_code == 200, opened.text
    assert opened.json()["status"] == "received"

    assert (
        guest.post(
            f"/api/submissions/{legacy}/feedback",
            json={"body": "after migrate"},
        ).status_code
        == 404
    )
    assert guest.post(f"/api/submissions/{legacy}/uploaded").status_code == 404
    assert guest.post(f"/api/submissions/{legacy}/checkout").status_code == 404
    assert guest.post(f"/api/submissions/{legacy}/reconcile-payment").status_code == 404

    # Primary write token retains intended permissions.
    assert (
        guest.post(
            f"/api/submissions/{primary}/feedback",
            json={"body": "owner feedback"},
        ).status_code
        == 200
    )
    assert guest.post(f"/api/submissions/{primary}/checkout").status_code == 200


def test_migrated_legacy_cannot_mutate_review_code_contact(
    tmp_path: Path, accounts: AccountStore, payments: PaymentStore
) -> None:
    client = _client(tmp_path, accounts, payments, review_codes=True)
    paths = client.app.openapi()["paths"]
    assert "/api/submissions/{token}/verify-contact" in paths
    assert "/api/submissions/{token}/contact-email" in paths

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
    store = client.app.state.store
    legacy = _plant_legacy_share(store, submission_id)

    report = migrate(store.root, apply=True)
    assert report.migrated == 1

    guest = TestClient(client.app)
    assert guest.get(f"/api/submissions/{legacy}").status_code == 200
    assert guest.post(f"/api/submissions/{legacy}/verify-contact").status_code == 404
    assert (
        guest.post(
            f"/api/submissions/{legacy}/contact-email",
            json={"email": "new@example.com"},
        ).status_code
        == 404
    )
    assert guest.post(f"/api/submissions/{primary}/verify-contact").status_code == 200
