# Deferred Findings Disposition Review

Date: 2026-12-07  
Mode: Read-only disposition review (no application code changes).  
Inputs:
- `canvases/application-audit-2026-12-06.canvas.tsx` (original finding definitions)
- `docs/audits/2026-12-07_FULL_AUDIT_REMEDIATION_STATUS.md` (consolidated ledger)
- `docs/audits/2026-12-07_RELEASE_READINESS_DECISION.md` (current gate decisions)

## Decision framing

**Vocabulary (mandatory):** every finding is tracked on two axes —
**accepted remediation** (Implemented / Tested / Independently Reviewed /
Accepted) vs **deployed remediation** (Committed / Deployed /
Production-Authorized). Closing accepted remediation never implies deploy.

This review originally covered 14 deferred findings. **S8–S11, C1, and C4 have
left the open set** on the accepted-remediation axis (deployed remediation still
No where code changed; S11 is scope-only). Remaining open findings:
- Performance: `P1`–`P5` (trigger-based)
- Contributing/refactors: `C2`, `C3`, `C5` (trigger-based)

Prioritization that separates remediation acceptance from release
authorization: `docs/audits/2026-12-07_OPEN_FINDINGS_PRIORITY.md`.

For each finding, this document answers:
1. Original problem
2. Actual risk if unresolved
3. Whether remediation is necessary before production
4. Whether it can be safely deferred
5. Evidence supporting that disposition
6. Required exception approvers

This document does **not** approve any exception.  
Current release posture remains: **NO-GO**.

---

## A. Security Findings (`S8`–`S11` accepted on Queue A; deploy separate)

### S8 — Shared viewer links also authorize guest writes

| Axis | State |
|------|-------|
| Accepted remediation | **CLOSED** (F1 path B + F5 + F6; independent reviews ACCEPT) |
| Deployed remediation | **No** / Committed No / Deployed No / Production-Authorized No |

Authoritative slice: `docs/audits/2026-12-07_S8_STATUS.md`.  
S8 is **not** an open deferred finding and **not** an open release exception.
Shipping still needs separate commit/deploy/production authorization.

Historical disposition (pre-closure): remediation was recommended before
production for shared links to untrusted recipients; that work is now
accepted in-tree, not yet deployed.

### S9 — Frontend lockfile advisories

| Axis | State |
|------|-------|
| Accepted remediation | **CLOSED** (`docs/audits/2026-12-07_S9_STATUS.md`) |
| Deployed remediation | **No** — Queue B ship track only |

Lockfiles upgraded; both trees `npm audit` 0; UI tests/builds green. Original
deferral path is obsolete for Queue A.

### S10 — Ingress hardening depends on external controls

1. **Original problem**  
   Route/body and runtime hardening are partially outside app code and not fully guaranteed by current deployment assertions.
2. **Actual risk if unresolved**  
   Potential resource-pressure or parser-abuse paths if edge limits/egress/runtime controls are weak or misconfigured.
3. **Remediation necessary before production?**  
   **Yes** (operational remediation): this is deployment-critical.
4. **Can it be safely deferred?**  
   **Not safely for production** unless equivalent infrastructure controls are already implemented and verified.
5. **Evidence**  
   Original audit references to `tools/public_site/app.py`, `tools/public_site/media_probe.py`, `docker-compose.yml`, `tools/public_site/settings.py`; release-readiness doc already treats this as deployment-dependent.
6. **Who must approve exception?**  
   Ops/deployment owner + security reviewer + release manager.

Disposition recommendation: **Must be resolved operationally before production authorization**.

### S11 — VMV/capture trusted-operator assumptions

| Axis | State |
|------|-------|
| Accepted remediation | **CLOSED via scope** (`docs/audits/2026-12-07_S11_OPERATOR_SCOPE.md`) |
| Deployed remediation | N/A (no hardening code in this pass) |

Queue A acceptance is the operator-only boundary for public-site release.
Queue B may record that scope on the GO checklist; it is not deploy approval.
Reopen on Queue A if VMV/capture is exposed beyond trusted operators.

---

## B. Performance Deferred Findings (`P1`–`P5`)

### P1 — Convert only detector-used frames

1. **Original problem**  
   Extra BGR frame materialization beyond cadence-retained frames.
2. **Actual risk if unresolved**  
   Efficiency/cost risk (CPU/memory), not direct correctness/security regression.
3. **Remediation necessary before production?**  
   **No**, not generally blocking for safe release.
4. **Can it be safely deferred?**  
   **Yes**, if current throughput/SLOs are acceptable.
5. **Evidence**  
   Original measured characterization in audit; no production outage evidence tied exclusively to this path.
6. **Who must approve exception?**  
   Performance owner + release manager.

Disposition recommendation: **Defer safely**, track as optimization backlog item with measured trigger thresholds.

### P2 — Idle worker rereads history repeatedly

1. **Original problem**  
   Maintenance/idle loop repeatedly scans full local history.
2. **Actual risk if unresolved**  
   Throughput/cost inefficiency; can become operational drag as history grows.
3. **Remediation necessary before production?**  
   **Usually no** for initial release if capacity headroom exists.
4. **Can it be safely deferred?**  
   **Yes**, with monitoring for queue latency and storage scan cost.
5. **Evidence**  
   Original measured read amplification from audit characterization.
6. **Who must approve exception?**  
   Performance owner + ops owner + release manager.

Disposition recommendation: **Defer with observability guardrails** (queue lag and worker duty-cycle metrics).

### P3 — Fusion rebuilds duplicate observation groups

1. **Original problem**  
   Duplicate grouping/index work in analyze + refuse paths.
2. **Actual risk if unresolved**  
   Efficiency and maintainability risk; potential future semantic drift if duplicate logic diverges.
3. **Remediation necessary before production?**  
   **No immediate blocker** unless performance/SLA shows pressure.
4. **Can it be safely deferred?**  
   **Yes**, if regression tests guard current semantics.
5. **Evidence**  
   Static algorithmic finding from original audit; no new functional breakage evidence from this session.
6. **Who must approve exception?**  
   Vision/analysis owner + release manager.

Disposition recommendation: **Defer**, but prioritize before major new fusion features to reduce divergence risk.

### P4 — Scenario evidence indexed repeatedly

1. **Original problem**  
   Scenario-level repeated recomputation of match-wide evidence.
2. **Actual risk if unresolved**  
   CPU/allocation overhead; impacts scalability, not immediate correctness.
3. **Remediation necessary before production?**  
   **No immediate blocker** for controlled load.
4. **Can it be safely deferred?**  
   **Yes**, with load/perf watch and staged optimization plan.
5. **Evidence**  
   Static algorithmic characterization in original audit; no contradictory session evidence.
6. **Who must approve exception?**  
   Analysis/coach owner + release manager.

Disposition recommendation: **Defer**, treat as medium-term scaling work.

### P5 — Stream evidence fingerprint hashing

1. **Original problem**  
   Whole-file read-based hashing can increase peak memory for large artifacts.
2. **Actual risk if unresolved**  
   Memory efficiency risk in large-manifest cases; not a direct security/correctness blocker.
3. **Remediation necessary before production?**  
   **No immediate blocker** unless manifest sizes near resource ceilings.
4. **Can it be safely deferred?**  
   **Yes**, with memory headroom checks and file-size thresholds.
5. **Evidence**  
   Original bounded-memory finding and proposed chunked hashing approach.
6. **Who must approve exception?**  
   Coach/artifacts owner + release manager.

Disposition recommendation: **Defer safely**, but keep as an early optimization candidate.

---

## C. Contributor/Refactor Deferred Findings (`C1`–`C5`)

### C1 — Fresh-checkout contributor lane

| Axis | State |
|------|-------|
| Accepted remediation | **CLOSED** (`docs/audits/2026-12-07_C4_C1_STATUS.md`) |
| Deployed remediation | **No** — CI/docs ship on Queue B only |

### C2 — Service split by transaction/responsibility

1. **Original problem**  
   Large service surface with mixed responsibilities increases change risk.
2. **Actual risk if unresolved**  
   Maintainability and regression risk over time; complexity tax.
3. **Remediation necessary before production?**  
   **No immediate blocker** if current critical bugs are addressed and tested.
4. **Can it be safely deferred?**  
   **Yes**, with discipline on incremental refactor sequencing.
5. **Evidence**  
   Original audit structural analysis and no scope authorization for this refactor in current phase.
6. **Who must approve exception?**  
   Backend owner + maintainer lead + release manager.

Disposition recommendation: **Defer**, retain as architectural workstream.

### C3 — Frontend/backend contract clarity

1. **Original problem**  
   Dormant UI branch implies capabilities not backed by explicit backend contract.
2. **Actual risk if unresolved**  
   Confusion and future mismatch risk; potential accidental UX claims.
3. **Remediation necessary before production?**  
   **Usually no immediate blocker** if dormant path is not exposed/used in release flow.
4. **Can it be safely deferred?**  
   **Yes**, but should be cleaned before expanding admin UX.
5. **Evidence**  
   Original audit references in admin detail UI/API path.
6. **Who must approve exception?**  
   Frontend owner + backend owner + release manager.

Disposition recommendation: **Defer short-term**, prioritize in next admin UX cycle.

### C4 — License/reporting/task-map clarity

| Axis | State |
|------|-------|
| Accepted remediation | **CLOSED** (`docs/audits/2026-12-07_C4_C1_STATUS.md`) |
| Deployed remediation | **No** — docs ship on Queue B only |

Open SPDX license *choice* remains a maintainer product decision; current
posture is explicit all-rights-reserved pending that choice.

### C5 — Tower score pending-confirmation dedup

1. **Original problem**  
   Duplicate candidate-advance logic in Tower score fusion raises drift risk.
2. **Actual risk if unresolved**  
   Future maintainability/regression risk in Tower score behavior.
3. **Remediation necessary before production?**  
   **No immediate blocker** if current behavior is covered by tests.
4. **Can it be safely deferred?**  
   **Yes**, with test coverage retained and future tower edits cautious.
5. **Evidence**  
   Original audit refs (`tower_score_fusion.py`, `tests/test_tower_score_fusion.py`).
6. **Who must approve exception?**  
   Vision/Tower owner + release manager.

Disposition recommendation: **Defer safely**; keep in "good-first-refactor" lane.

---

## D. Cross-Finding Prioritization (to avoid false equivalence)

Canonical order lives in `docs/audits/2026-12-07_OPEN_FINDINGS_PRIORITY.md`
(Queue A = accepted remediation; Queue B = release authorization). Summary:

1. **Band 0–2** — **DONE** on accepted remediation (`S1`–`S11`, `R1`–`R2`,
   `C4`, `C1`).
2. **Band 3 — performance** — `P2` → `P5` → `P1` → `P3` → `P4` (trigger-based).
3. **Band 4 — refactors** — `C3` → `C2` → `C5` (trigger-based).

Remaining release work is **Queue B** only:
`docs/audits/2026-12-07_QUEUE_B_PREREQUISITES.md` (proxy CIDRs, S10 ops incl.
edge JSON budgets, explicit ship authorization).

## E. Dependencies and Blockers

Key dependencies:
- Operational proof of production reverse-proxy CIDRs for `PUBLIC_TRUSTED_PROXIES` (deployed-remediation / ops track).
- Explicit risk-owner assignments for each **open** finding exception candidate (`S9`–`S11`, `P1`–`P5`, `C1`–`C5`).
- Clear statement of release scope (internal-only vs public/community).
- Separate deploy authorization for Accepted-but-undeployed remediations.

Primary blockers to GO:
- No approved disposition set for all **13 remaining open** findings.
- No operationally verified proxy CIDR evidence recorded in release package.
- No Production-Authorized flip for remediations intended to ship (e.g. S8).

## F. Recommended next sequence

1. Follow Queue A in `OPEN_FINDINGS_PRIORITY.md` (Band 0, then S10/S9/S11).
2. For each open finding, choose one path:
   - remediate toward Accepted, or
   - prepare explicit **release exception** request with owner and expiry (Queue B).
3. Independently review disposition / exception packets (does not authorize deploy).
4. Re-run release gate with updated Accepted vs exception state.
5. Only then request Committed/Deployed/Production-Authorized for ship set.
6. Keep release decision at **NO-GO** until Queue B is complete.

## G. Current decision (unchanged)

Release posture remains: **NO-GO**.  
S8 accepted remediation CLOSED does not change that.
