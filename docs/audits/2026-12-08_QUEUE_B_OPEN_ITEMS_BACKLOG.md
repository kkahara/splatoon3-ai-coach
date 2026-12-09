# Queue B — Open items backlog (deferred; not Order 4 blockers)

Date: 2026-12-08  
Stopping point: Order 3 **complete**; `origin/main` tip includes Order 4 prep.
Hygiene baseline / Order 4 **build** checkout:
`dfc7b3ee69445c3118929ad2430a34e1c3d8308f`.

Order 4: **build-only signed** (activation / Order 5 still open).  
No production activate authorized under build-only.

This list is for **later**. It does not reopen Queue A Accepted CLOSED findings.

---

## Release track (Queue B)

| ID | Item | Status |
|----|------|--------|
| B-O4 | Order 4 authorization | **Build-only signed**; activate/verify still open |
| B-O4E | Execute build; fill ledger §Built | In progress / see execution log |
| B-O4A | Activate + verify (separate decision) | **Open** — not authorized by build-only |
| B-O5 | Order 5 production GO | **Open** |
| B-PUB | Push `main` to `origin` | **Done** (`f0a8e72..dfc7b3e` and follow-on docs) |

---

## Ops residuals (optional / separate auth)

| ID | Item | Notes |
|----|------|-------|
| OPS-1 | Legacy role `coach` → `NOSUPERUSER` / `NOLOGIN` after soak | Not in Order 4 default scope |
| OPS-2 | S8 production legacy-share migrate | Tooling in tree; needs own auth |
| OPS-3 | Dockerfile `USER 10001` | Compose `user:` already Applied |
| OPS-4 | Wire app `json_body_max_bytes` middleware | Accepted S10 residual; edge `1m` covers control plane |
| OPS-5 | Egress refresh timer / inventory refresh automation | LKG + manual refresh exist |
| OPS-6 | Re-check `PUBLIC_TRUSTED_PROXIES` after nginx recreate | Order 1 peer was `172.19.0.2/32` |

---

## Deferred findings (exception packets already signed)

| ID | Item | Packet expiry |
|----|------|---------------|
| P1–P5 | Performance optimizations (trigger-based) | 2027-03-08 |
| C2 | Public service responsibility split | 2027-03-08 |
| C3 | Frontend/backend contract cleanup | 2027-03-08 |
| C5 | Tower score pending-confirmation dedup | 2027-03-08 |

Source: [ORDER3_EXCEPTION_PACKETS](2026-12-08_QUEUE_B_ORDER3_EXCEPTION_PACKETS.md).

---

## Vision / R2 (Deployed deferred)

| ID | Item | Notes |
|----|------|-------|
| R2-D | R2 same-frame WT Deployed deferred | [R2 disposition](2026-12-08_QUEUE_B_ORDER3_R2_DISPOSITION.md) |
| R2-X | Optional later: disentangle R2-only commit from tower score | Engineering backlog |
| TWR-1 | Uncommitted local tower WIP on dirty main checkout | Keep out of Order 4 build context; isolate via dedicated branch/worktree later |

---

## Explicit non-goals under build-only

- No production activate / compose recreate.  
- No Order 5.  
- No production config/DB change.  
- No committing deferred tower experimental tree into the ship tip.
