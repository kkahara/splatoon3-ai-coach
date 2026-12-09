# Queue B Order 4 — execution ledger (phased)

Date: 2026-12-08  
Status: **Empty — Order 4 UNSIGNED; no build, activation, or production change**  
Checkpoint: Order 3 complete; Order 4 controlled and ready for its authorization
decision only.

Readiness: [ORDER4_DEPLOYMENT_READINESS.md](2026-12-08_QUEUE_B_ORDER4_DEPLOYMENT_READINESS.md)  
Auth: [ORDER4_AUTHORIZATION.md](2026-12-08_QUEUE_B_ORDER4_AUTHORIZATION.md) (**unsigned**)

**Rule:** Built ≠ Activated ≠ Verified ≠ Order 5 GO.  
A successful image build is **not** permission to activate.

**Immutability:** Once a field below is filled, **do not overwrite** it. Especially
**never replace** §T0 / rollback identity after activation. Append later outcomes
in §Activated / §Verified / §Rollback only.

---

## Independent identity block (fill once; never overwrite)

### Source commit hashes

| Field | Value | Filled UTC | By |
|-------|-------|------------|-----|
| Commit A | `206488ac7d86920b3856cb0250f76470e97e9a45` | Order 3 | — |
| Commit B | `1bbfe958c227d65b1b4bfed82a8fa92a59b33d9b` | Order 3 | — |
| Commit C (build tip) | `995ad01e107f4b364a01f803883a9c9b8b4d3fa9` | Order 3 | — |
| Build-time `git rev-parse HEAD` | *(record at build; must equal C)* | | |

### T0 image digest (pre-activate; immutable)

| Field | Value | Filled UTC | By |
|-------|-------|------------|-----|
| T0 UTC | | | |
| T0 running image Id / digest | | | |
| T0 running tag(s) | | | |

### T0 rollback identity (immutable — do not overwrite after activation)

| Field | Value | Filled UTC | By |
|-------|-------|------------|-----|
| Rollback image Id / digest | | | |
| Rollback tag | | | |
| Exact rollback command | | | |

### New image digest (post-build; independent of T0)

| Field | Value | Filled UTC | By |
|-------|-------|------------|-----|
| Build UTC | | | |
| Build host / arch | | | |
| New image Id / digest | | | |
| Ship tag (≠ sole `dual-url-latest`) | | | |
| OCI / GIT_SHA label | | | |

---

## §Built

| Field | Value |
|-------|-------|
| Auth covering build | Signed? Y/N — ref |
| New digest matches identity block | Y/N |
| **Activated under this build?** | **No** unless §Activated filled under auth |

Stop allowed here.

---

## §Activated

| Field | Value |
|-------|-------|
| Auth covering activate | Signed? Y/N — ref |
| **Activation timestamp (UTC)** | |
| Compose image ref used | |
| Running digest after recreate | must equal **New image digest** above |
| Recreate command | |
| T0 / rollback identity unchanged | **Must remain as recorded above** |

---

## §Verified

Record each result independently (do not collapse into a single “OK”).

| Check | Pass Y/N | Evidence / notes | Checked UTC |
|-------|----------|------------------|-------------|
| Running digest == New image digest | | | |
| uid=10001 | | | |
| HOME=/data/public writable | | | |
| DB runtime user=`coach_app` | | | |
| DB migrate user=`coach_migrator` | | | |
| `/api/config` 200 | | | |
| Egress deny spot-check | | | |
| Egress allow spot-check | | | |
| Smoke (auth / share / webhook) | | | |

| Ship set **Deployed** | **Yes only if all Pass and §Rollback Decision = none/not required** |

---

## §Rollback decision and evidence (if applicable)

Fill only if abort/rollback runs. **Do not edit** T0 rollback identity block;
reference it.

| Field | Value |
|-------|-------|
| Rollback decision | none / abort-before-activate / rollback-after-activate |
| Decision UTC | |
| Reason | |
| Target digest used | must equal **T0 rollback image Id / digest** (or documented exception) |
| Command executed | |
| Post-rollback running digest | |
| Post-rollback `/api/config` | |
| Rollback accepted Y/N | |
| Evidence refs (log paths, inspect output) | |

---

## §Order 5

Not part of this ledger. Separate authorization required.

---

## Current authorization posture

| Item | State |
|------|-------|
| Order 4 auth | **Unsigned** |
| Build | **Not authorized** |
| Activation | **Not authorized** |
| Production change | **Not authorized** |
