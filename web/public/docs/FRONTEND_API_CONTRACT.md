# Frontend API contract

Phase 1 discovery only. This document records the REST surface the public UI uses at `e80c50bcb446c93a930c30cf383a5c145673091c`. It does not change route semantics.

**Authoritative implementation:** `tools/public_site/` in s3-coach.  
**Frontend client:** `web/public/src/api.js`. All `fetch(` calls live there. Media URLs are built in `web/public/src/pages/reviewMoments.js` and consumed as `<img>` / `<video>` `src`.  
**OpenAPI:** FastAPI exposes `/openapi.json` at runtime. No checked-in spec exists.

Extraction proposal for Phase 2, after approval: export OpenAPI from the `e80c50b` FastAPI app and check that snapshot into the frontend repo as a read-only contract fixture. Do not rewrite handlers to match a hand-written spec.

## Transport and session rules

| Rule | Current behavior |
|---|---|
| Origin | Same-origin `/api/...`. Vite proxies `/api` to `http://127.0.0.1:8770`. No `VITE_` / `import.meta.env` usage. |
| Fetch credentials | Default `same-origin`. Cookies are sent automatically on same-origin requests. The client does not set `credentials: "include"`. |
| CORS | FastAPI has no CORS middleware. Cross-origin SPA hosting would require a separately approved cookie/CORS/media change. |
| Session cookie | `s3_session`, HttpOnly, SameSite=Lax, Secure when `public_base_url` is HTTPS, path `/`, max-age 30 days. |
| Notice cookie | `notice_browser`, same flags, max-age 365 days. Set on guest create / contact confirmation flows. |
| JSON errors | `{ "detail": "..." }` plus optional `"reason"`. FastAPI validation errors may be 422 with the default `detail` array. |
| Guest capability | Raw submission token appears only in `CreateSubmissionResponse` / `ReviewCodeCreated`. Later guest calls put the token in the path. |
| Owned access | Session cookie plus submission id. The id is not a secret. |
| Admin access | Session cookie and `role == "admin"`. Unauthenticated: 401. Non-admin: 403. |
| Share token | `POST .../share` mints a read-only `review_path`. Share tokens can view; write actions require the primary token (`allow_share=False`). |

Recommended later deployment assumption, not activated now: reverse proxy serves the frontend and forwards `/api` to FastAPI so the browser stays same-origin.

## Error and status conventions the UI relies on

- `api.js` `read()` throws `Error(detail)` and copies string `reason` onto the error.
- `loadAccount()` treats 401, 404, and 503 as signed-out (`null`).
- `loadSubmission()` maps 404 to “This review was not found.”
- `resendReviewContact()` treats 429 with `reason=confirm_cooldown` as a cooldown, not a generic failure.
- Checkout uses `{ url, paid, pending }`. A non-null `url` is assigned with `window.location.assign`.
- Operator recording upload PUT treats HTTP 412 as `already_stored`.

## Config, funnel, contact

### `GET /api/config`

Auth: none. Optional session changes retention and payment flags.

Response: `PublicConfig`

```text
turnstile_site_key: string | null
dev_mode: boolean
review_codes_enabled: boolean
max_video_bytes: int | null          # null for an administrator
max_duration_seconds: int
retention_days: int                  # guest or account value for this session
feedback: boolean
price_cents: int | null
currency: string | null
pricing_version: int | null
payment_required: boolean            # false for an admin
```

Errors: non-OK is treated by the UI as site unavailable.

### `POST /api/funnel/page-view`

Auth: none. Empty body.

Response: `{ "recorded": boolean }`

### `POST /api/contact`

Auth: none.

Request: `ContactBody`

```text
turnstile_token, reason, name, email, message, reference, leave_blank
```

The UI honeypot field is `leave_blank`.

Response: `{ "ok": true }`

Errors: 4xx/5xx `{ detail }` from `RequestRejected` / HTTPException.

## Auth and account

All auth POSTs except login/register-adjacent reads are JSON.

| Method | Path | Auth | Request | Response |
|---|---|---|---|---|
| POST | `/api/auth/register` | none | `{ name, email, password }` | `{ sent: true }` |
| POST | `/api/auth/verify` | none | `{ token, password? }` | `{ name, email }` + `s3_session` |
| POST | `/api/auth/login` | none | `{ email, password }` | `{ name, email }` + `s3_session` |
| POST | `/api/auth/forgot` | none | `{ email }` | `{ sent: true }` |
| POST | `/api/auth/reset` | none | `{ token, password }` | `{ name, email }` + `s3_session` |
| POST | `/api/auth/logout` | session optional | empty | `{ ok: true }`, cookie deleted |
| GET | `/api/me` | session | none | `{ name, email, role, notify_by_email }` |
| PUT | `/api/me/notice-preference` | session | `{ enabled: boolean }` | `{ notify_by_email }` |
| POST | `/api/notices/confirm` | none | `{ token }` | `{ confirmed: true, review_path? }` |

Auth rate limits apply to register, login, forgot, and reset. Failures use `{ detail }`. Invalid confirmation links return 400 `BAD_LINK`.

`GET /api/me` 401/404/503 is handled by the UI as signed-out.

## Guest video submission

### `POST /api/vouchers/validate`

Auth: none. Scope is always the video-upload path.

Request: `{ "code": string }`

Accepted response:

```text
accepted: true
benefit_type
amount_due_cents
currency
```

Rejected voucher checks return 4xx `{ detail, reason? }`. The code is never echoed.

### `POST /api/submissions`

Auth: optional session. Guest notify flow may set `notice_browser`.

Request: `CreateBody` as sent by `submitForm.submissionBody`:

```text
turnstile_token
filename
size_bytes
content_type
email            # guest notify address, else null
notify
display_name     # UI currently sends null
voucher_code?    # omitted when empty
```

Response: `CreateSubmissionResponse`

```text
token                 # issued once
review_path           # /review/{token}
upload: { url, method: "PUT", headers, expires_at }
price_cents
payment_required
voucher_state         # pending | redeemed | failed | null
notice_pending
confirm_mail_outcome  # sent | cooldown | failed | not_required | null
confirm_mail_retry_after_seconds
```

Upload: browser `PUT`s the file to `upload.url` with `upload.headers`. Production URL is a presigned R2 PUT. Local storage uses `PUT /api/dev-upload/{grant_id}`.

### `POST /api/submissions/{token}/uploaded`

Auth: guest write token. Empty body.

Response: `PublicSubmissionResponse`. Wakes the worker after a successful check.

### `GET /api/submissions/{token}?locale=`

Auth: guest write or share token. Query `locale` is `en|ja|fr|es`, default `en`.

Response: `PublicSubmissionResponse`. See payload section below.

Polling: Review page reloads this endpoint every 3 seconds until `status` is `complete`, `failed`, or `expired`. When `payment_state` is `checkout_created`, it also calls reconcile once.

### `POST /api/submissions/{token}/checkout`

Auth: guest write token. Empty body.

Response:

```text
url: string | null     # Stripe Checkout URL
paid: boolean
pending: boolean
```

If `paid` is true the worker is woken. Review-code submissions require a verified contact before checkout.

Errors include 503 payment unavailable, 409 voucher pending (`reason=pending`), 400 payment not required, 404 not found.

### `POST /api/submissions/{token}/reconcile-payment`

Auth: guest write token. Empty body. Returns `PublicSubmissionResponse`.

### `POST /api/submissions/{token}/share`

Auth: guest write token. Response: `{ "review_path": "/review/{share_token}" }`.

### `POST /api/submissions/{token}/feedback`

Auth: guest write token. Request: `{ "body": string }`. Response: `{ "sent": true }`. Requires accounts/feedback to be enabled (`PublicConfig.feedback`).

## Owned submissions

| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/api/me/submissions` | session | `HistoryItem[]` |
| GET | `/api/me/submissions/{id}?locale=` | session owner | `PublicSubmissionResponse` |
| POST | `/api/me/submissions/{id}/checkout` | session owner | same checkout payload; Stripe returns to `/coaching/{id}` |
| POST | `/api/me/submissions/{id}/reconcile-payment` | session owner | `PublicSubmissionResponse` |
| POST | `/api/me/submissions/{id}/share` | session owner | `{ review_path }` |
| POST | `/api/me/submissions/{id}/feedback` | session owner | `{ sent: true }` |

`HistoryItem`:

```text
id, created_at, expires_at, status, step, display_status, display_name,
outcome, coaching_pipeline, battle_mode_id, stage_id, moment_count
```

`display_status` is a closed payment/acquisition-aware label from `display_status.py`.

## Review-code submissions

Enabled only when review codes, accounts, and payments are all available.

### `POST /api/review-code-submissions`

Auth: optional session. Guest email is required by the form when signed out.

Request: `ReviewCodeDraft` (`extra=forbid`)

```text
turnstile_token
review_code        # 16 letters/digits, normalized to XXXX-XXXX-XXXX-XXXX
email?
voucher_code?
```

Response: `ReviewCodeCreated`

```text
token, submission_id, review_path, payment_required, price_cents,
notice_pending, voucher_state, confirm_mail_outcome,
confirm_mail_retry_after_seconds
```

No upload grant. Operator recording happens later.

### `POST /api/review-code-submissions/validate-voucher`

Request: `{ "code": string }`. Same preview payload as video vouchers. Scope is `review_code`.

### `POST /api/submissions/{token}/verify-contact`

Auth: guest token + `notice_browser`. Empty body.

Success: `{ notice_pending, confirm_mail_outcome, retry_after_seconds }`

Browser cooldown: 429 `{ detail, reason: "confirm_cooldown", confirm_mail_outcome: "cooldown", retry_after_seconds }` and `Retry-After`.

### `POST /api/submissions/{token}/contact-email`

Request: `{ "email": string }`. Same success payload as verify-contact.

## Public submission payload

`PublicSubmissionResponse`:

```text
acquisition: AcquisitionView | null
status: received | validating | queued | processing | complete | failed | expired
step: received | checked | queued | analyzing | coaching | ready
created_at, expires_at, display_name
error, error_key            # error_key is game_language_undetermined | null
outcome                     # coached | no_deaths | no_moments | null
coaching_pipeline           # unit_v1 | match_v2
match_seconds, locale
result                      # unit_v1 PublicSubmissionResult | null
match_report                # match_v2 PublicMatchReport | null
payment_state               # not_required | unpaid | checkout_created | paid | null
voucher_state               # pending | redeemed | failed | null
voucher_failure_reason      # expired | revoked | exhausted | inactive | wrong_service | null
notice_pending, confirm_mail_dispatched, public_reference
```

`AcquisitionView` for review-code work:

```text
price_cents, state, contact_verified, customer_message,
contact_email_masked, confirm_mail_dispatched,
resend_retry_after_seconds, cancelled
```

`PublicSubmissionResult.moments[]` is the unit_v1 player view: scenario type, video time, statements, assessment fields, recommendations, frame/clip flags, heading, marks, gaps, recovery text, recording times.

`PublicMatchReport` (`m4d-1`) is the match_v2 player view: `match_summary`, `key_moments[]`, `strengths[]`, `improvement_opportunity`, `next_match_advice[]`, `limitations[]`, `lens=holistic`, `prose_shows_english_original`, `report_quality` (`full` | `partial`), and `partial_notice` (`string | null`). A `partial` report withheld unsupported claims before publication; `partial_notice` is deterministic localized UI chrome, never LLM prose or evidence. Items have `text`, `role` (`observation` | `interpretation`), and optional `frame` / `clip` / `video_time` on key moments. Evidence aliases are never included.

The UI chooses unit_v1 vs match_v2 from `coaching_pipeline` and the presence of `match_report`.

## Media downloads

These routes are not called by `api.js`. The review page uses them as element `src`:

```text
GET /api/submissions/{token}/moments/{index}/frame
GET /api/submissions/{token}/moments/{index}/clip
GET /api/submissions/{token}/moments/{index}/thumbnail
GET /api/me/submissions/{id}/moments/{index}/frame
GET /api/me/submissions/{id}/moments/{index}/clip
GET /api/me/submissions/{id}/moments/{index}/thumbnail
```

Behavior:

- Missing, incomplete, uncoached, blocked, or deleted media: 404.
- R2: browser follows 302 to a presigned GET. `Cache-Control: private, no-store`.
- JSON clients with `Accept: application/json` and no `text/html` receive `{ url, expires_at, content_type }`.
- Local storage streams the file.
- After one load failure the UI retries with `?refresh=1`. Backend routes at `e80c50b` do not read that parameter.

## Admin customer/ops routes used by the UI

All require admin session.

| Method | Path | Request | Response highlights |
|---|---|---|---|
| GET | `/api/admin/overview` | none | telemetry overview |
| GET | `/api/admin/requests` | `status`, `user`, `q`, `cursor`, `limit` | paged request list |
| GET | `/api/admin/requests/{id}` | id is 32 hex chars | runs/events plus `submission_state`, `public_reference`, `original_filename`, `submission` |
| GET | `/api/admin/users` | `q`, `cursor`, `limit` | paged users |
| GET | `/api/admin/users/{id}` | 36-char user id | user detail |
| GET | `/api/admin/pipeline` | `window`, `status`, `pipeline_version`, `vision_config` | pipeline metrics |
| GET | `/api/admin/failures` | window + failure filters + cursor/limit | recent execution failures shown on Pipeline |
| GET | `/api/admin/coaching` | `window` + observatory filters | coaching metrics |
| GET | `/api/admin/versions` | same | version metrics |
| GET | `/api/admin/llm` | same | LLM metrics |
| GET | `/api/admin/product` | `window` | product metrics |
| GET | `/api/admin/price` | none | price + upload limits + events |
| PUT | `/api/admin/price` | `{ price_cents }` 0..100000 | updated price payload |
| PUT | `/api/admin/upload-limit` | any of `account_uploads_per_hour`, `guest_uploads_per_hour`, `network_uploads_per_hour` | limit payload |
| GET | `/api/admin/worker-capacity` | none | `{ worker_key, max_concurrent_jobs, active_jobs, min, max }` |
| PUT | `/api/admin/worker-capacity` | `{ max_concurrent_jobs }` | same payload |
| GET | `/api/admin/reference/{reference}` | support reference | `{ public_reference, submission_id, source, created_at, status, payment_state, voucher_state, acquisition_state }` |

`window` defaults to `24h`. Admin list `limit` defaults to 50 on the server and is capped at 200. The UI client caps requested limits at 100.

Upload-limit PUT: omitted fields stay unchanged; `null` restores guest/network environment defaults; account limit cannot be null; at least one field is required; values are JSON integers 1..100.

There is no `GET /api/admin/upload-limit`. The price page loads limits from `GET /api/admin/price`.

### Documented mismatch: admin request retry

The UI helper `retryAdminRequest` posts:

```text
POST /api/admin/requests/{id}/retry
{ "note": string }
```

No FastAPI route implements this at `e80c50b`. The detail page also gates the button on `submission.resume_vision`, which the backend detail payload does not set. Extraction must preserve this current client call as a known gap. Do not invent the backend route during frontend isolation.

## Admin recording routes

All require admin session. Versioned actions use `expected_version`.

| Method | Path | Request | Response |
|---|---|---|---|
| GET | `/api/admin/recordings` | none | `{ jobs, unpaid }` |
| GET | `/api/admin/recordings/{id}` | none | recording detail |
| POST | `/api/admin/recordings/{id}/actions` | `RecordingAction` | updated detail |
| POST | `/api/admin/recordings/{id}/close-unpaid` | `{ expected_version, reason }` | `{ state: "expired", cancellation_email, email_sent }` |
| POST | `/api/admin/recordings/{id}/upload` | `{ expected_version, filename, content_type, size_bytes }` | `{ upload, version, attempt }` |
| POST | `/api/admin/recordings/{id}/upload/confirm` | `{ expected_version }` | updated detail |
| POST | `/api/admin/recordings/{id}/upload/cancel` | `{ expected_version }` | updated detail |

`RecordingAction.action` is one of:

```text
recording_failed, retry_recording, retry_analysis, correct_code,
record_refund, close_without_refund
```

plus required `note`, and optional `review_code`, `customer_message`, `refund_reference`.

Operator PUT uses the returned `upload` grant. HTTP 412 means the attempt’s object is already stored.

Accepted intake types: MP4 (`video/mp4`) and MOV (`video/quicktime`).

## Backend-only routes

Not called by `api.js`:

| Method | Path | Role |
|---|---|---|
| GET | `/api/healthz` | Liveness/readiness |
| POST | `/api/stripe/webhook` | Stripe signature-verified payment completion |
| PUT | `/api/dev-upload/{grant_id}` | Local upload target named by a create/recording grant |
| GET | `/api/dev-media/{grant_id}` | Local media grant target |
| GET | `/review/{token}` | SPA index, or crawler HTML from `share_page.py` |

Crawler HTML mirrors `web/public/src/i18n/en.json` `share.match_coaching` strings. That coupling remains after extraction and must stay documented.

## Async behavior

| Flow | Client behavior | Backend completion |
|---|---|---|
| Analysis/coaching | Poll submission view every 3s until terminal status | Worker updates status/step |
| Stripe return | Review/Coaching page reconciles once when `payment_state=checkout_created` | Webhook and/or reconcile mark paid and wake worker |
| Upload | Browser PUT, then `POST .../uploaded` | Server HEADs/probes the stored object |
| Review-code contact | Poll view; resend/change contact on user action | Mail + `notice_browser` cookie |
| Media expiry | One `?refresh=1` retry of the same API URL | Fresh 302 / local stream |

## Contract ownership after extraction

- s3-coach keeps FastAPI, OpenAPI generation, payments, storage, and media.
- The frontend repo owns `api.js`, page helpers, and later mocks/tests of this contract.
- Frontend isolation must not change request/response semantics.
- Phase 2 may add `VITE_API_BASE` with an empty/same-origin default. Absolute cross-origin bases are not a default.

## Proposed Phase 2 OpenAPI fixture

After approval, from the `e80c50b` app:

```text
GET /openapi.json  ->  frontend repo contract/openapi.e80c50b.json
```

Keep the export read-only. If a route changes later, regenerate from the backend and review the diff. Do not generate FastAPI routes from the frontend copy.
