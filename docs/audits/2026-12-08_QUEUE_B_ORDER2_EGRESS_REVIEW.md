# Independent review — egress ACL Phase 3 rehearsal (Order 2)

Date: 2026-12-08  
Reviewer: independent read-only pass against Phase 3 evidence artifacts
(no production SSH; DinD already destroyed after rehearsal).  
Scope: runbook execution fidelity, V1–V9 / LKG / R1–R5 evidence, residual risk.  
Out of scope: production apply authorization; Orders 3–5.

**Decision: ACCEPT**

The disposable Phase 3 rehearsal **PASS**es the runbook criteria and substantiates
the H1–H5 design on an isolated docker-in-docker host. This ACCEPT closes the
**design + disposable proof** gate for the egress ACL residual’s engineering
track. It does **not** authorize production firewall changes, commit, or deploy.

Overall release remains **NO-GO**.

---

## Evidence reviewed

| Artifact | Role |
|----------|------|
| `QUEUE_B_ORDER2_EGRESS_PHASE3_AUTHORIZATION.md` | Explicit Phase 3 auth |
| `QUEUE_B_ORDER2_EGRESS_REHEARSAL.md` | Runbook + results |
| `egress/phase3_results/rehearsal.log` | Probe transcript |
| `egress/phase3_results/VERDICT` | `REHEARSAL_PASS` |
| `egress/phase3_results/docker-user.applied.v4` | Substituted rules |
| `egress/phase3_results/lkg/` | LKG generations |
| `egress/phase3_results/post-rollback.docker-user.S` | Passthrough restored |
| Prior R2 design ACCEPT | Prerequisite |

---

## Runbook criteria

| Block | Verdict |
|-------|---------|
| Pre-flight A1–A10 | **Met** (A4/A8 N/A as documented) |
| V1–V9 | **Met** (all PASS in log) |
| LKG restore without refresh | **Met** |
| Post-rollback R1–R5 | **Met** |
| Production isolation | **Met** — DinD only; removed after |

---

## Findings by severity

### High / Medium

None that block ACCEPT of the disposable proof.

### Low

| ID | Finding | Disposition |
|----|---------|-------------|
| L1 | V6 required forcing a new IP via holder; same-IP recreate leaves identity valid (correct security, weaker as a “stale identity” demo without the holder) | Document in prod runbook: refresh still mandatory; same-IP reuse is OK |
| L2 | Allowlist used public `1.1.1.1` as disposable HTTPS target — not a production feed member | Prod apply must use policy hostnames/feeds only |
| L3 | No refresh daemon coded — rehearsal drove swaps by shell | Implementation still required before prod auth |
| L4 | Dual-network / `textroute_web` topology not simulated | Carry to production cutover inventory |

### Info

| ID | Finding |
|----|---------|
| I1 | `IPV6_MODE=disable_on_coaching_networks` proven on disposable; prod must re-run checklist |
| I2 | Cursor U1 still OPEN for production LLM lock claims |
| I3 | This ACCEPT ≠ production egress authorization request |

---

## Verdict summary

| Gate | Result |
|------|--------|
| Phase 3 disposable rehearsal | **ACCEPT** |
| Production egress apply | **Not authorized** — needs separate signed auth + live inventory |
| Commit / deploy / release | **Not authorized** |

**Explicit verdict: ACCEPT** Phase 3 disposable proof. Next human decision:
whether to open a **production** egress apply authorization (separate artifact),
or continue other Order 2 residuals (DB cutover signature, UID/ceilings).
