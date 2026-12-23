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

See `web/public/VENDOR.md` for the archive command and update rule.
