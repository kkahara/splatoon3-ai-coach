# Authorization request — Production DB least-privilege cutover

Date: 2026-12-08  
Prerequisite: **ACCEPT** in
`docs/audits/2026-12-07_QUEUE_B_ORDER2_DB_LEAST_PRIVILEGE_REVIEW.md`  
Status: **APPROVED** — ops signed 2026-12-08 (chat: “get done” + recommended
sequence). Execution may proceed under the boundaries below.  
**Activation constraint:** production image `861ea459…` does **not** implement
`PUBLIC_MIGRATE_DATABASE_URL` / `schema_database_url`; it calls `ensure_schema`
on `PUBLIC_DATABASE_URL` only. Therefore steps **1–7** (roles/ownership/grants)
may run while the app still uses legacy `coach`. Steps **8–10** (env flip to
`coach_app` + recreate) are **blocked** until a dual-URL-capable image is
deployed under a separate ship authorization (or an explicit override).

This request asks only for authorization to change **PostgreSQL roles /
grants / ownership** and **`PUBLIC_DATABASE_URL` /
`PUBLIC_MIGRATE_DATABASE_URL`** on the production host. It does **not**
authorize git commit, application image deploy, or production enablement of
the Accepted ship set (Queue B Orders 3–5 remain Open / No).

Passwords must never appear in chat, tickets, or audit docs. Generate and
store them only in the host secret path ops already uses for `.env`.

---

## Approval boundaries

| In scope (if approved) | Out of scope (still forbidden) |
|------------------------|--------------------------------|
| Create login roles `coach_migrator` and `coach_app` (NOSUPERUSER) | Committing the working tree |
| `REASSIGN OWNED BY coach TO coach_migrator` in DB `coach` | Building/pushing a new app image |
| `grant_runtime_dml` / schema USAGE+CREATE for migrator | Stripping `SUPERUSER` from `coach` in the **same** step as first cutover (soak first) |
| Set `PUBLIC_MIGRATE_DATABASE_URL` + point `PUBLIC_DATABASE_URL` at `coach_app` | Changing nginx, R2, Stripe, or other secrets |
| Recreate `s3-coaching-web` to load env | Queue B Orders 3–5 |
| Documented rollback of env **and** grants/ownership | Disabling legacy `coach` login before soak sign-off |

**Mandatory helper:** use `reassign_owned_by` (or equivalent SQL
`REASSIGN OWNED BY …`), **not** `reassign_app_ownership` alone (review L1).

---

## Preconditions (checklist)

- [x] Independent review ACCEPT recorded.
- [x] Maintenance window agreed; brief write pause acceptable (compose recreate).
- [ ] Fresh `pg_dump -Fc` of production `coach` stored off the app volume. *(at execute)*
- [ ] Copy `/srv/www/s3-coaching/.env` → dated `.env.bak-order2-db-…` on host only. *(at execute)*
- [x] Confirm running image still boots with **current** single `coach` URL (known-good).
- [x] SSH via `/Users/kenjikahara/programming/keys/hetzner` (or equivalent ops key) only.
- [x] Rollback steps below rehearsed on disposable cutover test the same day.

---

## Cutover steps (execute only after signature)

1. **Backup** dump + `.env` copy (preconditions).
2. **Create roles** `coach_migrator` / `coach_app` with strong passwords (no log echo);
   `NOSUPERUSER NOCREATEROLE NOCREATEDB`; `GRANT CONNECT` on DB `coach`.
3. **Schema privileges:** `GRANT USAGE, CREATE ON SCHEMA public TO coach_migrator`;
   `GRANT USAGE ON SCHEMA public TO coach_app`; `REVOKE CREATE … FROM coach_app`.
4. **Ownership:** `REASSIGN OWNED BY coach TO coach_migrator` connected to DB `coach`.
5. **Verify ownership:** all `db_roles.APP_TABLES` present and owned by
   `coach_migrator`; all `public` sequences owned by `coach_migrator`.
6. **Grants:** apply the same grants as `grant_runtime_dml(admin, migrator, runtime)`
   (tables SIUD; sequences USAGE+SELECT; `EXECUTE` on `s3_new_public_reference`;
   default privileges for migrator→app).
7. **Verify privileges:** `has_sequence_privilege('coach_app', seq, 'USAGE')` true;
   `coach_app` cannot `CREATE TABLE` / `CREATE ROLE`.
8. **Env:** set `PUBLIC_MIGRATE_DATABASE_URL` to migrator URL; set
   `PUBLIC_DATABASE_URL` to `coach_app` URL; keep other knobs unchanged.
9. **Activate:** `docker compose up -d --no-build --no-deps --force-recreate app`
   in `/srv/www/s3-coaching`.
10. **Soak checks:** `/api/config` 200; one admin or synthetic read path; confirm
    container env shows split URLs (names only); app logs show clean startup
    (schema bootstrap via migrator).
11. **Do not** `NOSUPERUSER` or `NOLOGIN` on legacy `coach` until a later,
    separately approved soak sign-off.

---

## Rollback steps (full — env alone is insufficient)

Trigger: boot failure, auth errors, missing sequence privileges, or any doubt.

1. Restore `.env` from the pre-cutover backup (single `PUBLIC_DATABASE_URL=coach…`;
   remove or empty `PUBLIC_MIGRATE_DATABASE_URL`).
2. As a privileged DB session on `coach`:
   - `revoke_runtime_dml` equivalent for `coach_app`
   - `REASSIGN OWNED BY coach_migrator TO coach`
3. Recreate app: `docker compose up -d --no-build --no-deps --force-recreate app`.
4. Verify `/api/config` 200 and spot-check gates/users counts unchanged vs dump
   expectations.
5. Leave `coach_migrator` / `coach_app` roles in place (disabled use) or drop only
   after confirming no ownership remains — optional cleanup, separate decision.

Data must not be dropped. Rollback restores **access model**, not a destructive
schema reset.

---

## Success criteria

- App runs with `PUBLIC_DATABASE_URL` as `coach_app` and migrate URL as
  `coach_migrator`.
- Migrator owns app tables + sequences; runtime has DML/`USAGE`/`EXECUTE` only.
- Runtime cannot create roles, databases, extensions, or tables.
- Legacy `coach` still usable for emergency rollback until soak sign-off.
- This cutover recorded in `QUEUE_B_ORDER2_S10_RESIDUALS.md` / least-privilege
  doc; Order 2 DB residual may move to Done only after soak, still without
  Orders 3–5.

---

## Sign-off

| Role | Name | Date | Decision |
|------|------|------|----------|
| Ops (authorize cutover) | Kenji Kahara | 2026-12-08 | **Approve** (steps 1–7 now; 8–10 after dual-URL image) |
| Ops (confirm soak; optional later `coach` deprivilege) | __________________ | __________ | Approve / Defer / Reject |

Rejected or unsigned ⇒ **no production DB changes**.  
Signed approve ⇒ steps 1–7 authorized; steps 8–10 remain gated on dual-URL image.
