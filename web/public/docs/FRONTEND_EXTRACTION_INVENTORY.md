# Frontend extraction inventory

Phase 1 discovery only. No files were moved, no commits were made, production was not changed, and PR #1 was not merged.

**Baseline:** `e80c50bcb446c93a930c30cf383a5c145673091c`  
**Branch:** `feature/significant-events-continuity`  
**Worktree inspected:** `/Users/kenjikahara/programming/splatoon3-ai-coach-coaching-redesign`  
**Inventory time:** 2026-12-22

Production is already running this commit. Do not extract from `main` (`49c4e482ef74b4000068adff4985cb33be8551ca`), which is 15 commits behind and lacks the production match-report UI.

## Git state

| Location | Branch | HEAD | Working tree |
|---|---|---|---|
| `/Users/kenjikahara/programming/splatoon3-ai-coach` | `main` | `49c4e48` | clean, tracks `origin/main` |
| `/Users/kenjikahara/programming/splatoon3-ai-coach-coaching-redesign` | `feature/significant-events-continuity` | `e80c50b` | clean, tracks origin |
| `/Users/kenjikahara/programming/splatoon3-ai-coach-player-detection` | `wip/player-detection-map` | `f3ef44f` | untracked `models/` only |
| `/Users/kenjikahara/programming/splatoon3-ai-coach-topdown-map-ink-battlefront` | `wip/topdown-map-ink-battlefront` | `1b8096e` | clean |
| `/Users/kenjikahara/programming/splatoon3-ai-coach-tower-control` | `wip/tower-control-research` | `49c4e48` | uncommitted Tower Control research |

No staged changes exist in any worktree.

Remote: `origin` `https://github.com/kkahara/splatoon3-ai-coach.git`.

PR [#1](https://github.com/kkahara/splatoon3-ai-coach/pull/1) is open: `main` <- `feature/significant-events-continuity` at `e80c50b`. Mergeable. Do not merge as part of this extraction.

`web/public/` at `e80c50b` differs from `main` by 10 files and +803 lines, including `matchReportReview.js`, `Review.jsx`, and i18n updates.

## Uncommitted work classification

| Class | Where it lives | Extraction action |
|---|---|---|
| Significant-events continuity | Committed history `49c4e48..e80c50b` | Use as extraction baseline. Includes public match-report UI and `tools/public_site` match_v2 work. |
| CI reliability | Archived uncommitted diff only: `/Users/kenjikahara/backup/s3-coach/20261222T2115Z-worktree-cleanup/ci-reliability-e80c50b.diff`. Temporary worktree `/tmp/s3-ci-reliability` and local branch `ci/reliability-e80c50b` were removed earlier. | Keep out of the frontend extraction. Not present in `e80c50b`. |
| Public website frontend | Tracked `web/public/` at `e80c50b`. No uncommitted frontend edits. | Phase 2 source. |
| Backend/public-site | `tools/public_site/` at `e80c50b` | Remains in s3-coach. |
| Other unrelated work | Player-detection `models/`; Tower Control WIP; frozen/research branches `wip/rainmaker-calibration`, `wip/vision-residual`, `wip/tower-control-calibration` | Preserve. Do not reset, clean, or include. |

Preserved local branches include `wip/player-detection-map`, `wip/topdown-map-ink-battlefront`, `wip/tower-control-research`, `wip/tower-control-calibration`, `wip/rainmaker-calibration`, `wip/vision-residual`, and the other checkpoint branches listed by `git branch`.

## Extraction boundary

**Frontend-owned, move in Phase 2:** `web/public/`

Tracked files at `e80c50b`:

```text
web/public/README.MD
web/public/index.html
web/public/package-lock.json
web/public/package.json
web/public/vite.config.js
web/public/public/apple-touch-icon.png
web/public/public/favicon-32.png
web/public/public/favicon.ico
web/public/src/AccountBar.jsx
web/public/src/App.jsx
web/public/src/LanguageSwitch.jsx
web/public/src/LocaleLink.jsx
web/public/src/api.js
web/public/src/assets/splatoon3-ai-coach-banner-en.jpg
web/public/src/assets/splatoon3-ai-coach-banner-fr.jpg
web/public/src/assets/splatoon3-ai-coach-banner-ja.jpg
web/public/src/i18n/LocaleContext.jsx
web/public/src/i18n/en.json
web/public/src/i18n/es.json
web/public/src/i18n/fr.json
web/public/src/i18n/ja.json
web/public/src/i18n/paths.js
web/public/src/i18n/translate.js
web/public/src/i18n/translate.test.js
web/public/src/main.jsx
web/public/src/styles.css
web/public/src/pages/About.jsx
web/public/src/pages/AdminCharts.jsx
web/public/src/pages/AdminCoaching.jsx
web/public/src/pages/AdminFailures.jsx
web/public/src/pages/AdminLayout.jsx
web/public/src/pages/AdminLlm.jsx
web/public/src/pages/AdminOverview.jsx
web/public/src/pages/AdminPipeline.jsx
web/public/src/pages/AdminPrice.jsx
web/public/src/pages/AdminProduct.jsx
web/public/src/pages/AdminRecordings.jsx
web/public/src/pages/AdminRequestDetail.jsx
web/public/src/pages/AdminRequests.jsx
web/public/src/pages/AdminUi.jsx
web/public/src/pages/AdminUserDetail.jsx
web/public/src/pages/AdminUsers.jsx
web/public/src/pages/AdminVersions.jsx
web/public/src/pages/Coaching.jsx
web/public/src/pages/ConfirmNotices.jsx
web/public/src/pages/Contact.jsx
web/public/src/pages/Forgot.jsx
web/public/src/pages/Login.jsx
web/public/src/pages/Register.jsx
web/public/src/pages/Reset.jsx
web/public/src/pages/Review.jsx
web/public/src/pages/ReviewCodeForm.jsx
web/public/src/pages/ReviewCodeStatus.jsx
web/public/src/pages/Submit.jsx
web/public/src/pages/Verify.jsx
web/public/src/pages/VoucherField.jsx
web/public/src/pages/adminFormat.js
web/public/src/pages/adminFormat.test.js
web/public/src/pages/adminLimits.js
web/public/src/pages/adminLimits.test.js
web/public/src/pages/confirmNotices.js
web/public/src/pages/confirmNotices.test.js
web/public/src/pages/contactConfirm.js
web/public/src/pages/contactConfirm.test.js
web/public/src/pages/contactCooldown.js
web/public/src/pages/contactCooldown.test.js
web/public/src/pages/contactForm.js
web/public/src/pages/contactForm.test.js
web/public/src/pages/historyCard.js
web/public/src/pages/historyCard.test.js
web/public/src/pages/matchReportReview.js
web/public/src/pages/matchReportReview.test.js
web/public/src/pages/recordingForm.js
web/public/src/pages/recordingForm.test.js
web/public/src/pages/reviewMoments.js
web/public/src/pages/reviewMoments.test.js
web/public/src/pages/reviewPayment.js
web/public/src/pages/reviewPayment.test.js
web/public/src/pages/submitForm.js
web/public/src/pages/submitForm.test.js
web/public/src/pages/supportReference.js
web/public/src/pages/supportReference.test.js
web/public/src/pages/voucherField.js
web/public/src/pages/voucherField.test.js
```

Files present only on `e80c50b` relative to `main`: `matchReportReview.js`, `matchReportReview.test.js`, plus updates to `Review.jsx`, `historyCard.js`, `historyCard.test.js`, and the four locale JSON files / `translate.test.js`.

`node_modules/` and `dist/` are gitignored local build products. They are not extraction inputs.

**Backend-owned, remain in s3-coach:**

- `tools/public_site/` FastAPI app, worker, payments, database, telemetry
- vision / analysis / coach pipeline
- `web/vmv/` developer viewer
- Dockerfile Node stage that currently builds the public UI into the backend image
- Production Hetzner deploy, `.env`, database, and reverse proxy

## Dependency inventory

`web/public/` is already a self-contained Vite/React app.

| Dependency | Finding | Class |
|---|---|---|
| Imports outside `web/public/` | None. All relative imports stay inside `src/`. | Frontend-owned |
| Shared JS modules | `src/api.js` is the only `fetch(` site. Pages import from `../api.js`. | Frontend-owned |
| Package deps | `react`, `react-dom`, `react-router-dom`, Vite, `@vitejs/plugin-react` | Frontend-owned |
| Build config | `vite.config.js` proxies `/api` to `http://127.0.0.1:8770` | Frontend-owned after env split |
| Assets | Banners in `src/assets/`; favicons in `public/` | Frontend-owned |
| Env vars | No `VITE_` or `import.meta.env` usage today | Shared contract: add `VITE_API_BASE` in Phase 2 |
| REST calls | Same-origin `/api/...` | Shared contract |
| Auth | Cookie `s3_session`, HttpOnly, SameSite=Lax. Browser `fetch` sends it only on same origin. | Shared contract |
| Notice cookie | `notice_browser` for guest confirmation | Shared contract |
| Payments | UI calls checkout/reconcile, then assigns `checkout.url` | Backend-owned Stripe; frontend uses returned URL |
| Upload | Create returns `upload.url`; browser PUTs bytes | Shared contract |
| Media | `<img>` / `<video>` hit `/api/.../moments/{index}/frame\|clip` | Shared contract |
| Turnstile | Site key from `GET /api/config`; widget script from Cloudflare | Shared contract |
| i18n | `en/ja/fr/es` JSON in the frontend | Frontend-owned; crawler copy in `share_page.py` mirrors English share strings |
| Tests | `node --test` helper tests under `src/i18n` and `src/pages` | Frontend-owned; not React component tests |
| TypeScript | App is JavaScript. No `tsc`. | Phase 2 choice |
| Deployment | Dockerfile builds UI and copies `dist` into the backend image. FastAPI `_mount_ui` serves it. | Backend-owned until a later deploy migration |

No Git submodule or local path dependency exists.

## Backend serving contract that extraction must not silently change

- FastAPI serves the built SPA from `web/public/dist` in `tools/public_site/app.py` `_mount_ui`.
- `/review/{token}` may return crawler HTML generated by `share_page.py`.
- Production image build requires `web/public/` in the same Git tree today.
- CI currently runs `npm ci && npm test` in `web/public`.

Removing `web/public/` from s3-coach before a separately approved deploy migration would break the next production image build.

## Risks and unresolved questions

1. Combined production image: UI and API ship together. Phase 2 must keep s3-coach buildable until deploy migration is approved.
2. Same-origin cookies and media URLs. Recommended later topology: reverse proxy serves the frontend and forwards `/api` to FastAPI. Cross-origin hosting would need cookie, CORS, and media changes, which this extraction must not make.
3. Current frontend tests do not mount React components. Meeting component and UI-interaction coverage requires a new test stack in Phase 2.
4. TypeScript was requested, but the app is JavaScript. First extraction can stay JS with OpenAPI-generated types or JSDoc. A full TS conversion is optional and larger.
5. New private GitHub repo name and local path are not created yet.
6. Crawler share HTML lives in the backend and mirrors frontend English i18n strings. That remains a documented shared contract.
7. Local/QA/production API bases are not yet environment-configured.
8. Frontend/backend mismatches that extraction must document, not silently fix:
   - `retryAdminRequest` calls `POST /api/admin/requests/{id}/retry`. No FastAPI route exists at `e80c50b`.
   - `AdminRequestDetail.jsx` shows retry when `request.submission.resume_vision` is truthy. The request-detail payload does not include `resume_vision`.
   - `mediaResourceUrl` appends `?refresh=1` after a failed media load. Media GET routes at `e80c50b` do not read that query parameter; a retry still re-requests the same authorized media URL and may obtain a fresh 302.
9. `web/public/README.MD` is stale local notes (Docker restart, production `.env` instructions). It is not a frontend contract.

## Assumptions

- Extraction baseline is production commit `e80c50b`, not `main`.
- The new repository hosts the public UI only. `tools/public_site/` stays in s3-coach.
- Phase 1 writes documents only. Phase 2 starts only after review.
- Production remains unchanged until a separately approved deploy migration.
