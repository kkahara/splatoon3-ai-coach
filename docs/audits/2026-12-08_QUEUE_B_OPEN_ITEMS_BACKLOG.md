# Queue B — Open items backlog (deferred; not Order 4 blockers)

Date: 2026-12-08  
Stopping point: Order 3 **complete** on git tip `995ad01…` (+ Order 4 prep docs).  
Order 4 authorization **unsigned**. No build / activate / production change
authorized.

This list is for **later**. It does not reopen Queue A Accepted CLOSED findings.

---

## Release track (Queue B)

| ID | Item | When |
|----|------|------|
| B-O4 | Sign Order 4: **build-only** or **build+activate+verify** | Next authorization decision |
| B-O4E | Execute per signed scope; fill [ORDER4_EXECUTION_LOG](2026-12-08_QUEUE_B_ORDER4_EXECUTION_LOG.md) (immutable T0 / digests) | After O4 sign |
| B-O5 | Sign and execute Order 5 production GO | After Verified Deployed |
| B-PUB | Push/publish `main` to `origin` if not yet (see publish checklist below) | Anytime; separate from O4 activate |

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
| R2-D | R2 same-frame WT Deployed deferred | [R2 disposition](2026-12-08_QUEUE_B_ORDER3_R2_DISPOSITION.md); do not ship entangled score fusion |
| R2-X | Optional later: disentangle R2-only commit from tower score | Engineering backlog |
| TWR-1 | Uncommitted local tower score fusion / FR–ES packs / `config/models.py` score fields | **Keep out of Order 4 image**; decide later branch/commit strategy |

---

## Git / publish checklist (main tree)

Local `main` was ahead of `origin/main` by Order 3 commits A/B/C. Order 4 prep
docs should land as a docs-only commit before or with push.

1. Confirm tip includes A/B/C (+ docs commit if used).  
2. `git push origin main` (or PR → merge if required by branch protection).  
3. Do **not** treat push as production activate.  
4. Production image build/activate only under signed Order 4.

---

## Explicit non-goals at this stopping point

- No Order 4 build/activate.  
- No Order 5.  
- No production config/DB change.  
- No committing deferred tower experimental tree into the ship tip.
