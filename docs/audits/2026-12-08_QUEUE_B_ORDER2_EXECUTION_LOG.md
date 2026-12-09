# Queue B Order 2 — execution log (2026-12-08)

Ops approval: chat “get done” + recommended sequence (Kenji Kahara).  
Overall release: **NO-GO**. Orders 3–5 (commit/deploy/production ship set): **not** granted.

**Three-state vocabulary (mandatory):**
[2026-12-08_QUEUE_B_THREE_STATE_VOCABULARY.md](2026-12-08_QUEUE_B_THREE_STATE_VOCABULARY.md)
— **Accepted** ≠ **Applied** ≠ **Deployed**.

---

## 1) DB least privilege

| Item | Result |
|------|--------|
| Cutover auth | **Signed** — `QUEUE_B_ORDER2_DB_CUTOVER_AUTHORIZATION.md` |
| Same-day disposable rehearsal | **2 passed** (`test_public_db_cutover_rehearsal`, `test_public_db_role_separation`) |
| Backup | `/root/s3-coach-backups/order2-db-20261208T232512Z/` (`coach.dump` + `.env` bak) |
| Roles | `coach_migrator`, `coach_app` — both `rolsuper=f` |
| Ownership | All 24 public app tables + 4 sequences + `s3_new_public_reference` → `coach_migrator` (targeted ALTER; blanket `REASSIGN OWNED BY coach` blocked by catalog ownership) |
| Grants | Runtime DML / sequence USAGE / EXECUTE + default privileges |
| Verify | `coach_app` connects + reads `users`; `CREATE TABLE` denied; migrator can CREATE; `/api/config` 200 |
| Legacy `coach` | Still **SUPERUSER** (intentional soak; optional later `NOSUPERUSER`/`NOLOGIN`) |
| App env flip (steps 8–10) | **Deployed** — see §4 dual-URL |

**Residual status:** Closed for Order 2 runtime path — app uses `coach_app` / `coach_migrator`. Legacy `coach` retained as SUPERUSER until separate soak sign-off.

Secrets: `/root/s3-coach-secrets/order2-db-roles-*.env` (host-only; not in git/chat).

---

## 2) Container hardening

| Item | Result |
|------|--------|
| UID | `user: "10001:10001"`; process `uid=10001` |
| Volume | `chown -R 10001:10001` on `s3-coaching_coaching-data`; write probe OK |
| Ceilings | `mem_limit=1536m`, `cpus=1.5`, `pids_limit=512` (inspect confirmed) |
| HOME | `HOME=/data/public` (compose + Dockerfile overlay); write probe OK under uid 10001 |
| Startup | Uvicorn up; `/api/config` **200** |
| Compose backup | `docker-compose.yml.bak-order2-uid-*` on host |

---

## 3) Production egress

| Item | Result |
|------|--------|
| Prod apply auth | **Signed** — `QUEUE_B_ORDER2_EGRESS_PROD_APPLY_AUTHORIZATION.md` |
| Applied | H1 fail-closed `DOCKER-USER` + ipsets; LKG `/var/lib/s3coach-egress/lkg` |
| WAN_OIF | `eth0` |
| IPv6 | disable mode (coaching nets `EnableIPv6=false`) |
| Probes | V1 Stripe TCP OK; V2 `8.8.8.8:443` Timeout (deny); V4 podcast exempt OK; V5 DB OK; site `/api/config` 200 |
| Cursor / LLM | Option A **complete**: live `Agent.prompt` → `api.cursor.com` + `api2.cursor.sh` (pcap). Origin SDK hosts added+retained. Claim: allowlisted to observed (+retained SDK) hosts — **not** locked forever. See `QUEUE_B_ORDER2_CURSOR_U1_DISPOSITION.md` |

Backup: `/root/s3-coach-backups/order2-egress-20261208T232626Z/`.

---

## 4) Dual-URL image + DB steps 8–10

| Item | Result |
|------|--------|
| Ship auth | **Signed narrow ops-only** — `QUEUE_B_ORDER2_DUAL_URL_SHIP_AUTHORIZATION.md` (not Orders 3–5) |
| Image | `s3-coaching-app:dual-url-latest` (`607ca4642366`) — surgical overlay on prod base (settings / app / schema_bootstrap / CLI / HOME) |
| Non-root + HOME | `uid=10001`; `HOME=/data/public`; home write probe OK |
| Activate | Compose image → `dual-url-latest`; recreate app under auth |
| Env flip | `PUBLIC_DATABASE_URL` → `coach_app`; `PUBLIC_MIGRATE_DATABASE_URL` → `coach_migrator` (usernames only logged); `.env.bak-dual-url-activate-*` on host |
| Wiring in image | `tools/public_site`: stores use `database_url`; DDL via `schema_database_url` → migrator when set |
| Verify | `/api/config` **200**; `root` **200**; `psycopg` as `coach_app` reads `users`; migrator connects; `pg_stat_activity` shows `coach_app` backends (monitoring `coach` psql only) |
| Rollback tag retained | `s3-coaching-app:rollback-pre-dual-url` |

**State:** dual-URL + DB 8–10 → **Deployed** (ops host). Code delta remains host/surgical until Orders 3–5 for the Accepted ship set.

---

## Three-state snapshot (post dual-URL activate)

| Work | Accepted | Applied | Deployed |
|------|----------|---------|----------|
| DB steps 1–7 | Yes | **Yes** | n/a |
| Dual-URL app + DB 8–10 | Yes (narrow ops) | **Yes** (host image + `.env`) | **Yes** |
| UID / ceilings (compose) | — | **Yes** | Image runs as 10001; Dockerfile `USER` still optional residual |
| Egress ACL | Yes | **Yes** | n/a |
| Cursor U1 Option A | Yes (procedure) | **Yes** (hosts Applied) | Verified tool-less call; not “forever locked” |

## Still open (not Order 2 blockers)

1. Optional soak: legacy `coach` → `NOSUPERUSER` / `NOLOGIN` (separate auth).  
2. Optional: Dockerfile `USER` in Accepted tree; egress refresh timer.  
3. **Orders 3–5** for the Accepted ship set (commit / deploy / production ship) — **not** granted.
