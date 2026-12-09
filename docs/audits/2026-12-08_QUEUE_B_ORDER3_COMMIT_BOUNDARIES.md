# Order 3 — Commit A/B/C boundary confirmation (final)

Date: 2026-12-08  
Base: `f0a8e72510ba5a6c49785e704c05eb58b94fff5f`  
Mode: Prep confirmation — **no commit until Order 3 auth**.

R2: **DEFER Deployed** —
[2026-12-08_QUEUE_B_ORDER3_R2_DISPOSITION.md](2026-12-08_QUEUE_B_ORDER3_R2_DISPOSITION.md).

---

## Verdict

| Commit | Authorized-only? |
|--------|------------------|
| **A** public-site / dual-URL / S8 UI / S9 / F1–F2 fixes | **Yes** |
| **B** C1 CI + C4 license/docs | **Yes** |
| **C** audit ledgers / Order 2–3 prep | **Yes** |

**Excluded:** tower score fusion; all `src/.../vision/**` WT; FR/ES packs;
`configs/default.yaml`; `docs/engineering/FEATURE_STATUS.md` + `TOWER_*`;
**`src/splatoon3_ai_coach/config/models.py`**; deferred P/C implementations.

---

## Commit A — include

```
.env.example
Dockerfile
docker-compose.yml
src/splatoon3_ai_coach/cli/public_site.py
tools/public_site/accounts.py
tools/public_site/admin_alerts.py
tools/public_site/app.py
tools/public_site/contact.py
tools/public_site/db_roles.py
tools/public_site/errors.py
tools/public_site/legacy_share_migration.py
tools/public_site/limits.py
tools/public_site/mail.py
tools/public_site/media_probe.py
tools/public_site/models.py
tools/public_site/notices.py
tools/public_site/payments.py
tools/public_site/recording_publish.py
tools/public_site/recording_routes.py
tools/public_site/recording_service.py
tools/public_site/recording_store.py
tools/public_site/request_limits.py
tools/public_site/schema_bootstrap.py
tools/public_site/service.py
tools/public_site/settings.py
tools/public_site/storage.py
tools/public_site/store.py
tools/public_site/worker.py
tests/test_public_abuse.py
tests/test_public_abuse_controls.py
tests/test_public_account_atomicity.py
tests/test_public_accounts.py
tests/test_public_auth_throttle.py
tests/test_public_db_cutover_rehearsal.py
tests/test_public_db_role_separation.py
tests/test_public_expiry_identity.py
tests/test_public_ingress_hardening.py
tests/test_public_legacy_share_migration.py
tests/test_public_payments.py
tests/test_public_recordings.py
tests/test_public_share_f5_f6.py
tests/test_public_share_primary_hash_guard.py
tests/test_public_smtp_tls.py
tests/test_public_storage.py
tests/test_public_subprocess_bounds.py
tests/test_public_upload_binding.py
web/public/package-lock.json
web/public/src/api.js
web/public/src/pages/Review.jsx
web/vmv/package-lock.json
```

F1/F2 deltas in this commit: `tests/test_public_recordings.py` (webhook contract),
`tools/public_site/app.py` + `storage.py` (grant-bounded local PUT),
`tests/test_public_ingress_hardening.py` (grant-bound 413 proof).

---

## Commit B — include

```
.github/workflows/ci.yml
AGENTS.md
CONTRIBUTING.md
LICENSE
README.md
SECURITY.md
docs/follow-ups/retention-deletion.md
pyproject.toml
tests/conftest.py
tests/map_ink_reference/f11/test_f11_guard.py
```

---

## Commit C — include

```
docs/audits/
```

---

## Explicit exclude (must stay unstaged)

```
calibration/tower_control/**
configs/default.yaml
docs/engineering/FEATURE_STATUS.md
docs/engineering/TOWER_*
src/splatoon3_ai_coach/config/models.py
src/splatoon3_ai_coach/vision/**
tests/fixtures/tower_control/**
tests/test_tower_*
```

Boundary check: after staging A–C, `git diff --cached --name-only` must not list
any exclude path.
