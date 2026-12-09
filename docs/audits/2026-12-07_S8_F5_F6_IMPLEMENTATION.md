# S8 F5 / F6 Implementation

Date: 2026-12-07  
Mode: Implementation of accepted product directions for F5 and F6.  
No commit or deployment in this slice. Independent security review gates S8 closure.

## Requirements implemented

### F5 — Guest share distributes read-only URL only

- `POST /api/submissions/{token}/share` mints via primary write token only
  (`mint_share_for_token` → `_require(..., allow_share=False)`).
- Returns `review_path` under a new `by_share_token` alias; never returns the
  primary token.
- Owner `POST /api/me/submissions/{id}/share` uses the same `mint_share_link`.
- Frontend: `shareGuestReview` + `ShareReview` / guest `copyLink` mint read-only
  paths instead of `window.location.href`.

### F6 — Share and legacy aliases expire with the submission

- `_require(allow_share=True)` tracks resolution via `primary` / `share` /
  `orphan`.
- If via `share` or `orphan` and submission is expired (`status == expired` or
  `expires_at` elapsed) → `410` with `SHARE_EXPIRED` and `reason=share_expired`.
- Primary write token still projects an expired view.
- Minting shares after expiry is refused (`410`).

## Changed files

| Area | Path |
|------|------|
| API / auth | `tools/public_site/service.py`, `app.py`, `errors.py` |
| UI | `web/public/src/api.js`, `web/public/src/pages/Review.jsx` |
| Tests | `tests/test_public_share_f5_f6.py` |

## Test evidence (disposable Postgres)

```text
tests/test_public_share_f5_f6.py                  ....
tests/test_public_share_primary_hash_guard.py      .....
tests/test_public_legacy_share_migration.py        ......
tests/test_public_accounts.py::test_owner_share…   PASS
tests/test_public_recordings.py::test_share_token… PASS
tests/test_public_abuse_controls.py                PASS
→ 24 passed
```

## Closure

Independent review **ACCEPT** — `docs/audits/2026-12-07_S8_F5_F6_REVIEW.md`.  
S8 audit finding **CLOSED** — `docs/audits/2026-12-07_S8_STATUS.md`.  
Commit/deploy still not authorized.
