# Queue B Order 4 — Deployment-readiness review

Date: 2026-12-08  
Status: **Build-only AUTHORIZED** (2026-12-08). Activation / Order 5 **not**
authorized.

**Checkpoint:** Order 3 **complete**. Build checkout:
`dfc7b3ee69445c3118929ad2430a34e1c3d8308f`.

Ledger phases (mandatory — never collapse):

| Phase | Meaning | Authorizes by itself? |
|-------|---------|------------------------|
| **Built** | Image exists locally/registry from A/B/C tip; digest recorded | **No** — not permission to activate |
| **Activated** | Production compose points at that digest; container recreated | **No** — not “verified Deployed” |
| **Verified** | Production checks + abort criteria passed | Required before calling ship set **Deployed** |
| **Order 5** | Explicit production GO (separate) | Separate signature |

**Built ≠ Activated ≠ Verified ≠ Order 5 GO.**

Ledger must record **independently** (and not overwrite): source commit hashes;
T0 image digest; T0 rollback identity; new image digest; activation timestamp;
verification results; rollback decision/evidence if applicable. **Never
overwrite the original T0 rollback identity after activation.**

Vocabulary: [THREE_STATE](2026-12-08_QUEUE_B_THREE_STATE_VOCABULARY.md)  
Execution ledger: [ORDER4_EXECUTION_LOG.md](2026-12-08_QUEUE_B_ORDER4_EXECUTION_LOG.md)  
Auth (build-only signed): [ORDER4_AUTHORIZATION.md](2026-12-08_QUEUE_B_ORDER4_AUTHORIZATION.md)

---

## Hard rule

**Do not treat the currently running dual-URL image as the final release image.**

| Image | Role |
|-------|------|
| `s3-coaching-app:dual-url-latest` (`607ca4642366`) | Surgical Order 2 overlay — **not** ship identity |
| Image from `dfc7b3e…` (contains A/B/C) | Order 4 build-only candidate |
| `s3-coaching-app:rollback-pre-dual-url` | Rollback candidate — reconfirm digest at T0 |

---

## Final pre-sign confirmation gate

Complete **every** row before signing Order 4 auth. Blank / Open ⇒ **do not sign**.

### 1) Exact A/B/C source hashes

| Field | Required value | Confirmed (Y/N) | Evidence |
|-------|----------------|-----------------|----------|
| Commit A | `206488ac7d86920b3856cb0250f76470e97e9a45` | Y (locked) | Order 3 log |
| Commit B | `1bbfe958c227d65b1b4bfed82a8fa92a59b33d9b` | Y (locked) | Order 3 log |
| Commit C | `995ad01e107f4b364a01f803883a9c9b8b4d3fa9` | Y (locked) | Order 3 log |
| Build checkout (hygiene tip) | `dfc7b3ee69445c3118929ad2430a34e1c3d8308f` | Y (policy) | Contains A/B/C + Order 4 prep docs |
| Build-time `git rev-parse HEAD` | Must equal build checkout | Fill at build | Ledger |
| Exclusions | No tower score / `config/models.py` score / R2 WT | Y (policy) | Boundaries |

### 2) Production T0 image digest and rollback command

Capture **before** any activate (may capture before or after build; **must** be before activate):

| Field | Value | Confirmed |
|-------|-------|-----------|
| T0 UTC | __________________ | Open |
| Running image Id / digest | __________________ | Open |
| Running tag(s) | __________________ | Open |
| Rollback image Id / digest | __________________ | Open |
| Rollback tag | e.g. `rollback-pre-dual-url` or T0 digest pin | Open |
| Rollback command (exact) | See template below; paste host-verified form | Open |

Rollback command template (fill host paths/tags at T0):

```bash
cd /srv/www/s3-coaching
# Pin compose/app image to recorded ROLLBACK_DIGEST or tag, then:
docker compose up -d --no-build --no-deps --force-recreate app
# If .env was changed: restore .env.bak-… then recreate again.
```

Acceptance: reviewer can execute rollback from written command + recorded digest
**without** inventing tags.

### 3) New image digest after build

| Field | Value | Confirmed |
|-------|-------|-----------|
| Build authorized? | Only after Order 4 sign (or narrower build-only sign) | Open |
| Build host / arch | __________________ | Open |
| `GIT_SHA` / OCI revision label | Must be C | Open |
| New image Id / digest | __________________ | Open |
| Ship tag (≠ `dual-url-latest`) | __________________ | Open |
| Built phase logged | Ledger §Built only — **not** Activated | Open |

**A successful build is not permission to activate.**

### 4) Database migration compatibility

| Check | Expected | Confirmed |
|-------|----------|-----------|
| `PUBLIC_DATABASE_URL` user | `coach_app` | Open (re-read at T0 + after activate) |
| `PUBLIC_MIGRATE_DATABASE_URL` user | `coach_migrator` | Open |
| DDL path | `schema_database_url` → migrator only | In git (A); re-verify on new image |
| Runtime DML | `database_url` → app role only | Same |
| Compose hardcoded `coach` URL | Absent | In git (A) |
| Startup / migrate on new image | No unexpected DDL failure; `/api/config` 200 | Open (post-activate) |
| Legacy `coach` SUPERUSER strip | **Out of scope** unless separate auth | N/A |

### 5) Container identity and writable directory

| Check | Expected | When |
|-------|----------|------|
| `user` | `10001:10001` | T0 + post-activate |
| Process `id` | `uid=10001` | Post-activate |
| `HOME` | `/data/public` | Image + env |
| Write probe | `touch "$HOME/.order4_write_probe"` then rm | Post-activate |
| Ceilings | mem/cpu/pids unchanged unless separately authorized | T0 |

### 6) Egress verification

| Check | Expected | When |
|-------|----------|------|
| LKG present | `/var/lib/s3coach-egress/lkg` (or current path) | Pre-activate |
| App activate does not rewrite filters | Policy | Always |
| Deny spot-check | Non-allowlisted WAN times out / refused | Post-activate |
| Allow spot-check | Config/Stripe (or documented allow) still works | Post-activate |
| “LLM locked forever” | **Forbidden** claim | Always |

### 7) Abort conditions and rollback acceptance

Abort / rollback **immediately** if:

| Condition | Acceptance of rollback |
|-----------|------------------------|
| New digest ≠ build record | Recreate to **T0/rollback digest**; success = running digest matches rollback record |
| `/api/config` non-200 or crash loop | Same |
| Runtime DB user ≠ `coach_app` | Restore `.env` bak if needed + rollback image |
| uid ≠ 10001 or HOME not writable | Rollback image |
| Egress unexpectedly open or critical allow dead | Rollback app; if filters changed, LKG restore (separate) |
| Sustained payment/webhook 5xx / data-plane storm | Rollback image |

Rollback **accepted** only when: running digest == recorded rollback digest,
`/api/config` 200, and DB username still `coach_app` (unless rolling to a
pre–dual-URL image under explicit note).

---

## Phase separation (execution ledger)

Use [ORDER4_EXECUTION_LOG.md](2026-12-08_QUEUE_B_ORDER4_EXECUTION_LOG.md):

1. **§Built** — digests only; stop possible here.  
2. **§Activated** — only after explicit activate step in signed auth.  
3. **§Verified** — checks + abort outcome; only then Deployed=Yes for ship set.  
4. Order 5 — separate document/signature.

Do **not** mark Deployed because a build succeeded.

---

## Readiness rollup (pre-sign)

| # | Item | Prep now | Block sign if |
|---|------|----------|---------------|
| 1 | A/B/C hashes | Locked | Checkout ≠ C at build |
| 2 | T0 digest + rollback command | **Must fill at T0** | Blank |
| 3 | New image digest | After authorized build | Activate without digest |
| 4 | DB migrator/app compatibility | Design ready | Post-activate mismatch |
| 5 | UID / HOME | Ops ready | Post-activate fail |
| 6 | Egress | Ops ready | Spot-check fail |
| 7 | Abort / rollback acceptance | Defined | No written rollback command |

**STOP.** Sign Order 4 only after this gate is explicitly confirmed; keep Built /
Activated / Verified distinguishable in the ledger.
