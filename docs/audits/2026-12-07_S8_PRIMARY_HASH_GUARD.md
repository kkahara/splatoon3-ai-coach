# S8-C4 — Primary-Hash Write Authorization Guard

Date: 2026-12-07  
Mode: Implementation of independent-review finding **F1-(B)**.  
No production migration, no TTL/expiry changes, no payment/Tower/SCLC changes,
no commit, no deployment.

Implements: `docs/audits/2026-12-07_S8_INDEPENDENT_REVIEW.md` § F1 option (B).  
Does not modify: `tools/public_site/legacy_share_migration.py`.

**F1-(B) independently verified and ACCEPT**ed in
`docs/audits/2026-12-07_S8_PRIMARY_HASH_GUARD_REVIEW.md` (S8-C5).  
**S8 overall remains open** — F5 disposition pending; F6 = FIX REQUIRED
(impl not authorized). See `docs/audits/2026-12-07_S8_STATUS.md`. C5/F6
acceptances do not authorize commit, deploy, production migration, or F6
implementation.

---

## 1. Objective

A `by_token` resolution must not imply write capability. Write paths require the
presented token’s hash to equal `Submission.access_token_hash`. Legacy orphan
aliases may still **read** (via default `_require` / share-aware reads) but
cannot mutate.

This closes the legacy write bypass **in application code**, independently of
whether production `--apply` has run.

---

## 2. Changes

| File | Change |
|------|--------|
| `tools/public_site/service.py` | `_require(..., allow_share=False)` rejects when `hash_token(token) != found.access_token_hash` (404) |
| `tools/public_site/app.py` | `post_guest_feedback` uses `_require(token, allow_share=False)` instead of bare `get_by_hash` |
| `tests/test_public_share_primary_hash_guard.py` | **New** service + HTTP matrix for primary / new share / unmigrated orphan / migrated orphan / contact |
| `tests/test_public_legacy_share_migration.py` | Pre-migrate feedback expectation updated to 404 (guard active before migrate) |

### Enforcement rule

```text
_require(token, allow_share=False):
  resolve via by_token / (no share) / recordings primary digest
  if missing → 404
  if hash_token(token) != submission.access_token_hash → 404
  else → submission
```

Read paths keep `allow_share=True` (default): orphan `by_token` aliases and
`by_share_token` aliases still project. New share namespace behavior unchanged.
Migrator untouched.

---

## 3. Tests executed (disposable Postgres)

Environment: loopback `coach_test`, isolated `tmp_path` FS, `PUBLIC_LOAD_DOTENV=0`.

```text
tests/test_public_share_primary_hash_guard.py   .....
tests/test_public_legacy_share_migration.py     ......
tests/test_public_accounts.py                   (full)
tests/test_public_recordings.py                 (full; 1 pre-existing flake deselected)
tests/test_public_abuse_controls.py
tests/test_public_contact_cooldown.py

→ 97 passed, 1 deselected
```

Deselected: `test_crash_after_payment_before_queue_and_missing_json_recovers`
(pre-existing; unrelated to S8-C4).

Covered:

- Primary token: service write resolve + HTTP read/write (feedback, checkout)
- New share: HTTP read; feedback/upload/checkout/reconcile denied
- Unmigrated orphan: service write rejected; HTTP read; five write classes denied;
  review-code contact denied; primary contact/write retained
- Migrated legacy share: still readable and write-denied
- Invalid token: 404
- Primary never rejected by the new guard when hash matches

---

## 4. Remaining risks / open S8 items

1. **Production migrate still recommended** as cleanup (orphans out of `by_token`),
   but is **no longer the sole security control** for write bypass.
2. **Deploy ordering** (F2): ship this code before any production `--apply` so
   migrated links resolve on `by_share_token`.
3. **Guest primary-URL “share”** (F5) disposition still pending.
4. **F6** product direction: FIX REQUIRED (expire shares with submission);
   implementation not authorized.

---

## 5. Decision posture

| Item | Status |
|------|--------|
| F1-(B) primary-hash write guard | Implemented |
| F1-(B) independent review (S8-C5) | **ACCEPT** |
| New share read-only | Unchanged / still PASS |
| Legacy orphan writes without migrate | **Blocked in code** |
| Production migration | Not performed / not authorized by C5 |
| F5 | Disposition pending (`…_S8_STATUS.md`) |
| F6 | FIX REQUIRED; impl not authorized |
| S8 finding | **KEEP OPEN** (F5 + F6 impl) |
| Release posture | Unchanged; no commit/deploy/F6 impl from these acceptances |
