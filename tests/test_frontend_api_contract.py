"""Vendored public frontend paths versus the live FastAPI OpenAPI surface."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest
from public_site.accounts import AccountStore
from public_site.app import create_app
from public_site.payments import PaymentStore
from public_site.settings import PublicSettings
from public_site.share_page import MATCH_COACHING

from splatoon3_ai_coach.config.paths import PROJECT_ROOT, default_config_path

VENDOR_SRC = PROJECT_ROOT / "web" / "public" / "src"
API_JS = VENDOR_SRC / "api.js"
REVIEW_MOMENTS = VENDOR_SRC / "pages" / "reviewMoments.js"
ADMIN_DETAIL = VENDOR_SRC / "pages" / "AdminRequestDetail.jsx"
EN_JSON = VENDOR_SRC / "i18n" / "en.json"
PUBLIC_SITE = PROJECT_ROOT / "tools" / "public_site"

API_LITERAL = re.compile(r"""[`'"](/api/[^`'"]+)[`'"]""")
LOCALE_QUERY = re.compile(r"\$\{localeQuery\([^}]+\)\}")
TEMPLATE_EXPR = re.compile(r"\$\{[^}]+\}")
PATH_PARAM = re.compile(r"\{[^}]+\}")

# Documented and intentionally unfixed. Path, field, and query stay separate.
RETRY_PATH = "/api/admin/requests/{}/retry"
MEDIA_PATHS = (
    "/api/submissions/{}/moments/{}/frame",
    "/api/submissions/{}/moments/{}/clip",
    "/api/me/submissions/{}/moments/{}/frame",
    "/api/me/submissions/{}/moments/{}/clip",
)


def _normalize_frontend_path(raw: str) -> str:
    value = LOCALE_QUERY.sub("", raw)
    value = value.split("?", 1)[0]
    value = TEMPLATE_EXPR.sub("{}", value)
    return value


def _normalize_openapi_path(path: str) -> str:
    return PATH_PARAM.sub("{}", path)


def frontend_api_paths() -> set[str]:
    """Return normalized `/api` paths used by the vendored UI client."""
    source = API_JS.read_text(encoding="utf-8")
    paths = {
        _normalize_frontend_path(match.group(1)) for match in API_LITERAL.finditer(source)
    }
    paths.update(MEDIA_PATHS)
    unexpected = sorted(path for path in paths if not path.startswith("/api/"))
    if unexpected:
        raise AssertionError(f"non-API frontend paths: {unexpected}")
    return paths


def _database_url() -> str:
    url = os.environ.get("PUBLIC_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("PUBLIC_DATABASE_URL is not set")
    return url


def _openapi_paths(tmp_path: Path) -> dict[str, dict]:
    url = _database_url()
    accounts = AccountStore(url)
    payments = PaymentStore(url)
    accounts.ensure_schema()
    payments.ensure_schema()
    settings = PublicSettings(
        root=tmp_path / "public",
        config_path=default_config_path(),
        static_dir=tmp_path / "no-dist",
        dev_mode=True,
        review_codes_enabled=True,
        worker_id="worker-test",
        public_base_url="http://coach.example",
        max_video_bytes=1000,
        database_url=url,
    )
    app = create_app(
        settings,
        accounts=accounts,
        payments=payments,
        verifier=lambda token: token == "ok",
        start_worker=False,
        run_command=lambda _argv: 0,
    )
    return app.openapi()["paths"]


def test_share_crawler_string_matches_vendored_english() -> None:
    payload = json.loads(EN_JSON.read_text(encoding="utf-8"))
    assert payload["share.match_coaching"] == MATCH_COACHING


def test_documented_resume_vision_mismatch_is_unchanged() -> None:
    detail = ADMIN_DETAIL.read_text(encoding="utf-8")
    assert "submission?.resume_vision" in detail
    backend_hits = [
        path.relative_to(PROJECT_ROOT).as_posix()
        for path in PUBLIC_SITE.rglob("*.py")
        if "resume_vision" in path.read_text(encoding="utf-8")
    ]
    assert backend_hits == []


def test_documented_media_refresh_mismatch_is_unchanged() -> None:
    helper = REVIEW_MOMENTS.read_text(encoding="utf-8")
    assert "?refresh=1" in helper


def test_frontend_paths_match_openapi_except_documented_retry(
    tmp_path: Path,
) -> None:
    openapi = _openapi_paths(tmp_path)
    openapi_normalized = {_normalize_openapi_path(path) for path in openapi}
    client_paths = frontend_api_paths()
    unmatched = sorted(client_paths - openapi_normalized)
    assert unmatched == [RETRY_PATH]
    assert RETRY_PATH not in openapi_normalized
    for path in MEDIA_PATHS:
        matching = [
            spec for raw, spec in openapi.items() if _normalize_openapi_path(raw) == path
        ]
        assert matching, path
        parameters = matching[0].get("get", {}).get("parameters", [])
        names = {item.get("name") for item in parameters}
        assert "refresh" not in names
