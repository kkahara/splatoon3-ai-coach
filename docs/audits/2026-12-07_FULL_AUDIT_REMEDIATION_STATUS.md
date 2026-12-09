# Full Audit Remediation Status (Consolidated)

Date: 2026-12-07  
Scope: Reconciliation of the original 23 findings from `application-audit-2026-12-06.canvas.tsx` against the current working tree, observed tests, and current docs.  
Mode: Read-only reconciliation of implementation evidence; no deploy actions.

## Status Vocabulary

**Accepted remediation** (finding may be audit-closed while still undeployed):

- **Implemented**: Code changes present in the working tree that address the finding's implementation intent.
- **Tested**: Targeted or related tests were observed passing in this session or in prior recorded audit runs.
- **Independently Reviewed**: Separate review pass (distinct from implementation) completed and recorded.
- **Accepted**: Explicit acceptance that the finding's remediation intent is satisfied in this audit lineage (does **not** imply committed or live).

**Deployed remediation** (runtime / release track; independent of audit acceptance):

- **Committed**: Changes committed to git.
- **Deployed**: Changes promoted to a runtime environment.
- **Production-Authorized**: Explicit approval to release/deploy to production.

A finding can be **Accepted = Yes** and still **Committed/Deployed/Production-Authorized = No**.

**Freeze:** Queue A completed acceptance work is frozen. Do **not** reopen an
Accepted finding merely because it has not shipped. Release readiness continues
only on **Queue B**: `docs/audits/2026-12-07_QUEUE_B_PREREQUISITES.md`.
**Overall release: NO-GO.**

## Executive Position (Current)

- Security remediation **S1-S7**: substantial implementation progress, with S6 verification gaps closed in code.
- Reliability **R1-R2**: implemented in working tree.
- Auth + abuse protection through **S5/S6**: implemented and targeted-tested.
- Queue admission serialization including late-pay reopen: implemented.
- Proxy trust boundary: enforced in app code and documented, but production CIDR configuration remains a deployment prerequisite.
- Security **S8**: **accepted remediation / audit CLOSED** (F1 path B + F5/F6 implemented; independent reviews ACCEPT) — see `docs/audits/2026-12-07_S8_STATUS.md`. **Not deployed remediation**: still uncommitted, undeployed, and not production-authorized.
- Band 0 accepted remediation CLOSED: **S1–S5, S7, R1–R2** (`BAND0_INDEPENDENT_REVIEW.md`). S6/S8 Accepted. **S10** Accepted (ingress app controls); **S9** remediated (lockfile advisories cleared); **S11** Accepted via operator-only scope decision. Deployed remediation still No for all code remediations.
- Open findings (Accepted=No): **P1–P5, C2, C3, C5** (trigger-based). **C4** and **C1** Accepted in working tree (`docs/audits/2026-12-07_C4_C1_STATUS.md`).
- Working-tree commit/deploy/release status overall: **not committed, not deployed, not production-authorized**.

## 23-Finding Authoritative Ledger

| ID | Finding | Implemented | Tested | Independently Reviewed | Accepted | Committed | Deployed | Production-Authorized | Evidence (changed files/tests) | Remaining limitations / notes |
|---|---|---|---|---|---|---|---|---|---|---|
| S1 | Upload binding integrity | Yes | Yes | Yes | **Yes (audit closed)** | No | No | No | `tools/public_site/service.py`, `storage.py`, `worker.py`; `tests/test_public_upload_binding.py`; `docs/audits/2026-12-07_BAND0_INDEPENDENT_REVIEW.md` | **Accepted.** Deployed=No. R2 conditional/metadata = ops verify. |
| S2 | Account atomicity races | Yes | Yes | Yes | **Yes (audit closed)** | No | No | No | `tools/public_site/accounts.py`; `tests/test_public_account_atomicity.py`; Band0 review | **Accepted.** Deployed=No. |
| S3 | SMTP TLS peer auth | Yes | Yes | Yes | **Yes (audit closed)** | No | No | No | `tools/public_site/mail.py`, `notices.py`, `contact.py`, `admin_alerts.py`; `tests/test_public_smtp_tls.py`; Band0 review | **Accepted.** Prod cert-chain handshake = ops verify. Deployed=No. |
| S4 | Subprocess bounds / slot release | Yes | Yes | Yes | **Yes (audit closed)** | No | No | No | `tools/public_site/worker.py`, `settings.py`; `tests/test_public_subprocess_bounds.py`; Band0 review | **Accepted.** Container USER/CPU/mem isolation remains deploy-level. Deployed=No. |
| S5 | Auth throttling | Yes | Yes | Yes | **Yes (audit closed)** | No | No | No | `tools/public_site/app.py`, `limits.py`, `settings.py`, `errors.py`; `tests/test_public_auth_throttle.py`; Band0 review | **Accepted.** IP buckets depend on S6 proxy ops. Deployed=No. |
| S6 | Abuse counters, capacity, proxy trust | Yes | Yes | No | **Yes (explicit)** | No | No | No | `tools/public_site/limits.py`, `tools/public_site/store.py`, `tools/public_site/service.py`, `tools/public_site/recording_service.py`, `tools/public_site/recording_store.py`, `tools/public_site/app.py`, `.env.example`; `tests/test_public_abuse_controls.py`, targeted `test_public_recordings.py` cases | **Production prerequisite**: set `PUBLIC_TRUSTED_PROXIES` to real reverse-proxy peer CIDRs. Multi-host admission remains out of scope (single-host file-lock design). |
| S7 | Expiry identity cleanup parity | Yes | Yes | Yes | **Yes (audit closed)** | No | No | No | `tools/public_site/service.py`, `models.py`; `tests/test_public_expiry_identity.py`; Band0 review; `docs/follow-ups/retention-deletion.md` (S7 follow-up **complete**) | **Accepted.** Deployed=No. Unpaid/ordinary identity scrub parity closed; broader leftovers remain policy-only. |
| S8 | Share scope (read/write capability split) | Yes | Yes | Yes (F1-B C5; F5/F6 review) | **Yes (audit closed)** | **No** | **No** | **No** | S8-A–F5/F6 in working tree; `docs/audits/2026-12-07_S8_STATUS.md`; `…_S8_PRIMARY_HASH_GUARD_REVIEW.md`; `…_S8_F5_F6_REVIEW.md`; `tests/test_public_share_*.py` | **Accepted remediation:** finding CLOSED. **Deployed remediation:** not started (uncommitted / undeployed / not production-authorized). Optional Low/Info hardening only. |
| S9 | Frontend dependency advisories | Yes | Yes | Yes | **Yes (audit closed)** | No | No | No | Lockfile upgrades; `npm audit` 0; UI tests+builds; `S9_FRONTEND_ADVISORIES.md` / `S9_STATUS.md` | **Accepted.** Deployed=No. Queue B = ship lockfiles separately. |
| S10 | Ingress hardening / deployment controls | Yes | Yes | Yes | **Yes (audit closed)** | No | No | No | `request_limits.py`, webhook/dev-upload caps, ffprobe whitelist, prod default-password reject; `tests/test_public_ingress_hardening.py`; `S10_STATUS.md` | **Accepted.** Queue B residuals: edge body budgets, egress ACL, DB least-privilege, container UID/ceilings, **unwired `json_body_max_bytes`** (settings-only; not middleware). Deployed=No. |
| S11 | VMV/capture trust boundary hardening | N/A (scope) | N/A | Yes (scope doc) | **Yes (scope closed)** | N/A | N/A | N/A | `docs/audits/2026-12-07_S11_OPERATOR_SCOPE.md` | **Accepted via operator-only scope.** Reopens if VMV/capture exposed beyond trusted operators. |
| R1 | Paid-job handoff recovery | Yes | Yes | Yes | **Yes (audit closed)** | No | No | No | `service.py`, `payments.py` (`unfinished_queue_ids`); payments/recordings recovery tests; Band0 review | **Accepted.** Deployed=No. Single-host; maintain abort-on-first-error residual; overlaps P2 scan growth. |
| R2 | Tower same-frame cue eligibility/backdating | Yes | Yes | Yes | **Yes (audit closed)** | No | No | No | `tower_took.py`, `tower_control_state.py`, `tower_opponent_lost.py`, `state.py`; ambiguous-frame tests; Band0 review | **Accepted.** Deployed=No. Tower events/scenarios still deferred. |
| P1 | Cadence frame conversion optimization | No | No | No | No | No | No | No | — | **Open / trigger-based.** Exception unless SLO miss. |
| P2 | Idle worker reread reduction | No | No | No | No | No | No | No | — | **Open / trigger-based.** Exception + queue/lag metrics. |
| P3 | Fusion duplicate grouping work | No | No | No | No | No | No | No | — | **Open / trigger-based.** Pull before major fusion work. |
| P4 | Match-evidence indexing reuse | No | No | No | No | No | No | No | — | **Open / trigger-based.** Scaling backlog. |
| P5 | Streamed evidence fingerprinting | No | No | No | No | No | No | No | — | **Open / trigger-based.** Early opt if memory pressure. |
| C1 | Fresh-checkout contributor lane | Yes | Yes (CI designed) | Yes | **Yes (audit closed)** | No | No | No | CI Postgres + frontend tests; skip private crops / missing F11 history; CONTRIBUTING `[dev,web]`; `C4_C1_STATUS.md` | **Accepted CLOSED.** Deployed=No until Queue B ship auth. |
| C2 | Public service split by responsibility | No | No | No | No | No | No | No | No refactor implementation observed. | **Open.** Trigger-based Band 4. |
| C3 | Frontend/backend contract cleanup | No | No | No | No | No | No | No | No implementation observed. | **Open.** Trigger-based Band 4. |
| C4 | License/security-reporting/task-map docs | Yes | Yes (doc review) | Yes | **Yes (audit closed)** | No | No | No | `LICENSE`, `SECURITY.md`, pyproject license field, README/CONTRIBUTING/AGENTS updates; `C4_C1_STATUS.md` | **Accepted CLOSED.** Open SPDX still a maintainer product choice. Deployed=No. |
| C5 | Tower score pending-confirmation dedup | No | No | No | No | No | No | No | No implementation observed for this refactor. | **Open.** Trigger-based Band 4. |

## Evidence Summary by Implementation Slice

### Slice completed in working tree

- **Phase A**: S1, S2, S3
- **Phase B**: R2
- **Phase C**: S7, R1, S4, S5, S6
- **S8**: F1 primary-hash guard + F5 guest read-only share + F6 share/legacy expiry (accepted remediation; not deployed)

### Key test evidence observed in this session lineage

- `tests/test_public_abuse_controls.py`: pass (S6 including proxy/capacity/rate-file behaviors).
- `tests/test_public_recordings.py` targeted cases for late-pay reactivation/capacity: pass in disposable PostgreSQL run.
- S8 focused suites (disposable Postgres): `tests/test_public_share_primary_hash_guard.py`, `tests/test_public_share_f5_f6.py`, `tests/test_public_legacy_share_migration.py`, plus share regressions in accounts/recordings.
- Prior focused runs (recorded in this session lineage) include pass results for new targeted suites:
  - `tests/test_public_upload_binding.py`
  - `tests/test_public_account_atomicity.py`
  - `tests/test_public_smtp_tls.py`
  - `tests/test_public_subprocess_bounds.py`
  - `tests/test_public_auth_throttle.py`
  - `tests/test_public_expiry_identity.py`

## Reconciliation Notes

- This ledger intentionally separates **accepted remediation** (Implemented / Tested / Independently Reviewed / Accepted) from **deployed remediation** (Committed / Deployed / Production-Authorized) for **every** finding, not only S8.
- **S8** is the template: Accepted=Yes / audit CLOSED while Committed/Deployed/Production-Authorized remain **No**.
- Open findings (`P1`–`P5`, `C2`, `C3`, `C5`) stay Accepted=No until remediated **or** until a Queue B release exception is recorded — an exception does not flip Accepted to Yes. Closed reviews for Band 0 + S8–S11 + C1/C4 are reconciled into this ledger; Accepted ≠ Deployed.
- For S6, accepted remediation is complete; production correctness still depends on deployment-side proxy CIDR configuration (deployed-remediation / ops track).
- No evidence in this reconciliation indicates the branch has been committed or deployed.
- Multi-host queue admission remains out of scope of the current single-host file-lock architecture and should not be inferred as solved.
- Engineering priority: Queue A acceptance **frozen**; only active release track is
  Queue B — `docs/audits/2026-12-07_QUEUE_B_PREREQUISITES.md` /
  `docs/audits/2026-12-07_OPEN_FINDINGS_PRIORITY.md`.

## Release Authorization Gate (Queue B only)

Controlling worklist (all currently **Open** → **NO-GO**):

1. Production proxy CIDR verification  
2. S10 operational residuals, including edge JSON budgets  
3. Explicit commit authorization  
4. Explicit deployment authorization  
5. Explicit production authorization for the accepted ship set  

Plus exceptions (or triggered remediations) for still-open `P1`–`P5`, `C2`,
`C3`, `C5`. Do not reopen Accepted findings for undeployed status.
