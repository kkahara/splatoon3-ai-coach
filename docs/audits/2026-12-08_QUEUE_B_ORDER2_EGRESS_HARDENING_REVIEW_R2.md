# Independent review R2 — egress ACL H1–H5 resolutions

Date: 2026-12-08  
Reviewer: independent read-only pass against updated Phase 2 policy,
NON-APPLIED templates, LKG/IPv6/rehearsal docs (no production SSH; no apply).  
Prior review: [2026-12-08_QUEUE_B_ORDER2_EGRESS_HARDENING_REVIEW.md](2026-12-08_QUEUE_B_ORDER2_EGRESS_HARDENING_REVIEW.md) (**KEEP OPEN**).  
Scope: five acceptance criteria after H1–H5 design resolutions.  
Out of scope: Phase 3 execution; production apply; Orders 3–5.

**Decision: ACCEPT (design gate)**

The H1–H5 resolutions close the prior KEEP OPEN gaps **at the design / runbook
layer**. Disposable `iptables-restore --test` / `ip6tables-restore --test`
confirms the new rule shape parses. This ACCEPT does **not** authorize Phase 3
behavioral rehearsal execution or production firewall changes.

Overall release remains **NO-GO**.

---

## Acceptance criteria

| # | Criterion | Verdict |
|---|-----------|---------|
| 1 | Fail-closed: missing vars, empty source sets, malformed inputs, failed updates cannot create unintended access | **Met** (design) |
| 2 | Atomicity: no intermediate firewall state exposes traffic during source-set replacement | **Met** (design) |
| 3 | IPv6 parity: no alternate IPv6 route bypasses intended restrictions | **Met** (design) |
| 4 | Recovery: last-known-good restorable without the failed update mechanism | **Met** (design) |
| 5 | Operational safety: rehearsal has explicit rollback, verification, and abort criteria | **Met** (runbook; not executed) |

---

## Evidence reviewed

| Artifact | Role |
|----------|------|
| `QUEUE_B_ORDER2_EGRESS_POLICY.md` | §§3.1, 4, 7.4–7.5, 9.4, 13 |
| `egress/DOCKER-USER.ipv4.rules.template` | Unknown WAN DROP; exempt RETURN |
| `egress/DOCKER-USER.ipv6.rules.template` | H3 mirror |
| `egress/ipsets.conf.template` / `ipsets.ipv6.conf.template` | app + exempt + dst |
| `egress/LKG.md` | On-disk LKG + restore without refresh |
| `egress/IPV6_DISABLE_CHECKLIST.md` | Disable-mode proof rows |
| `QUEUE_B_ORDER2_EGRESS_REHEARSAL.md` | Abort / verify / rollback / post-rollback |
| Syntax re-run 2026-12-08T08:41Z | `SYNTAX_CHECK_OK_V4_V6` |

---

## Criterion notes

### 1 — Fail-closed — Met

Prior H1: `!app_src → RETURN` left missing app identity unrestricted.

**Now:** WAN path is allowlisted app → DROP known app → RETURN exempt →
**DROP unknown**. Recreate before identity swap denies WAN (availability, not
fail-open). Overlap app∩exempt refused. Empty app_src does not grant WAN.
Failed refresh does not swap. Missing `WAN_OIF` → refuse apply.

Low residual: refresh **implementation** still absent; enforceability is
contractual until coded. Does not reopen the design defect.

### 2 — Atomicity — Met

`staging_swap_only`; full batch validate; ordered `ipset swap`; no live
add/del replace. Unknown DROP means unclassified SIPs are not permissive
during multi-set sequences. Destination widening only via one validated swap.

### 3 — IPv6 — Met (design)

Both paths supplied: disable checklist **or** mirror templates + v6 syntax
fixtures (`SYNTAX_CHECK_OK_V4_V6`). Live disable proof / mirror apply remains
Phase 3 (P3-4).

### 4 — Recovery — Met

`LKG.md` defines directory layout, `meta.json`, write triggers, hash checks,
and restore via `ipset restore` + `iptables-restore --noflush` without refresh.
Distinguished from passthrough rollback and emergency bypass.

### 5 — Operational safety — Met (runbook)

Rehearsal doc defines A1–A10 abort, V1–V9 verification (incl. H1 recreate
deny), LKG drill, §6 rollback, R1–R5 post-rollback acceptance, and explicit
non-authorization of Phase 3/prod. Status **NOT EXECUTED**.

---

## Findings by severity

### High / Medium

None that block design-gate ACCEPT.

### Low

| ID | Finding | Disposition |
|----|---------|-------------|
| L1 | No refresh/apply implementation yet — knobs are design contracts | Phase 3 implements against policy |
| L2 | Exempt inventory on shared `textroute_web` must be complete or neighbors’ WAN drops | Rehearsal V4 + inventory prerequisite |
| L3 | Fail-closed recreate denies app WAN until refresh — ops must alert/SLO | Document in Phase 3 ops notes |

### Info

| ID | Finding |
|----|---------|
| I1 | Prior review KEEP OPEN remains historical; this R2 supersedes for the five criteria |
| I2 | Cursor U1 still OPEN — correct refuse-to-apply when provider=cursor and hosts empty |
| I3 | Production and Phase 3 execution **not** authorized by this ACCEPT |

---

## Verdict summary

| Gate | Result |
|------|--------|
| Five acceptance criteria (design / runbook) | **ACCEPT** |
| Phase 3 disposable execution | **Not authorized — consider separately** |
| Production egress apply | **Not authorized** |
| Commit / deploy / release | **Not authorized** |

**Explicit verdict: ACCEPT** the H1–H5 design resolutions against the five
criteria. Next step for humans: decide whether to authorize Phase 3 execution
of `QUEUE_B_ORDER2_EGRESS_REHEARSAL.md` on disposable only.
