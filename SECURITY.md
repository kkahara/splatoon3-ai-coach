# Security reporting

Please report security issues **privately**. Do not open a public GitHub issue
for vulnerabilities that could affect the live coaching site or user data.

## How to report

1. Prefer the site contact form at [https://s3-coach.com](https://s3-coach.com)
   (choose a security / abuse related reason when available) and include:
   - affected surface (`public-site`, accounts/payments, worker, VMV, capture, …)
   - impact summary
   - reproduction steps or a proof-of-concept that does **not** target third
     parties
   - whether you believe production data is at risk
2. If the form is unavailable, email the operators using the address published
   on the site’s contact / About pages (do not invent one).

We aim to acknowledge valid reports within a few business days. Please give us
reasonable time to remediate before any public disclosure.

## Out of scope for “public site” reports

Local **VMV** and **capture** tooling are trusted-operator workflows
(`docs/audits/2026-12-07_S11_OPERATOR_SCOPE.md`). Issues that only matter if
those tools are published as multi-tenant services should still be reported,
but they are tracked separately from public-site production hardening.

## Non-security bugs

Use normal GitHub issues / pull requests for product bugs that do not create a
security or privacy risk.
