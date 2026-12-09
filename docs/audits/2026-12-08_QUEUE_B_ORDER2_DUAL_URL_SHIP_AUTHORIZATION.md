# Authorization request — Dual-URL image ship + DB steps 8–10

Date: 2026-12-08  
Status: **APPROVED — narrow ops-only** — Kenji Kahara (chat 2026-12-08:
recommended next move / dual-URL sequence). Does **not** authorize Orders 3–5
or the full Accepted ship set.

Vocabulary: Accepted / Applied / Deployed —
[2026-12-08_QUEUE_B_THREE_STATE_VOCABULARY.md](2026-12-08_QUEUE_B_THREE_STATE_VOCABULARY.md).

Checklist: [2026-12-08_QUEUE_B_ORDER2_DUAL_URL_SHIP_CHECKLIST.md](2026-12-08_QUEUE_B_ORDER2_DUAL_URL_SHIP_CHECKLIST.md).  
DB cutover auth (steps 1–7 Applied): [2026-12-07_QUEUE_B_ORDER2_DB_CUTOVER_AUTHORIZATION.md](2026-12-07_QUEUE_B_ORDER2_DB_CUTOVER_AUTHORIZATION.md).

---

## What this asks for

| In scope if approved | Still out of scope unless separately granted |
|----------------------|-----------------------------------------------|
| Build/activate an image that includes dual-URL wiring (`PUBLIC_MIGRATE_DATABASE_URL` / `schema_database_url`) on `debian-4gb-hel1-1` | Full Accepted ship set (S1–S11, R1–R2, C1, C4, …) unless Order 3–5 also signed |
| Host compose: stop hardcoding `PUBLIC_DATABASE_URL` to `coach` | Stripping `SUPERUSER` from legacy `coach` (soak sign-off later) |
| `.env` flip: runtime=`coach_app`, migrate=`coach_migrator` (steps 8–10) | Full Accepted ship set without Orders 3–5 |
| Writable `HOME` for non-root Cursor SDK | Claiming LLM egress “locked forever” |
| Verify startup, pg_stat_activity usernames, `/api/config`, rollback drill | Git push / GitHub release rituals beyond what ops requires for this host build |

Passwords stay on the host secret path only.

---

## Success criteria (Deployed)

- Running image loads `PUBLIC_MIGRATE_DATABASE_URL` and uses it for DDL only.  
- Runtime stores connect as **`coach_app`** (no `coach` in app backends).  
- `/api/config` 200; smoke read paths OK.  
- Documented in Order 2 execution log as **Deployed** for dual-URL transition.  
- Orders 3–5 remain whatever the signer set (this auth may be narrow ops-only
  or combined with Order 3–4 — signer must state which).

---

## Sign-off

| Role | Name | Date | Decision |
|------|------|------|----------|
| Ops / release (authorize dual-URL ship + DB 8–10) | Kenji Kahara | 2026-12-08 | **Approve narrow ops-only** |
| Scope note (required if Approve) | dual-URL image + compose URL/.env flip + HOME for uid 10001; **not** Orders 3–5 full ship | | |

Unsigned ⇒ **no image activate, no env flip**.
