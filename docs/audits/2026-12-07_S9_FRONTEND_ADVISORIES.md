# S9 — Frontend lockfile advisories

Date: 2026-12-07  
Mode: Accepted remediation in working tree. **Not** commit/deploy authorization.

## Original

`npm audit` reported high advisories in both `web/public` and `web/vmv`
lockfiles: `react-router` / `react-router-dom` 7.18.4, `vite` ≤6.4.3,
`source-map-js` 1.2.1. Production serves built static assets (not Vite SSR).

## Remediation

Ran `npm audit fix` in both trees:

| Package | Before | After |
|---------|--------|-------|
| react-router | 7.18.4 | 7.18.7 |
| vite | 6.4.3 | 6.4.6 |
| source-map-js | 1.2.1 | 1.3.0 |

Post-fix:
- `web/public`: `npm audit` → **0 vulnerabilities**; unit tests **140 passed**;
  `vite build` succeeded.
- `web/vmv`: `npm audit` → **0 vulnerabilities**; unit tests **19 passed**;
  `vite build` succeeded.

## Axis state

| Axis | State |
|------|-------|
| Accepted remediation | **CLOSED** — see `docs/audits/2026-12-07_S9_STATUS.md` |
| Deployed remediation | Committed **No** / Deployed **No** / Production-Authorized **No** |

Queue B is separate: shipping these lockfile bumps still needs explicit
commit/deploy/production authorization.

Remaining advisory process (non-blocking): keep CI/runtime vs build-tool audit
separation as a follow-up; native multimedia / image scans stay separate from npm.
