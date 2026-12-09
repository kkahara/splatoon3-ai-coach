# S8-C3 — Independent Review

Date: 2026-12-07  
Mode: Independent security review of S8-A / S8-B / S8-C1 / S8-C2.  
No application code changes, no production migration, no commit, no deployment.

Reviewed artifacts:
- Code: `tools/public_site/store.py`, `service.py`, `app.py`, `recording_service.py`,
  `legacy_share_migration.py`; CLI `public-admin legacy-share-tokens`
- Tests: `tests/test_public_legacy_share_migration.py`, share assertions in
  `test_public_accounts.py` / `test_public_recordings.py`, `test_public_abuse_controls.py`
- Prior docs: `2026-12-07_S8_SHARE_TOKEN_AUTHORIZATION_REVIEW.md`,
  `2026-12-07_S8_LEGACY_SHARE_TOKEN_POLICY.md`,
  `2026-12-07_S8_LEGACY_SHARE_TOKEN_MIGRATION.md`
- Parent: `2026-12-07_DEFERRED_FINDINGS_DISPOSITION.md` (§ S8)

Second-reader pass: [S8 security independent review](892902c0-939c-44bf-a4ec-a03563c6529c)
(security-review subagent; code-only). This document merges that pass with a
fresh route audit and a re-run of the disposable-Postgres regression set.

---

## 1. Executive verdict

| Question | Answer |
|----------|--------|
| Are **newly minted** owner share links read-only in code? | **Yes** |
| Is S8-B contact gating correct for new shares? | **Yes** |
| Is the C2 migrator safe for confirmed orphans (primary untouched, skip ambiguous, idempotent, interrupt-repairable, no hash leakage)? | **Yes** |
| Is the **original** S8 bypass fully closed without ops action? | **No** — pre-S8 `by_token` orphans remain write-capable until production migrate **or** an in-code primary-hash guard |
| Close S8 now? | **KEEP OPEN** |

---

## 2. What is closed in code (S8-A / S8-B)

### 2.1 Mint path

`POST /api/me/submissions/{id}/share` writes only via `remember_share_token` →
`by_share_token/<hash>` (working tree). Committed HEAD still used `remember_token`
→ `by_token` (provenance of legacy risk).

### 2.2 Resolution

`SubmissionService._require(token, allow_share=...)`:

1. `get_by_hash` (`by_token` only)
2. if miss and `allow_share`: `get_by_share_hash`
3. recordings DB primary `access_token_hash` only (cannot resolve share hashes)

### 2.3 Mutation matrix (new `by_share_token` aliases)

| Mutation | Enforcement | New share |
|----------|-------------|-----------|
| Guest feedback | `get_by_hash` only | Blocked |
| Upload confirm | `_require(..., allow_share=False)` | Blocked |
| Checkout | same | Blocked |
| Reconcile | same | Blocked |
| Review-code verify-contact / contact-email | `_contact_request` → `allow_share=False` | Blocked |

Read paths (`view`, media, `/review/{token}`) intentionally allow share.

Owner `/api/me/...` and admin routes remain session-scoped (no share token).

### 2.4 Regression re-verification (this review)

Disposable Postgres `coach_test`, isolated FS, `PUBLIC_LOAD_DOTENV=0`:

```text
tests/test_public_legacy_share_migration.py                         6 passed
tests/test_public_accounts.py::test_owner_share_link_opens_...      PASS
tests/test_public_recordings.py::test_share_token_cannot_mutate_... PASS
tests/test_public_abuse_controls.py                                 PASS
→ 15 passed
```

---

## 3. Migrator review (S8-C2)

| Property | Assessment |
|----------|------------|
| Primary never migrated | Confirmed: classify + pre-write + pre-unlink refuse `hash == access_token_hash` |
| Ambiguous / missing / duplicate / invalid skipped | Confirmed; re-classify before mutate |
| Idempotent | Confirmed by test (second apply → migrated=0) |
| Interrupt repair | Share written first (`os.replace`); leftover `by_token` → `already_migrated` → unlink |
| Hash non-disclosure | Opaque `sha256("s8-c2\|"+hash)[:12]` + submission id only; tests assert raw hashes absent |
| CLI safety | `--root` required; default dry-run; `--apply` opt-in |
| Two-file non-atomicity | **Accept**: fail-open toward “still write-capable briefly,” never “share-only without unlink recovery”; re-run repairs |

False-positive risk of orphan heuristic depends on no other writers putting
non-primary hashes in `by_token`. Current code has no other such writer (C1 +
this review). Production dry-run must still triage `ambiguous` /
`missing_submission` / `duplicate_conflict` counts.

---

## 4. Findings (severity-ordered)

### F1 — High: legacy `by_token` orphans still write-capable in code

Any pre-S8 share alias still under `by_token` authorizes every write path that
treats `get_by_hash` hits as primary. The suite itself demonstrates pre-migrate
feedback `200` on a planted orphan.

**Must resolve before calling S8 remediations complete**, by either:

- **(A)** Deploy S8-A/B code first, then backup → dry-run → `--apply` →
  follow-up dry-run with `legacy_share=0` and reviewed residuals; **or**
- **(B)** Add an in-code primary-hash guard: when `allow_share=False` (and on
  guest feedback), reject `by_token` hits where `hash_token(token) !=
  submission.access_token_hash`. Then migration becomes cleanup, not the sole
  security control.

Independent review **recommends (B) in addition to (A)** so security does not
depend solely on an ops window.

### F2 — Medium (process): deploy-before-migrate ordering

If migration runs on a host still running pre-S8 code:

- that host keeps minting write-capable `by_token` shares;
- that host cannot resolve `by_share_token`, so migrated links 404 on read.

**Required process:** deploy S8-A/B → dry-run → backup → apply → dry-run again →
spot-check.

### F3 — Low: feedback bypasses `_require`

`post_guest_feedback` uses `get_by_hash` directly. Correct today for new shares
only because they never enter `by_token`. Fragile; fold into F1-(B).

### F4 — Low (accept): two-directory migrate is not one atomic txn

Documented; interrupt-safe; acceptable for a maintenance tool.

### F5 — Low / product (accept, track separately): guest copies primary URL

Non-owned `ShareReview` uses `window.location.href` (often the primary write
token). Outside orphan-migration scope; needs a product decision (mint
read-only share for guests vs accept write-URL sharing).

### F6 — Low / lifecycle (accept, track separately): no share TTL / revoke-on-expiry

Pointers are not unlinked on report expiry; each share-panel open mints another
alias. Follow-up lifecycle slice; not required to close the original
write-via-share bypass once F1 is resolved.

### F7 — Info: doc drift

`2026-12-07_S8_SHARE_TOKEN_AUTHORIZATION_REVIEW.md` still describes contact as
`allow_share=True` (pre-S8-B). Treat C3 + C2 docs as current for contact gating.

---

## 5. Close criteria (explicit)

Close S8 only when **all** hold:

1. **F1 resolved** via (A) production migrate with clean follow-up inventory,
   and/or (B) primary-hash guard on all write lookups (preferred belt-and-suspenders).
2. **F2 ordering** followed for any production apply.
3. Production spot-check: known legacy/new share URL **reads**; all five write
   classes **404**; primary token still writes.
4. **F5** and **F6** formally accepted or scheduled as separate tracked work
   (not silent drops).

### Progress since this review

- **F1 path B** implemented (S8-C4) and independently **ACCEPT**ed (S8-C5).
- Criteria 2–3 apply only if/when production migrate is later authorized
  (cleanup; not required for F1 write safety after path B).
- **F5** and **F6** product directions are both **FIX REQUIRED**;
  implementation is **not** authorized — see living ledger.

Living ledger: `docs/audits/2026-12-07_S8_STATUS.md`.

Until F5 and F6 are implemented under separate authorization: **S8 remains OPEN**.

---

## 6. Recommended next actions (priority)

1. ~~Implement F1-(B) primary-hash write guard + regressions~~ **Done (C4); C5 ACCEPT.**
2. ~~Explicit **F5** disposition~~ **Done: FIX REQUIRED** (impl not authorized).
3. ~~Explicit **F6** disposition~~ **Done: FIX REQUIRED** (impl not authorized).
4. When separately authorized: implement F5 (no guest write-URL redistribution)
   and F6 (expire share + legacy aliases with submission; expired visitor message)
   as scoped eng tasks.
5. Ops cleanup (optional): production dry-run → deploy guard first → backup →
   `--apply` only if separately authorized.
6. Refresh or supersede the stale S8-A authorization review doc for contact.

---

## 7. Decision posture

| Item | Status |
|------|--------|
| New share write bypass | Closed in code |
| Contact share bypass (S8-B) | Closed in code |
| Migrator safety (S8-C2) | Accepted for ops use after deploy |
| Legacy orphan write bypass (F1) | **Resolved via B; C5 ACCEPT** |
| Production migration | **Not performed / not authorized by C5** |
| F5 guest primary-URL copy | **FIX REQUIRED** (direction accepted; impl not authorized) |
| F6 lifecycle | **FIX REQUIRED** (direction accepted; impl not authorized) |
| S8 finding | **KEEP OPEN** (F5 + F6 impl) |
| Independent review (this document) | Complete; superseded for F1 by C5 ACCEPT |
