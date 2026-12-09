# Independent review — DB least-privilege (Order 2 residual)

Date: 2026-12-08  
Reviewer: independent read-only pass against the working tree + disposable
Postgres evidence (no production SSH, no role/credential changes).  
Scope: design, helpers, dual-URL wiring, greenfield proof, cutover rehearsal.  
Out of scope: production cutover execution; Orders 3–5 ship authorization.

**Decision: ACCEPT**

The disposable cutover rehearsal and supporting wiring meet the acceptance
criteria for proceeding to a **separate** production cutover authorization
request. Residual Low/Info findings belong in the cutover runbook; they do
**not** reopen Accepted S10 app remediation and do **not** authorize
production credential changes by themselves.

Production `coach` remains untouched. Overall release remains **NO-GO**.

---

## Acceptance criteria

| # | Criterion | Verdict |
|---|-----------|---------|
| 1 | Ownership: existing tables/sequences/relevant objects → migrator | **Met** (cutover path) |
| 2 | Sequences: runtime limited to what ops need | **Met** with Low note |
| 3 | Functions: `EXECUTE` only as needed, incl. `s3_new_public_reference` | **Met** with Info note |
| 4 | Dual URLs: startup / bootstrap / failure behavior | **Met** with Low note |
| 5 | Rollback: ownership + grants → legacy; data intact | **Met** |
| 6 | Repeatability: no privilege accumulation / half-applied state | **Met** with Low note |

---

## Test evidence (re-run 2026-12-08 for this review)

```text
pytest tests/test_public_db_cutover_rehearsal.py \
       tests/test_public_db_role_separation.py
→ 2 passed
```

Local disposable DBs only (`coach_test_cutover_*`, `coach_test_roles_*`).
Passwords ephemeral; not recorded here.

| Suite | What it proves |
|-------|----------------|
| `test_public_db_cutover_rehearsal.py` | Legacy-owned schema+sequences → `REASSIGN OWNED` → grants → dual-URL migrator bootstrap + runtime CRUD/telemetry/gates → revoke+reassign rollback with data preserved and runtime `SELECT` denied |
| `test_public_db_role_separation.py` | Greenfield migrator DDL; runtime non-superuser; escalation probes denied; runtime `ensure_schema` fails |

Artifacts reviewed: `tools/public_site/db_roles.py`, `schema_bootstrap.py`,
`settings.py` (`schema_database_url` / `PUBLIC_MIGRATE_DATABASE_URL`),
`app.py` startup wiring, CLI `ensure_public_schemas` call sites,
`docs/audits/2026-12-07_QUEUE_B_ORDER2_DB_LEAST_PRIVILEGE.md`.

---

## Findings by severity

### Medium

None that block ACCEPT.

### Low

| ID | Finding | Disposition |
|----|---------|-------------|
| L1 | `reassign_app_ownership` does **not** move sequences; greenfield test still calls it. Production cutover **must** use `reassign_owned_by` (as the rehearsal does), or sequences can remain owned by legacy `coach`. | Runbook mandate; do not use table-only helper for prod cutover |
| L2 | Runtime sequence grant is `USAGE, SELECT` on **all** sequences in `public`, not an allowlist. Adequate for a dedicated app DB; slightly broader than “identity nextval only.” | Accept for single-DB deploy; optional harden later |
| L3 | Dual-URL behavior is proven at store/`ensure_public_schemas` level; no dedicated `create_app(...)` integration test with split URLs. Wiring review shows schema URL for DDL and `database_url` for stores. | Accept; optional follow-up test |
| L4 | Env-only rollback (restore old `.env`, recreate app) **without** `revoke_runtime_dml` + ownership reassign leaves unused role grants in the catalog. Rehearsal’s full rollback clears them. | Cutover auth must require grant/ownership rollback steps, not env flip alone |
| L5 | No automated “interrupt after REASSIGN, before GRANT” recovery drill. Operators must treat cutover as a short maintenance window with checklist ordering. | Runbook sequencing |

### Info

| ID | Finding |
|----|---------|
| I1 | Explicit `EXECUTE` is granted only for `s3_new_public_reference`; default privileges also grant future functions’ `EXECUTE` to runtime when created by migrator — intentional for schema evolution. |
| I2 | `AccountStore.clear` (`TRUNCATE`) is test-oriented and correctly unavailable to runtime under DML-only grants. |
| I3 | Legacy single-URL mode (`PUBLIC_MIGRATE_DATABASE_URL` unset) remains supported via `schema_database_url` fallback — required until cutover. |
| I4 | Production credentials, role creation, and live config were **not** modified during design, rehearsal, or this review. |

---

## Criterion notes

### 1) Ownership

Cutover rehearsal asserts every inventoried app table and every `public`
sequence moves from legacy → migrator via `REASSIGN OWNED BY`, then back on
rollback. That is the correct production mechanism (L1).

### 2) Sequences

Runtime receives `USAGE, SELECT` (not `UPDATE`/`OWN`). Rehearsal confirms
`has_sequence_privilege(..., USAGE)` true after cutover and false after
rollback, and that telemetry `job_events` inserts work under runtime (L2).

### 3) Functions

Gate inserts under runtime populate `public_reference` via
`s3_new_public_reference()` default — functional proof of `EXECUTE`. Escalation
probes deny `CREATE` of new routines’ prerequisites (`CREATE TABLE` / role /
extension) (I1).

### 4) Dual URLs

`PublicSettings.schema_database_url` selects migrator when set; `create_app`
and CLI admin paths call `ensure_public_schemas` on that URL and construct
stores with `PUBLIC_DATABASE_URL`. Runtime `ensure_schema` fails after split
(L3).

### 5) Rollback

Rehearsal preserves seed + post-cutover rows under legacy after
`revoke_runtime_dml` + `REASSIGN OWNED` back; runtime loses table `SELECT`
(L4).

### 6) Repeatability

Grants/reassigns are idempotent PostgreSQL operations; rehearsal leaves no
runtime privileges after full rollback. Interrupted partial cutover is an
ops sequencing concern (L5), not a silent privilege accumulator in the happy
path.

---

## Decision

| Axis | Result |
|------|--------|
| Design + disposable evidence | **ACCEPT** |
| Order 2 DB residual checklist row | Remains **In progress** until production cutover is authorized and completed (or explicitly excepted) |
| Production credential / role changes | **Not authorized by this ACCEPT** |
| Commit / deploy / production enablement (Orders 3–5) | **Still No** |

Next artifact after ACCEPT: separate production cutover authorization request
(`docs/audits/2026-12-07_QUEUE_B_ORDER2_DB_CUTOVER_AUTHORIZATION.md`) with
rollback steps and approval boundaries.
