"""Closure tests for match_v2 media: partial R2 publish and owner HTTP.

Uses the in-process fake S3 and PostgreSQL when ``PUBLIC_DATABASE_URL`` points
at a live server (same convention as ``test_public_media_delivery``).
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from fake_s3_helpers import fake_s3
from fastapi.testclient import TestClient
from public_site.accounts import AccountStore
from public_site.match_media import (
    MatchMediaEntry,
    MatchMediaIndex,
    write_match_media_index,
)
from public_site.match_media_publish import publish_match_media
from public_site.match_report_persist import match_report_envelope
from public_site.models import Submission
from public_site.report_store import ReportStore
from public_site.storage import ObjectStat
from public_site.store import PublicStore, add_days, utc_now
from public_site.tokens import hash_token, new_token
from report_test_helpers import r2_for, report_client

from tests.test_public_accounts import _PASSWORD, _mail_link, _token_from
from tests.test_public_site import _valid_match_report


def _database_url() -> str:
    url = os.environ.get("PUBLIC_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("PUBLIC_DATABASE_URL is not set")
    parts = urlsplit(url)
    admin = urlunsplit((parts.scheme, parts.netloc, "/postgres", parts.query, ""))
    test_url = urlunsplit((parts.scheme, parts.netloc, "/coach_test", parts.query, ""))
    try:
        with psycopg.connect(admin, autocommit=True) as conn:
            found = conn.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s",
                ("coach_test",),
            ).fetchone()
            if found is None:
                conn.execute("CREATE DATABASE coach_test")
    except psycopg.OperationalError as exc:
        pytest.skip(f"postgres unavailable: {exc}")
    return test_url


@pytest.fixture
def db_url() -> str:
    return _database_url()


class _FailClipWriter:
    """PUT succeeds for frames; raises for clips."""

    def __init__(self) -> None:
        self.puts: list[str] = []
        self.stats: dict[str, ObjectStat] = {}

    def put_file(
        self,
        key: str,
        source: Path,
        content_type: str,
        sha256: str,
        size_bytes: int,
    ) -> None:
        self.puts.append(key)
        if key.endswith(".mp4"):
            raise OSError("clip upload refused")
        self.stats[key] = ObjectStat(key, size_bytes, sha256)

    def head(self, key: str) -> ObjectStat | None:
        return self.stats.get(key)


def _plant_media(analysis: Path) -> None:
    write_match_media_index(
        analysis,
        MatchMediaIndex(
            entries=[
                MatchMediaEntry(
                    index=0,
                    safe_id="match_km_000",
                    video_time=8.0,
                    aliases_used=["E1"],
                )
            ]
        ),
    )
    (analysis / "public_frames").mkdir(parents=True, exist_ok=True)
    (analysis / "public_clips").mkdir(parents=True, exist_ok=True)
    (analysis / "public_frames" / "match_km_000.jpg").write_bytes(b"jpeg-bytes")
    (analysis / "public_clips" / "match_km_000.mp4").write_bytes(b"mp4-bytes-xx")


def test_partial_r2_publish_registers_only_successful_puts(tmp_path: Path) -> None:
    analysis = tmp_path / "analysis"
    analysis.mkdir()
    _plant_media(analysis)
    registered: list = []

    def register(submission_id, **kwargs):
        registered[:] = list(kwargs["assets"])

    store = SimpleNamespace(register_match_media_assets=register)

    published = SimpleNamespace(
        submission_id="d" * 32,
        active_run_id="run-partial",
        attempt_generation=1,
        publication_state="verified",
        expires_at=None,
    )
    writer = _FailClipWriter()
    count = publish_match_media(
        store,  # type: ignore[arg-type]
        writer=writer,
        bucket="reports",
        published=published,  # type: ignore[arg-type]
        analysis_dir=analysis,
    )
    assert count == 1
    assert len(registered) == 1
    assert registered[0].asset_type == "frame"
    assert registered[0].moment_index == 0
    assert any(key.endswith(".jpg") for key in writer.puts)
    assert any(key.endswith(".mp4") for key in writer.puts)


def test_projection_flags_follow_registered_assets_not_local_files(
    tmp_path: Path,
) -> None:
    """After a verified partial publish, clip on disk must not set clip=True."""
    from public_site.match_media import apply_match_media_flags, media_flags_for_index
    from public_site.models import PublicMatchReport, PublicMatchReportItem

    analysis = tmp_path / "analysis"
    analysis.mkdir()
    _plant_media(analysis)
    index = MatchMediaIndex(
        entries=[
            MatchMediaEntry(
                index=0,
                safe_id="match_km_000",
                video_time=8.0,
                aliases_used=["E1"],
            )
        ]
    )
    # Only the frame was registered.
    flags = media_flags_for_index(
        analysis,
        index,
        published_frames={0},
        published_clips=set(),
    )
    report = PublicMatchReport(
        match_summary="Summary.",
        key_moments=[
            PublicMatchReportItem(text="Hold mid.", role="observation"),
        ],
    )
    flagged = apply_match_media_flags(report, flags)
    assert flagged.key_moments[0].frame is True
    assert flagged.key_moments[0].clip is False
    # Local clip still exists — flags must ignore it when published sets exist.
    assert (analysis / "public_clips" / "match_km_000.mp4").is_file()


def _verified_match_row(
    reports: ReportStore,
    *,
    submission_id: str,
    now: datetime,
) -> None:
    from datetime import timedelta

    report = _valid_match_report()
    report["key_moments"] = [
        {
            "text": "You contested the zone.",
            "role": "observation",
            "evidence_aliases": ["E1"],
        }
    ]
    envelope = match_report_envelope(report)
    reports.ensure_match_pending(
        submission_id,
        source_object_key=None,
        source_upload_expires_at=None,
        expires_at=None,
        now=now,
    )
    lease = reports.lease_attempt(
        submission_id,
        "run-match-media",
        now + timedelta(seconds=600),
        now,
    )
    assert lease is not None
    reports.commit_match_verified(
        submission_id,
        run_id=lease.attempt_run_id,
        generation=lease.generation,
        outcome="coached",
        battle_mode_id="rainmaker",
        stage_id=None,
        moment_count=1,
        result_json=envelope,
        published_at=now,
        expires_at=None,
        now=now,
    )
    published = reports.get(submission_id)
    assert published is not None
    assert published.publication_state == "verified"


def test_live_partial_publish_then_guest_owner_presign_after_cleanup(
    tmp_path: Path, db_url: str
) -> None:
    """Extracted media → partial R2 → clear analysis → guest/owner 302 for frame only."""
    now = datetime.now(UTC)
    accounts = AccountStore(db_url)
    accounts.ensure_schema()
    accounts.clear()
    with fake_s3() as fake:
        client = report_client(
            tmp_path,
            fake,
            database_url=db_url,
            report_publish=True,
            coach_pipeline="match_v2",
            media_url_seconds=60,
        )
        reports = ReportStore(db_url)
        reports.ensure_schema()
        reports.clear()
        client.app.state.report_store = reports
        client.app.state.service.report_store = reports
        client.app.state.accounts = accounts
        client.app.state.service.accounts = accounts
        if client.app.state.payments is not None:
            client.app.state.payments.set_price(0)
        if client.app.state.reports is not None:
            client.app.state.reports.report_store = reports
            client.app.state.reports.bucket = fake.bucket
            client.app.state.reports.writer = r2_for(fake)

        stamp = utc_now()
        token = new_token()
        submission_id = "e" * 32
        submission = Submission(
            id=submission_id,
            access_token_hash=hash_token(token),
            created_at=stamp,
            updated_at=stamp,
            expires_at=add_days(stamp, 7),
            status="complete",
            step="ready",
            outcome="coached",
            coaching_pipeline="match_v2",
            analysis_dir=None,
        )
        store: PublicStore = client.app.state.store
        store.save_submission(submission)
        store.remember_token(submission.id, hash_token(token))

        analysis = Path(client.app.state.settings.root) / "analysis" / submission.id
        analysis.mkdir(parents=True)
        _plant_media(analysis)
        submission.analysis_dir = str(analysis)
        store.save_submission(submission)

        _verified_match_row(reports, submission_id=submission.id, now=now)
        published = reports.get(submission.id)
        assert published is not None

        # Partial writer: frame ok, clip fails — then register survivors via real R2.
        class _SelectiveWriter:
            def __init__(self, inner):
                self.inner = inner

            def put_file(self, key, source, content_type, sha256, size_bytes):
                if key.endswith(".mp4"):
                    raise OSError("clip upload refused")
                self.inner.put_file(key, source, content_type, sha256, size_bytes)

            def head(self, key):
                return self.inner.head(key)

            def read_sha256(self, key):
                return self.inner.read_sha256(key)

        writer = _SelectiveWriter(r2_for(fake))
        count = publish_match_media(
            reports,
            writer=writer,
            bucket=fake.bucket,
            published=published,
            analysis_dir=analysis,
            now=now,
        )
        assert count == 1
        assets = reports.list_active_media_assets(submission.id)
        assert [a.asset_type for a in assets] == ["frame"]

        # Clear analysis — durable path only.
        import shutil

        shutil.rmtree(analysis)
        submission.analysis_dir = None
        store.save_submission(submission)

        view = client.app.state.service.project(submission, "en")
        assert view.match_report is not None
        moment = view.match_report.key_moments[0]
        assert moment.frame is True
        assert moment.clip is False

        frame = client.get(
            f"/api/submissions/{token}/moments/0/frame", follow_redirects=False
        )
        assert frame.status_code == 302
        assert frame.headers["location"].startswith("http")

        clip = client.get(
            f"/api/submissions/{token}/moments/0/clip", follow_redirects=False
        )
        assert clip.status_code == 404

        # Owner session
        assert (
            client.post(
                "/api/auth/register",
                json={
                    "name": "Owner",
                    "email": "owner@match-media.test",
                    "password": _PASSWORD,
                },
            ).status_code
            == 200
        )
        verify = client.post(
            "/api/auth/verify",
            json={
                "token": _token_from(
                    _mail_link(client.app.state.settings.root, "verify")
                )
            },
        )
        assert verify.status_code == 200, verify.text
        user = accounts.user_from_session(
            client.cookies.get("s3_session", ""), datetime.now(UTC)
        )
        assert user is not None
        accounts.record_history(
            user.id, submission.id, submission.created_at, submission.expires_at
        )
        submission.user_id = user.id
        store.save_submission(submission)

        owned_frame = client.get(
            f"/api/me/submissions/{submission.id}/moments/0/frame",
            follow_redirects=False,
        )
        assert owned_frame.status_code == 302
        owned_clip = client.get(
            f"/api/me/submissions/{submission.id}/moments/0/clip",
            follow_redirects=False,
        )
        assert owned_clip.status_code == 404
        logged_out = TestClient(client.app)
        denied = logged_out.get(
            f"/api/me/submissions/{submission.id}/moments/0/frame",
            follow_redirects=False,
        )
        assert denied.status_code == 401
