# IPv6 disablement proof checklist (H3)

**NON-APPLIED — DESIGN ONLY**

Use when `IPV6_MODE=disable_on_coaching_networks`. Every row must be **Pass**
before apply on that environment. Record outputs in the rehearsal log (no
secrets). If any row fails, either fix disablement or switch to
`mirror_deny_rules` and install the IPv6 templates.

| # | Check | Pass criteria |
|---|--------|---------------|
| D1 | App container has no IPv6 address on any network | `docker inspect` Networks `GlobalIPv6Address` / `IPv6Gateway` empty for `s3-coaching-web` |
| D2 | Coaching user-defined networks have IPv6 disabled | `EnableIPv6` false (or equivalent) on `s3-coaching_default` and any other net the app joins |
| D3 | No IPv6 default route in app netns | `ip -6 route` inside app shows no default / no reachable WAN via v6 |
| D4 | Host ip6tables DOCKER-USER does not need coaching allowlists | Either no IPv6 docker forward for those nets, or documented that containers cannot source v6 WAN |
| D5 | Probe | From app: connect to a documented IPv6-only literal (disposable) **fails**; IPv4 allowlisted path still tested separately |

**Refuse apply** if D1–D5 are not all Pass while `IPV6_MODE=disable_on_coaching_networks`.

Mirror alternative: `DOCKER-USER.ipv6.rules.template` + `ipsets.ipv6.conf.template`
with the same H1/H2 semantics; syntax-check both families before apply.
