# S10 — Ingress hardening (app controls + ops checklist)

Date: 2026-12-07  
Mode: Accepted-remediation implementation in working tree.  
**Does not authorize commit, deploy, or production release.**

Original finding: ingress hardening depended on controls outside the app
(unbounded Stripe body buffer, unrestricted ffprobe protocol discovery, shared
Compose DB login with local default password, edge body/egress not asserted).

## Accepted remediation (in tree)

| Control | Implementation |
|---------|----------------|
| Bounded Stripe webhook body (incl. chunked) | `request_limits.read_limited_body` + `_stripe_webhook`; default 256 KiB (`PUBLIC_STRIPE_WEBHOOK_MAX_BYTES`) |
| Dev upload body ceiling | Same helper capped at `max_video_bytes` (production media still direct-to-R2) |
| Restrict decoder protocol discovery | `ffprobe -proto_whitelist file,crypto` in `media_probe.probe_file` |
| Reject local default DB password in production | `production_problem()` fails closed when URL password is `coach` and `PUBLIC_DEV_MODE` is off |
| Settings knobs | `stripe_webhook_max_bytes` (wired). `json_body_max_bytes` is reserved for control-plane JSON; not yet applied as middleware — edge JSON ceilings remain Queue B. |

Tests: `tests/test_public_ingress_hardening.py`, extended
`test_production_problem_requires_r2_prod_bucket_and_report_flags`.

## Deployed remediation / ops checklist (Queue B — still required for GO)

These remain **outside** accepted-code closure and must be verified before
Production-Authorized:

1. **Edge body budgets** on `textroute_web` (or equivalent): small JSON/webhook
   ceilings; never proxy multi-hundred-MB bodies into the app; keep ordinary
   uploads direct to object storage.
2. **Egress ACL**: app/worker cannot open arbitrary outbound protocols beyond
   required SMTP/Stripe/R2/LLM endpoints.
3. **DB least privilege**: runtime role ≠ migration/superuser; non-default
   `PUBLIC_DB_PASSWORD` / URL password in production (enforced in-app when
   password is literally `coach`).
4. **Runtime UID / resource ceilings** for the shared web+worker container
   (complements S4 stage timeouts).

## Axis state

| Axis | State |
|------|-------|
| Accepted remediation | Implemented + tested (review pending in this pass) |
| Deployed remediation | Committed No / Deployed No / Production-Authorized No |
