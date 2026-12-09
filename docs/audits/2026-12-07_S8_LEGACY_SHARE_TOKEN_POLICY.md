# S8-C1 — Legacy Share Token Provenance and Policy

Date: 2026-12-07  
Mode: **Read-only** investigation. No application code changes, no token
revocation, no database mutations, no commits, no deployment.  
Preserves: S8-A (`by_share_token` namespace + write-path `allow_share=False`) and
S8-B (review-code contact `allow_share=False`).

Related:
- S8-A/B authorization review: `docs/audits/2026-12-07_S8_SHARE_TOKEN_AUTHORIZATION_REVIEW.md`
- Deferred disposition: `docs/audits/2026-12-07_DEFERRED_FINDINGS_DISPOSITION.md` (§ S8)
- Working-tree share mint: `tools/public_site/app.py` → `remember_share_token`
- Committed (pre-S8) share mint: `remember_token` into `by_token` (HEAD still)

**S8 remains open** until this legacy-token policy is explicitly approved and a
follow-up lifecycle decision (TTL / revoke-on-expiry) is accepted.

---

## 1. Executive finding

Pre-S8 owner share links are **indistinguishable from write tokens at the
authorization layer** because they were stored as ordinary `by_token` pointers.
S8-A/B only gate the new `by_share_token` namespace. Any legacy share alias that
still exists under `by_token` continues to authorize every mutation path that
calls `_require(..., allow_share=False)` or `store.get_by_hash`, because those
paths treat **all** `by_token` hits as write-capable.

Legacy shares **can** be distinguished offline from primary owner/guest tokens
by comparing each `by_token/<hash>` pointer to
`submissions/<id>.json` → `access_token_hash`. Orphan aliases (hash ≠ primary)
are almost certainly historical share mints. There is no in-app revoke API today;
revocation/rotation is a filesystem (or future API) operation on those orphan
pointers only.

---

## 2. Token provenance inventory

### 2.1 Creation / storage paths (historical and current)

| Path | When | Storage | Purpose |
|------|------|---------|---------|
| Video create (`SubmissionService` create) | Always | `by_token/<access_token_hash>` + `Submission.access_token_hash` | Primary guest/owner write token |
| Review-code create (`RecordingService._new_submission` + publish) | Always | Same: primary `access_token_hash` into `by_token` (publish restores pointer if missing) | Primary write token |
| Notice seal (`notices.seal`) | On create / guest notice flows | `notice_secrets/<submission_id>` raw primary token | Email review URL uses **primary** token; not a separate capability |
| `POST /api/me/submissions/{id}/share` **before S8-A** (committed HEAD) | Since 2026-09-28 (`511eb1a`) | `remember_token` → **`by_token/<new_hash>`** | Intended “share link”; same namespace as write |
| `POST /api/me/submissions/{id}/share` **after S8-A** (working tree) | Uncommitted S8 work | `remember_share_token` → **`by_share_token/<new_hash>`** | Read-only share alias |
| Recording DB `by_token` (`recording_store.by_token`) | Lookup only | Matches `submission_snapshot.access_token_hash` | Restores primary projection; **does not** index share hashes |

No other application writer was found that places a non-primary hash into
`by_token`. The only historical orphan source is the pre-S8 share endpoint.

### 2.2 Share mint UX (multiplies aliases)

`web/public/src/pages/Review.jsx` → `ShareReview.openPanel`:

- **Owned** review: every open of the share panel calls
  `shareOwnedReview(id)` → `POST .../share` → **mints a new token**.
- **Non-owned** (token URL): copies `window.location.href` (the capability
  already in the URL — typically the **primary** write token for guests).

Implication: a single owner who opened the share panel *N* times under pre-S8
code left up to *N* orphan `by_token` aliases for one submission, each fully
write-capable.

### 2.3 What is **not** a share token

- Primary create token (`review_path` from create / sealed notice URL).
- Owner session routes under `/api/me/submissions/{submission_id}` (no share
  token involved).
- Recording-store DB digest lookup (primary `access_token_hash` only).

---

## 3. Current authorization behavior

### 3.1 Resolution order (`SubmissionService._require`)

1. `store.get_by_hash` → **`by_token` only**
2. If miss and `allow_share=True`: `store.get_by_share_hash` → `by_share_token`
3. If miss and recordings enabled: `recordings.database.by_token` (primary hash in snapshot)

`allow_share=False` skips step 2 only. It does **not** compare the hit to
`Submission.access_token_hash`. Therefore:

| Token class | `get_by_hash` / mutations with `allow_share=False` | Read with default `_require` |
|-------------|-----------------------------------------------------|------------------------------|
| Primary `by_token` (= `access_token_hash`) | Authorized | Authorized |
| **Legacy share** in `by_token` (orphan hash) | **Authorized (write)** | Authorized |
| New share in `by_share_token` | Rejected | Authorized when `allow_share=True` |
| Unknown | 404 | 404 |

Guest feedback bypasses `_require` and uses `store.get_by_hash` only → same
legacy-write exposure for orphan `by_token` aliases; new `by_share_token`
aliases stay blocked.

### 3.2 Routes that accept legacy `by_token` share aliases

Any route that resolves via `get_by_hash` or `_require` (regardless of
`allow_share`) will accept a legacy orphan if the pointer file still exists:

**Read (intended for shares; also works for legacy):**

- `GET /api/submissions/{token}`
- `GET /api/submissions/{token}/moments/{index}/{frame,clip,thumbnail}`
- `GET /review/{token}` (HTML/OG via `service.view`)

**Mutations (unintended for shares; still open to legacy orphans):**

- `POST /api/submissions/{token}/feedback` (`get_by_hash`)
- `POST /api/submissions/{token}/uploaded` (`allow_share=False`, but `by_token` hit first)
- `POST /api/submissions/{token}/checkout`
- `POST /api/submissions/{token}/reconcile-payment`
- `POST /api/submissions/{token}/verify-contact` (when review-codes mounted; S8-B blocks *new* shares only)
- `POST /api/submissions/{token}/contact-email` (same)

**Not reachable via legacy share token:**

- Owner `/api/me/...` routes (session + submission id)
- Admin routes
- Mint share without owner session (`401`)

---

## 4. Legacy versus new token comparison

| Property | Primary write token | Legacy share (pre-S8) | New share (S8-A+) |
|----------|---------------------|------------------------|-------------------|
| Directory | `by_token` | `by_token` | `by_share_token` |
| Recorded on `Submission.access_token_hash` | Yes | **No** | No |
| Distinguishable offline | Yes (matches field) | Yes (orphan vs field) | Yes (directory) |
| Distinguishable in `_require` today | No purpose claim | **No** (treated as write) | Yes (`allow_share`) |
| Feedback / upload / checkout / reconcile / contact | Yes | **Yes** | No |
| Read projection / media | Yes | Yes | Yes |
| Minted by | Create / publish | `POST .../share` → `remember_token` | `POST .../share` → `remember_share_token` |
| Cleared on report/submission expiry | **No** pointer unlink | **No** pointer unlink | **No** pointer unlink |

---

## 5. Expired-report aliases and lookup behavior

Observations from code (and prior S8 matrix):

1. `_expire_one` / `_clear_expired_identity` clear email, display name, user id,
   sealed notice secrets, history linkage, and analysis/video objects as
   designed — they **do not** delete `by_token` or `by_share_token` pointer
   files, and they **do not** clear `access_token_hash` on the submission JSON.
2. No other sweeper was found that unlinks token pointer files.
3. Therefore an expired submission with an intact orphan (or primary) pointer
   still resolves through `_require` / `get_by_hash`. Projection returns
   `status=expired` (read). Mutation endpoints may still authenticate the
   capability and then fail later on payment/state checks — feedback in
   particular has no “must be non-expired” gate at token lookup.
4. Recording DB lookup cannot elevate a share hash; it only matches primary
   `access_token_hash`. Publish may **re-create** a missing **primary**
   `by_token` pointer from the snapshot — it never recreates share orphans.

---

## 6. Existing-link compatibility and reliance

### 6.1 Product reliance (code / UX evidence)

- Share is a first-class owned-review feature (`ShareReview`, i18n copy,
  social share panel, OG tags in `share_page.py`).
- Each panel open mints a **fresh** link; previously minted links remain valid
  until their pointer files are removed.
- Guests “share” by copying the current review URL (often the primary write
  token). That is a separate capability-leak pattern from orphan `by_token`
  shares, but it means **breaking all `by_token` pointers** would also break
  legitimate guest review bookmarks and email sealed links.

### 6.2 Live inventory status

This investigation did **not** scan a production `PUBLIC_ROOT` (none configured
in the local `.env` as `PUBLIC_ROOT`). Live orphan counts are therefore
**unknown** here.

**Ops read-only inventory (recommended before any migration):**

```text
For each file H in $PUBLIC_ROOT/by_token/:
  sid <- file contents
  load submissions/sid.json
  if missing -> dangling alias
  else if H == access_token_hash -> primary
  else -> legacy share orphan (candidate)
Also count $PUBLIC_ROOT/by_share_token/ (post-S8 mints only).
```

No raw tokens are stored in pointer filenames (hashes only); inventory does not
require the plaintext share URL.

### 6.3 Compatibility implications by policy choice

| Policy | Existing legacy share URLs | Primary / email / guest URLs | Write risk from legacy shares |
|--------|----------------------------|------------------------------|-------------------------------|
| Leave as-is | Keep working | Intact | **Remains** |
| Convert orphans `by_token` → `by_share_token` | Keep working (read-only) | Intact | **Removed** |
| Delete orphans | **Break** until owner re-opens share panel | Intact | Removed |
| Delete all `by_token` | Break shares **and** primary links | **Broken** | N/A — unacceptable |
| Rotate primary hashes | Breaks sealed/email/guest bookmarks | Requires re-issue | Does not fix orphans unless orphans also handled |

---

## 7. Migration / revocation options

### Option A — Accept until natural churn (not recommended alone)

Leave orphan `by_token` aliases in place. New shares are safe (S8-A/B). Legacy
write risk remains for every historical share mint still on disk. Expiry does
**not** naturally revoke pointers.

### Option B — Convert orphans to `by_share_token` (recommended default)

One-time, reversible-with-backup filesystem migration:

1. Inventory orphans (hash ≠ `access_token_hash`).
2. For each orphan: write the same `submission_id` into
   `by_share_token/<hash>`, then remove `by_token/<hash>`.
3. Never touch pointers where hash == `access_token_hash`.
4. Never rewrite submission JSON.

Effect: existing shared URLs keep reading; feedback/upload/checkout/reconcile/
contact stop authorizing those aliases. Aligns with S8-A semantics without
forcing users to re-copy links.

### Option C — Delete orphans

Same inventory, delete `by_token` orphans only. Forces owners to mint new
post-S8 share links. Cleaner disk state; worse UX for already-distributed links.

### Option D — Explicit revoke API + lifecycle (future S8 slice)

Independent of A–C:

- Per-submission revoke-all-shares (delete that submission’s share pointers).
- Optional TTL on share mint.
- Revoke-on-report-expiry (delete share pointers when `_expire_one` runs).

Requires product approval; not implemented today. Legacy conversion (B or C)
can proceed without waiting for TTL if inventory is accepted.

### Independent revoke/rotate today

| Action | Possible without code change? | Affects primary write token? |
|--------|-------------------------------|------------------------------|
| Delete one orphan pointer file | Yes (ops) | No |
| Move orphan to `by_share_token` | Yes (ops) | No |
| Delete primary `by_token` pointer | Yes but harmful | Yes — breaks guest/email URL |
| Change `access_token_hash` | Would need code + re-seal | Yes |
| API revoke | **No** | — |

Legacy shares **can** be revoked/rotated independently of owner primary tokens
**if and only if** operators use the orphan heuristic (or future metadata) and
never delete the primary hash pointer.

---

## 8. Recommended policy (pending explicit approval)

**Do not treat S8 as closed until approved.**

Recommended package:

1. **Keep S8-A/B as-is** (new shares read-only; contact gated).
2. **Approve Option B** (convert orphan `by_token` → `by_share_token`) after a
   production read-only inventory and a backup of `by_token`/`by_share_token`.
3. **Do not** rotate or delete primary `access_token_hash` pointers as part of
   S8 legacy cleanup.
4. **Defer** share TTL / revoke-on-expiry / revoke API to a separate S8
   lifecycle slice; document that expiry currently leaves aliases intact.
5. **Acknowledge residual product issue**: non-owned “share” still copies the
   primary write URL; that is outside orphan-migration scope and needs a
   separate product decision (e.g. always mint a read-only share even for
   guests, or stop encouraging URL copy for unpaid/active write sessions).

Fallback if product requires zero link breakage **and** zero migration risk:
Option A plus operational constraint (disable share UI / feedback) — weaker,
and conflicts with “remediate before production” disposition unless explicitly
exception-approved.

---

## 9. Regression test requirements (for the approved migration slice)

When a migration/lifecycle implementation is authorized, require disposable
Postgres integration coverage for:

1. **Orphan heuristic**: pointer hash ≠ `access_token_hash` classified as legacy
   share; primary untouched.
2. **Post-conversion auth**: converted alias can `GET` submission; cannot
   feedback / uploaded / checkout / reconcile / verify-contact / contact-email.
3. **Primary preserved**: primary token still performs intended mutations.
4. **Invalid token** still 404.
5. **New `by_share_token` mint** still read-only (S8-A/B suites remain green).
6. **Expired submission** + converted alias: read returns expired; mutations
   remain unauthorized at the share layer (not merely failing later state
   checks).
7. **Dangling pointer** (submission JSON missing): lookup fails closed.
8. **Review-codes-disabled**: video share/write matrix unchanged.
9. **No false conversion**: a submission with only the primary pointer is a
   no-op under migration dry-run.

Until migration code exists, keep current S8-A/B tests as the gate that new
shares stay read-only; they do **not** prove legacy orphan hardening.

---

## 10. Decision posture

| Item | Status |
|------|--------|
| Provenance of legacy shares | Established: pre-S8 `POST .../share` → `by_token` |
| Offline distinguishability | Yes via orphan heuristic |
| Runtime authorization distinguishability | **No** for `by_token` orphans |
| Existing-link reliance | Product UX depends on durable share URLs; live count unknown without ops inventory |
| Independent revoke | Ops-possible on orphans only; no API |
| Recommended remediation | Option B after inventory + backup |
| S8 finding | **Still open** — awaiting explicit policy approval |
| Release posture | Unchanged by this document (still blocked on open S8 among other findings) |

**Approval needed from:** security reviewer + product owner (link-breakage
tolerance) + release manager, consistent with deferred-disposition S8
exception rules.
