# Vendored public frontend

This directory is a pinned copy of the independent public frontend.
It exists so the combined s3-coach production image can keep building
UI from the local tree.

```text
Source repository:
kkahara/s3-coach-public-frontend

Source commit:
3177bd77cabe422fe584af870306d1bc7ca6caca

Original extraction baseline:
kkahara/splatoon3-ai-coach e80c50bcb446c93a930c30cf383a5c145673091c
path web/public/
```

The files in this directory, except `VENDOR.md` and `VENDOR_MANIFEST.sha256`, were exported with:

```bash
git archive 3177bd77cabe422fe584af870306d1bc7ca6caca
```

Do not edit this vendored copy as the source of truth. Frontend
changes belong in `kkahara/s3-coach-public-frontend`. A later pin updates this
directory from a new frontend commit.

The production image still builds with the existing Dockerfile:

```text
COPY web/public/... -> npm ci && npm run build -> copy dist -> FastAPI serves dist
```

The image build does not clone the frontend repository and does not
use GitHub credentials.
