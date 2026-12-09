# Queue B — Controlling release-authorization worklist

Date: 2026-12-07  
**Overall release: NO-GO**

This file is the **controlling** five-item release-authorization checklist.
Orders 1–3 are **Closed** (Order 3 = git commits A–C only). Orders 4–5 remain
**Open**. Deploy / production authorization are **not granted**. Audit closure
is **not** release authorization.

## Governance boundaries

- **Queue A remains frozen.** No further remediation-acceptance work unless a
  defined trigger or new finding arises.
- **Three states stay separate** (see
  `2026-12-08_QUEUE_B_THREE_STATE_VOCABULARY.md`):
  - **Accepted** — remediation passed review (working tree / design).
  - **Applied** — production config/infra changed (may lack matching app image).
  - **Deployed** — corresponding application release is running and verified.
- **Accepted ≠ Applied ≠ Deployed.** Example: DB steps 1–7 are Applied; dual-URL
  app transition is not Deployed.
- **Operational verification does not authorize Orders 3–5.** Completing
  items 1–2 does not flip commit/deploy/production ship authorization.
- **Exceptions do not constitute remediation acceptance.** Time-bounded
  release exceptions for open findings satisfy the finding-closure gate only;
  they do not mark Implemented/Accepted and do not authorize ship.
- **No commit, deployment, or production authorization has been granted** for
  the Accepted ship set (Orders 3–5 Open / No).

## Execution order

| Order | Work item | Current status | Owner slot |
|------:|-----------|----------------|------------|
| 1 | Verify production proxy CIDRs on live host | **Closed** | Ops Kenji Kahara |
| 2 | S10 operational residuals, including edge JSON budgets | **Closed** (runtime path) | Ops Kenji Kahara |
| 3 | Explicit commit authorization | **Closed** — A/B/C committed | Release Kenji Kahara |
| 4 | Explicit deployment authorization | **Open** | Release / Ops ________ |
| 5 | Explicit production authorization | **Open** | Release ________ |

Accepted ship set (Deployed=No until orders 3–5 flip): S1–S10, R1–R2, C1, C4
(S8 if shipping shares; S11 is scope-only).

Sign-off cross-ref: `docs/audits/2026-12-07_RELEASE_READINESS_DECISION.md` §6.

---

## Order 1 — Production proxy CIDR verification

**Status: Closed** (ops sign-off 2026-12-08). Overall release **NO-GO**.
Commit / deploy / production authorization **not granted**. Queue A remains
**frozen**. Closing Order 1 does **not** flip Orders 2–5.

**Acceptance condition:** Complete steps 1–6 below, then obtain **explicit
operations sign-off** (step 7) before changing this checklist row from Open.

### Milestone procedure

| Step | Action | Status |
|-----:|--------|--------|
| 1 | Inspect the **live** production ingress topology | **Done** — `textroute-nginx-1` → `s3-coaching-web:8770` on `textroute_web` |
| 2 | Identify the **actual** peer CIDRs reaching the application | **Done** — immediate peer `172.19.0.2` (`172.19.0.0/16`) |
| 3 | Verify those CIDRs against the production `PUBLIC_TRUSTED_PROXIES` configuration | **Done** — initial mismatch (empty); corrected then matched |
| 4 | Record the evidence in this Queue B checklist (fields below) | **Done** — see evidence + attempt log |
| 5 | Authorized configuration correction (`172.19.0.2/32`) | **Done** — `.env` + app recreate 2026-12-08 |
| 6 | Running configuration reverified | **Done** — peer ∈ allowlist |
| 7 | Obtain **explicit operations sign-off** — only then may the Order 1 row leave Open | **Done** — Kenji Kahara, 2026-12-08 |

Attempt log: `docs/audits/2026-12-07_QUEUE_B_ORDER1_PROXY_CIDR_ATTEMPT.md`.

Do **not** invent CIDRs. Do **not** treat a local or staging topology as
production evidence. Completing steps 1–6 without step 7 leaves the row **Open**.

### Checks

| Check | Status |
|-------|--------|
| Live immediate reverse-proxy peer addresses (`textroute_web` or equivalent) | **Verified** — nginx `172.19.0.2` on `172.19.0.0/16` |
| `PUBLIC_TRUST_PROXY=1` in production | **Verified** — `1` in running container and `.env` |
| `PUBLIC_TRUSTED_PROXIES` matches observed peer CIDRs (empty allowlist fails closed) | **Match after correction** — `172.19.0.2/32` |
| Evidence recorded below | **Recorded** |
| Ops sign-off (required to close Order 1) | **Signed — Kenji Kahara, 2026-12-08** |

Discovery hint (production ops host only):

```bash
docker network inspect textroute_web \
  --format '{{range .Containers}}{{.Name}} {{.IPv4Address}}{{"\n"}}{{end}}'
```

Also capture the configured allowlist from the running app environment (values
only as observed; never paste secrets beyond the CIDR list), e.g. the
`PUBLIC_TRUST_PROXY` / `PUBLIC_TRUSTED_PROXIES` settings in effect.

### Evidence record

- Inspection host / when: **`debian-4gb-hel1-1` (`62.238.8.101`)**, inspect `2026-12-07T21:54:58Z`; correction/reverify `2026-12-08T01:57:12Z` UTC; via `~/programming/keys/hetzner`
- Observed peers / CIDRs: **immediate peer `172.19.0.2` (textroute-nginx-1)**; edge subnet `172.19.0.0/16` (not allowlisted)
- Configured `PUBLIC_TRUST_PROXY`: **`1`**
- Configured `PUBLIC_TRUSTED_PROXIES`: **`172.19.0.2/32`** (was empty; corrected)
- Match result (match / mismatch / fail-closed): **match** after correction (peer ∈ `/32`); nginx IP not compose-pinned — recreate requires re-check
- Evidence artifact / log ref: `docs/audits/2026-12-07_QUEUE_B_ORDER1_PROXY_CIDR_ATTEMPT.md`
- Ops signer / date (step 7): **Kenji Kahara / 2026-12-08**

---

## Order 2 — S10 operational residuals

**Status: Closed** (runtime path 2026-12-08). App-level S10 stays
**Accepted CLOSED**. Residuals do **not** reopen it. Closing Order 2 does
**not** authorize deployment (Orders 4–5).

Attempt / inventory: `docs/audits/2026-12-07_QUEUE_B_ORDER2_S10_RESIDUALS.md`.

| Residual | Status |
|----------|--------|
| Edge body budgets (small JSON/webhook; media stays direct-to-object-storage) | **Done** — nginx `client_max_body_size 1m` (was 800M); 413 verified |
| **Edge JSON request budgets** (covers unwired app `json_body_max_bytes`) | **Partial** — edge `1m` in place; app middleware still unwired (accepted scope) |
| Egress ACL | **Done — ops** — prod ACL applied; Cursor U1 Option A verified 2026-12-08 |
| DB least privilege (runtime ≠ migration; beyond blocking password `coach`) | **Partial** — migrator/app roles + ownership/grants live; app still uses legacy `coach` until dual-URL image + env flip |
| Container UID / resource ceilings | **Done — ops** — uid 10001; mem/cpu/pids limits set |

Ops signer / date (when complete): __________________

---

## Orders 3–5 — Ship authorization (never inferred)

| Order | Gate | Status |
|------:|------|--------|
| 3 | Explicit **commit** authorization for the accepted ship set | **Closed — Yes** (A/B/C; see `ORDER3_EXECUTION_LOG.md`) |
| 4 | Explicit **deployment** authorization | **Open — No** |
| 5 | Explicit **production** authorization | **Open — No** |

Order 3 commit auth does **not** satisfy Orders 4–5.

---

## Parallel owner activity (does not replace orders 1–5)

Owners may prepare **time-bounded exceptions** for trigger-based open findings
while ops runs orders 1–2. Each exception must identify:

| Field | Required |
|-------|----------|
| Finding ID(s) | `P1`–`P5` and/or `C2` / `C3` / `C5` as applicable |
| Owner | Yes |
| Scope | Yes |
| Rationale | Yes |
| Expiry | Yes (dated) |

Exceptions:
- may clear the 23-finding **closure** half of the release gate for those IDs,
- do **not** constitute remediation acceptance,
- do **not** authorize commit, deployment, or production,
- do **not** substitute for orders 1–5.

Suggested owner slots:

- P2 / P5 / P1 / P3 / P4: __________________
- C3 / C2 / C5: __________________

---

## Verdict

**Queue B incomplete → release NO-GO** (Orders 4–5 still Open).  
Next: Order 4 deployment-readiness review  
(`2026-12-08_QUEUE_B_ORDER4_DEPLOYMENT_READINESS.md`), then signed Order 4
auth before any ship-image build/activate. Order 5 remains separate.
