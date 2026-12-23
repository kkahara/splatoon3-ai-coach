# S3 Coach public frontend

Private React/Vite UI for the public S3 Coach site. This repository was extracted from `kkahara/splatoon3-ai-coach` at `e80c50bcb446c93a930c30cf383a5c145673091c` (`web/public/`). The backend and the current production image stay in s3-coach.

Production still serves a combined UI + API deployment. This repo does not deploy and does not change that image.

## Requirements

Use Node.js 22 LTS. `.nvmrc`, `package.json` `engines`, GitHub Actions, and this README all pin that version.

Dependency engines that drove the pin:

- Vitest 5 requires `^22.12.0 || ^24.0.0 || >=26.0.0`
- jsdom 29 requires `^20.19.0 || ^22.13.0 || >=24.0.0`
- MSW 3 requires `>=22.12.0`

```bash
nvm use
npm ci
```

## Scripts

| Command | What it does |
|---|---|
| `npm run dev` | Vite on port 5173. Mocking follows `VITE_USE_MSW` in the loaded env. |
| `npm run dev:mock` | Vite with MSW. No backend required. |
| `npm run dev:integrated` | Vite with MSW off. `/api` is proxied to `VITE_DEV_API_PROXY`. |
| `npm test` | Runs `test:unit` and `test:ui`. |
| `npm run test:unit` | Existing Node helper tests. |
| `npm run test:ui` | Vitest + React Testing Library + jsdom component tests. |
| `npm run build` | Production bundle in `dist/`. |

## Environment

Copy `.env.example` to `.env.local` for machine-specific values. Only `VITE_` variables are visible to the browser. Do not put Stripe secrets, database URLs, or storage keys here.

| Variable | Default | Meaning |
|---|---|---|
| `VITE_API_BASE` | empty | Empty keeps same-origin `/api/...` requests and cookies. |
| `VITE_DEV_API_PROXY` | `http://127.0.0.1:8770` | Vite `/api` proxy target when mock mode is off. |
| `VITE_USE_MSW` | unset | `1` enables MSW in Vite development only. |

Upload PUTs still use the backend-issued `upload.url`. The API base never rewrites those URLs.

## Mock mode

Mock mode is explicit. It starts only when both of these are true:

- Vite is running in development (`import.meta.env.DEV`)
- `VITE_USE_MSW=1`

```bash
npm run dev:mock
```

Then open `http://127.0.0.1:5173`. Port 8770 can be empty. MSW intercepts `/api` in the browser.

Seeded mock accounts:

- `player@example.com` / `password`
- `admin@example.com` / `password`

Guest review fixtures:

- `/en/review/guest-review-token` — `unit_v1` report
- `/en/review/guest-match-token` — `match_v2` report
- `/en/review/guest-unpaid-token` — payment required
- `/en/review/guest-review-code-token` — review-code unpaid flow

Production builds never start MSW, even if `VITE_USE_MSW` is present at build time.

## Integrated development

To talk to a real FastAPI process on port 8770:

```bash
npm run dev:integrated
```

Vite keeps proxying `/api` to `http://127.0.0.1:8770` unless `VITE_DEV_API_PROXY` overrides it. Leave `VITE_API_BASE` empty so cookies stay same-origin through that proxy.

## Tests

Tests do not need a backend. Node helper tests cover form/review helpers and the API base resolver. UI tests cover submit, login, coaching history, unpaid checkout, payment reconcile, `unit_v1` review, `match_v2` report rendering, and polling.

```bash
npm test
npm run test:unit
npm run test:ui
```

## Contract snapshot

`contract/openapi.e80c50b.json` is the FastAPI OpenAPI export from the source commit. See `contract/README.md` for generation notes and known frontend/backend mismatches.

## Provenance

See `PROVENANCE.md` and `docs/`.
