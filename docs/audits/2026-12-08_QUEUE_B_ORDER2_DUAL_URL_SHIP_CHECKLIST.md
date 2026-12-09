# Dual-URL application image — prepare + ship checklist

Date: 2026-12-08  
**Status: Deployed (narrow ops)** — auth signed; surgical image activated;
DB steps 8–10 env flip verified. Orders 3–5 still not granted.  
Vocabulary: [2026-12-08_QUEUE_B_THREE_STATE_VOCABULARY.md](2026-12-08_QUEUE_B_THREE_STATE_VOCABULARY.md)

Prerequisite Applied: DB steps 1–7 (`coach_migrator` / `coach_app` + grants).  
Deployed evidence: execution log §4 (`s3-coaching-app:dual-url-latest`,
`coach_app` / `coach_migrator` usernames, `/api/config` 200).

---

## 1) Prepare (working tree — this pass)

| Check | Evidence |
|-------|----------|
| Runtime stores use `settings.database_url` only | `app.py` wiring after `ensure_public_schemas` |
| DDL uses `settings.schema_database_url` (= migrator when set) | `settings.py`, `schema_bootstrap.py`, CLI `public_site.py` |
| Env: `PUBLIC_DATABASE_URL` + optional `PUBLIC_MIGRATE_DATABASE_URL` | `.env.example` |
| Compose must **not** hardcode `coach` URL over `.env` | Repo `docker-compose.yml` (patched 2026-12-08) |
| Disposable greenfield + cutover tests | `tests/test_public_db_role_separation.py`, `tests/test_public_db_cutover_rehearsal.py` |

### Prepare verification commands (local)

```bash
PYTHONPATH=src:tools:. PUBLIC_DATABASE_URL='postgresql://coach:…@127.0.0.1:5432/coach_test' \
  .venv/bin/python -m pytest \
  tests/test_public_db_role_separation.py \
  tests/test_public_db_cutover_rehearsal.py -q
```

Startup / reconnect / rollback behavior is covered by the cutover rehearsal
(dual URL → runtime CRUD → revoke+reassign rollback).

---

## 2) Ship authorization

**Signed narrow ops-only** —
[2026-12-08_QUEUE_B_ORDER2_DUAL_URL_SHIP_AUTHORIZATION.md](2026-12-08_QUEUE_B_ORDER2_DUAL_URL_SHIP_AUTHORIZATION.md).  
Does **not** authorize Orders 3–5 / full Accepted ship set.

---

## 3) Deployed — DB steps 8–10 (completed 2026-12-08)

| Step | Evidence |
|------|----------|
| `.env` backup | `/srv/www/s3-coaching/.env.bak-dual-url-activate-*` |
| Migrator URL | `PUBLIC_MIGRATE_DATABASE_URL` user=`coach_migrator` |
| App URL | `PUBLIC_DATABASE_URL` user=`coach_app` |
| Compose | image `s3-coaching-app:dual-url-latest`; no hardcoded `coach` URL |
| Recreate | `docker compose up -d --no-build --no-deps --force-recreate app` |
| Verify | `/api/config` 200; `coach_app` read `users`; `pg_stat_activity` shows `coach_app` (monitoring `coach` psql only) |
| Soak residual | Legacy `coach` still SUPERUSER until separate auth |

Rollback: restore `.env` + tag `s3-coaching-app:rollback-pre-dual-url`; recreate app;
full grant rollback per cutover auth §Rollback if needed.
