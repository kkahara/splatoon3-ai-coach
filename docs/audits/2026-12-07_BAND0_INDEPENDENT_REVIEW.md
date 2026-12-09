# Band 0 Independent Review — S1–S5, S7, R1–R2

Date: 2026-12-07  
Mode: Read-only acceptance closeout for already-implemented remediations.  
**Does not authorize commit, deploy, or production release.**

Vocabulary:
- **Accepted remediation** = Implemented / Tested / Independently Reviewed / Accepted
- **Deployed remediation** = Committed / Deployed / Production-Authorized (all remain **No**)

Second-reader passes:
- Security review [S1–S3](f5d87aac-874e-4662-876c-58d377316dc5)
- Security review [S4, S5, S7](dcbaac26-e221-4ec2-b173-1699d2ef9a99)
- Reliability second-reader [R1](f4122ed9-f9cd-4ded-b01e-49a6880d238a) (**ACCEPT**);
  R2 completed by parent call-site audit + [explore](897895c4-9dc5-490d-a7a7-7dbd169b7c36)
  after that pass left R2 unread

Parent re-ran targeted tests (working tree, undeployed):
- Non-DB: `test_public_upload_binding`, `test_public_smtp_tls`,
  `test_public_subprocess_bounds`, tower took/opponent-lost/four-lang → **52 passed**
- DB (`coach_test`): `test_public_account_atomicity`, `test_public_auth_throttle`,
  `test_public_expiry_identity` → **18 passed**

---

## Verdict table

| ID | Independently Reviewed | Accepted remediation | Deployed remediation | Notes |
|----|------------------------|----------------------|----------------------|-------|
| S1 | **Yes** | **Yes / CLOSED** | No | Create-only + probed digest + worker mismatch refuse |
| S2 | **Yes** | **Yes / CLOSED** | No | Conditional unverified update + atomic token consume |
| S3 | **Yes** | **Yes / CLOSED** | No | Shared `mail.send_smtp` + `ssl.create_default_context()`; prod handshake = ops |
| S4 | **Yes** | **Yes / CLOSED** | No | Per-stage deadlines + process-group kill + slot release; container isolation = deploy |
| S5 | **Yes** | **Yes / CLOSED** | No | Auth throttles before hash/mail; non-disclosing forgot |
| S7 | **Yes** | **Yes / CLOSED** | No | Shared identity scrub on unpaid + ordinary expiry; backfill/retry |
| R1 | **Yes** | **Yes / CLOSED** | No | `unfinished_queue_ids` recovers stranded PG-queued handoff; single-host remains |
| R2 | **Yes** | **Yes / CLOSED** | No | Shared `same_frame_control_results`; ambiguous frames cannot seed/backdate |

---

## Per-finding summaries

### S1 — Upload binding integrity — **ACCEPT**

Ordinary uploads bind create-only object identity (`If-None-Match: *` / attempt
metadata) and persist the probed SHA-256; worker refuses analyze on digest/attempt
mismatch. Tests cover create-only, concurrent single winner, and mismatch refuse.

Residual (ops): confirm R2 conditional/metadata behavior in the live bucket.

### S2 — Account atomicity — **ACCEPT**

Unverified credential writes require `verified_at IS NULL` with rowcount == 1.
Token consume is a single conditional `UPDATE … RETURNING`. Concurrent
verify/reset/register cases covered under disposable Postgres.

### S3 — SMTP TLS peer auth — **ACCEPT**

All mail paths use `public_site.mail.send_smtp` with
`ssl.create_default_context()`. Failed handshake never login/sends. Production
cert-chain behavior remains a Queue B / ops verification item.

### S4 — Subprocess bounds / slot release — **ACCEPT**

CLI stages honor per-stage timeouts; timeout kills the process group, records
interrupted outcome, cleans scratch, releases the slot. Harmless over-budget
fake stage covered by tests. Full container USER/CPU/memory isolation remains
deployment-level (not required to close the stated stage-stall hole).

### S5 — Auth throttling — **ACCEPT**

Login / forgot / register refreshes throttle before expensive work; forgot
remains non-disclosing at limit; reset cooldown preserves usable link.
Effective IP identity still depends on trusted-proxy config (S6 ops).

### S7 — Expiry identity cleanup parity — **ACCEPT**

`_delete_unpaid` and ordinary expiry share `_clear_expired_identity`; expired
rows with residual identity are backfilled/retried. Broader retention policy
items outside this scrub stay out of scope. Follow-up doc
`docs/follow-ups/retention-deletion.md` updated to match S7 (no longer claims
unpaid identity bypass).

### R1 — Paid-job handoff recovery — **ACCEPT**

Crash between `try_queue` (gate already `queued`) and local `_queue` projection
is recovered via `payments.unfinished_queue_ids()` in `_recover_ready`, in
addition to classic `ready_ids` (paid/received). Design uses recover-after-
`try_queue` rather than moving queue intent into the payment transaction; the
stranded-handoff hole is closed. Single-worker assumption unchanged.

Residuals (non-blocking): one failing recovery can abort that maintain pass
(pre-existing shape; R1 widens the recovered set); unbounded historical
`queued` scan overlaps P2; single-host lock; unrelated
`test_crash_after_payment_before_queue_and_missing_json_recovers` expectation
drift on webhook error surfacing (review-code path, not R1).

### R2 — Tower same-frame cue eligibility — **ACCEPT**

`same_frame_control_results` is shared by took / opponent-lost / control fuser.
`len(cues) != 1` clears ownership / ends groups; mixed 5.0 + clean 5.5 starts
at 5.5 without backdating (`test_ambiguous_frame_does_not_seed_or_backdate_*`
+ four-lang clear-to-unknown: **3 passed** on re-run). No Tower
GameEvents/Scenario expansion (intentional).

---

## Authorization boundary

Band 0 **accepted remediation is CLOSED** for S1–S5, S7, R1–R2.

Deployed remediation for each remains **Committed No / Deployed No /
Production-Authorized No** until separate explicit approval.

Immediate milestone after these reviews: reconcile into the canonical ledger,
record S7 retention follow-up complete, preserve S10 unwired JSON budget as
residual, then S9 → S11 — see `OPEN_FINDINGS_PRIORITY.md`. P*/C2/C3/C5 stay
trigger-based. No commit/deploy implied.
