"""S6: atomic queue capacity, rate-file hygiene, and trusted-proxy identity."""

from __future__ import annotations

import ipaddress
import json
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from public_site.app import _client_ip, create_app
from public_site.errors import CAPACITY, RequestRejected
from public_site.limits import RateLimiter
from public_site.media_probe import ProbeFacts
from public_site.settings import PublicSettings
from public_site.store import PublicStore
from starlette.requests import Request

from splatoon3_ai_coach.config.paths import default_config_path


def _settings(tmp_path: Path, **overrides) -> PublicSettings:
    root = tmp_path / "public"
    root.mkdir(parents=True, exist_ok=True)
    values = {
        "root": root,
        "config_path": default_config_path(),
        "static_dir": tmp_path / "no-dist",
        "dev_mode": True,
        "worker_id": "worker-abuse",
        "public_base_url": "http://coach.example",
        "max_video_bytes": 1000,
        "submissions_per_hour": 100,
        "guest_submissions_per_hour": 100,
        "max_queued": 1,
    }
    values.update(overrides)
    return PublicSettings(**values)


def _client(tmp_path: Path, **overrides) -> TestClient:
    settings = _settings(tmp_path, **overrides)
    app = create_app(
        settings,
        verifier=lambda token: token == "ok",
        probe=lambda _path: ProbeFacts(12.0, 1920, 1080, "mp4"),
        run_command=lambda _argv: 0,
        start_worker=False,
    )
    return TestClient(app)


def _body(filename: str = "match.mp4") -> dict:
    return {
        "turnstile_token": "ok",
        "filename": filename,
        "size_bytes": 8,
        "content_type": "video/mp4",
    }


def test_concurrent_creates_respect_max_queued(tmp_path: Path) -> None:
    client = _client(tmp_path, max_queued=1)
    barrier = threading.Barrier(12)
    outcomes: list[int] = []

    def attempt() -> int:
        barrier.wait(timeout=5)
        return client.post("/api/submissions", json=_body()).status_code

    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = [pool.submit(attempt) for _ in range(12)]
        for future in as_completed(futures):
            outcomes.append(future.result())
    assert outcomes.count(200) == 1
    assert outcomes.count(429) == 11
    assert len(list((client.app.state.settings.root / "submissions").glob("*.json"))) == 1
    blocked = client.post("/api/submissions", json=_body(filename="extra.mp4"))
    assert blocked.status_code == 429
    assert blocked.json()["detail"] == CAPACITY


def test_rate_write_purges_stale_untouched_keys(tmp_path: Path) -> None:
    store = PublicStore(tmp_path / "public")
    store.root.mkdir(parents=True, exist_ok=True)
    stale = (datetime.now(UTC) - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    store.write_rate(
        {
            "old-network": [stale, stale],
            "live-network": [stale],
        }
    )
    limiter = RateLimiter(store, limit=5, window_seconds=3600)
    now = datetime.now(UTC)
    assert limiter.allow_all([("live-network", 5)], now) is None
    payload = store.read_rate()
    assert "old-network" not in payload
    assert len(payload["live-network"]) == 1
    assert payload["live-network"][0].endswith("Z")


def test_rate_write_is_atomic_replace(tmp_path: Path) -> None:
    store = PublicStore(tmp_path / "public")
    store.root.mkdir(parents=True, exist_ok=True)
    store.write_rate({"a": ["2020-01-01T00:00:00Z"]})
    path = store.rate_path()
    assert path.is_file()
    assert not path.with_name(path.name + ".tmp").exists()
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert list(raw) == ["a"]
    assert path.stat().st_mode & 0o777 == 0o600
    path.chmod(0o644)
    store.write_rate({"a": ["2020-01-01T00:00:00Z"], "b": ["2020-01-01T00:00:01Z"]})
    assert path.stat().st_mode & 0o777 == 0o600
    assert not path.with_name(path.name + ".tmp").exists()


def _request(peer: str, headers: dict[str, str] | None = None) -> Request:
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/",
        "raw_path": b"/",
        "query_string": b"",
        "headers": [
            (key.lower().encode(), value.encode())
            for key, value in (headers or {}).items()
        ],
        "client": (peer, 12345),
        "server": ("testserver", 80),
    }
    return Request(scope)


def test_direct_peer_cannot_spoof_forwarded_client_ip(tmp_path: Path) -> None:
    settings = _settings(
        tmp_path,
        trust_proxy=True,
        trusted_proxy_cidrs=(ipaddress.ip_network("10.0.0.0/8"),),
    )
    request = _request(
        "203.0.113.50",
        {"x-real-ip": "198.51.100.7", "cf-connecting-ip": "198.51.100.7"},
    )
    assert _client_ip(request, settings) == "203.0.113.50"


def test_trusted_proxy_peer_may_set_forwarded_client_ip(tmp_path: Path) -> None:
    settings = _settings(
        tmp_path,
        trust_proxy=True,
        trusted_proxy_cidrs=(ipaddress.ip_network("10.0.0.0/8"),),
    )
    request = _request("10.8.0.2", {"cf-connecting-ip": "198.51.100.7"})
    assert _client_ip(request, settings) == "198.51.100.7"


def test_trust_proxy_without_allowlist_ignores_forwarded_headers(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, trust_proxy=True, trusted_proxy_cidrs=())
    request = _request("10.8.0.2", {"x-real-ip": "198.51.100.7"})
    assert _client_ip(request, settings) == "10.8.0.2"


def test_capacity_guard_blocks_overlapping_service_creates(tmp_path: Path) -> None:
    client = _client(tmp_path, max_queued=1)
    service = client.app.state.service
    barrier = threading.Barrier(8)
    results: list[str] = []

    def attempt() -> str:
        barrier.wait(timeout=5)
        try:
            service.create(
                turnstile_token="ok",
                filename="match.mp4",
                size_bytes=8,
                content_type="video/mp4",
                email=None,
                notify=False,
                display_name=None,
                ip="203.0.113.9",
                verifier=lambda _token: True,
            )
            return "ok"
        except RequestRejected as exc:
            return exc.detail

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(attempt) for _ in range(8)]
        for future in as_completed(futures):
            results.append(future.result())
    assert results.count("ok") == 1
    assert results.count(CAPACITY) == 7
