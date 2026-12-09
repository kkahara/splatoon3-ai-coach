# S8-C5 — Independent Verification of Primary-Hash Authorization Guard

Date: 2026-12-07  
Mode: **Read-only** independent security review of S8-C4.  
No application code changes, no production migration, no commit, no deployment.

Reviewed:
- `tools/public_site/service.py` (`_require`)
- `tools/public_site/app.py` (`post_guest_feedback` and `{token}` mutation routes)
- `tools/public_site/recording_service.py` (`_contact_request`)
- `tools/public_site/store.py` / `recording_store.py` (lookup surfaces)
- `tests/test_public_share_primary_hash_guard.py`
- `tests/test_public_legacy_share_migration.py` (S8 assertions)
- `docs/audits/2026-12-07_S8_PRIMARY_HASH_GUARD.md`

Second-reader pass: [S8-C5 primary-hash review](90c7a6c9-14bd-438c-9b51-966e48a5b3d0)
(security-review subagent). This document merges that pass with a fresh call-site
audit and an independently executed disposable-Postgres suite.

---

## 1. Verdict

| Question | Answer |
|----------|--------|
| Does every token-accepting **write** path enforce `hash_token(token) == access_token_hash`? | **Yes** |
| Does guest feedback share that invariant? | **Yes** |
| Are unmigrated orphans readable but non-mutating? | **Yes** |
| Are new `by_share_token` shares read-only? | **Yes** |
| Do primary tokens retain intended writes? | **Yes** |
| Any alternate lookup bypass of the guard? | **None found** |
| Migrator compatible / unchanged by C4? | **Yes** (no `allow_share` coupling; C4 did not edit it) |
| **F1-(B) / S8-C4 code remediation** | **ACCEPT** |

Production `--apply` remains recommended **cleanup**, not a security dependency
for write authorization. Broader S8 residual items (deploy-before-migrate
ordering, guest primary-URL share UX, share TTL/revoke) stay tracked outside
F1-(B); they do not reopen this guard finding.

---

## 2. Guard under review

```1202:1211:tools/public_site/service.py
        token_hash = hash_token(token)
        found = self.store.get_by_hash(token_hash)
        if found is None and allow_share:
            found = self.store.get_by_share_hash(token_hash)
        if found is None and self.recordings is not None:
            found = self.recordings.publish(self.recordings.database.by_token(token_hash))
        if found is None:
            raise RequestRejected(404, "not found")
        if not allow_share and token_hash != found.access_token_hash:
            raise RequestRejected(404, "not found")
```

Properties confirmed:

- Hash check runs **after** every lookup branch.
- `allow_share=False` never consults `by_share_token`.
- An orphan `by_token` hit fails the hash check and does not fall through to a
  different authorization outcome.
- Recordings DB `by_token` matches only `submission_snapshot.access_token_hash`,
  so that fallback cannot resolve share/orphan hashes.
- `access_token_hash` is a required `str` on `Submission` — no `None`/empty bypass.

Guest feedback (`app.py`) now calls `_require(token, allow_share=False)` (no
longer bare `get_by_hash`).

---

## 3. Authorization matrix (token-accepting routes)

| Route | Resolver | Primary | New share | Unmigrated orphan | Migrated orphan |
|-------|----------|---------|-----------|-------------------|-----------------|
| `GET /api/submissions/{token}` | `_require()` default | read | read | read | read |
| `GET …/moments/{i}/frame\|clip\|thumbnail` | `_require()` default | read | read | read | read |
| SPA `/review/{token}` | `view` → `_require()` | read | read | read | read |
| `POST …/uploaded` | `confirm` → `allow_share=False` | write | 404 | 404 | 404 |
| `POST …/checkout` | `start_checkout` → `allow_share=False` | write | 404 | 404 | 404 |
| `POST …/reconcile-payment` | `reconcile_checkout_for_token` → `allow_share=False` | write | 404 | 404 | 404 |
| `POST …/feedback` | `_require(allow_share=False)` | write | 404 | 404 | 404 |
| `POST …/verify-contact` | `_contact_request` → `allow_share=False` | write | 404 | 404 | 404 |
| `POST …/contact-email` | `_contact_request` → `allow_share=False` | write | 404 | 404 | 404 |

Non-token routes (session `/api/me/...`, admin, Stripe webhook, notice-confirm
challenge, grant-based media) are out of share-token scope and were not found to
accept orphan share hashes as write credentials.

---

## 4. Bypass analysis

| Candidate | Outcome |
|-----------|---------|
| Bare `store.get_by_hash` on mutation routes | **Removed** from feedback; remaining `get_by_hash` at `arrange_guest_notice` uses `created.token` from create/resend flows that already passed write auth or are create-time primary mint |
| `get_by_share_hash` on writes | Skipped when `allow_share=False` |
| Recordings DB digest lookup | Primary `access_token_hash` only |
| Owner `POST …/share` | Writes `by_share_token` only — no new orphans |
| Migrator | Does not authorize HTTP writes; only moves pointers |

**No write-authorization bypass found** for legacy orphans or new shares.

---

## 5. Checklist (requested verify items)

1. Every write path requires primary hash match — **PASS**
2. Guest feedback same invariant — **PASS**
3. Legacy orphans readable, non-mutating — **PASS** (service + HTTP)
4. New shares read-only — **PASS**
5. Primary retains writes — **PASS**
6. No alternate lookup bypass — **PASS**
7. Migrated vs unmigrated write behavior consistent (both 404) — **PASS**
8. Migrator compatible with guard — **PASS**

---

## 6. Findings by severity

| ID | Severity | Finding | Disposition |
|----|----------|---------|-------------|
| — | Critical / High / Medium / Low | None | — |
| I1 | Info | No dedicated test forces primary resolve via recordings-DB fallback under `allow_share=False`. Code path is primary-hash-only by SQL. | Accept; optional future regression |
| I2 | Info | Read-path `publish()` / locale projection side effects pre-exist; not write capability for share holders | Out of F1-(B) |
| I3 | Info | Mismatched projection `access_token_hash` fails closed (404) on writes | Accept |

---

## 7. Independent test evidence

Environment: disposable PostgreSQL `coach_test` on loopback sockets; isolated
filesystem store; `PUBLIC_LOAD_DOTENV=0`. Executed by this review (not taken from
the C4 author report alone):

```text
tests/test_public_share_primary_hash_guard.py                 5 passed
tests/test_public_legacy_share_migration.py                   6 passed
tests/test_public_accounts.py::test_owner_share_link_opens_…  PASS
tests/test_public_accounts.py::test_guest_feedback_is_stored… PASS
tests/test_public_recordings.py::test_share_token_cannot_…    PASS

→ 14 passed
```

---

## 8. Decision posture

| Item | Status |
|------|--------|
| S8-C4 primary-hash guard (F1-(B)) | **ACCEPT** |
| Write bypass closed in application code | **Yes** |
| Production migration | Still recommended cleanup; not required to keep writes safe |
| F5 guest primary-URL share / F6 TTL-revoke | Separate tracked items |
| This review | Complete; no code changes |

**Explicit verdict: ACCEPT** the S8-C4 primary-hash authorization guard as closing
independent-review finding F1-(B).
