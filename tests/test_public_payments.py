"""Per-analysis price, Checkout gate, and funnel counts."""

from __future__ import annotations

import json
import os
import threading
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from public_site.accounts import AccountStore
from public_site.app import SESSION_COOKIE, create_app
from public_site.errors import (
    PAYMENT_UNAVAILABLE,
    PROBE_DURATION,
    RATE_LIMIT,
    RequestRejected,
)
from public_site.media_probe import ProbeFacts, ProbeRejected
from public_site.payments import PaymentStore, PriceQuote
from public_site.recording_store import RecordingStore
from public_site.settings import PublicSettings
from public_site.stripe_checkout import (
    CheckoutEvent,
    CheckoutSession,
    CheckoutSignatureError,
)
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
def payments() -> PaymentStore:
    store = PaymentStore(_database_url())
    store.ensure_schema()
    store.clear()
    yield store
    store.clear()


class FakeCheckout:
    """In-memory Checkout. One idempotency key always returns the same session."""

    def __init__(self) -> None:
        self.sessions: dict[str, CheckoutSession] = {}
        self.by_key: dict[str, CheckoutSession] = {}
        self.created: list[CheckoutSession] = []
        self.expires_at: datetime | None = None
        self.success_url = ""

    def create_session(
        self,
        *,
        submission_id: str,
        price_cents: int,
        currency: str,
        expires_at: datetime,
        success_url: str,
        cancel_url: str,
        idempotency_key: str,
    ) -> CheckoutSession:
        existing = self.by_key.get(idempotency_key)
        if existing is not None:
            return existing
        session = CheckoutSession(
            id=f"cs_{len(self.created) + 1}",
            url=f"https://pay.example/{idempotency_key}",
            status="open",
            payment_status="unpaid",
            amount_subtotal=price_cents,
            amount_total=price_cents,
            currency=currency,
            payment_intent_id=None,
            client_reference_id=submission_id,
        )
        self.sessions[session.id] = session
        self.by_key[idempotency_key] = session
        self.created.append(session)
        self.expires_at = expires_at
        self.success_url = success_url
        self.cancel_url = cancel_url
        return session

    def retrieve_session(self, session_id: str) -> CheckoutSession:
        return self.sessions[session_id]

    def construct_event(
        self, payload: bytes, signature: str, secret: str
    ) -> CheckoutEvent:
        if signature != "signed" or secret != "whsec":
            raise CheckoutSignatureError("invalid signature")
        body = json.loads(payload)
        session = CheckoutSession(**body["session"])
        return CheckoutEvent(type=body["type"], session=session)

    def expire(self, session_id: str) -> None:
        self.sessions[session_id] = replace(self.sessions[session_id], status="expired")

    def expire_session(self, session_id: str) -> CheckoutSession:
        """Like Stripe: only an open session can be expired."""
        self.expire_calls = getattr(self, "expire_calls", 0) + 1
        if self.sessions[session_id].status != "open":
            raise RuntimeError("session is not open")
        self.expire(session_id)
        return self.sessions[session_id]

    def pay(self, session_id: str, intent: str = "pi_test") -> None:
        """The customer completes payment at Stripe."""
        self.sessions[session_id] = replace(
            self.sessions[session_id],
            status="complete",
            payment_status="paid",
            payment_intent_id=intent,
        )


def _probe_ok(_path: Path) -> ProbeFacts:
    return ProbeFacts(12.0, 1920, 1080, "mp4")


def _client(
    tmp_path: Path,
    payments: PaymentStore,
    checkout: FakeCheckout,
    *,
    accounts: AccountStore | None = None,
    probe=_probe_ok,
    run_command=None,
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
        stripe_webhook_secret="whsec",
        payment_hold_seconds=24 * 60 * 60,
    )
    app = create_app(
        settings,
        accounts=accounts,
        payments=payments,
        checkout=checkout,
        verifier=lambda token: token == "ok",
        probe=probe,
        run_command=run_command or (lambda _argv: 0),
        start_worker=False,
    )
    return TestClient(app)


def _create(client: TestClient) -> dict:
    response = client.post(
        "/api/submissions",
        json={
            "turnstile_token": "ok",
            "filename": "match.mp4",
            "size_bytes": 8,
            "content_type": "video/mp4",
            "language": "en",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def _put(client: TestClient, created: dict) -> str:
    upload = created["upload"]
    response = client.put(upload["url"], content=b"12345678", headers=upload["headers"])
    assert response.status_code == 200, response.text
    return created["token"]


def _gate(client: TestClient, token: str):
    submission = client.app.state.store.get_by_hash(hash_token(token))
    assert submission is not None
    return client.app.state.payments.get(submission.id), submission


def _event(
    session: CheckoutSession,
    *,
    payment_status: str = "paid",
    amount_subtotal: int | None = None,
    amount_total: int | None = None,
    client_reference_id: str | None = None,
    session_id: str | None = None,
) -> bytes:
    payload = {
        "type": "checkout.session.completed",
        "session": {
            "id": session_id or session.id,
            "url": session.url,
            "status": "complete",
            "payment_status": payment_status,
            "amount_subtotal": (
                session.amount_subtotal if amount_subtotal is None else amount_subtotal
            ),
            "amount_total": (
                session.amount_total if amount_total is None else amount_total
            ),
            "currency": "usd",
            "payment_intent_id": "pi_test",
            "client_reference_id": client_reference_id or session.client_reference_id,
        },
    }
    return json.dumps(payload).encode()


def _webhook(client: TestClient, payload: bytes, signature: str = "signed"):
    return client.post(
        "/api/stripe/webhook",
        content=payload,
        headers={"stripe-signature": signature},
    )


def _admin_session(accounts: AccountStore) -> str:
    now = datetime.now(UTC)
    verify = accounts.register(
        name="Ada", email="ada@example.com", password=_PASSWORD, now=now
    )
    _account, session = accounts.verify(verify, now)
    accounts.set_role("ada@example.com", "admin")
    return session


def test_admin_can_change_the_account_upload_limit(
    tmp_path: Path, payments: PaymentStore
) -> None:
    accounts = AccountStore(payments.database_url)
    accounts.ensure_schema()
    accounts.clear()
    client = _client(tmp_path, payments, FakeCheckout(), accounts=accounts)
    client.cookies.set(SESSION_COOKIE, _admin_session(accounts))
    current = client.get("/api/admin/price")
    assert current.status_code == 200
    assert current.json()["account_uploads_per_hour"] == 5
    saved = client.put("/api/admin/upload-limit", json={"account_uploads_per_hour": 8})
    assert saved.status_code == 200
    assert saved.json()["account_uploads_per_hour"] == 8
    assert saved.json()["account_uploads_per_hour_source"] == "saved"
    assert payments.account_upload_limit() == 8
    priced = client.put("/api/admin/price", json={"price_cents": 200})
    assert priced.status_code == 200
    assert priced.json()["pricing_version"] == 1
    assert priced.json()["account_uploads_per_hour"] == 8
    rejected = client.put("/api/admin/upload-limit", json={"account_uploads_per_hour": 0})
    assert rejected.status_code == 422
    for value in (8.5, 8.0, "8", "nope", 101, True):
        bad = client.put(
            "/api/admin/upload-limit",
            json={"account_uploads_per_hour": value},
        )
        assert bad.status_code == 422
    assert payments.account_upload_limit() == 8
    accounts.clear()


def _admin_client(tmp_path: Path, payments: PaymentStore) -> TestClient:
    accounts = AccountStore(payments.database_url)
    accounts.ensure_schema()
    accounts.clear()
    client = _client(tmp_path, payments, FakeCheckout(), accounts=accounts)
    client.cookies.set(SESSION_COOKIE, _admin_session(accounts))
    return client


def _limits(response) -> dict:
    assert response.status_code == 200, response.text
    body = response.json()
    return {
        name: (body[f"{name}_uploads_per_hour"], body[f"{name}_uploads_per_hour_source"])
        for name in ("account", "guest", "network")
    }


def test_guest_and_network_limits_start_from_the_environment(
    tmp_path: Path, payments: PaymentStore
) -> None:
    client = _admin_client(tmp_path, payments)
    assert _limits(client.get("/api/admin/price")) == {
        "account": (5, "saved"),
        "guest": (2, "environment"),
        "network": (6, "environment"),
    }


def test_partial_limit_updates_leave_the_other_limits_alone(
    tmp_path: Path, payments: PaymentStore
) -> None:
    client = _admin_client(tmp_path, payments)
    both = client.put(
        "/api/admin/upload-limit",
        json={"account_uploads_per_hour": 10, "network_uploads_per_hour": 7},
    )
    assert _limits(both) == {
        "account": (10, "saved"),
        "guest": (2, "environment"),
        "network": (7, "saved"),
    }
    guest = client.put("/api/admin/upload-limit", json={"guest_uploads_per_hour": 9})
    assert _limits(guest) == {
        "account": (10, "saved"),
        "guest": (9, "saved"),
        "network": (7, "saved"),
    }
    network = client.put("/api/admin/upload-limit", json={"network_uploads_per_hour": 20})
    assert _limits(network)["account"] == (10, "saved")
    assert _limits(network)["guest"] == (9, "saved")
    assert _limits(client.get("/api/admin/price"))["network"] == (20, "saved")


def test_explicit_null_restores_only_that_environment_default(
    tmp_path: Path, payments: PaymentStore
) -> None:
    client = _admin_client(tmp_path, payments)
    client.put(
        "/api/admin/upload-limit",
        json={
            "account_uploads_per_hour": 10,
            "guest_uploads_per_hour": 9,
            "network_uploads_per_hour": 8,
        },
    )
    reset = client.put("/api/admin/upload-limit", json={"guest_uploads_per_hour": None})
    assert _limits(reset) == {
        "account": (10, "saved"),
        "guest": (2, "environment"),
        "network": (8, "saved"),
    }
    assert payments.upload_limits().guest is None
    assert payments.upload_limits().network == 8
    reset = client.put("/api/admin/upload-limit", json={"network_uploads_per_hour": None})
    assert _limits(reset)["network"] == (6, "environment")
    assert _limits(reset)["account"] == (10, "saved")


def test_bad_limit_requests_save_nothing(tmp_path: Path, payments: PaymentStore) -> None:
    client = _admin_client(tmp_path, payments)
    client.put("/api/admin/upload-limit", json={"guest_uploads_per_hour": 9})
    before = payments.upload_limits()
    bodies = [
        {},
        {"unrelated": 3},
        {"account_uploads_per_hour": None},
        {"guest_uploads_per_hour": 0},
        {"network_uploads_per_hour": 101},
        {"guest_uploads_per_hour": 3.5},
        {"network_uploads_per_hour": "7"},
        {"guest_uploads_per_hour": True},
        {"guest_uploads_per_hour": 4, "network_uploads_per_hour": 0},
    ]
    for body in bodies:
        response = client.put("/api/admin/upload-limit", json=body)
        assert response.status_code == 422, body
    assert payments.upload_limits() == before


def test_store_refuses_bad_limits_before_writing(payments: PaymentStore) -> None:
    payments.set_upload_limits(guest=9)
    for kwargs in (
        {"account": None},
        {"guest": 0},
        {"network": 101},
        {"guest": True},
        {"network": 4, "guest": 200},
        {},
    ):
        with pytest.raises(ValueError):
            payments.set_upload_limits(**kwargs)
    assert payments.upload_limits().guest == 9
    assert payments.upload_limits().network is None


def test_limit_schema_is_idempotent_and_keeps_saved_limits(
    payments: PaymentStore,
) -> None:
    payments.set_upload_limits(account=11, guest=12, network=13)
    payments.ensure_schema()
    payments.ensure_schema()
    saved = payments.upload_limits()
    assert (saved.account, saved.guest, saved.network) == (11, 12, 13)


def _service_create(client: TestClient, ip: str, user_id: str | None) -> None:
    client.app.state.service.create(
        turnstile_token="ok",
        filename="match.mp4",
        size_bytes=8,
        content_type="video/mp4",
        email=None,
        notify=False,
        display_name=None,
        ip=ip,
        verifier=lambda token: token == "ok",
        user_id=user_id,
    )


def _limited(client: TestClient, ip: str, user_id: str | None) -> str:
    with pytest.raises(RequestRejected) as excinfo:
        _service_create(client, ip, user_id)
    assert excinfo.value.status_code == 429
    return excinfo.value.detail


@pytest.mark.parametrize("seventh", [None, "account-7"])
def test_saved_network_limit_applies_across_guests_and_accounts(
    tmp_path: Path, payments: PaymentStore, seventh: str | None
) -> None:
    payments.set_price(199)
    payments.set_upload_limits(account=10, guest=10, network=6)
    client = _client(tmp_path, payments, FakeCheckout())
    ip = "203.0.113.50"
    for user_id in (None, None, None, "account-a", "account-a", "account-b"):
        _service_create(client, ip, user_id)
    assert _limited(client, ip, seventh) == RATE_LIMIT
    _service_create(client, "198.51.100.50", seventh)


def test_saved_guest_limit_is_enforced_and_null_falls_back(
    tmp_path: Path, payments: PaymentStore
) -> None:
    payments.set_price(199)
    payments.set_upload_limits(guest=1, network=50)
    client = _client(tmp_path, payments, FakeCheckout())
    _service_create(client, "203.0.113.60", None)
    assert _limited(client, "203.0.113.60", None) == RATE_LIMIT
    payments.set_upload_limits(guest=None)
    _service_create(client, "203.0.113.61", None)
    _service_create(client, "203.0.113.61", None)
    assert _limited(client, "203.0.113.61", None) == RATE_LIMIT


def test_guest_is_refused_until_a_price_exists(
    tmp_path: Path, payments: PaymentStore
) -> None:
    client = _client(tmp_path, payments, FakeCheckout())
    refused = client.post(
        "/api/submissions",
        json={
            "turnstile_token": "ok",
            "filename": "match.mp4",
            "size_bytes": 8,
            "content_type": "video/mp4",
            "language": "en",
        },
    )
    assert refused.status_code == 503
    assert refused.json()["detail"] == PAYMENT_UNAVAILABLE
    assert client.app.state.store.list_submissions() == []
    config = client.get("/api/config").json()
    assert config["payment_required"] is True
    assert config["price_cents"] is None


def test_zero_price_queues_on_upload_without_checkout(
    tmp_path: Path, payments: PaymentStore
) -> None:
    payments.set_price(0)
    client = _client(tmp_path, payments, FakeCheckout())
    created = _create(client)
    assert created["payment_required"] is False
    token = _put(client, created)
    queued = client.post(f"/api/submissions/{token}/uploaded")
    assert queued.status_code == 200
    assert queued.json()["status"] == "queued"
    assert queued.json()["payment_state"] == "not_required"


def test_snapshot_survives_a_later_price_change(
    tmp_path: Path, payments: PaymentStore
) -> None:
    payments.set_price(99)
    with psycopg.connect(payments.database_url) as conn:
        conn.execute("UPDATE analysis_price SET pricing_version = 3, price_cents = 99")
    checkout = FakeCheckout()
    client = _client(tmp_path, payments, checkout)
    created = _create(client)
    assert created["price_cents"] == 99
    assert created["payment_required"] is True
    gate, submission = _gate(client, created["token"])
    assert gate.pricing_version == 3
    assert gate.price_cents == 99
    changed = payments.set_price(199)
    assert changed.pricing_version == 4
    assert changed.price_cents == 199

    token = _put(client, created)
    waiting = client.post(f"/api/submissions/{token}/uploaded")
    assert waiting.json()["status"] == "received"
    assert waiting.json()["payment_state"] == "unpaid"
    opened = client.post(f"/api/submissions/{token}/checkout")
    assert opened.status_code == 200, opened.text
    assert checkout.created[0].amount_total == 99
    assert checkout.expires_at == payments.get(submission.id).expires_at
    assert checkout.success_url == f"http://coach.example/review/{token}"

    session = checkout.created[0]
    for subtotal, total in ((199, 199), (99, 89), (89, 99)):
        event = _event(session, amount_subtotal=subtotal, amount_total=total)
        mismatch = _webhook(client, event)
        assert mismatch.status_code == 400
        assert mismatch.json()["detail"] == "amount"
        assert payments.get(submission.id).payment_state == "checkout_created"

    paid = _webhook(client, _event(checkout.created[0]))
    assert paid.status_code == 200
    assert paid.json()["result"] == "paid"
    assert client.app.state.store.get(submission.id).status == "queued"
    fresh = payments.get(submission.id)
    assert fresh.payment_state == "paid"
    assert fresh.price_cents == 99
    assert fresh.pricing_version == 3
    assert fresh.payment_intent_id == "pi_test"


def test_checkout_reuses_an_open_session_and_replaces_an_expired_one(
    tmp_path: Path, payments: PaymentStore
) -> None:
    payments.set_price(199)
    checkout = FakeCheckout()
    client = _client(tmp_path, payments, checkout)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    first = client.post(f"/api/submissions/{token}/checkout")
    second = client.post(f"/api/submissions/{token}/checkout")
    assert first.json()["url"] == second.json()["url"]
    assert len(checkout.created) == 1

    checkout.expire(checkout.created[0].id)
    replaced = client.post(f"/api/submissions/{token}/checkout")
    assert replaced.status_code == 200, replaced.text
    assert len(checkout.created) == 2
    assert replaced.json()["url"] != first.json()["url"]
    gate, submission = _gate(client, token)
    assert gate.checkout_attempt == 2
    assert gate.checkout_session_id == checkout.created[1].id

    stale = payments.apply_paid(
        submission_id=submission.id,
        session_id=checkout.created[0].id,
        amount_subtotal=199,
        amount_total=199,
        currency="usd",
        payment_intent_id="pi_old",
    )
    assert stale == "stale"
    current = payments.get(submission.id)
    assert current.payment_state == "checkout_created"
    assert current.checkout_session_id == checkout.created[1].id


def test_webhook_ignores_unpaid_status_and_a_foreign_session(
    tmp_path: Path, payments: PaymentStore
) -> None:
    payments.set_price(199)
    checkout = FakeCheckout()
    client = _client(tmp_path, payments, checkout)
    first = _create(client)
    second = _create(client)
    token = _put(client, first)
    client.post(f"/api/submissions/{token}/uploaded")
    client.post(f"/api/submissions/{token}/checkout")
    session = checkout.created[0]
    _other_gate, other = _gate(client, second["token"])

    unpaid = _webhook(client, _event(session, payment_status="unpaid"))
    assert unpaid.status_code == 200
    assert unpaid.json()["result"] == "ignored"
    gate, submission = _gate(client, token)
    assert gate.payment_state == "checkout_created"

    foreign = _webhook(client, _event(session, client_reference_id=other.id))
    assert foreign.status_code == 400
    assert foreign.json()["detail"] == "association"
    assert payments.get(submission.id).payment_state == "checkout_created"
    assert payments.get(other.id).payment_state == "unpaid"

    bad = _webhook(client, _event(session), signature="nope")
    assert bad.status_code == 400


def test_repeat_paid_webhook_does_not_queue_twice(
    tmp_path: Path, payments: PaymentStore
) -> None:
    payments.set_price(199)
    checkout = FakeCheckout()
    client = _client(tmp_path, payments, checkout)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    client.post(f"/api/submissions/{token}/checkout")
    payload = _event(checkout.created[0])
    assert _webhook(client, payload).status_code == 200
    again = _webhook(client, payload)
    assert again.status_code == 200
    assert client.app.state.store.count_status("queued") == 1


def test_tax_added_by_stripe_still_counts_as_paid(
    tmp_path: Path, payments: PaymentStore
) -> None:
    payments.set_price(200)
    checkout = FakeCheckout()
    client = _client(tmp_path, payments, checkout)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    client.post(f"/api/submissions/{token}/checkout")
    event = _event(checkout.created[0], amount_subtotal=200, amount_total=213)
    taxed = _webhook(client, event)
    assert taxed.status_code == 200, taxed.text
    assert taxed.json()["result"] == "paid"
    gate, submission = _gate(client, token)
    assert gate.payment_state == "paid"
    assert client.app.state.store.get(submission.id).status == "queued"


def _payment_events(payments: PaymentStore, submission_id: str) -> int:
    with payments._conn() as conn:
        return conn.execute(
            """SELECT count(*) AS n FROM price_events
               WHERE submission_id = %s AND kind = 'payment_completed'""",
            (submission_id,),
        ).fetchone()["n"]


def test_checkout_records_a_session_stripe_shows_paid_without_a_webhook(
    tmp_path: Path, payments: PaymentStore
) -> None:
    payments.set_price(199)
    checkout = FakeCheckout()
    client = _client(tmp_path, payments, checkout)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    client.post(f"/api/submissions/{token}/checkout")
    session = checkout.created[0]
    checkout.pay(session.id)
    for _ in range(2):
        again = client.post(f"/api/submissions/{token}/checkout")
        assert again.status_code == 200, again.text
        assert again.json() == {"url": None, "paid": True, "pending": False}
    gate, submission = _gate(client, token)
    assert gate.payment_state == "paid"
    assert client.app.state.store.get(submission.id).status == "queued"
    assert _payment_events(payments, submission.id) == 1
    late = _webhook(client, _event(checkout.sessions[session.id]))
    assert late.status_code == 200 and late.json()["result"] == "paid"
    assert _payment_events(payments, submission.id) == 1
    assert len(checkout.created) == 1


def test_checkout_leaves_a_paid_session_with_a_wrong_amount_pending(
    tmp_path: Path, payments: PaymentStore
) -> None:
    payments.set_price(199)
    checkout = FakeCheckout()
    client = _client(tmp_path, payments, checkout)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    client.post(f"/api/submissions/{token}/checkout")
    session = checkout.created[0]
    checkout.sessions[session.id] = replace(session, amount_subtotal=99, amount_total=99)
    checkout.pay(session.id)
    again = client.post(f"/api/submissions/{token}/checkout")
    assert again.status_code == 200, again.text
    assert again.json() == {"url": None, "paid": False, "pending": True}
    gate, submission = _gate(client, token)
    assert gate.payment_state == "checkout_created"
    assert _payment_events(payments, submission.id) == 0
    assert client.app.state.store.get(submission.id).status != "queued"


def test_upload_and_payment_queue_exactly_once(payments: PaymentStore) -> None:
    payments.set_price(199)
    quote = payments.quote(admin=False)
    submission_id = uuid.uuid4().hex
    payments.open_gate(submission_id, quote, datetime.now(UTC) + timedelta(hours=24))
    attempt = payments.claim_checkout(submission_id, None)
    assert attempt is not None
    assert payments.attach_session(
        submission_id, attempt, "cs_race", "https://pay.example/race"
    )
    barrier = threading.Barrier(2)
    wins: list[bool] = []

    def upload() -> None:
        barrier.wait(timeout=5)
        payments.mark_uploaded(submission_id)
        wins.append(payments.try_queue(submission_id))

    def pay() -> None:
        barrier.wait(timeout=5)
        payments.apply_paid(
            submission_id=submission_id,
            session_id="cs_race",
            amount_subtotal=199,
            amount_total=199,
            currency="usd",
            payment_intent_id="pi_race",
        )
        wins.append(payments.try_queue(submission_id))

    threads = [threading.Thread(target=upload), threading.Thread(target=pay)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    gate = payments.get(submission_id)
    assert gate is not None
    assert gate.status == "queued"
    assert gate.uploaded is True
    assert gate.payment_state == "paid"
    assert wins.count(True) == 1


def test_confirmed_payment_wins_over_unpaid_cleanup(
    tmp_path: Path, payments: PaymentStore
) -> None:
    payments.set_price(199)
    quote = payments.quote(admin=False)
    past = datetime.now(UTC) - timedelta(minutes=1)
    submission_id = uuid.uuid4().hex
    payments.open_gate(submission_id, quote, past)
    payments.mark_uploaded(submission_id)
    attempt = payments.claim_checkout(submission_id, None)
    assert attempt is not None
    payments.attach_session(submission_id, attempt, "cs_tie", "https://pay.example/tie")
    video = tmp_path / "source.mp4"
    video.write_bytes(b"12345678")

    def pay() -> None:
        payments.apply_paid(
            submission_id=submission_id,
            session_id="cs_tie",
            amount_subtotal=199,
            amount_total=199,
            currency="usd",
            payment_intent_id="pi_tie",
        )

    def expire() -> None:
        if not payments.claim_unpaid_expiry(submission_id, datetime.now(UTC)):
            return
        if payments.remains_unpaid_expired(submission_id) and video.is_file():
            video.unlink()

    for _ in range(12):
        if not video.is_file():
            video.write_bytes(b"12345678")
        with psycopg.connect(payments.database_url) as conn:
            conn.execute(
                """
                UPDATE submission_gates
                SET status = 'received', payment_state = 'checkout_created',
                    uploaded = true, expires_at = %s
                WHERE submission_id = %s
                """,
                (past, submission_id),
            )
        barrier = threading.Barrier(2)

        def run_pay(start: threading.Barrier = barrier) -> None:
            start.wait(timeout=5)
            pay()

        def run_expire(start: threading.Barrier = barrier) -> None:
            start.wait(timeout=5)
            expire()

        threads = [threading.Thread(target=run_pay), threading.Thread(target=run_expire)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        gate = payments.get(submission_id)
        assert gate is not None
        if gate.payment_state == "paid":
            assert video.is_file()
            assert gate.status != "expired"
        else:
            assert gate.status == "expired"
            assert gate.payment_state != "paid"


def test_unpaid_upload_is_not_queued_and_expires_with_its_video(
    tmp_path: Path, payments: PaymentStore
) -> None:
    payments.set_price(199)
    client = _client(tmp_path, payments, FakeCheckout())
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    submission = client.app.state.store.list_submissions()[0]
    video = client.app.state.store.get_video(submission.id)
    assert video is not None
    assert client.app.state.service.storage.head(video.object_key) is not None
    aged = datetime.now(UTC) - timedelta(hours=2)
    submission.created_at = aged.strftime("%Y-%m-%dT%H:%M:%SZ")
    client.app.state.store.save_submission(submission)
    client.app.state.service.maintain(datetime.now(UTC))
    held = client.app.state.store.get(submission.id)
    assert held is not None
    assert held.status == "received"
    assert client.app.state.service.storage.head(video.object_key) is not None

    with psycopg.connect(payments.database_url) as conn:
        conn.execute(
            "UPDATE submission_gates SET expires_at = %s WHERE submission_id = %s",
            (datetime.now(UTC) - timedelta(minutes=1), submission.id),
        )
    client.app.state.service.maintain(datetime.now(UTC))
    expired = client.app.state.store.get(submission.id)
    assert expired is not None
    assert expired.status == "expired"
    assert client.app.state.service.storage.head(video.object_key) is None
    assert any(row.kind == "analysis_failed" for row in payments.event_counts())


def test_paid_cleanup_leaves_the_video(tmp_path: Path, payments: PaymentStore) -> None:
    payments.set_price(199)
    checkout = FakeCheckout()
    client = _client(tmp_path, payments, checkout)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    client.post(f"/api/submissions/{token}/checkout")
    _webhook(client, _event(checkout.created[0]))
    submission = client.app.state.store.list_submissions()[0]
    video = client.app.state.store.get_video(submission.id)
    assert video is not None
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
    assert client.app.state.service.storage.head(video.object_key) is not None
    assert payments.get(submission.id).payment_state == "paid"


def test_funnel_counts_failures_without_a_conversion_rate(
    tmp_path: Path, payments: PaymentStore
) -> None:
    payments.set_price(199)
    accounts = AccountStore(payments.database_url)
    accounts.ensure_schema()
    accounts.clear()

    def fail(_path: Path) -> ProbeFacts:
        raise ProbeRejected(PROBE_DURATION)

    checkout = FakeCheckout()
    client = _client(tmp_path, payments, checkout, accounts=accounts, probe=fail)
    assert client.post("/api/funnel/page-view").status_code == 200
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    client.post(f"/api/submissions/{token}/checkout")
    _webhook(client, _event(checkout.created[0]))
    counts = {row.kind: row.count for row in payments.event_counts()}
    assert counts["page_viewed"] == 1
    assert counts["upload_started"] == 1
    assert counts["upload_completed"] == 1
    assert counts["checkout_opened"] == 1
    assert counts["payment_completed"] == 1
    assert counts["analysis_failed"] == 1

    client.cookies.set(SESSION_COOKIE, _admin_session(accounts))
    admin = client.get("/api/admin/price")
    assert admin.status_code == 200
    body = admin.json()
    assert body["price_cents"] == 199
    assert body["pricing_version"] == 1
    assert "conversion" not in admin.text
    assert any(row["kind"] == "analysis_failed" for row in body["events"])
    saved = client.put("/api/admin/price", json={"price_cents": 299})
    assert saved.status_code == 200
    assert saved.json()["pricing_version"] == 2
    assert saved.json()["price_cents"] == 299
    accounts.clear()


def test_admin_skips_payment_when_no_price_is_saved(
    tmp_path: Path, payments: PaymentStore
) -> None:
    accounts = AccountStore(payments.database_url)
    accounts.ensure_schema()
    accounts.clear()
    client = _client(tmp_path, payments, FakeCheckout(), accounts=accounts)
    client.cookies.set(SESSION_COOKIE, _admin_session(accounts))
    created = _create(client)
    assert created["payment_required"] is False
    token = _put(client, created)
    queued = client.post(f"/api/submissions/{token}/uploaded")
    assert queued.json()["status"] == "queued"
    accounts.clear()


def test_processing_failure_is_an_allowlisted_funnel_event(
    tmp_path: Path, payments: PaymentStore
) -> None:
    payments.set_price(199)
    checkout = FakeCheckout()
    client = _client(tmp_path, payments, checkout, run_command=lambda _argv: 1)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    client.post(f"/api/submissions/{token}/checkout")
    _webhook(client, _event(checkout.created[0]))
    assert client.app.state.worker.pump() is True
    client.app.state.worker.join()
    failed = [row for row in payments.event_counts() if row.kind == "analysis_failed"]
    assert len(failed) == 1
    assert failed[0].price_cents == 199
    with psycopg.connect(payments.database_url) as conn:
        row = conn.execute(
            "SELECT failure_category FROM price_events WHERE kind = 'analysis_failed'"
        ).fetchone()
    assert row is not None
    assert row[0] == "processing"


def test_same_price_does_not_bump_the_version(payments: PaymentStore) -> None:
    first = payments.set_price(199)
    second = payments.set_price(199)
    third = payments.set_price(299)
    assert first.pricing_version == 1
    assert second.pricing_version == 1
    assert third.pricing_version == 2


def test_review_schema_is_gated_and_base_payment_flow_needs_no_acquisition_tables() -> (
    None
):
    """Payment startup stays on the legacy schema until review is enabled."""
    base_url = _database_url()
    parts = urlsplit(base_url)
    admin_url = urlunsplit((parts.scheme, parts.netloc, "/postgres", parts.query, ""))
    name = f"coach_test_review_gate_{uuid.uuid4().hex}"
    isolated_url = urlunsplit((parts.scheme, parts.netloc, f"/{name}", parts.query, ""))
    with psycopg.connect(admin_url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        payments = PaymentStore(isolated_url)
        payments.ensure_schema()
        assert not payments.source_column_available
        with payments._conn() as conn:
            assert not conn.execute(
                """SELECT EXISTS (SELECT 1 FROM information_schema.columns
                   WHERE table_schema = current_schema()
                     AND table_name = 'submission_gates'
                     AND column_name = 'source') AS present"""
            ).fetchone()["present"]
            assert not conn.execute(
                "SELECT to_regclass('review_code_acquisitions') IS NOT NULL AS present"
            ).fetchone()["present"]
        with pytest.raises(RuntimeError, match="Review-code schema is missing"):
            payments.refresh_source_schema(required=True)

        quote = PriceQuote(199, "usd", 1, "unpaid")
        video_id = uuid.uuid4().hex
        payments.open_gate(video_id, quote, datetime.now(UTC) + timedelta(hours=1))
        attempt = payments.claim_checkout(video_id, None)
        assert attempt is not None
        assert payments.attach_session(video_id, attempt, "cs_legacy", "https://pay.test")
        assert (
            payments.apply_paid(
                submission_id=video_id,
                session_id="cs_legacy",
                amount_subtotal=199,
                amount_total=199,
                currency="usd",
                payment_intent_id="pi_legacy",
            )
            == "paid"
        )
        assert payments.mark_uploaded(video_id)
        assert payments.try_queue(video_id)

        recordings = RecordingStore(payments)
        recordings.ensure_schema(30, 365)
        recordings.ensure_schema(30, 365)
        assert payments.source_column_available
        with payments._conn() as conn:
            sources = conn.execute(
                "SELECT submission_id, source FROM submission_gates "
                "ORDER BY submission_id"
            ).fetchall()
        assert {row["submission_id"]: row["source"] for row in sources} == {
            video_id: "upload"
        }
        review_id = uuid.uuid4().hex
        payments.open_gate(
            review_id,
            quote,
            datetime.now(UTC) + timedelta(hours=1),
            source="nintendo_review_code",
        )
        with payments._conn() as conn:
            assert (
                conn.execute(
                    "SELECT source FROM submission_gates WHERE submission_id = %s",
                    (review_id,),
                ).fetchone()["source"]
                == "nintendo_review_code"
            )
    finally:
        with psycopg.connect(admin_url, autocommit=True) as conn:
            conn.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                    sql.Identifier(name)
                )
            )


def _open_checkout(tmp_path: Path, payments: PaymentStore, checkout: FakeCheckout):
    payments.set_price(199)
    client = _client(tmp_path, payments, checkout)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    opened = client.post(f"/api/submissions/{token}/checkout")
    assert opened.status_code == 200, opened.text
    gate, submission = _gate(client, token)
    assert gate.payment_state == "checkout_created"
    return client, token, submission, checkout.created[0]


def test_reconcile_marks_paid_when_stripe_session_is_complete(
    tmp_path: Path, payments: PaymentStore
) -> None:
    checkout = FakeCheckout()
    client, token, submission, session = _open_checkout(tmp_path, payments, checkout)
    checkout.pay(session.id)
    reconciled = client.post(f"/api/submissions/{token}/reconcile-payment")
    assert reconciled.status_code == 200, reconciled.text
    assert reconciled.json()["payment_state"] == "paid"
    assert reconciled.json()["status"] == "queued"
    assert payments.get(submission.id).payment_state == "paid"
    again = client.post(f"/api/submissions/{token}/reconcile-payment")
    assert again.status_code == 200
    assert again.json()["payment_state"] == "paid"
    assert again.json()["status"] == "queued"


def test_reconcile_and_webhook_are_idempotent_under_concurrency(
    tmp_path: Path, payments: PaymentStore
) -> None:
    checkout = FakeCheckout()
    client, token, submission, session = _open_checkout(tmp_path, payments, checkout)
    checkout.pay(session.id)
    service = client.app.state.service
    results: list[str] = []
    errors: list[BaseException] = []
    barrier = threading.Barrier(3)

    def reconcile() -> None:
        try:
            barrier.wait(timeout=5)
            view = service.reconcile_checkout_for_token(token)
            results.append(view.payment_state)
        except BaseException as exc:  # noqa: BLE001 - collect for assertion
            errors.append(exc)

    def webhook() -> None:
        try:
            barrier.wait(timeout=5)
            event = CheckoutEvent(
                type="checkout.session.completed",
                session=checkout.sessions[session.id],
            )
            results.append(service.apply_webhook(event))
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [
        threading.Thread(target=reconcile),
        threading.Thread(target=reconcile),
        threading.Thread(target=webhook),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert payments.get(submission.id).payment_state == "paid"
    assert client.app.state.store.get(submission.id).status == "queued"
    assert results.count("paid") >= 1


def test_reconcile_leaves_gate_unchanged_when_stripe_retrieve_fails(
    tmp_path: Path, payments: PaymentStore
) -> None:
    from public_site.stripe_checkout import CheckoutRequestError

    checkout = FakeCheckout()
    client, token, submission, session = _open_checkout(tmp_path, payments, checkout)

    def boom(_session_id: str):
        raise CheckoutRequestError("timeout")

    checkout.retrieve_session = boom  # type: ignore[method-assign]
    reconciled = client.post(f"/api/submissions/{token}/reconcile-payment")
    assert reconciled.status_code == 200, reconciled.text
    assert reconciled.json()["payment_state"] == "checkout_created"
    assert payments.get(submission.id).checkout_session_id == session.id
    assert payments.get(submission.id).payment_state == "checkout_created"


def test_reconcile_recovers_queue_after_paid_transition(
    tmp_path: Path, payments: PaymentStore
) -> None:
    checkout = FakeCheckout()
    client, token, submission, session = _open_checkout(tmp_path, payments, checkout)
    checkout.pay(session.id)
    service = client.app.state.service
    calls = {"n": 0}
    original = service.attempt_queue

    def flaky(submission_obj, token_value: str):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("probe temporarily unavailable")
        return original(submission_obj, token_value)

    service.attempt_queue = flaky  # type: ignore[method-assign]
    first = client.post(f"/api/submissions/{token}/reconcile-payment")
    assert first.status_code == 200
    assert first.json()["payment_state"] == "paid"
    assert first.json()["status"] == "received"
    assert payments.get(submission.id).payment_state == "paid"

    second = client.post(f"/api/submissions/{token}/reconcile-payment")
    assert second.status_code == 200
    assert second.json()["payment_state"] == "paid"
    assert second.json()["status"] == "queued"


def test_stranded_queue_handoff_finishes_on_maintain(
    tmp_path: Path, payments: PaymentStore
) -> None:
    """Crash after try_queue leaves PG queued and local received; maintain finishes."""
    payments.set_price(199)
    checkout = FakeCheckout()
    client = _client(tmp_path, payments, checkout)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    client.post(f"/api/submissions/{token}/checkout")
    service = client.app.state.service
    real_queue = service._queue

    def crash_after_gate(*_args, **_kwargs) -> None:
        raise RuntimeError("injected crash after try_queue")

    service._queue = crash_after_gate  # type: ignore[method-assign]
    paid = _webhook(client, _event(checkout.created[0]))
    assert paid.status_code == 200, paid.text
    gate, submission = _gate(client, token)
    assert gate is not None
    assert gate.status == "queued"
    assert gate.payment_state == "paid"
    assert submission.status == "received"
    assert submission.id in payments.unfinished_queue_ids()
    assert payments.try_queue(submission.id) is False

    service._queue = real_queue  # type: ignore[method-assign]
    service.maintain(datetime.now(UTC))
    finished = client.app.state.store.get(submission.id)
    assert finished is not None and finished.status == "queued"
    assert payments.get(submission.id).status == "queued"


def test_stranded_queue_handoff_finish_is_idempotent(
    tmp_path: Path, payments: PaymentStore
) -> None:
    payments.set_price(199)
    checkout = FakeCheckout()
    client = _client(tmp_path, payments, checkout)
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    client.post(f"/api/submissions/{token}/checkout")
    service = client.app.state.service
    real_queue = service._queue

    def crash_after_gate(*_args, **_kwargs) -> None:
        raise RuntimeError("injected crash after try_queue")

    service._queue = crash_after_gate  # type: ignore[method-assign]
    _webhook(client, _event(checkout.created[0]))
    service._queue = real_queue  # type: ignore[method-assign]
    gate, submission = _gate(client, token)
    assert submission.status == "received"
    first = service.attempt_queue(submission, token)
    assert first.status == "queued"
    second = service.attempt_queue(client.app.state.store.get(submission.id), token)
    assert second.status == "queued"
    service.maintain(datetime.now(UTC))
    assert client.app.state.store.get(submission.id).status == "queued"
    assert payments.get(submission.id).status == "queued"
    assert payments.try_queue(submission.id) is False


def test_unfinished_queue_ids_ignore_unpaid_received(
    tmp_path: Path, payments: PaymentStore
) -> None:
    payments.set_price(199)
    client = _client(tmp_path, payments, FakeCheckout())
    created = _create(client)
    token = _put(client, created)
    client.post(f"/api/submissions/{token}/uploaded")
    gate, submission = _gate(client, token)
    assert gate is not None
    assert gate.status == "received"
    assert gate.payment_state == "unpaid"
    assert submission.status == "received"
    assert payments.unfinished_queue_ids() == []
    assert submission.id not in payments.ready_ids()
    client.app.state.service.maintain(datetime.now(UTC))
    assert client.app.state.store.get(submission.id).status == "received"
    assert payments.get(submission.id).status == "received"


def test_stale_checkout_session_cannot_pay_after_replacement(
    tmp_path: Path, payments: PaymentStore
) -> None:
    checkout = FakeCheckout()
    client, token, submission, first_session = _open_checkout(
        tmp_path, payments, checkout
    )
    checkout.expire(first_session.id)
    replaced = client.post(f"/api/submissions/{token}/checkout")
    assert replaced.status_code == 200
    current = checkout.created[1]
    checkout.pay(first_session.id)
    stale = client.post(f"/api/submissions/{token}/reconcile-payment")
    assert stale.status_code == 200
    assert stale.json()["payment_state"] == "checkout_created"
    assert payments.get(submission.id).checkout_session_id == current.id

    checkout.pay(current.id)
    paid = client.post(f"/api/submissions/{token}/reconcile-payment")
    assert paid.json()["payment_state"] == "paid"


def test_owned_reconcile_payment_requires_session_and_marks_paid(
    tmp_path: Path, payments: PaymentStore
) -> None:
    accounts = AccountStore(payments.database_url)
    accounts.ensure_schema()
    accounts.clear()
    payments.set_price(199)
    checkout = FakeCheckout()
    client = _client(tmp_path, payments, checkout, accounts=accounts)
    now = datetime.now(UTC)
    verify = accounts.register(
        name="Ada", email="ada@example.com", password=_PASSWORD, now=now
    )
    _account, session = accounts.verify(verify, now)
    client.cookies.set(SESSION_COOKIE, session)

    created = client.post(
        "/api/submissions",
        json={
            "turnstile_token": "ok",
            "filename": "match.mp4",
            "size_bytes": 8,
            "content_type": "video/mp4",
            "language": "en",
        },
    )
    assert created.status_code == 200, created.text
    body = created.json()
    token = _put(client, body)
    uploaded = client.post(f"/api/submissions/{token}/uploaded")
    assert uploaded.status_code == 200
    submission = client.app.state.store.get_by_hash(hash_token(token))
    assert submission is not None and submission.user_id is not None

    opened = client.post(f"/api/me/submissions/{submission.id}/checkout")
    assert opened.status_code == 200, opened.text
    checkout.pay(checkout.created[0].id)

    anonymous = TestClient(client.app)
    denied = anonymous.post(f"/api/me/submissions/{submission.id}/reconcile-payment")
    assert denied.status_code == 401

    paid = client.post(f"/api/me/submissions/{submission.id}/reconcile-payment")
    assert paid.status_code == 200, paid.text
    assert paid.json()["payment_state"] == "paid"
    accounts.clear()

