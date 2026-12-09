# Authorization — Production egress ACL apply (Order 2)

Date: 2026-12-08  
Prerequisite: Phase 3 disposable **PASS** + Phase 4 **ACCEPT**  
Status: **APPROVED** — Kenji Kahara (chat: “get done” + recommended sequence,
including production egress)

| Field | Value |
|-------|-------|
| Target | `debian-4gb-hel1-1` (`62.238.8.101`) only |
| Scope | Install `DOCKER-USER` app egress ACL + `s3coach_*` ipsets; LKG under `/var/lib/s3coach-egress/lkg` |
| Out of scope | Git commit; app image rebuild; Orders 3–5 ship of Accepted code set |
| LLM / Cursor | `PUBLIC_LLM_PROVIDER=cursor`. Provisional DNS allow for `api.cursor.com` and `api2.cursor.sh` (plus CNAMEs observed at apply). **Do not claim LLM egress is locked** — U1 remains OPEN until connect()-level evidence |

IPv6 mode: `disable_on_coaching_networks` (coaching nets `EnableIPv6=false`; app has no GlobalIPv6Address at inventory).
