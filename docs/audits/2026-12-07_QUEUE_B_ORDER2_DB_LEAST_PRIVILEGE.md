# Queue B Order 2 — DB least-privilege role separation

Date: 2026-12-08  
**Order 2 residual status: In progress** (disposable proof done; production
credentials **not** changed)  
**Overall release: NO-GO**  
Do **not** revoke `SUPERUSER` from production `coach` until migrator/runtime
separation is cut over and rollback is rehearsed.

Passwords and connection URLs with secrets are **never** written in this file.

## 1) Inventory — application queries vs migrations

### Migration / DDL path (must use migrator role)

Triggered today by `ensure_schema` / SQL files (also at app startup via
`schema_bootstrap.ensure_public_schemas`):

| Module | DDL kinds |
|--------|-----------|
| `accounts.py` (+ `GUEST_SCHEMA`) | `CREATE TABLE` / `ALTER TABLE` / indexes for `users`, `sessions`, `email_tokens`, `coaching_history`, `feedback`, guest notice tables |
| `payments.py` | tables `analysis_price`, `submission_gates`, `price_events`, `account_upload_limit`; `CREATE OR REPLACE FUNCTION s3_new_public_reference()`; constraints/indexes |
| `vouchers.py` | `vouchers`, `voucher_redemptions`; FK onto `submission_gates` |
| `telemetry.py` | `job_runs`, `job_events` (`bigserial`), `llm_call_metrics`, `admin_audit_log` (`bigserial`); constraint churn |
| `worker_capacity.py` | `analysis_worker_capacity` |
| `report_store.py` | migrations `003` / `004` → `published_reports`, `published_assets` |
| `recording_store.py` | migrations `001` / `002` → `review_code_acquisitions`, `review_code_acquisition_events` (`GENERATED … IDENTITY`); `ALTER … retention_days` |

**Extensions:** application DDL does **not** `CREATE EXTENSION`. `gen_random_uuid()`
is used inside `s3_new_public_reference` (core in PostgreSQL 13+).

**Advisory locks:** `pg_advisory_xact_lock` during schema setup (migrator only).

### Runtime DML (must use runtime role)

Stores issue ordinary `SELECT` / `INSERT` / `UPDATE` / `DELETE` (and
`USAGE`/`SELECT` on identity/`bigserial` sequences) plus `EXECUTE` on
`s3_new_public_reference()` when defaults fire. Test-only `AccountStore.clear`
uses `TRUNCATE` (not required for production runtime).

Background worker and HTTP handlers share the same store classes and therefore
the same runtime URL (`PUBLIC_DATABASE_URL`).

## 2) Permission target

| Object class | Migrator (`coach_migrator`) | Runtime (`coach_app`) |
|--------------|-----------------------------|------------------------|
| Role attributes | `LOGIN`, **no** `SUPERUSER` / `CREATEROLE`; `CREATEDB` optional and **not** required | `LOGIN`, **no** `SUPERUSER` / `CREATEROLE` / `CREATEDB` |
| Schema `public` | `USAGE, CREATE` | `USAGE` only (`CREATE` revoked) |
| App tables (see `db_roles.APP_TABLES`) | **OWNER** | `SELECT, INSERT, UPDATE, DELETE` |
| Sequences | OWNER via table ownership | `USAGE, SELECT` |
| `s3_new_public_reference()` | OWNER | `EXECUTE` |
| Default privileges | For role migrator → grant DML/EXECUTE to runtime | — |
| `CREATE ROLE` / `DATABASE` / `EXTENSION` / arbitrary `CREATE TABLE` | Not required for steady-state migrate-in-public | **Must fail** |

## 3) Code wiring (working tree; not production-deployed)

| Piece | Purpose |
|-------|---------|
| `PUBLIC_MIGRATE_DATABASE_URL` | Optional; DDL / `ensure_schema` only |
| `PUBLIC_DATABASE_URL` | Runtime stores / worker |
| `PublicSettings.schema_database_url` | `migrate` or fallback to runtime URL (legacy single-role) |
| `schema_bootstrap.ensure_public_schemas` | One place for all DDL |
| `db_roles.py` | Role create/grant/ownership helpers; escalation probes |
| `tests/test_public_db_role_separation.py` | Disposable DB proof |

`.env.example` documents the split. **No production `.env` change in this pass.**

## 4) Disposable PostgreSQL verification

### 4a) Greenfield role split

Command: `pytest tests/test_public_db_role_separation.py` with a
superuser-capable URL confined to `coach_test*`.

Observed 2026-12-08 (local compose DB, disposable `coach_test_roles_*`):

| Check | Result |
|-------|--------|
| Migrator runs full `ensure_public_schemas` (incl. review-code migrations) | Pass |
| Both roles `rolsuper=false` | Pass |
| Runtime register / `set_price` / `set_capacity` | Pass |
| Runtime `CREATE ROLE` / `CREATE DATABASE` / `CREATE EXTENSION` / `CREATE TABLE` | Denied |
| Runtime `AccountStore.ensure_schema()` | Raises `psycopg.Error` |

### 4b) Production-like cutover rehearsal (existing ownership)

Command: `pytest tests/test_public_db_cutover_rehearsal.py`

This rehearsal intentionally starts as a **legacy superuser** stand-in (like
today’s production `coach`), creates tables/sequences/functions under that
owner, seeds rows, then cuts over:

1. Create `coach_migrator` + `coach_app` (non-superuser).
2. `REASSIGN OWNED BY legacy TO migrator` (tables **and** sequences/functions).
3. Apply the intended runtime grants (`grant_runtime_dml`).
4. Configure dual URLs; `ensure_public_schemas` via migrator.
5. Application stores use **only** the runtime URL.
6. Exercise register/price/gates (`s3_new_public_reference` default), telemetry
   job_events (identity/`bigserial` sequences), worker capacity.
7. Rollback: `revoke_runtime_dml` + `REASSIGN OWNED BY migrator TO legacy`.
8. Confirm seed + post-cutover data intact under legacy; runtime loses
   `SELECT` (grants not left half-applied); sequence USAGE cleared.

Observed 2026-12-08 (disposable `coach_test_cutover_*`): **Pass**.

Helpers added for rehearsal/rollback: `reassign_owned_by`,
`revoke_runtime_dml`, `app_table_owners`, `app_sequence_owners`,
`runtime_has_sequence_usage`.

Passwords used in the tests were ephemeral in-process secrets and were not
logged.

## 5) Production rollback (prepare before any credential cutover)

Do not apply until ops explicitly authorizes production cutover.

1. **Keep** the current superuser login (`coach`) enabled until after soak.
2. Before cutover: take a DB dump
   (`pg_dump -Fc`) and copy `/srv/www/s3-coaching/.env` to a dated
   `.env.bak-order2-db-…` (ops host only; not into git).
3. Cutover plan (high level): create `coach_migrator` + `coach_app`; migrate
   ownership + grants; set `PUBLIC_MIGRATE_DATABASE_URL` + runtime
   `PUBLIC_DATABASE_URL`; recreate app; confirm boot + CRUD; **only then**
   consider `NOSUPERUSER` / login disable on legacy `coach`.
4. **Rollback:** restore prior `.env` (single `PUBLIC_DATABASE_URL` as
   `coach`), `unset` migrate URL, `docker compose up -d --no-build --no-deps
   --force-recreate app`. If grants break the app mid-cutover, re-grant
   `SUPERUSER` to `coach` or reconnect app to `coach` before debugging.
5. Never publish role passwords in audit docs, chat logs, or tickets.

## 6) Explicit non-actions this pass

- Production `coach` still **superuser** (unchanged).
- No production role creates / password rotates.
- No `NOSUPERUSER` revoke on `coach`.
- App image / git commit / Queue B Orders 3–5 still unauthorized.
