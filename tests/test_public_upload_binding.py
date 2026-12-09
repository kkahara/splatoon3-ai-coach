"""Ordinary uploads keep one object identity and the digest of the probed bytes."""

from __future__ import annotations

import hashlib
import threading
from pathlib import Path

from public_site.errors import UPLOAD_MISMATCH
from public_site.recording_publish import MISMATCH
from public_site.storage import ObjectExists
from test_public_site import _client, _create


def _digest(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def test_ordinary_upload_is_create_only_and_binds_its_digest(tmp_path: Path) -> None:
    client = _client(tmp_path)
    created = _create(client)
    upload = created["upload"]
    headers = upload["headers"]
    assert headers["If-None-Match"] == "*"
    assert headers["x-amz-meta-attempt"]
    stored = client.put(upload["url"], content=b"12345678", headers=headers)
    assert stored.status_code == 200, stored.text
    replaced = client.put(upload["url"], content=b"87654321", headers=headers)
    assert replaced.status_code == 412
    confirmed = client.post(f"/api/submissions/{created['token']}/uploaded")
    assert confirmed.status_code == 200, confirmed.text
    submission = client.app.state.store.list_submissions()[0]
    video = client.app.state.store.get_video(submission.id)
    assert video is not None
    assert video.upload_attempt == headers["x-amz-meta-attempt"]
    assert video.sha256 == _digest(b"12345678")
    assert submission.status == "queued"


def test_concurrent_creates_keep_one_body(tmp_path: Path) -> None:
    client = _client(tmp_path)
    created = _create(client)
    upload = created["upload"]
    grant_id = upload["url"].rsplit("/", 1)[-1]
    storage = client.app.state.service.storage
    barrier = threading.Barrier(2)
    results: list[str] = []

    def once(body: bytes) -> None:
        barrier.wait()
        try:
            storage.write_grant(grant_id, body)
            results.append("ok")
        except ObjectExists:
            results.append("exists")

    threads = [
        threading.Thread(target=once, args=(b"12345678",)),
        threading.Thread(target=once, args=(b"87654321",)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results) == ["exists", "ok"]
    submission = client.app.state.store.list_submissions()[0]
    video = client.app.state.store.get_video(submission.id)
    assert video is not None
    _size, digest = storage.read_sha256(video.object_key)
    assert digest in {_digest(b"12345678"), _digest(b"87654321")}
    confirmed = client.post(f"/api/submissions/{created['token']}/uploaded")
    assert confirmed.status_code == 200, confirmed.text
    video = client.app.state.store.get_video(submission.id)
    assert video is not None and video.sha256 == digest


def test_a_changed_object_is_not_analyzed(tmp_path: Path) -> None:
    calls: list[list[str]] = []
    client = _client(tmp_path, run_command=lambda argv: calls.append(argv) or 0)
    created = _create(client)
    upload = created["upload"]
    client.put(upload["url"], content=b"12345678", headers=upload["headers"])
    confirmed = client.post(f"/api/submissions/{created['token']}/uploaded")
    assert confirmed.json()["status"] == "queued"
    submission = client.app.state.store.list_submissions()[0]
    video = client.app.state.store.get_video(submission.id)
    assert video is not None
    target = client.app.state.settings.root / "objects" / video.object_key
    target.write_bytes(b"87654321")
    assert client.app.state.worker.pump() is True
    client.app.state.worker.join()
    failed = client.app.state.store.get(submission.id)
    assert failed is not None
    assert failed.status == "failed"
    assert failed.error == MISMATCH
    assert calls == []


def test_a_digest_mismatch_rejects_before_queue_and_a_fresh_upload_retries(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    created = _create(client)
    upload = created["upload"]
    client.put(upload["url"], content=b"12345678", headers=upload["headers"])
    submission = client.app.state.store.list_submissions()[0]
    video = client.app.state.store.get_video(submission.id)
    assert video is not None
    video.sha256 = "0" * 64
    client.app.state.store.save_video(video)
    rejected = client.post(f"/api/submissions/{created['token']}/uploaded")
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["status"] == "failed"
    assert rejected.json()["error"] == UPLOAD_MISMATCH
    retry = _create(client, filename="retry.mp4")
    client.put(
        retry["upload"]["url"],
        content=b"12345678",
        headers=retry["upload"]["headers"],
    )
    queued = client.post(f"/api/submissions/{retry['token']}/uploaded")
    assert queued.json()["status"] == "queued"
