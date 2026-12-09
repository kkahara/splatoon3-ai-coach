# Queue B Order 3 — Release preparation (read-only)

Date: 2026-12-08  
Mode: **Preparation only.** No commit, no image activation, no production
deploy, no DB changes, no deferred-finding edits, no Queue A reopen.

**Overall release: NO-GO**  
**Orders 3–5: unsigned**  
Base ref: `main` @ `f0a8e72510ba5a6c49785e704c05eb58b94fff5f`  
(“Retire unused vision config fields and record post-audit follow-ups.”)

Vocabulary: [2026-12-08_QUEUE_B_THREE_STATE_VOCABULARY.md](2026-12-08_QUEUE_B_THREE_STATE_VOCABULARY.md)  
Controlling checklist: [2026-12-07_QUEUE_B_PREREQUISITES.md](2026-12-07_QUEUE_B_PREREQUISITES.md)  
Acceptance ledger: [2026-12-07_FULL_AUDIT_REMEDIATION_STATUS.md](2026-12-07_FULL_AUDIT_REMEDIATION_STATUS.md)

**STOP for review before Order 3 execution.**

---

## 0) Order 2 posture (input to this prep)

Order 2 **runtime path CLOSED** (ops verified 2026-12-08):

| Fact | Evidence |
|------|----------|
| Dual-URL image | `s3-coaching-app:dual-url-latest` / `607ca4642366` |
| Runtime UID | `10001` |
| Writable HOME | `/data/public` |
| DB identities | runtime `coach_app`; migrate `coach_migrator` |
| Health | `/api/config` 200; `coach_app` reads `users`; `pg_stat_activity` shows `coach_app` |

That closes the **ops residual** for dual-URL + DB 8–10. It does **not**:

- Commit the Accepted ship set into git  
- Deploy the full Accepted ship set (prod runs a **surgical overlay**, not the
  full working-tree remediations)  
- Authorize Orders 3–5  

Optional Order 2 leftovers (not Order 3 blockers): legacy `coach` still
SUPERUSER; Dockerfile still lacks `USER` (compose `user:` Applied); app
`json_body_max_bytes` remains unwired (Accepted S10 residual; edge `1m` Applied).

---

## 1) Accepted ship-set inventory (three-state)

Accepted ship set (per Queue B): **S1–S10, R1–R2, C1, C4** (S8 if shipping
shares — yes, in tree; **S11** scope-only).  
**P1–P5, C2, C3, C5** are **not** Accepted; require exception packets or
triggered remediation (none signed).

| ID | Accepted | Committed (git) | Applied (prod infra) | Deployed (matching app release) | Notes |
|----|----------|-----------------|----------------------|----------------------------------|-------|
| S1 | Yes CLOSED | **No** | n/a | **No** | Upload binding — WT only |
| S2 | Yes CLOSED | **No** | n/a | **No** | Account atomicity — WT only |
| S3 | Yes CLOSED | **No** | n/a | **No** | SMTP TLS — WT only |
| S4 | Yes CLOSED | **No** | Partial (UID/ceilings Applied) | **No** full code | Worker bounds in WT; compose UID Applied |
| S5 | Yes CLOSED | **No** | n/a | **No** | Auth throttle — WT only |
| S6 | Yes CLOSED | **No** | Proxy CIDRs **Applied** (Order 1) | **No** code | Trust-proxy ops Closed; abuse code WT |
| S7 | Yes CLOSED | **No** | n/a | **No** | Expiry identity — WT only |
| S8 | Yes CLOSED | **No** | n/a | **No** | Shares F1/F5/F6 — WT; legacy prod migrate **not** authorized |
| S9 | Yes CLOSED | **No** | n/a | **No** | Lockfile advisories — WT lockfiles |
| S10 | Yes CLOSED | **No** | Edge `1m`, egress, UID, DB roles **Applied**; dual-URL **Deployed** (narrow) | **No** full app ingress image | App controls WT; residuals closed or Partial as above |
| S11 | Yes (scope) | N/A | N/A | N/A | Operator-only VMV/capture — docs |
| R1 | Yes CLOSED | **No** | n/a | **No** | Paid-job handoff — WT only |
| R2 | Yes CLOSED | **No** | n/a | **No (deferred)** | WT entangled with score fusion — Deployed **deferred**; not in A–C ([R2 disposition](2026-12-08_QUEUE_B_ORDER3_R2_DISPOSITION.md)) |
| C1 | Yes CLOSED | **No** | n/a | **No** | CI Postgres + frontend tests — WT |
| C4 | Yes CLOSED | **No** | n/a | **No** | LICENSE / SECURITY.md / docs — WT |
| Dual-URL / DB roles helpers | Yes (design+code) | **No** | Roles/grants Applied; env Applied | **Yes** (surgical image only) | Host overlay ≠ git commit |
| P1–P5 | **No** | No | — | — | Exception packets **missing** |
| C2, C3, C5 | **No** | No | — | — | Exception packets **missing** |

**Already-committed Accepted fixes:** **none.**  
No ship-set remediation file from the ledger is present at `HEAD`. Example
confirmed absent from `HEAD`: `tools/public_site/mail.py`,
`request_limits.py`, `schema_bootstrap.py`, `db_roles.py`,
`legacy_share_migration.py`, `LICENSE`, `SECURITY.md`,
`tests/test_public_auth_throttle.py`, `tests/test_public_share_f5_f6.py`.

---

## 2) Working-tree vs HEAD (Accepted fixes still uncommitted)

### 2.1 Proposed ship-set paths (include)

**Public-site / security / reliability / dual-URL**

- Modified: `tools/public_site/{accounts,admin_alerts,app,contact,errors,limits,media_probe,models,notices,payments,recording_*,service,settings,storage,store,worker}.py`
- Modified: `src/splatoon3_ai_coach/cli/public_site.py`
- New: `tools/public_site/{mail,request_limits,schema_bootstrap,db_roles,legacy_share_migration}.py`
- Modified: `.env.example`, `Dockerfile` (`HOME=/data/public`), `docker-compose.yml` (no hardcoded coach URL; `user`/limits for local parity)
- Modified tests: `tests/test_public_{abuse,accounts,payments,recordings,storage}.py`
- New tests:  
  `test_public_abuse_controls.py`, `test_public_account_atomicity.py`,
  `test_public_auth_throttle.py`, `test_public_db_cutover_rehearsal.py`,
  `test_public_db_role_separation.py`, `test_public_expiry_identity.py`,
  `test_public_ingress_hardening.py`, `test_public_legacy_share_migration.py`,
  `test_public_share_f5_f6.py`, `test_public_share_primary_hash_guard.py`,
  `test_public_smtp_tls.py`, `test_public_subprocess_bounds.py`,
  `test_public_upload_binding.py`

**S8 UI**

- `web/public/src/api.js`, `web/public/src/pages/Review.jsx` (guest read-only share mint)

**S9**

- `web/public/package-lock.json`, `web/vmv/package-lock.json`

**C1 / C4**

- `.github/workflows/ci.yml`, `CONTRIBUTING.md`, `README.md`, `AGENTS.md`,
  `pyproject.toml`, `LICENSE`, `SECURITY.md`
- C1 helpers: `tests/conftest.py`, `tests/map_ink_reference/f11/test_f11_guard.py`
  (shallow-CI skip behavior)

**Audit / follow-up docs (ship-set evidence; no runtime effect)**

- `docs/audits/**` (Queue A ledgers + Queue B Order 1–2 evidence)
- `docs/follow-ups/retention-deletion.md` (S7)
- `docs/audits/egress/**` (templates + Phase 3 artifacts; **not** prod apply scripts)

### 2.2 Must remain excluded (unrelated / experimental / deferred)

| Bucket | Paths / reason |
|--------|----------------|
| Tower score fusion (**C5** open; not Accepted) | `src/.../tower_score_fusion.py`, `tests/test_tower_score_fusion.py`, score fields in `models.py` / `state.py` / `pipeline.py` / `configs/default.yaml`, `tower_fusion.py` score comments |
| Tower FR/ES packs + four-lang research | `calibration/tower_control/{es,fr}/**`, `tests/fixtures/tower_control/{es,fr}/**`, `tests/test_tower_control_four_lang.py`, `docs/engineering/TOWER_SCORE_*`, `TOWER_CONTROL_CUE_INVENTORY.md`, `TOWER_OWNERSHIP_TRANSITION_TABLE.md` |
| FEATURE_STATUS tower expansion | `docs/engineering/FEATURE_STATUS.md` (opt-in Tower status rewrite) |
| R2 / tower WT (Deployed deferred) | All vision/tower/score/FR–ES paths — [R2 disposition](2026-12-08_QUEUE_B_ORDER3_R2_DISPOSITION.md) |
| Deferred findings | Do not implement or “close” P1–P5 / C2 / C3 / C5 in this ship |
| Queue A CLOSED reopen | Do not reopen S1–S11 / R1–R2 / C1 / C4 for undeployed status |
| Host secrets / prod dumps | Never commit `/root/s3-coach-secrets/**`, `.env`, DB dumps |

---

## 3) Test evidence and coverage gaps

Fresh run: [2026-12-08_QUEUE_B_ORDER3_TEST_EVIDENCE.md](2026-12-08_QUEUE_B_ORDER3_TEST_EVIDENCE.md).

| Check | Result |
|-------|--------|
| Ship-set pytest (18 public files) | **229 passed, 0 failed** |
| `npm audit --omit=dev` (public + vmv) | **0** |

F1/F2 resolved (test contract + grant-bounded local PUT). Residuals unchanged:
unwired `json_body_max_bytes`; S8 legacy migrate not authorized; R2 deferred.

---

## 4) Decisions resolved in this prep pass

### 4.1 R2 — **DEFER Deployed**

[2026-12-08_QUEUE_B_ORDER3_R2_DISPOSITION.md](2026-12-08_QUEUE_B_ORDER3_R2_DISPOSITION.md).  
Defer (not extract-now; not silent score-fusion ship). Queue A Accepted CLOSED unchanged. A–C exclude all tower/vision/score paths. `HEAD` already clears multi-cue ownership.

### 4.2 Fresh tests — **229 passed / 0 failed** (F1/F2 resolved)

[2026-12-08_QUEUE_B_ORDER3_TEST_EVIDENCE.md](2026-12-08_QUEUE_B_ORDER3_TEST_EVIDENCE.md).

### 4.3 Exception packets — **signed**

[2026-12-08_QUEUE_B_ORDER3_EXCEPTION_PACKETS.md](2026-12-08_QUEUE_B_ORDER3_EXCEPTION_PACKETS.md).

### 4.4 Commit A/B/C boundaries — confirmed

[2026-12-08_QUEUE_B_ORDER3_COMMIT_BOUNDARIES.md](2026-12-08_QUEUE_B_ORDER3_COMMIT_BOUNDARIES.md).  
Also exclude `src/splatoon3_ai_coach/config/models.py`.

### 4.5 Still noted

Prod surgical image ≠ full git ship; Order 2 checklist wording stale → Commit C.

---

## 5) Proposed commit manifest (Order 3 — not authorized)

Suggested split (exact paths; review may collapse 5a+5b):

### Commit A — `public-site: Accepted security/reliability + dual-URL`

Scope: §2.1 public-site, CLI, `.env.example`, Dockerfile HOME, compose URL/user
parity, public tests (new+modified), S8 UI, S9 lockfiles.

Message sketch:

```text
public-site: ship Accepted Band0/S6/S8/S10 remediations and dual-URL DB roles

Keep runtime DML on coach_app and DDL on coach_migrator; do not hardcode
coach in compose. Leaves tower/R2 and deferred P/C findings out of this commit.
```

### Commit B — `chore: C1 CI contributor lane + C4 license/security docs`

Scope: CI workflow, CONTRIBUTING/README/AGENTS/pyproject, LICENSE, SECURITY.md,
conftest/F11 skip helpers, retention follow-up doc.

### Commit C — `docs: Queue A/B audit ledgers and Order 2 evidence`

Scope: `docs/audits/**` (incl. egress templates/results), update Order 2
Closed/runtime-closed wording in prerequisites + open-findings priority.

### Commit D — **not in this release**

R2 Deployed **deferred** (§4.1). No vision/tower commit in Orders 3–5 unless a
later disentangle is separately authorized.

**Do not commit:** §2.2 exclusions + boundary exclude list.

---

## 6) Proposed deployment manifest (Orders 4–5 — not authorized)

### 6.1 Image identity

| Field | Proposed |
|-------|----------|
| Build context | Post–Order 3 `main` (or release tag) after Commits A–C only |
| Image name | New tag, e.g. `s3-coaching-app:<gitsha>` — **not** reuse `dual-url-latest`/`607ca4642366` as the ship identity |
| Non-root | Compose/runtime `user: 10001:10001` (already Applied); image `HOME=/data/public`; optional Dockerfile `USER` |
| Compare-to-live | Diff image contents vs surgical overlay; expect public-site remediation delta beyond dual-URL |

### 6.2 Migrations / DB

| Step | Action |
|------|--------|
| Pre | Backup `.env` + `pg_dump` (roles already Applied) |
| Startup DDL | Via `PUBLIC_MIGRATE_DATABASE_URL` → `coach_migrator` only |
| Runtime | `PUBLIC_DATABASE_URL` → `coach_app` (already Deployed) |
| S8 legacy migrate | **Out of scope** unless separately signed |
| Legacy `coach` SUPERUSER soak | **Out of scope** unless separately signed |

### 6.3 Configuration (expected already true; re-verify)

- `PUBLIC_TRUST_PROXY=1`
- `PUBLIC_TRUSTED_PROXIES=172.19.0.2/32` (re-check after any nginx recreate)
- Split DB URLs (usernames only in logs)
- Edge `client_max_body_size 1m`
- Egress LKG present; do not claim LLM “locked forever”

### 6.4 Rollback

1. Retag/recreate app from `s3-coaching-app:rollback-pre-dual-url` **or** last
   known full good image retained at deploy time (capture digest before
   activate).  
2. Restore `.env` bak if URL flip regresses.  
3. Egress: LKG restore per `docs/audits/egress/ROLLBACK.md` (infra-only).  
4. DB grants: cutover auth rollback path (only if deploy broke role assumptions).

### 6.5 Verification criteria

- `/api/config` 200; site root 200  
- Process `uid=10001`; `HOME` writable  
- `pg_stat_activity` app backends = `coach_app` (not runtime `coach`)  
- Auth throttle / abuse / share read-only smoke (S5/S6/S8)  
- Payment webhook path still accepts within edge `1m`  
- Denied egress probe still times out (spot-check)  
- No tower score fusion / experimental detectors enabled unless Commit D+score
  explicitly authorized  

---

## 7) Outstanding exception-packet inventory (GO gate)

**Drafted, unsigned** —
[2026-12-08_QUEUE_B_ORDER3_EXCEPTION_PACKETS.md](2026-12-08_QUEUE_B_ORDER3_EXCEPTION_PACKETS.md).
Required signed before Order 5 GO:

| Finding | Packet status |
|---------|---------------|
| P1–P5, C2, C3, C5 | Draft present; owner + release countersign **missing** |

Exceptions ≠ Accepted remediation; ≠ commit/deploy/production authorization.

---

## 8) Explicit release blockers (current)

| # | Blocker | Blocks |
|---|---------|--------|
| B1 | Order 3 commit authorization **unsigned** | Commit |
| B2 | Order 4 deployment authorization **unsigned** | Image activate of full ship set |
| B3 | Order 5 production authorization **unsigned** | GO |
| B4 | ~~Exception packets unsigned~~ → **signed** | — |
| B5 | ~~R2 entanglement~~ → **DEFER** | — |
| B6 | ~~Ship-set tests 2 failed~~ → **229 passed** | — |
| B7 | Checklist docs still stale on Order 2 DB row | Docs accuracy in Commit C |
| B8 | Order 3 authorization **unsigned** | Commit execute |

Non-blockers (do not reopen Queue A): R2 Accepted-but-undeployed (deferred);
unwired `json_body_max_bytes`; Cursor “not locked forever”; legacy `coach`
SUPERUSER soak.

---

## 9) Recommended authorization boundary

| Order | Authorize | Do **not** authorize in the same signature |
|------:|-----------|--------------------------------------------|
| **3** | Commit A–C only per boundary file. R2 Deployed **deferred**. Exclude all tower/score/FR–ES paths. | Prod image activate; DB SUPERUSER strip; S8 legacy migrate; Orders 4–5; deferred finding implementation; entangled R2/tower ship |
| **4** | Build+activate **new** image from authorized commit(s); verification §6.5; keep dual-URL env | Full GO; exception-free claim; LLM egress forever-lock claim |
| **5** | Production GO only after B4 exception packets signed (or triggered remediations Accepted) + Orders 1–4 evidence complete | Expanding scope to P/C implementations |

**Recommended next human action:** Sign
[ORDER3_AUTHORIZATION.md](2026-12-08_QUEUE_B_ORDER3_AUTHORIZATION.md)
(A/B/C only). Then execute commits and **STOP for Order 4**.

---

## 10) Deliverables checklist (this document)

| Deliverable | Section |
|-------------|---------|
| Accepted ship-set inventory | §1 |
| Commit manifest | §5 |
| Deployment manifest | §6 |
| Outstanding exception-packet inventory | §7 |
| Explicit release blockers | §8 |
| Recommended authorization boundary | §9 |

**STOP.** Awaiting review / Order 3 signature before any commit.
