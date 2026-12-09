# Queue B Order 4 — execution ledger (phased)

Date: 2026-12-08  
Status: **Build-only in progress** — activation / Order 5 **not** authorized  
Auth: [ORDER4_AUTHORIZATION.md](2026-12-08_QUEUE_B_ORDER4_AUTHORIZATION.md)
(**APPROVED build-only**)

**Rule:** Built ≠ Activated ≠ Verified ≠ Order 5 GO.  
A successful image build is **not** permission to activate.

**Immutability:** Once a field below is filled, **do not overwrite** it. Especially
**never replace** §T0 / rollback identity after activation. Append later outcomes
in §Activated / §Verified / §Rollback only.

---

## Independent identity block

### Source commit hashes

| Field | Value | Filled UTC | By |
|-------|-------|------------|-----|
| Commit A | `206488ac7d86920b3856cb0250f76470e97e9a45` | Order 3 | — |
| Commit B | `1bbfe958c227d65b1b4bfed82a8fa92a59b33d9b` | Order 3 | — |
| Commit C | `995ad01e107f4b364a01f803883a9c9b8b4d3fa9` | Order 3 | — |
| Build checkout | `dfc7b3ee69445c3118929ad2430a34e1c3d8308f` | 2026-12-08 | build-only auth |
| Build-time `git rev-parse HEAD` | *(fill at build)* | | |

### T0 image digest (pre-activate; immutable) — not required for build-only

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
| Build UTC | *(fill at build)* | | |
| Build host / arch | *(fill at build)* | | |
| New image Id / digest | *(fill at build)* | | |
| Ship tag | `s3-coaching-app:order4-dfc7b3e` (planned) | | |
| OCI / GIT_SHA label | must = build checkout | | |

---

## §Built

| Field | Value |
|-------|-------|
| Auth covering build | **Yes** — build-only 2026-12-08 |
| Worktree | *(fill)* |
| New digest matches identity block | *(fill)* |
| Artifact inspection | *(fill)* |
| **Activated under this build?** | **No** (build-only) |

---

## §Activated

**Not authorized** under build-only. Leave blank.

---

## §Verified

**Not authorized** under build-only. Leave blank.

---

## §Rollback decision and evidence

N/A until an activate attempt. Do not edit T0 rollback identity block.

---

## §Order 5

Not authorized.
