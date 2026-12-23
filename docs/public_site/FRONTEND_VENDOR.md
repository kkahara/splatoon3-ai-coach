# Vendored public frontend pin

Until a separately approved deploy migration, s3-coach continues to ship a combined UI+API image. The React app is vendored under `web/public/` from the independent frontend repository.

| Field | Value |
|---|---|
| Source repository | `kkahara/s3-coach-public-frontend` |
| Source commit | `2b8e847b243ec610a72c3a2fc1b530f0dd5c1ab5` |
| Extraction baseline | `e80c50bcb446c93a930c30cf383a5c145673091c` |
| Image build | Existing Dockerfile COPY of `web/public/` then `npm ci && npm run build` |

The image build does not fetch the frontend repository and does not use GitHub credentials. `web/public/` is not deleted. Production deploy, Compose, reverse proxy, and `.env` are unchanged by this pin.

s3-coach CI no longer runs public-frontend unit tests. Those tests live in `kkahara/s3-coach-public-frontend`. s3-coach CI still builds the vendored copy on Node 22 and still runs `web/vmv` tests.

## Updating the pin

Frontend changes land in `kkahara/s3-coach-public-frontend`. s3-coach then vendors one full commit SHA:

```bash
.venv/bin/python tools/diagnostics/vendor_public_frontend.py \
  --frontend-repo /path/to/s3-coach-public-frontend \
  --sha <40-character-frontend-commit>
```

The helper refuses a dirty frontend tree, a short SHA, and archives that contain `node_modules/`, `dist/`, or `.env`. It replaces `web/public/` from `git archive <sha>`, rewrites `web/public/VENDOR.md`, and writes `web/public/VENDOR_MANIFEST.sha256`.

The Dockerfile stays unchanged. The image build still copies in-tree `web/public/` and does not clone the private frontend repository.

## Local development

Production still serves the combined UI+API image. FastAPI continues to mount `web/public/dist`.

Public UI work happens in `kkahara/s3-coach-public-frontend`, not in the vendored copy:

```bash
# Mock UI, no FastAPI required
npm run dev:mock

# Integrated UI against a local API
s3-coach public-site --port 8770
npm run dev:integrated
```

Leave `VITE_API_BASE` empty so the Vite `/api` proxy keeps cookies same-origin. See the frontend repository README for mock accounts and fixture review URLs.

`web/public/` may still be built locally to check the combined image. It is not the place for new UI features.

See `web/public/VENDOR.md` for the current archive command and update rule.
