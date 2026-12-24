# Frontend commit plan

Phase 1 plan only. Do not create commits, repositories, or production changes until Phase 2 is separately approved.

**Baseline:** `e80c50bcb446c93a930c30cf383a5c145673091c` on `feature/significant-events-continuity`.  
**Do not extract from** `main` at `49c4e48`.  
**Do not include:** CI reliability work, Tower Control WIP, player-detection models, PR #1 merge, production deploy.

## Preconditions for Phase 2

All of these require explicit approval after Phase 1 review:

1. New private GitHub repository name and local path.
2. Confirmation that extraction source is `e80c50b`, not current `main`.
3. Confirmation that s3-coach continues to serve a combined production image until a later deploy migration.
4. Decision to keep JavaScript for the first cut.
5. Decision that same-origin reverse-proxy hosting remains the production assumption.

The Phase 1 docs currently live in:

```text
/Users/kenjikahara/programming/s3-coach-frontend-extraction/
```

Phase 2 copies the same four files into the new frontend repo.

## New repository commits

### Commit 1 — import production frontend

Import `web/public/` from `e80c50b` as the repository root (or as the only app directory if a thin wrapper is approved).

Include a provenance note:

```text
Imported from kkahara/splatoon3-ai-coach
commit e80c50bcb446c93a930c30cf383a5c145673091c
path web/public/
```

Do not import:

- `tools/public_site/`
- `web/vmv/`
- Python packages, configs, calibration, or pipeline code
- `node_modules/` or `dist/`
- CI reliability patches
- uncommitted research from other worktrees

This first commit should build with the current scripts:

```text
npm ci
npm test
npm run build
```

No API rewrite in commit 1.

### Commit 2 — same-origin API base

Add `VITE_API_BASE` with empty/same-origin default. Route `api.js` and media URL helpers through one resolver. Keep Vite `/api` proxy for integrated local mode.

No production hostname change.

### Commit 3 — MSW mocks and independent dev/test

Add mock handlers from `FRONTEND_API_CONTRACT.md`. `npm test` and mock `npm run dev` must succeed with no FastAPI process.

### Commit 4 — contract fixture

Check in OpenAPI exported from the `e80c50b` FastAPI app, plus any generated JSDoc/`.d.ts` types. Backend remains authoritative.

Document the known mismatches:

- missing `POST /api/admin/requests/{id}/retry`
- unused `resume_vision` client gate
- media `?refresh=1` query not read by current routes

Do not “fix” those by changing frontend behavior unless a later ticket says so.

### Commit 5 — component and interaction tests

Add React test tooling and MSW-backed component/interaction tests. Keep existing helper tests.

### Commit 6 — independent frontend CI and docs

Frontend GitHub Actions: `npm ci`, `npm test`, `npm run build`.

Replace stale `web/public/README.MD` operator notes with frontend install/dev/test/build instructions. Production deploy and `.env` instructions stay in s3-coach docs.

## s3-coach commits

s3-coach commits happen only after the new repo builds independently.

### s3-coach commit A — pin the frontend source, keep the image buildable

Until deploy migration is approved, the Dockerfile still needs a UI `dist`.

Safe options, pick one at approval time:

1. Keep `web/public/` in s3-coach temporarily, now treated as a vendored copy pinned to a frontend commit SHA.
2. Replace in-tree source with a documented fetch of the frontend repo at a pinned SHA during image build.

Either option must keep:

```text
DOCKERFILE Node stage -> npm ci && npm run build -> copy dist -> FastAPI _mount_ui
```

Production image build must not depend on an unpinned `main` of the new repo.

### s3-coach commit B — stop running frontend unit tests in s3-coach CI

After frontend CI is green, s3-coach CI can drop `web/public` `npm test`. Keep `web/vmv` tests. Keep a contract check that the pinned frontend still builds if the combined image still includes it.

### s3-coach commit C — remove `web/public/` source

Only after a separately approved deploy migration.

Until then:

- Do not delete `web/public/` from the production branch.
- Do not change Hetzner compose, reverse proxy, or `.env`.
- Do not switch production to a cross-origin SPA.

After migration approval, the cleanup commit may remove in-tree frontend source once the image or reverse proxy consumes a pinned frontend artifact. Crawler HTML in `share_page.py` stays in s3-coach and continues to mirror the documented English share strings.

## What not to commit

- CI reliability diff archived at `/Users/kenjikahara/backup/s3-coach/20261222T2115Z-worktree-cleanup/ci-reliability-e80c50b.diff`
- Tower Control research in `/Users/kenjikahara/programming/splatoon3-ai-coach-tower-control`
- Player-detection `models/`
- Top-down map ink research
- PR #1 merge
- Production deploy, secrets, or host `.env`
- Backend Python copied into the frontend repo

## Suggested review gates

| Gate | Must be true |
|---|---|
| After frontend commit 1 | New repo tests and build match current `web/public` at `e80c50b` |
| After frontend commits 2–6 | Independent install/test/build/dev work without FastAPI |
| After s3-coach commit A | Combined production image still builds from a clean tree |
| Before s3-coach commit C | Deploy migration approved; production still healthy |
| Always | PR #1 unmerged unless separately requested; preserved WIP worktrees untouched |

## Phase 2 stop conditions

Stop and ask if:

- the new repo name/path is still unknown
- `e80c50b` is no longer the intended production baseline
- a proposed s3-coach cleanup would make the next image build fail
- any step would require production, proxy, or cookie changes
