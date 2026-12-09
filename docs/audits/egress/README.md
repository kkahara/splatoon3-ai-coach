# Egress ACL templates (Order 2)

**NON-APPLIED — DESIGN ONLY**

Phase 2 policy (H1–H5 resolutions):
[`../2026-12-07_QUEUE_B_ORDER2_EGRESS_POLICY.md`](../2026-12-07_QUEUE_B_ORDER2_EGRESS_POLICY.md).

Do not load onto production until Phase 4 ACCEPT **and** signed production
authorization. Phase 3 disposable execution requires its own explicit auth.

| File | Purpose |
|------|---------|
| `DOCKER-USER.ipv4.rules.template` | H1 fail-closed IPv4 `DOCKER-USER` |
| `DOCKER-USER.ipv6.rules.template` | H3 mirror IPv6 rules |
| `ipsets.conf.template` | IPv4 sets (`app_src`, `exempt_src`, dst_*) |
| `ipsets.ipv6.conf.template` | IPv6 sets |
| `refresh.env.template` | Knobs (no secrets) |
| `LKG.md` | H4 on-disk last-known-good + restore |
| `IPV6_DISABLE_CHECKLIST.md` | H3 disable-mode proof rows |
| `ROLLBACK.md` | Passthrough rollback / emergency bypass |
| `syntax-check.sample.*` | Disposable `--test` fixtures (v4/v6) |

Related runbook (not executed):
[`../2026-12-08_QUEUE_B_ORDER2_EGRESS_REHEARSAL.md`](../2026-12-08_QUEUE_B_ORDER2_EGRESS_REHEARSAL.md).
