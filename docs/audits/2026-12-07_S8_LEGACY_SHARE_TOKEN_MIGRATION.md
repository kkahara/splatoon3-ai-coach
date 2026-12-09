# S8-C2 — Legacy Share Token Migration

Date: 2026-12-07  
Mode: Implementation + isolated test validation. **No production migration**, no
commit, no deployment, no TTL / payment changes.

Policy source: `docs/audits/2026-12-07_S8_LEGACY_SHARE_TOKEN_POLICY.md` (Option B).  
Preserves: S8-A (`by_share_token` + write `allow_share=False`) and S8-B (contact
gate).

**S8 remains open** pending independent review of this migration tooling and an
explicit production-run approval.

---

## 1. Objective

Convert **confirmed** pre-S8 share aliases from `by_token` → `by_share_token`
so existing plaintext share URLs keep working as **read-only** links, while
primary `access_token_hash` pointers stay write-capable and untouched.

---

## 2. Implementation

| Piece | Path |
|-------|------|
| Classifier + migrator | `tools/public_site/legacy_share_migration.py` |
| CLI | `s3-coach public-admin legacy-share-tokens --root DIR [--apply] [--json]` |
| Tests | `tests/test_public_legacy_share_migration.py` |

CLI defaults to **dry-run**. `--root` is required (never silently targets env
`PUBLIC_ROOT`). `--apply` performs migration. Reports use opaque refs
(`sha256("s8-c2\|" + hash)[:12]`) and never emit raw token hashes.

---

## 3. Phase 1 — Dry-run inventory classes

Every file under `$ROOT/by_token/` (non-dot) is classified:

| Class | Rule |
|-------|------|
| `primary` | Body is one submission id; record loads; hash == `access_token_hash` |
| `legacy_share` | Body is one submission id; record loads; hash ≠ `access_token_hash`; no conflicting share pointer |
| `already_migrated` | Same as legacy, but `by_share_token/<hash>` already maps to the **same** submission (interrupted migrate) |
| `missing_submission` | Valid id body; submission JSON absent |
| `duplicate_conflict` | `by_share_token/<hash>` maps to a **different** submission |
| `ambiguous` | Empty/multi-id body; unreadable/invalid submission JSON; invalid `access_token_hash`; malformed share body; primary hash also present under `by_share_token` |
| `invalid` | Filename is not a 64-hex token hash; unreadable pointer |

Ambiguous / missing / duplicate / invalid / primary are **never** migrated.

---

## 4. Phase 2 — Migration algorithm

For each `legacy_share` when `--apply`:

1. Re-classify immediately before mutation.
2. Re-load submission; refuse if hash == `access_token_hash`.
3. Verify `by_token` body still names that submission.
4. Atomically write `by_share_token/<hash>` → `submission_id\\n` (temp + `os.replace`), or accept an existing same-sid share pointer.
5. Confirm share pointer content.
6. Re-check primary guard; then unlink `by_token/<hash>` only.

For each `already_migrated` when `--apply`: unlink leftover `by_token/<hash>`
after confirming the share pointer (repairs interrupted runs).

Idempotent: a second `--apply` reports `migrated=0` / `repaired=0` when clean.

---

## 5. Phase 3 — Regression results

Environment: disposable PostgreSQL (`coach_test`) on loopback sockets; isolated
`tmp_path` filesystem store; `PUBLIC_LOAD_DOTENV=0`.

```text
tests/test_public_legacy_share_migration.py  ......  6 passed
tests/test_public_accounts.py::test_owner_share_link_opens_without_logging_in  PASS
tests/test_public_recordings.py::test_share_token_cannot_mutate_review_code_contact  PASS
tests/test_public_abuse_controls.py  PASS
```

Covered behaviors:

- Inventory separates primary / legacy / missing / ambiguous / duplicate / invalid without exposing hashes.
- Dry-run does not mutate storage.
- Confirmed legacy moves to `by_share_token`; primary `by_token` untouched.
- Re-run safe; interrupted (share written, `by_token` left) repairs via `already_migrated`.
- Missing/ambiguous not migrated.
- After migrate: legacy token **reads**; cannot feedback / uploaded / checkout / reconcile / review-code contact.
- Primary token retains feedback + checkout.
- New S8-A/B share read-only behavior still passes.

---

## 6. Production posture

- **Not run** against any live `PUBLIC_ROOT` in this phase.
- Recommended production sequence (when approved): backup `by_token` +
  `by_share_token` → dry-run `--json` review → `--apply` → spot-check a known
  share URL read + mutation 404 → retain backup until acceptance.
- TTL / revoke-on-expiry / revoke API remain **out of scope** (future S8
  lifecycle slice).

---

## 7. Residual gaps (S8 still open)

1. Production orphan inventory count still unknown until ops dry-run.
2. Guest “share” via copying the primary write URL is unchanged (product issue).
3. Expiry still does not unlink share pointers (lifecycle decision pending).
4. Independent review of migrator safety and production-run approval required
   before S8 can close.

---

## 8. Decision posture

| Item | Status |
|------|--------|
| Option B tooling | Implemented |
| Isolated regressions | PASS |
| Production migration | **Not performed** |
| S8 finding | **Open** — pending independent review + production approval |
| Release posture | Unchanged by this slice |
