# S11 — Operator-only scope decision

Date: 2026-12-07  
Mode: Scope decision for Queue A / release exception path.  
**Does not harden VMV/capture code in this pass.**  
**Does not authorize commit, deploy, or production release.**

## Decision

**Public-site production scope treats VMV and capture tooling as trusted-operator
only.** They are not part of the internet-facing threat model for the public
coaching site release.

| Surface | Production exposure | Policy |
|---------|---------------------|--------|
| `public-site` (s3-coach.com) | Internet-facing | In scope for public hardening |
| `vmv-site` / VMV React UI | Local/operator; CLI defaults to loopback | **Trusted operator only** — must not be published or forwarded as a multi-tenant service without a separate hardening assignment |
| Capture package gates / `CaptureArtifact.path` | Local operator workflow | **Trusted operator only** — third-party packages outside the operator trust boundary are out of scope until path confinement + identity-before-decode is implemented |

## Consequences for finding closure

- **Accepted remediation path for this release scope:** explicit operator-only
  boundary (this document) — finding may be Accepted **via scope**, not via
  code hardening.
- If VMV or capture is later exposed beyond trusted operators, S11 **reopens**
  and the canvas fix (bounded VMV uploads, path confinement under `artifacts/`,
  identity before decode) becomes required remediation before that exposure.

## Axis state

| Axis | State |
|------|-------|
| Accepted remediation | **Yes (scope decision)** — public-site release assumes operator-only VMV/capture |
| Deployed remediation | N/A for scope; no code change to deploy for this decision |

## Queue A vs Queue B

| Track | Meaning for S11 |
|-------|-----------------|
| **Queue A (this doc)** | Accepted via operator-only **scope** for the public-site release threat model |
| **Queue B** | Release owners may still record the scope statement on the GO checklist; this is **not** code deploy authorization and does **not** approve publishing VMV/capture |

If a future release exposes VMV or capture beyond trusted operators, reopen S11
on Queue A for the canvas hardening work before that exposure.

## Exception / release wording (Queue B only)

Optional checklist text: “S11 accepted as trusted-operator tooling; VMV/capture
not internet-exposed in this release.” Owner: tooling + security + release
manager. Does not authorize commit/deploy of unrelated remediations.
