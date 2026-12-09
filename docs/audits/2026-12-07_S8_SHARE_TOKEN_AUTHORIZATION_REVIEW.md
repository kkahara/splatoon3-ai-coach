# S8 Share Token Authorization Review

Date: 2026-12-07  
Mode: Read-only review of the first S8 hardening slice.  
Scope: Current working-tree implementation only. No application code changes, commits, or deploys.

Related:
- Implementation under review: `tools/public_site/store.py`, `tools/public_site/service.py`, `tools/public_site/app.py`
- Test touchpoint: `tests/test_public_accounts.py::test_owner_share_link_opens_without_logging_in`
- Parent disposition: `docs/audits/2026-12-07_DEFERRED_FINDINGS_DISPOSITION.md`

## 1. Endpoint inventory (submission-token accepting)

Endpoints that accept a raw submission/review token in the path (not session cookies, not Stripe webhook, not auth email tokens):

| Endpoint | Classification | Token resolution path | Share token can reach? |
|---|---|---|---|
| `GET /api/submissions/{token}` | Read-only | `service.view` → `_require(token)` default `allow_share=True` | **Yes** (intended) |
| `GET /api/submissions/{token}/moments/{index}/frame` | Read-only | `_media_response` → `resolve_guest_media` → `_require(token)` default | **Yes** (intended) |
| `GET /api/submissions/{token}/moments/{index}/clip` | Read-only | same as frame | **Yes** (intended) |
| `GET /api/submissions/{token}/moments/{index}/thumbnail` | Read-only | same as frame | **Yes** (intended) |
| `GET /review/{token}` (SPA HTML/OG) | Read-only | `review_html` → `service.view` → `_require` default | **Yes** (intended) |
| `POST /api/submissions/{token}/feedback` | State-changing | **bypasses `_require`**; uses `store.get_by_hash` only | **No** (hard reject) |
| `POST /api/submissions/{token}/uploaded` | State-changing | `service.confirm` → `_require(..., allow_share=False)` | **No** |
| `POST /api/submissions/{token}/checkout` | Financial/checkout | `service.start_checkout` → `_require(..., allow_share=False)` | **No** |
| `POST /api/submissions/{token}/reconcile-payment` | Financial/checkout | `service.reconcile_checkout_for_token` → `_require(..., allow_share=False)` | **No** |
| `POST /api/submissions/{token}/verify-contact` | State-changing (review-code) | Mounted only when review codes enabled; `recordings.resend_contact` → `_contact_request` → `svc._require(token)` **default allow_share=True** | **Latent yes** if routes mounted and share resolves submission |
| `POST /api/submissions/{token}/contact-email` | State-changing (review-code) | Same as verify-contact | **Latent yes** if routes mounted and share resolves submission |

Owner/admin endpoints that do **not** accept share tokens (session/`submission_id` auth):

| Endpoint | Classification | Share token access |
|---|---|---|
| `POST /api/me/submissions/{submission_id}/share` | State-changing (mint share) | Rejected without owner session (`401`) |
| `GET/POST /api/me/submissions/{submission_id}...` | Owner operations | Rejected without owner session (`401`) |
| Admin recording/payment routes | Administrative | Require admin session; no submission token |

## 2. Authorization matrix (current S8 slice)

| Capability | Primary owner/guest token (`by_token`) | Share token (`by_share_token`) |
|---|---|---|
| Read submission projection | Yes | Yes |
| Read moment media | Yes | Yes |
| Post guest feedback | Yes | No (`get_by_hash` only) |
| Confirm upload | Yes | No (`allow_share=False`) |
| Start checkout | Yes | No (`allow_share=False`) |
| Reconcile payment | Yes | No (`allow_share=False`) |
| Mint new share / owner APIs | Session-owned only | No |
| Review-code contact resend/change | Yes via `_require` default | **Not blocked at `_require` layer** when those routes are mounted |

## 3. Mutation-path verification

Explicit share rejection confirmed for:

1. Feedback: `app.post_guest_feedback` uses `store.get_by_hash` only; share pointers live under `by_share_token`.
2. Upload confirm: `confirm(..., allow_share=False)`.
3. Checkout: `start_checkout(..., allow_share=False)`.
4. Payment reconcile: `reconcile_checkout_for_token(..., allow_share=False)`.

## 4. Alternate routes / bypass analysis

### 4.1 Intentional bypass of `_require`

- Guest feedback intentionally bypasses `_require` and uses write-token lookup only. This is currently protective for share tokens.

### 4.2 Latent bypass / incomplete enforcement

- `RecordingService._contact_request` calls `svc._require(token)` with default `allow_share=True`.
- Those handlers are only registered when `review_codes_enabled` and accounts/payments are configured.
- In the default video-only test configuration, `verify-contact` / `contact-email` are not mounted (FastAPI `404 Not Found`).
- When review codes are enabled, a share token that resolves a review-code submission could reach contact-mutation logic unless an additional `allow_share=False` is added.

### 4.3 Legacy / alias paths

- Pre-S8 shared tokens written into `by_token` remain write-capable until revoked/rotated. No migration/revocation of legacy share aliases was part of this slice.
- Share aliases are not auto-removed when a submission/report expires. An expired submission can still be resolved by an intact share pointer and returns `status=expired` (observed in matrix).
- Recording DB token lookup (`recording_store.by_token` on `access_token_hash`) is consulted by `_require` after filesystem lookups; share hashes do not match primary access hashes, so this is not a share elevation path by itself.

## 5. Owner-only operation confirmation

Share tokens cannot call owner endpoints:

- `POST /api/me/submissions/{id}/share` → `401`
- `GET /api/me/submissions/{id}` → `401`

Share minting remains session-authenticated and ownership-checked via `_owned`.

## 6. Required integration test matrix — execution results

Environment: disposable PostgreSQL (`coach_test`) on loopback sockets; `PUBLIC_DATABASE_URL` injected for the run. Application code unchanged during this review.

### 6.1 Matrix results

| Case | Result |
|---|---|
| Share token can read shared submission | **PASS** (`200`) |
| Share token cannot post guest feedback | **PASS** (`404`) |
| Share token cannot confirm uploads | **PASS** (`404`) |
| Share token cannot initiate checkout | **PASS** (`404`) |
| Share token cannot reconcile checkout | **PASS** (`404`) |
| Primary owner/guest token retains feedback permission | **PASS** (`200`) |
| Primary token retains checkout permission | **PASS** (`200`) |
| Invalid share token rejected | **PASS** (`404`) |
| Deleted/revoked share pointer rejected | **PASS** (`404`) |
| Share token cannot access owner-only APIs | **PASS** (`401`) |
| Expired submission + intact share alias | **Resolves** (`200`, `status=expired`) — alias not auto-revoked |

### 6.2 Focused pytest

- `tests/test_public_accounts.py::test_owner_share_link_opens_without_logging_in` — **PASS**
- `tests/test_public_accounts.py::test_guest_feedback_is_stored_without_an_account` — **PASS**

## 7. Missing protections / remaining risks

1. **No independent share expiry/revocation model**  
   Share aliases persist until the pointer file is removed. Report/submission expiry does not revoke share tokens.

2. **Legacy write-capable share aliases**  
   Tokens minted before this slice and stored in `by_token` still authorize mutations.

3. **Review-code contact mutation path not share-gated**  
   `_contact_request` still uses `_require(token)` with share allowed. Not exercised when review-code routes are disabled; becomes material when they are enabled.

4. **No purpose claim on token records**  
   Share vs write is directory-separated, but there is still no explicit purpose/expiry metadata object for shares.

5. **Independent review / release status**  
   S8 remains implementation-in-progress for the broader finding (revocation, expiry, legacy migration). This review does **not** authorize exception closure or release GO.

## 8. Recommended next implementation slice

Keep the current S8 namespace split, then add a focused follow-up:

1. Force `allow_share=False` in `RecordingService._contact_request` (and any other state-changing token helpers).
2. Add permanent regression tests for:
   - share cannot mutate contact endpoints under `review_codes_enabled=True`
   - primary token retains contact mutation rights
3. Design share lifecycle:
   - optional TTL / explicit revoke
   - revoke-on-report-expiry policy decision
4. Decide migration policy for legacy `by_token` share aliases (revoke all, leave until natural rotation, or one-time conversion).

## 9. Decision posture

- First S8 hardening slice: **directionally correct** for the core video share/write split.
- Required matrix cases for that slice: **PASS** under disposable Postgres.
- Broader S8 finding: **not closed**.
- Release posture remains: **NO-GO** (unchanged).
