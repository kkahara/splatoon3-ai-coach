# Order 3 — Exception packet rollup (P1–P5, C2, C3, C5)

Date: 2026-12-08  
Status: **SIGNED** for the 23-finding closure half of the GO gate.  
Exceptions ≠ Accepted remediation; ≠ commit / deploy / production authorization.

Sources: `DEFERRED_FINDINGS_DISPOSITION.md`, `QUEUE_B_PREREQUISITES.md`,
`RELEASE_READINESS_DECISION.md`.

**Common expiry:** 2027-03-08 (90 days). Pull remediation earlier on the listed
triggers.

Sign-off (this chat / prep gate): **Kenji Kahara**, 2026-12-08 —
“Finalize and sign the exception rollup for P1–P5 and C2/C3/C5.”

---

## Performance

### P1 — Cadence frame conversion optimization

| Field | Value |
|-------|-------|
| Disposition | Time-bounded release exception |
| Owner | Release / performance (Kenji Kahara) |
| Scope | Production public-site + analyze worker under Orders 4–5; no cadence semantic change |
| Rationale | Efficiency/cost only; no correctness/security regression evidence for current load |
| Expiry | 2027-03-08 |
| Trigger | Sustained CPU/memory SLO miss on analyze attributable to extra BGR materialization |
| Signed | **Yes** — Kenji Kahara / 2026-12-08 |

### P2 — Idle worker reread reduction

| Field | Value |
|-------|-------|
| Disposition | Time-bounded release exception |
| Owner | Release / ops (Kenji Kahara) |
| Scope | Single-host worker idle/maintenance loop under current retention |
| Rationale | Throughput/cost; acceptable with capacity headroom |
| Observability | Watch queue lag, unfinished count, worker duty cycle via admin/monitor |
| Expiry | 2027-03-08 |
| Trigger | Queue lag or scan cost above ops threshold |
| Signed | **Yes** — Kenji Kahara / 2026-12-08 |

### P3 — Fusion duplicate grouping work

| Field | Value |
|-------|-------|
| Disposition | Time-bounded release exception |
| Owner | Vision/analysis (Kenji Kahara) |
| Scope | Analyze + refuse fusion grouping duplication; no semantic change here |
| Rationale | Efficiency/maintainability; regression tests guard shipped semantics |
| Expiry | 2027-03-08 |
| Trigger | Before major new fusion work, or measured fusion CPU pressure |
| Signed | **Yes** — Kenji Kahara / 2026-12-08 |

### P4 — Match-evidence indexing reuse

| Field | Value |
|-------|-------|
| Disposition | Time-bounded release exception |
| Owner | Analysis/coach (Kenji Kahara) |
| Scope | Scenario evidence recomputation under controlled production load |
| Rationale | Scalability overhead; not an immediate correctness blocker |
| Expiry | 2027-03-08 |
| Trigger | Coach/analyze latency or allocation pressure on large sessions |
| Signed | **Yes** — Kenji Kahara / 2026-12-08 |

### P5 — Streamed evidence fingerprinting

| Field | Value |
|-------|-------|
| Disposition | Time-bounded release exception |
| Owner | Coach/artifacts (Kenji Kahara) |
| Scope | Whole-file fingerprint hashing under current size envelope + Applied mem_limit |
| Rationale | Peak-memory efficiency risk only |
| Expiry | 2027-03-08 |
| Trigger | Manifest/artifact sizes approaching container memory headroom |
| Signed | **Yes** — Kenji Kahara / 2026-12-08 |

---

## Maintainability / refactors

### C2 — Public service split by responsibility

| Field | Value |
|-------|-------|
| Disposition | Time-bounded release exception |
| Owner | Backend (Kenji Kahara) |
| Scope | Leave large service surfaces as-is for Orders 3–5; no responsibility split in ship |
| Rationale | Structural tax; Accepted remediations covered by ship-set tests |
| Expiry | 2027-03-08 |
| Trigger | Next major public-site feature touching payment/queue core |
| Signed | **Yes** — Kenji Kahara / 2026-12-08 |

### C3 — Frontend/backend contract cleanup

| Field | Value |
|-------|-------|
| Disposition | Time-bounded release exception |
| Owner | Frontend/backend (Kenji Kahara) |
| Scope | Dormant/admin contract mismatches outside release-critical paths; S8 share UI is Accepted separately |
| Rationale | Confusion risk only if dormant paths are productized |
| Expiry | 2027-03-08 |
| Trigger | Before expanding admin UX or enabling dormant branches |
| Signed | **Yes** — Kenji Kahara / 2026-12-08 |

### C5 — Tower score pending-confirmation dedup

| Field | Value |
|-------|-------|
| Disposition | Time-bounded release exception |
| Owner | Vision/Tower (Kenji Kahara) |
| Scope | **No tower score fusion in Orders 3–5.** R2 Deployed deferred (`ORDER3_R2_DISPOSITION.md`). C5 remains open/unrefactored |
| Rationale | Finding is score-fusion maintainability; shipping score fusion is out of scope |
| Expiry | 2027-03-08 |
| Trigger | Before enabling Tower score fusion in production analyze |
| Signed | **Yes** — Kenji Kahara / 2026-12-08 |

---

## Rollup

| ID | Expiry | Signed |
|----|--------|--------|
| P1 | 2027-03-08 | Yes |
| P2 | 2027-03-08 | Yes |
| P3 | 2027-03-08 | Yes |
| P4 | 2027-03-08 | Yes |
| P5 | 2027-03-08 | Yes |
| C2 | 2027-03-08 | Yes |
| C3 | 2027-03-08 | Yes |
| C5 | 2027-03-08 | Yes |

Release manager countersignature: **Kenji Kahara / 2026-12-08**

**Clears** the exception half of the 23-finding GO gate. Does **not** authorize
Orders 3–5 by itself.
