# Authorization request — Order 3 commit (Commits A/B/C only)

Date: 2026-12-08  
Status: **APPROVED** — Kenji Kahara (chat 2026-12-08: Order 3 execution
instructions).  
Vocabulary: Accepted ≠ Applied ≠ Deployed.

Prerequisites satisfied for this request:

| Item | State |
|------|-------|
| Order 1 proxy CIDRs | Closed |
| Order 2 runtime path | Closed (dual-URL Deployed surgically) |
| R2 Deployed | **Deferred** — [R2 disposition](2026-12-08_QUEUE_B_ORDER3_R2_DISPOSITION.md) |
| Exception rollup P1–P5 / C2 / C3 / C5 | **Signed** — [exception packets](2026-12-08_QUEUE_B_ORDER3_EXCEPTION_PACKETS.md) |
| Commit boundaries A/B/C | Confirmed — [boundaries](2026-12-08_QUEUE_B_ORDER3_COMMIT_BOUNDARIES.md) |
| Fresh ship-set tests | **229 passed, 0 failed** — [test evidence](2026-12-08_QUEUE_B_ORDER3_TEST_EVIDENCE.md) |

---

## What Approve authorizes

Exactly three git commits on `main`, using the **exact path lists** in the
boundary file:

1. **Commit A** — public-site Accepted remediations (S1–S10, R1, S8 UI, S9),
   dual-URL helpers, F1 test contract alignment, F2 grant-bounded local
   `/api/dev-upload` body limit.  
2. **Commit B** — C1 CI contributor lane + C4 LICENSE/SECURITY/docs.  
3. **Commit C** — `docs/audits/**` ledgers and Order 2–3 prep evidence.

Base: `f0a8e72510ba5a6c49785e704c05eb58b94fff5f`.

---

## Explicitly out of scope (Approve does **not** grant)

| Out of scope |
|--------------|
| Orders 4–5 (build/activate/production GO) |
| Image activation or production deploy |
| Production configuration / DB changes |
| Legacy `coach` SUPERUSER removal |
| S8 production legacy-token migrate |
| R2 WT / tower score fusion / FR–ES packs / `config/models.py` |
| Any deferred finding implementation (P*/C2/C3/C5) |
| Queue A reopen of Accepted CLOSED findings |

---

## Success criteria (after authorized execute)

- Three commits match boundary path lists; exclude list remains unstaged/uncommitted.  
- Ship-set pytest green on the committed tree (same suite as test evidence).  
- Stop again for **Order 4** authorization before any image build/activate.

---

## Sign-off

| Role | Name | Date | Decision |
|------|------|------|----------|
| Release (Order 3 commit auth) | Kenji Kahara | 2026-12-08 | **Approve** |
| Scope note | A/B/C only; R2 deferred; no Orders 4–5; no deploy/image/prod | | |

Hashes: [ORDER3_EXECUTION_LOG.md](2026-12-08_QUEUE_B_ORDER3_EXECUTION_LOG.md).
