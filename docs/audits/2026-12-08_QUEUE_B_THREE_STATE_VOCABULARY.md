# Queue B — Accepted / Applied / Deployed (mandatory)

Date: 2026-12-08  
Keep these three states **separate**. Do not collapse them in ledgers or
sign-offs.

| State | Meaning | Example (Order 2, 2026-12-08) |
|-------|---------|------------------------------|
| **Accepted** | Security / eng remediation passed independent review in the working tree (or ops design review). Does **not** mean live. | Dual-URL code + DB role helpers: Accepted (review ACCEPT). Egress design R2 ACCEPT. |
| **Applied** | Production **configuration or infrastructure** changed on the live host (firewall, compose limits, DB roles/grants, nginx). May run **without** a matching app image. | DB steps 1–7 Applied. UID/ceilings Applied. Egress ACL Applied. |
| **Deployed** | The corresponding **application release** is built, running on production, and verified for that change. | Dual-URL image + env flip (DB steps 8–10): **not Deployed**. Accepted ship set (S1–S11, …): **not Deployed** until Orders 3–5. |

## Rules

1. **Accepted ≠ Applied ≠ Deployed.**  
2. Applied infrastructure without a Deployed app that consumes it is an
   incomplete transition (today’s DB cutover).  
3. Deployed requires explicit Order 3–5 authorization for the Accepted ship
   set; Applied ops changes may use a narrower signed ops auth (as with
   egress prod apply / DB steps 1–7).  
4. Cursor U1 OPEN means Applied egress must **not** be described as “LLM
   egress locked.”  
5. **Order 4 phases (do not collapse):** **Built ≠ Activated ≠ Verified.**
   A successful image build is **not** permission to activate. Deployed for
   the Accepted ship set requires Verified (see
   `QUEUE_B_ORDER4_EXECUTION_LOG.md`). Order 5 remains a separate GO.

## Current Order 2 snapshot

| Work | Accepted | Applied | Deployed |
|------|----------|---------|----------|
| Edge body `1m` | n/a (ops) | Yes | n/a |
| DB roles/ownership/grants (steps 1–7) | Yes (design/review) | **Yes** | n/a (DB) |
| App dual-URL + runtime=`coach_app` (steps 8–10) | Yes (code in tree) | No | **No** |
| Container UID + ceilings | Partial (compose Applied; Dockerfile `USER` not in image) | **Yes** (compose `user`/limits) | Image-native `USER`: No |
| Egress ACL | Yes (Phase 3/4) | **Yes** | n/a (host filter) |
| Cursor U1 Option A | Procedure yes | Hosts Applied + live call verified | Not “forever locked” |
