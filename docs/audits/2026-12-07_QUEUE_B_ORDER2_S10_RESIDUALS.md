# Queue B Order 2 — S10 operational residuals

Date: 2026-12-08 (started after Order 1 close)  
Host: `debian-4gb-hel1-1` (`62.238.8.101`)  
Access: `ssh -o IdentitiesOnly=yes -i ~/programming/keys/hetzner root@62.238.8.101`  
**Order 2 status: Open**  
**Overall release: NO-GO**  
App-level S10 remains **Accepted CLOSED** (not reopened).  
Commit / deploy / production authorization: **not granted**.  
**Vocabulary:** Accepted ≠ Applied ≠ Deployed —
`2026-12-08_QUEUE_B_THREE_STATE_VOCABULARY.md`.

## Residual tracker

| Residual | Live finding (2026-12-08T01:59Z) | Status |
|----------|----------------------------------|--------|
| Edge body budgets (small JSON/webhook; media R2-direct) | Was `client_max_body_size 800M` on both coaching TLS servers | **Corrected** → `1m`; 413 probe pass |
| **Edge JSON request budgets** (covers unwired app `json_body_max_bytes`) | Same edge `1m` ceiling now applies; app `json_body_max_bytes` still unwired middleware | **Partial** — edge done; app wiring remains accepted-out-of-scope / Deployed=No |
| Egress ACL | Prod ACL applied; Cursor U1 Option A **verified** (live `api.cursor.com`/`api2.cursor.sh`; origin hosts retained). See `QUEUE_B_ORDER2_CURSOR_U1_DISPOSITION.md` | **Done** |
| DB least privilege | Steps 1–7 done (roles/ownership/grants). App still on legacy `coach` — env flip blocked until dual-URL image. Auth signed | **Partial** |
| Container UID / resource ceilings | `user=10001:10001`, mem 1536m, cpus 1.5, pids 512; `/api/config` 200 | **Done** |

## Edge body / JSON budget correction

| Field | Value |
|-------|-------|
| File | `/srv/www/textroute/infra/nginx/local.d/s3-coaching.conf` |
| Backup | `s3-coaching.conf.bak-order2-20261208T015919Z` |
| Change | `client_max_body_size 800M` → `1m` (2 server blocks: legacy host `/api/` and `s3-coach.com` `/`) |
| Activate | `nginx -t` + `nginx -s reload` in `textroute-nginx-1` |
| Rationale | Production media is direct-to-R2; `/api/dev-upload` is not registered when storage is R2. Multi-hundred-MB proxy bodies into the app violated the S10 ops checklist. `1m` covers control-plane JSON and Stripe webhook (app default 256 KiB) with headroom. |

### Reverify probes

| Probe | Result |
|-------|--------|
| `POST` ~1.5 MiB body to `https://127.0.0.1/api/config` (Host `s3-coach.com`) | **413** Request Entity Too Large (nginx) |
| `GET /api/config` | **200** |
| `POST /api/funnel/page-view` small JSON | **200** `{"recorded":true}` |
| Mounted conf `client_max_body_size` | `1m` at lines 28 and 64 |

## Inventory notes (uncorrected residuals)

### Egress

- Host filter FORWARD default DROP with Docker isolation only.
- No destination allowlist applied on **production**.
- Disposable Phase 3 in isolated DinD: **REHEARSAL_PASS** (V1–V9, LKG, R1–R5);
  Phase 4 review **ACCEPT**. Production apply requires a separate signed
  authorization + live inventory (Cursor U1 still OPEN for LLM lock claims).

### DB

```text
coach|t|t|t|t   -- rolsuper, rolcreaterole, rolcreatedb, rolcanlogin
```

Runtime login is the same powerful role used historically for migrations.
Password is non-`coach` (Order 1 / S10 in-app reject of literal `coach` already
satisfied for that sub-check). Least-privilege split remains Open.

### Runtime UID / ceilings

```text
User= (image default) → id inside container: uid=0(root)
Memory=0 NanoCpus=0 PidsLimit unset
```

No compose `user:` / `mem_limit` / `cpus` / `pids_limit`.

## App settings observed (non-secret)

| Variable | Running value |
|----------|---------------|
| `PUBLIC_TRUST_PROXY` | `1` |
| `PUBLIC_TRUSTED_PROXIES` | `172.19.0.2/32` |
| `PUBLIC_STRIPE_WEBHOOK_MAX_BYTES` | unset (code default 256 KiB) |
| `PUBLIC_JSON_BODY_MAX_BYTES` | unset (code default 64 KiB; **not** middleware-wired) |

## Governance

- Order 2 stays **Open** until remaining residuals are closed **or** an
  explicit ops decision records them as time-bounded exceptions with expiry.
- Completing Order 2 does **not** authorize commit, deployment, or production
  enablement (Orders 3–5).
