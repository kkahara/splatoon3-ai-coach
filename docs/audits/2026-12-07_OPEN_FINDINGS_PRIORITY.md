# Open Findings Priority (Remediation Track ≠ Release Track)

Date: 2026-12-07  
Mode: Planning / ledger only (no commit, deploy, or production authorization).

**Overall release: NO-GO**

**Confirmed track transition (2026-12-07):**
- Queue A: acceptance work **frozen**. No further remediation-acceptance work
  unless a defined trigger or new finding arises.
- Queue B: `QUEUE_B_PREREQUISITES.md` is the controlling five-item checklist;
  Orders 1–3 Closed; Orders 4–5 remain **Open**.
- Accepted-but-undeployed findings remain **closed** on the acceptance axis.
- Deploy / production authorization: **not granted** (Order 3 commits only).
- Governance rule: **audit closure is not release authorization**.

Sources:
- Canonical acceptance ledger: `docs/audits/2026-12-07_FULL_AUDIT_REMEDIATION_STATUS.md`
- **Controlling release worklist:** `docs/audits/2026-12-07_QUEUE_B_PREREQUISITES.md`
- `docs/audits/2026-12-07_RELEASE_READINESS_DECISION.md`

## Vocabulary (mandatory)

| Axis | Meaning | Authorizes |
|------|---------|------------|
| **Accepted remediation** | Implemented → Tested → Independently Reviewed → Accepted | Audit finding may close |
| **Deployed remediation** | Committed → Deployed → Production-Authorized | Runtime / release may ship |

**Freeze rule:** Do **not** reopen an Accepted finding merely because Committed /
Deployed / Production-Authorized are still No. Undeployed Accepted work is a
**Queue B** shipping problem, not a Queue A acceptance regression.

## Queue freeze / active track

| Queue | Role now |
|-------|----------|
| **Queue A** | **Frozen** for completed acceptance work (Bands 0–2). Trigger bands only if a measured pull fires. |
| **Queue B** | **Only active release-readiness track** — `QUEUE_B_PREREQUISITES.md` |

---

## What remains

### Queue A (frozen)

| Item | State |
|------|-------|
| S9, S11, C4 → C1, Band 0, S6/S8/S10 | **Accepted CLOSED** — frozen; do not reopen for undeployed status |
| `P2`, `P5`, `P1`, `P3`, `P4` | Trigger-based only (inactive) |
| `C3`, `C2`, `C5` | Trigger-based only (inactive) |

### Queue B — all open (controlling execution order)

| Order | Work item | Status |
|------:|-----------|--------|
| 1 | Verify production proxy CIDRs on live host | **Closed** (ops signed 2026-12-08) |
| 2 | S10 operational residuals, including edge JSON budgets | **Closed** (runtime path; dual-URL Deployed surgically) |
| 3 | Explicit commit authorization | **Closed** (A/B/C 2026-12-08; see `ORDER3_EXECUTION_LOG.md`) |
| 4 | Explicit deployment authorization | **Open** |
| 5 | Explicit production authorization | **Open** |

Item 1 acceptance condition: record actual production ingress peer CIDRs and
supporting evidence; **leave the row Open until ops signs it**.

Parallel (owners): time-bounded exceptions for `P1`–`P5` and `C2`/`C3`/`C5`
(owner, scope, rationale, expiry). Exceptions ≠ remediation acceptance; ≠ ship auth.

Controlling detail: `docs/audits/2026-12-07_QUEUE_B_PREREQUISITES.md`.

---

## Accepted inventory (frozen on acceptance axis)

| Cohort | IDs |
|--------|-----|
| Band 0 | S1–S5, S7, R1–R2 |
| Prior security | S6, S8, S10 |
| Band 1 | S9, S11 |
| Band 2 | C4, C1 |

Deployed remediation for code changes remains **No** until Queue B items 3–5.

---

## Trigger bands (inactive unless pulled)

Performance: P2 → P5 → P1 → P3 → P4.  
Maintainability: C3 → C2 → C5.  
Default: Queue B exception packets, not implementation.

---

## Immediate milestone — Order 2 S10 residuals

**Queue B Order 1: Closed** (ops Kenji Kahara, 2026-12-08). Evidence:
`QUEUE_B_ORDER1_PROXY_CIDR_ATTEMPT.md` (`PUBLIC_TRUSTED_PROXIES=172.19.0.2/32`).

**Queue B Order 2: Closed** (runtime). See `QUEUE_B_ORDER2_EXECUTION_LOG.md`.

**Queue B Order 3: Closed** (commits A/B/C). See `QUEUE_B_ORDER3_EXECUTION_LOG.md`.

Queue A **frozen**; overall release **NO-GO** until Orders 4–5. Deploy /
production authorization for Accepted ship set **not granted**.

Next: Order 4 deployment authorization → Order 5 production authorization.
Keep Accepted / Applied / Deployed separate (`QUEUE_B_THREE_STATE_VOCABULARY.md`).
