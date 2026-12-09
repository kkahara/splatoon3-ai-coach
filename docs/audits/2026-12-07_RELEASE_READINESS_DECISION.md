# Release Readiness Decision (Consolidated)

Date: 2026-12-07

Source of truth:
- Consolidated audit ledger: `docs/audits/2026-12-07_FULL_AUDIT_REMEDIATION_STATUS.md`
- Audit canvas: `canvases/application-audit-2026-12-06.canvas.tsx`

Mode:
- Read-only decision document.
- No commit, no deploy, no production enablement actions performed here.

**Overall release: NO-GO**

**Confirmed track transition (2026-12-07):**
- Queue A acceptance **frozen** (no further acceptance work unless trigger/new finding).
- Queue B (`QUEUE_B_PREREQUISITES.md`) is the **only** active release-readiness track; all five items **Open**.
- Accepted-but-undeployed findings stay closed on acceptance.
- Commit / deploy / production authorization: **not granted**.
- **Audit closure is not release authorization.**

## 0. Decision Rule (strict)

This doc intentionally does **not** auto-accept findings because tests passed,
and does **not** treat accepted remediation as deployment approval.

Vocabulary (same as the full-audit ledger):
- **Accepted remediation** = Implemented / Tested / Independently Reviewed / Accepted
- **Deployed remediation** = Committed / Deployed / Production-Authorized

Release eligibility requires **all** of:
1. Each finding is either (a) evidence-approved / Accepted, or (b) covered by an **explicitly approved release exception** (exception ≠ Accepted).
2. Queue B items 1–2 operationally verified (proxy CIDRs; S10 residuals incl. edge JSON budgets).
3. Queue B items 3–5: explicit commit, deployment, and production authorization for the accepted ship set.

Priority / freeze policy: `docs/audits/2026-12-07_OPEN_FINDINGS_PRIORITY.md`.  
Controlling worklist: `docs/audits/2026-12-07_QUEUE_B_PREREQUISITES.md`.

Multi-host admission is **explicitly unsupported** until shared admission coordination exists.

## 1. 23-Finding Closure Gate

### 1.1 Required outcome

For **every** finding among:
- Security: `S1`–`S11`
- Reliability: `R1`–`R2`
- Performance: `P1`–`P5`
- Contributing/refactors: `C1`–`C5`

You must record one of:
- **Evidence-approved closure** (acceptable evidence present), or
- **Explicitly approved exception** (risk accepted / deferred), including the scope and owner.

### 1.2 Current ledger status (accepted remediation vs deployed remediation)

Refer to `docs/audits/2026-12-07_FULL_AUDIT_REMEDIATION_STATUS.md` for the per-finding lifecycle states.

Use two distinct axes:

| Axis | Meaning | S8 today |
|------|---------|----------|
| **Accepted remediation** | Finding intent satisfied in working tree; tested; independently reviewed; accepted → audit may be CLOSED | **Yes / CLOSED** |
| **Deployed remediation** | Committed, deployed, and/or production-authorized | **No** (all three still No) |

This release-readiness doc marks which findings still need evidence-approved closure **or** an explicit exception for the 23-finding gate, and separately whether accepted remediations are live.

#### Security findings

- `S1`–`S7`: **Accepted remediation CLOSED** (Band 0 independent reviews ACCEPT for S1–S5,S7; S6 already Accepted; S8 separately CLOSED). **Deployed remediation incomplete** for all — require explicit commit/deploy/production authorization.
- `S6` (abuse counters + rate-file hygiene + proxy trust): **Code-verified**, but **release depends on operational verification**:
  - `PUBLIC_TRUST_PROXY=1`
  - `PUBLIC_TRUSTED_PROXIES` must include the *actual* reverse-proxy peer addresses for the `textroute_web` ingress path.
- `S8`: **Accepted remediation COMPLETE / audit CLOSED** (F1 + F5 + F6; independent reviews ACCEPT). Ledger: `docs/audits/2026-12-07_S8_STATUS.md`. **Deployed remediation incomplete**: not committed, not deployed, not production-authorized; optional production legacy-token migrate still not authorized.
- `S9`–`S11`: **Accepted remediation CLOSED** (S9 lockfile fix; S10 app ingress + review ACCEPT; S11 operator-only scope). Deployed=No for S9/S10 code; S11 is scope-only.

#### Reliability findings

- `R1`–`R2`: **Accepted remediation CLOSED** (Band 0); Deployed=No; single-host assumptions remain in scope.

#### Performance findings

- `P1`–`P5`: **Open** (Accepted=No; Deployed=No). Band 3 — prefer exception packets unless a measured trigger pulls remediation.

#### Contributing / refactors

- `C4`, `C1`: **Accepted remediation CLOSED** (`C4_C1_STATUS.md`); Deployed=No.
- `C2`, `C3`, `C5`: **Open** — trigger-based only; prefer Queue B exceptions until pulled.
- Queue A non-trigger stack is complete; remaining release work is **Queue B**
  (`QUEUE_B_PREREQUISITES.md`).

### 1.3 Closure gate verdict

**Not eligible for GO yet** because:
- Open deferred findings remain (`P1`–`P5`, `C2`, `C3`, `C5`) and need remediation **or** explicit exceptions, and
- Accepted-but-undeployed remediations still need commit/deploy/production authorization, and
- S6/S10 operational prerequisites (proxy CIDRs, edge budgets, etc.) are unverified.

Security Band 1 (`S9`–`S11`) and contributor Band 2 (`C4`, `C1`) no longer block the **finding-closure** half on acceptance. Deployed remediation remains a separate authorization track.

### 1.4 Exception list (required for GO; currently unapproved)

The following would need explicit approval (names/owners to be filled):
- Deferred performance exceptions: `P1`, `P2`, `P3`, `P4`, `P5`
- Deferred contributor/refactor exceptions: `C2`, `C3`, `C5`

No longer open exceptions (accepted remediation closed): `S1`–`S11`, `R1`–`R2`, `C1`, `C4`.
Shipping any of those code remediations still requires the commit/deploy/production-authorization track.

Until the remaining exceptions are explicitly approved (and operational prerequisites hold), the closure gate remains **NO-GO**.

## 2. Security Gate

### 2.1 Required scope

This gate covers:
- Authentication throttles (`S5`)
- Abuse controls and counters correctness (`S6`)
- Trusted proxy boundary enforcement (`S6`)
- Worker isolation and bounded stages (`S4`)

### 2.2 Evidence anchors (read-only)

Authentication throttles:
- `tools/public_site/app.py` (auth throttles and routing)
- `tools/public_site/limits.py` (shared lock + bounded rate buckets)
- `tests/test_public_auth_throttle.py` (focused auth throttle coverage, where runnable)

Abuse counters + rate-file hygiene:
- `tools/public_site/store.py`:
  - atomic `os.replace` plus explicit `os.chmod(temporary, 0o600)` before replace
- `tools/public_site/limits.py`:
  - serialized admission with an `fcntl` lock and stale key pruning

Trusted proxy boundary:
- `tools/public_site/app.py`:
  - `_client_ip()` honors forwarded headers only when:
    - `settings.trust_proxy` is enabled, and
    - the immediate TCP peer IP is in `settings.trusted_proxy_cidrs`
- `tools/public_site/settings.py`:
  - `trust_proxy=_flag("PUBLIC_TRUST_PROXY")`
  - `trusted_proxy_cidrs=_proxy_networks("PUBLIC_TRUSTED_PROXIES")`

Worker isolation / deadlines:
- `tools/public_site/worker.py`:
  - stage timeout uses a process group kill (SIGTERM then SIGKILL) on expiry

### 2.3 Security gate operational prerequisites

Proxy CIDR verification is mandatory operationally (must be verified in the real deployment topology):
- Confirm production reverse proxy peer addresses are within `PUBLIC_TRUSTED_PROXIES`.
- If the allowlist is empty, forwarded headers are ignored and the client IP falls back to the immediate peer IP (fail-closed by design).

### 2.4 Security gate verdict

- **Mechanisms**: Pass (code evidence and targeted tests exist for the remediated parts).
- **Operational proxy CIDR verification**: Required prerequisite for a GO decision.

Given the presence of unresolved findings in the 23-finding gate, the overall release remains NO-GO even if security mechanisms pass.

## 3. Payment Gate

### 3.1 Required scope

This gate covers:
- Payment lifecycle transitions (paid/unpaid/checkout states)
- Webhook handling correctness and idempotency
- Reconciliation safeguards for payment-to-queue and post-crash recovery (`R1`)

### 3.2 Evidence anchors (read-only)

Payment webhook + reconciliation wiring:
- `tools/public_site/service.py`:
  - `apply_webhook()` and `record_paid_session()`
  - `reconcile_open_checkout()` which replays queue attempt when payment is already paid

Queue eligibility and crash recovery:
- `tools/public_site/payments.py`:
  - `try_queue` (transactional gate update)
  - `ready_ids()` for crash recovery after payment-to-queue handoff
  - `unfinished_queue_ids()` for local received projections when a local write races with queue admission

### 3.3 Payment gate verdict

Mechanisms appear aligned with the remediated failure modes (`R1`).

However, **the release is still NO-GO** until the full 23-finding closure gate is satisfied (including performance/deferred security findings).

## 4. Capacity Gate

### 4.1 Required scope

This gate covers:
- Queue admission correctness and concurrency serialization
- Resource limits and stage deadlines
- Single-host assumptions and explicit out-of-scope multi-host admission

### 4.2 Evidence anchors (read-only)

Queue admission serialization:
- `tools/public_site/store.py`:
  - `capacity_guard()` serializes queue-capacity check + reservation with `.capacity.lock` and `fcntl.flock`
  - `unfinished_count()` counts video submissions in `UNFINISHED`

Late-pay reopen occupancy:
- `tools/public_site/recording_store.py`:
  - `reconcile(max_open=...)` and helper activation paths now respect the open-capacity cap under the shared capacity guard.

Worker capacity bounds:
- `tools/public_site/settings.py`:
  - `max_concurrent_jobs` per worker key
- `tools/public_site/worker.py`:
  - stage timeout hard deadlines kill the process group and release worker slot.

### 4.3 Capacity gate verdict

Pass for the remediated S6 queue admission and late-pay reopen behavior.

Release remains NO-GO due to open trigger-based findings (`P1`–`P5`, `C2`,
`C3`, `C5`), unverified ops prerequisites, and Accepted-but-undeployed
remediations awaiting separate commit/deploy authorization.

## 5. Operational Gate

### 5.1 Required scope

This gate covers:
- Environment configuration correctness
- File permissions and atomic replacement expectations
- Monitoring hooks for queue health
- Rollback plan

### 5.2 Evidence anchors (read-only)

Environment configuration:
- `tools/public_site/settings.py` for proxy and core env toggles.

Proxy env documentation:
- `.env.example` now documents `PUBLIC_TRUST_PROXY` and `PUBLIC_TRUSTED_PROXIES` expectations.

Rate-file permissions:
- `tools/public_site/store.py` ensures the temporary file is `0600` before `os.replace`.

Monitoring:
- `tools/public_site/monitor.py` provides a human-readable submission state and `unfinished` / `max_queued` display.

### 5.3 Operational gate prerequisites checklist (must be verified)

- `PUBLIC_TRUST_PROXY=1`
- `PUBLIC_TRUSTED_PROXIES` contains the *actual* immediate reverse-proxy peer CIDRs for `textroute_web`
- SMTP and Stripe secrets are set to valid non-empty values (so runtime does not fail open).
- Worker stage timeout envs remain in safe operational defaults (do not reduce below required stage durations without evidence).

### 5.4 Operational gate verdict

Operational readiness is **conditionally satisfied** once the proxy CIDRs are verified.

Overall release remains NO-GO pending 23-finding closure decisions.

## 6. Release Authorization (Explicit GO / NO-GO)

### 6.1 Decision: NO-GO (current)

**NO-GO.** Queue A acceptance frozen. Active track is Queue B execution order
(`QUEUE_B_PREREQUISITES.md`), all **Open**:

**Next milestone (Order 1 — still Open):**  
1. Inspect live production ingress topology → 2. Identify actual peer CIDRs →
3. Verify against `PUBLIC_TRUSTED_PROXIES` → 4. Record evidence in Queue B →
5. Explicit ops sign-off before the Order 1 row leaves Open.

Then Order 2 (S10 residuals incl. edge JSON budgets) → 3 commit auth →
4 deploy auth → 5 production auth.

Until Order 1 is signed: Queue A frozen; release **NO-GO**; commit/deploy/
production authorization not granted. Parallel exceptions for `P1`–`P5` /
`C2`/`C3`/`C5` allowed (owner/scope/rationale/expiry); exceptions ≠ acceptance;
ops verification ≠ deploy auth.

### 6.2 Sign-off fields (fill after review)

- Release Manager: __________________
- Security Reviewer: __________________
- Payment/Queue Reviewer: __________________
- Ops/Deployment Reviewer: __________________
- Queue A acceptance: **FROZEN** (S1–S11, R1–R2, C1, C4 Accepted CLOSED where applicable)
- Queue B execution order (`QUEUE_B_PREREQUISITES.md`) — all **Open**:
  1. Production proxy CIDRs (evidence recorded; ops signed): **No** — ______
  2. S10 ops residuals (incl. edge JSON budgets): **No** — ______
  3. Explicit commit authorization: **No** — ______
  4. Explicit deployment authorization: **No** — ______
  5. Explicit production authorization: **No** — ______
- Parallel exception packets (owner / scope / rationale / expiry):
  - P1–P5: __________________
  - C2 / C3 / C5: __________________

