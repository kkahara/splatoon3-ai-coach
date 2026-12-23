# Backend OpenAPI snapshot

`openapi.e80c50b.json` is a read-only export of the FastAPI application at s3-coach commit `e80c50bcb446c93a930c30cf383a5c145673091c`.

The frontend repository does not own these routes. The snapshot exists so frontend work can check request and response shapes without importing backend source.

## How it was generated

The export used the actual application factory, not a hand-written spec:

1. Source tree: `kkahara/splatoon3-ai-coach` at `e80c50b`.
2. Factory: `public_site.app.create_app`.
3. Worker disable: `start_worker=False`. The factory signature includes that flag.
4. Isolated settings: temporary `root` and `static_dir`, `dev_mode=True`, `review_codes_enabled=True`.
5. Database: local URL rewritten onto `coach_test`. Production and the developer `coach` database were not used.
6. Command: `app.openapi()` written only into this repository.

Review-code and recording routes are registered only when accounts, payments, and review codes are available, so the export used the isolated test database. No backend source was changed.

The snapshot includes 63 paths. It does not include SPA HTML routes because `static_dir` had no built UI.

## Contract notes for the frontend

- Browser calls stay same-origin `/api/...` unless `VITE_API_BASE` is set.
- Session cookie: `s3_session`. Notice cookie: `notice_browser`.
- Guest capability is the submission token in the path.
- Owned and admin routes require the session cookie.
- Uploads PUT to the backend-issued `upload.url`.
- Media GETs are used as `<img>` / `<video>` `src` and may 302 to storage.
- Review pages poll submission status until `complete`, `failed`, or `expired`.
- Checkout returns `{ url, paid, pending }`. Reconciliation is a separate POST.

Human-readable route notes remain in `docs/FRONTEND_API_CONTRACT.md`.

## Known mismatches kept on purpose

These are documented, not silently fixed:

1. The frontend calls `POST /api/admin/requests/{id}/retry`. The exported spec has no such path.
2. The admin request detail page checks `submission.resume_vision`. The backend detail payload does not include that field.
3. Media retry appends `?refresh=1`. Media routes do not declare that query parameter.

Do not add mock-only backend routes to hide these gaps.
