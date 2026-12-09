# Authorization request — Order 4 (UNSIGNED)

Date: 2026-12-08  
Status: **UNSIGNED — no build, no activate, no production change**  
Checkpoint preserved; ready for an authorization decision only.  
Prerequisite: final confirmation gate in  
[ORDER4_DEPLOYMENT_READINESS.md](2026-12-08_QUEUE_B_ORDER4_DEPLOYMENT_READINESS.md)  
Ledger: [ORDER4_EXECUTION_LOG.md](2026-12-08_QUEUE_B_ORDER4_EXECUTION_LOG.md)
(independent fields; T0 rollback identity immutable after fill)  
Order 3 complete: [ORDER3_EXECUTION_LOG.md](2026-12-08_QUEUE_B_ORDER3_EXECUTION_LOG.md)

---

## Phase rule (mandatory)

| Phase | If authorized | Does **not** imply |
|-------|---------------|--------------------|
| **Build** | Produce image from tip `995ad01…`; record digest in ledger §Built | Activate, Deployed, Order 5 |
| **Activate** | Point prod at that digest; recreate app; ledger §Activated | Verified / Deployed / Order 5 |
| **Verify** | Run checks; ledger §Verified; Deployed only if pass | Order 5 GO |

**A successful image build is not permission to activate.**  
Signer may Approve **build-only**, or **build+activate+verify**, but must state which.

---

## Pre-sign confirmation (all required)

Before Approve, reviewer confirms readiness gate filled for:

1. Exact A/B/C hashes (tip = C).  
2. Plan to capture T0 digest + exact rollback command.  
3. New image digest recorded after build (before any activate).  
4. DB `coach_app` / `coach_migrator` compatibility checks.  
5. UID 10001 + writable `/data/public`.  
6. Egress verification (no filter rewrite by default).  
7. Abort conditions + rollback acceptance criteria.

Dual-URL surgical image (`607ca4642366`) is **not** the ship identity.

---

## What Approve covers (signer must check one)

- [ ] **Build only** — §Built; stop; separate auth required to activate.  
- [ ] **Build + activate + verify** — all ledger sections under abort/rollback rules.  

Out of scope either way: Order 5; legacy `coach` SUPERUSER strip; S8 legacy
migrate; egress redesign; tower/R2 WT.

---

## Sign-off

| Role | Name | Date | Decision |
|------|------|------|----------|
| Release / Ops | __________________ | ______ | Approve / Reject |
| Scope (required if Approve) | Build-only **or** Build+activate+verify: ________ | | |

**Unsigned ⇒ no build, no activate.**
