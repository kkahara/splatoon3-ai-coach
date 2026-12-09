# Authorization — Order 4 **build-only**

Date: 2026-12-08  
Status: **APPROVED — build-only** — Kenji Kahara (chat 2026-12-08: recommended
next sequence).  

**Explicitly excluded:** activation, deployment, Order 5, production compose
recreate, env changes, egress changes, legacy `coach` SUPERUSER strip, S8
legacy migrate.

Prerequisite: [ORDER4_DEPLOYMENT_READINESS.md](2026-12-08_QUEUE_B_ORDER4_DEPLOYMENT_READINESS.md)  
Ledger: [ORDER4_EXECUTION_LOG.md](2026-12-08_QUEUE_B_ORDER4_EXECUTION_LOG.md)  
Order 3: [ORDER3_EXECUTION_LOG.md](2026-12-08_QUEUE_B_ORDER3_EXECUTION_LOG.md)

---

## Build source

| Field | Value |
|-------|-------|
| Build checkout | `dfc7b3ee69445c3118929ad2430a34e1c3d8308f` |
| Contains Order 3 | A `206488ac…` + B `1bbfe958…` + C `995ad01e…` + Order 4 prep docs |
| Clean worktree | Required; dirty main tower WIP must not be the build context |
| Ship tag | Distinct from `dual-url-latest` (e.g. `s3-coaching-app:order4-dfc7b3e`) |

---

## What Approve authorizes

1. Create/use a clean git worktree at `dfc7b3e…`.  
2. `docker build` with `GIT_SHA=dfc7b3ee69445c3118929ad2430a34e1c3d8308f`.  
3. Record source hashes, image digest, build results, artifact inspection in the
   Order 4 execution ledger §Built / identity block.  
4. **Stop for review.**

## What Approve does **not** authorize

| Excluded |
|----------|
| Image activation / `docker compose … recreate` on production |
| Pointing prod compose at the new image |
| Order 5 production GO |
| Any production configuration or DB change |
| Overwriting T0 rollback identity (T0 may be captured later before activate) |

**Built ≠ Activated.** A successful build is not permission to activate.

---

## Sign-off

| Role | Name | Date | Decision |
|------|------|------|----------|
| Release / Ops | Kenji Kahara | 2026-12-08 | **Approve build-only** |
| Scope | Build+inspect+ledger only; no activate / deploy / Order 5 | | |
