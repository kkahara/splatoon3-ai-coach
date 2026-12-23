# Frontend isolation plan

Phase 1 plan only. Do not implement these steps until Phase 2 is approved.

**Goal:** a private frontend repository that can `npm ci`, `npm test`, `npm run build`, and `npm run dev` without a running s3-coach process, while production continues to ship the current combined UI+API image until a later deploy migration is approved.

**Source:** `web/public/` at `e80c50b`.  
**Backend:** remains in s3-coach. The frontend repo receives REST contracts, not FastAPI source.

## What “independent” means

| Command | Independent of backend runtime? | Notes |
|---|---|---|
| `npm ci` | Yes | Uses `package.json` / `package-lock.json` only |
| `npm test` | Yes | Today: `node --test` helper tests. Phase 2 adds MSW so API-calling tests do not need FastAPI |
| `npm run build` | Yes | Vite production build. Same-origin default needs no API process |
| `npm run dev` | Yes for boot; optional live API | MSW can serve `/api` during mock dev. A real FastAPI on 8770 remains an opt-in integration mode |
| End-to-end against QA/production | No | Requires the real API and same-origin cookies |

`npm run dev` must start even when nothing is listening on 8770.

## Language and client strategy

Keep the first extraction in JavaScript.

- The app has no TypeScript and no `tsc` script.
- `src/api.js` is already the single REST client. Keep it centralized.
- Do not rewrite pages to TypeScript in the first cut.
- After OpenAPI export, generate `.d.ts` or JSDoc types for request/response shapes if that helps tests. A full TS conversion is a later optional project.

Rationale: extraction is a repository and runtime boundary change. Combining it with a language rewrite would mix two risks.

## API base URL

Today every request is a relative `/api/...` path. Media URLs are also relative.

Phase 2 change, after approval:

1. Add a small resolver used by `api.js` and `mediaResourceUrl`.
2. Default `VITE_API_BASE` to empty, which keeps same-origin `/api` behavior.
3. In Vite dev, keep the current `/api` proxy to `http://127.0.0.1:8770` when mock mode is off.
4. Do not default production to a cross-origin API host.

Suggested env files, none committed with secrets:

```text
.env.example
VITE_API_BASE=
VITE_DEV_API_PROXY=http://127.0.0.1:8770
VITE_USE_MSW=1

.env.local            # developer machine, gitignored
.env.qa               # QA same-origin or proxy, no secrets
.env.production       # empty VITE_API_BASE while the reverse proxy keeps same-origin
```

Rules:

- Only `VITE_` variables are visible to the browser.
- Turnstile site key, Stripe publishable behavior, and price still come from `GET /api/config`.
- Do not put Stripe secrets, database URLs, or R2 keys in frontend env files.
- Upload PUTs continue to use the backend-issued `upload.url`. That URL may be R2 or local `/api/dev-upload/...`. The API base does not rewrite storage hosts.

Same-origin remains the production assumption. A non-empty absolute `VITE_API_BASE` is an explicit opt-in and would also require cookie, CORS, and media work that this extraction must not make.

## Mocking for independent test and dev

Add MSW in Phase 2.

- Handlers live in the frontend repo and match `FRONTEND_API_CONTRACT.md`.
- `npm test` uses handlers. Existing helper tests keep running under `node --test` or a compatible runner.
- `npm run dev` can boot with `VITE_USE_MSW=1` and no FastAPI.
- Integration mode sets `VITE_USE_MSW=0` and proxies to a real local API.

Minimum mock groups:

- `GET /api/config`
- auth/account session
- guest and owned submission views, including `unit_v1` and `match_v2` payloads
- checkout/reconcile
- review-code create and contact confirmation, including 429 cooldown
- admin overview and one detail route
- media URLs can remain relative fixtures; component tests do not need real R2

Mocks must not copy backend Python. Fixture JSON is enough.

## Tests required by the original isolation brief

Current suite: helper tests under `src/i18n` and `src/pages`. No React mount tests.

Phase 2 adds a browser-capable test stack without converting the app to TypeScript unless later approved. Suggested additions:

- Unit tests for `api.js` URL joining, error `reason` copying, and 401 handling
- Component tests for submit, review payment state, and match-report rendering against MSW
- UI interaction tests for login, submit, and review polling stop on terminal status
- Keep current helper tests as the contract for i18n, history cards, vouchers, and review moments

Independent CI in the frontend repo:

```text
npm ci
npm test
npm run build
```

No Python, ffmpeg, or public-site database.

## Local development modes

| Mode | Frontend | API | Use |
|---|---|---|---|
| Mock | Vite + MSW | none | UI work, unit/component tests |
| Integrated local | Vite proxy `/api` | `s3-coach public-site` on 8770 | cookie, upload, Stripe, media checks |
| Combined image | FastAPI serves `dist` | same process | current production topology |

Until deploy migration approval, production remains Combined image. The frontend repo build artifact can be reviewed independently; it does not replace the Hetzner image yet.

## What stays a backend contract

These are not reimplemented in the frontend:

- Session cookie issuance and admin authorization
- Turnstile verification
- Voucher HMAC and redemption
- Stripe checkout, webhook, and reconcile
- Upload grant signing, object verification, and queueing
- Media authorization and presigned GET
- Crawler HTML for `/review/{token}`
- Match-report projection and localization

The frontend only consumes documented REST and same-origin media URLs.

## Production-safe boundary during isolation

While the combined image is still the deploy unit:

1. s3-coach keeps building UI from a pinned frontend source.
2. Do not delete `web/public/` from s3-coach in the first frontend-repo commit.
3. Independent frontend CI can exist in parallel with s3-coach CI.
4. Removing `web/public/` from s3-coach waits for a separately approved deploy migration that either:
   - continues to copy a pinned frontend `dist` into the image, or
   - serves frontend and API through the reverse proxy.

See `FRONTEND_COMMIT_PLAN.md` for the commit order.

## Out of scope for isolation

- Changing FastAPI route semantics to match missing client calls
- Implementing `POST /api/admin/requests/{id}/retry`
- Cross-origin cookie/CORS migration
- Moving `web/vmv/`
- Moving `tools/public_site/`
- Production deploy or env changes
