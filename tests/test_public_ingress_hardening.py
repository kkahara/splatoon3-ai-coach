"""S10: bounded webhook bodies, restricted probe protocols, prod DB secret."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from public_site.media_probe import ProbeRejected, probe_file
from public_site.request_limits import BodyTooLarge, read_limited_body
from public_site.settings import PublicSettings


def _settings(tmp_path: Path, **extra) -> PublicSettings:
    root = tmp_path / "public"
    root.mkdir(parents=True, exist_ok=True)
    values = {
        "root": root,
        "config_path": root / "missing.yaml",
        "static_dir": tmp_path / "no-dist",
        "dev_mode": True,
        "stripe_webhook_secret": "whsec_test",
        "stripe_webhook_max_bytes": 64,
        "public_base_url": "http://coach.example",
    }
    values.update(extra)
    return PublicSettings(**values)


def test_read_limited_body_rejects_declared_and_chunked_oversize(tmp_path: Path) -> None:
    app = FastAPI()

    @app.post("/echo")
    async def echo(request: Request) -> dict:
        try:
            body = await read_limited_body(request, 8)
        except BodyTooLarge:
            return {"too_large": True}
        return {"n": len(body)}

    client = TestClient(app)
    assert client.post("/echo", content=b"12345678").json() == {"n": 8}
    oversized = client.post("/echo", content=b"123456789")
    assert oversized.json() == {"too_large": True}
    declared = client.post(
        "/echo",
        content=b"xx",
        headers={"content-length": "100"},
    )
    assert declared.json() == {"too_large": True}


def test_stripe_webhook_rejects_oversized_payload_before_signature(
    tmp_path: Path,
) -> None:
    from public_site.app import create_app
    from public_site.media_probe import ProbeFacts
    from public_site.store import PublicStore
    from public_site.stripe_checkout import CheckoutSignatureError

    from splatoon3_ai_coach.config.paths import default_config_path

    settings = _settings(
        tmp_path,
        config_path=default_config_path(),
        stripe_secret_key="sk_test",
        max_video_bytes=1000,
    )
    checkout = MagicMock()
    checkout.construct_event.side_effect = AssertionError("must not verify oversize")

    app = create_app(
        settings,
        store=PublicStore(settings.root),
        probe=lambda _path: ProbeFacts(1.0, 640, 360, "mp4"),
        checkout=checkout,
        start_worker=False,
    )
    client = TestClient(app)
    response = client.post(
        "/api/stripe/webhook",
        content=b"x" * (settings.stripe_webhook_max_bytes + 1),
        headers={"stripe-signature": "signed"},
    )
    assert response.status_code == 413
    checkout.construct_event.assert_not_called()

    # A normal-sized forged payload still reaches signature verification.
    checkout.construct_event.side_effect = CheckoutSignatureError("bad")
    forged = client.post(
        "/api/stripe/webhook",
        content=b"{}",
        headers={"stripe-signature": "forged"},
    )
    assert forged.status_code == 400
    checkout.construct_event.assert_called_once()


def test_dev_upload_put_is_bounded_by_grant_size_not_settings_cap(
    tmp_path: Path,
) -> None:
    """Local PUT rejects bodies over the grant; settings.max_video_bytes alone
    must not open an unbounded buffer. Production R2 never registers this route.
    """
    from public_site.app import create_app
    from public_site.media_probe import ProbeFacts
    from public_site.store import PublicStore

    from splatoon3_ai_coach.config.paths import default_config_path

    settings = _settings(
        tmp_path,
        config_path=default_config_path(),
        max_video_bytes=100,
        submissions_per_hour=20,
        account_submissions_per_hour=20,
        guest_submissions_per_hour=20,
    )
    app = create_app(
        settings,
        store=PublicStore(settings.root),
        probe=lambda _path: ProbeFacts(1.0, 640, 360, "mp4"),
        start_worker=False,
    )
    client = TestClient(app)
    created = client.post(
        "/api/submissions",
        json={
            "turnstile_token": "dev",
            "filename": "match.mp4",
            "size_bytes": 8,
            "content_type": "video/mp4",
        },
    )
    assert created.status_code == 200, created.text
    upload = created.json()["upload"]
    over = client.put(
        upload["url"],
        content=b"123456789",
        headers=upload["headers"],
    )
    assert over.status_code == 413, over.text
    assert over.json()["detail"] == "That video is too large."
    ok = client.put(
        upload["url"],
        content=b"12345678",
        headers=upload["headers"],
    )
    assert ok.status_code == 200, ok.text


def test_probe_file_passes_local_protocol_whitelist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: list[list[str]] = []

    def fake_run(argv, **_kwargs):
        captured.append(list(argv))
        completed = MagicMock()
        completed.returncode = 1
        completed.stdout = ""
        return completed

    monkeypatch.setattr("public_site.media_probe.subprocess.run", fake_run)
    settings = _settings(tmp_path)
    path = tmp_path / "clip.mp4"
    path.write_bytes(b"not-a-real-video")
    with pytest.raises(ProbeRejected):
        probe_file(path, settings)
    assert captured
    argv = captured[0]
    assert "-protocol_whitelist" in argv
    assert argv[argv.index("-protocol_whitelist") + 1] == "file,crypto"
