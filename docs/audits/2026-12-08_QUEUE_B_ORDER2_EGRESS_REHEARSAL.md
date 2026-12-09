# Queue B Order 2 — Egress ACL rehearsal runbook (H5) + Phase 3 results

Date: 2026-12-08  
**Status: EXECUTED — REHEARSAL_PASS**  
**Phase 3 authorization:** [2026-12-08_QUEUE_B_ORDER2_EGRESS_PHASE3_AUTHORIZATION.md](2026-12-08_QUEUE_B_ORDER2_EGRESS_PHASE3_AUTHORIZATION.md)  
**Production apply: not authorized**

Policy: [2026-12-07_QUEUE_B_ORDER2_EGRESS_POLICY.md](2026-12-07_QUEUE_B_ORDER2_EGRESS_POLICY.md)  
Templates: [egress/](egress/)  
Evidence: [egress/phase3_results/](egress/phase3_results/)

---

## 0) Scope and hard stops

| In scope | Out of scope |
|----------|----------------|
| Disposable Docker + iptables/ipset host/VM only | Production Hetzner host |
| Prove H1–H4 behaviors with probes | Inventing destination CIDRs |
| LKG restore + full rollback drills | Commit, image deploy, Orders 3–5 |

**Global abort:** any step marked ABORT → immediate §6 rollback to baseline;
do not continue; do not “fix forward” on production-like hosts.

---

## 1) Pre-flight abort criteria (do not start apply)

| ID | Abort if |
|----|----------|
| A1 | Target is production / shared prod VM without explicit Phase 3 auth |
| A2 | `WAN_OIF` unset or not equal to disposable default-route device |
| A3 | `IPV6_MODE=disable_on_coaching_networks` but disable checklist not Pass |
| A4 | `IPV6_MODE=mirror_deny_rules` but v6 templates/sets not syntax-checked |
| A5 | `s3coach_app_src*` would be empty |
| A6 | App IP appears in `exempt_src*` (overlap) |
| A7 | Other non-app containers exist and `exempt_src*` would be empty |
| A8 | Cursor provider active and Cursor host set empty |
| A9 | Pre-change baseline not written |
| A10 | Syntax-check of substituted rules failed |

### Phase 3 pre-flight result

| ID | Result |
|----|--------|
| A1 | **Pass** — isolated `docker:27-dind` (`s3coach-p3-dind`); not Hetzner |
| A2 | **Pass** — `WAN_OIF=eth0` (dind default route) |
| A3 | **Pass** — `EnableIPv6=false`; app `GlobalIPv6Address` empty |
| A4 | N/A — disable mode |
| A5–A7 | **Pass** — app/exempt/db IPs distinct; exempt non-empty |
| A8 | N/A — no Cursor provider in rehearsal |
| A9 | **Pass** — `baseline.iptables.v4`, `baseline.docker-user.S` |
| A10 | **Pass** — `iptables-restore --test` on substituted rules |

---

## 2) Baseline capture

Recorded under `egress/phase3_results/`. Baseline `DOCKER-USER`: single `-j RETURN`.

Topology (disposable):

| Role | Name | IPv4 (initial) |
|------|------|----------------|
| App | `s3-p3-app` | 172.19.0.3 → recreated 172.19.0.5 |
| DB | `s3-p3-db` | 172.19.0.2 |
| Exempt | `s3-p3-exempt` | 172.19.0.4 |
| Network | `coach_net` | 172.19.0.0/16, IPv6 off |
| Allow probe | `1.1.1.1:443` in `dst_https` | |
| Deny probe | `8.8.8.8:443` not in set | |

---

## 3) Apply sequence

1. Staging sets populated; H2 ordered `ipset swap`; LKG written.  
2. Substituted `DOCKER-USER` applied via `iptables-restore --noflush`.  
3. DinD torn down after rehearsal (`docker rm -f s3coach-p3-dind`).

---

## 4) Verification criteria — Phase 3 results

| ID | Probe | Result |
|----|-------|--------|
| V1 | App → allowlisted HTTPS (`1.1.1.1`) | **PASS** (rc=0) |
| V2 | App → non-allowlisted (`8.8.8.8:443`) | **PASS** (rc=28 timeout/DROP) |
| V3 | App SIP removed from `app_src` → WAN | **PASS** (rc=28; H1) |
| V4 | Exempt → arbitrary WAN | **PASS** (rc=0) |
| V5 | App → DB :5432 | **PASS** |
| V6 | Recreate app (new IP 172.19.0.5, old held) before refresh | **PASS** (rc=28; H1) |
| V7 | Staging swap refresh with new app IP | **PASS** (allow + deny) |
| V8 | IPv6 disable still holds | **PASS** |
| V9 | Bad refresh (empty https staging) — no swap | **PASS** |

---

## 5) LKG recovery drill — Phase 3 results

| Step | Result |
|------|--------|
| Bad live identity → deny | Observed |
| Restore from `$LKG_DIR/CURRENT` without refresh | **PASS** |
| Post-restore V1/V2/V4/V5 | **PASS** |

LKG path: `egress/phase3_results/lkg/CURRENT` → `generations/20261208T165304Z-postv7`.

---

## 6–7) Rollback + post-rollback

| ID | Check | Result |
|----|-------|--------|
| R1 | `DOCKER-USER` passthrough RETURN | **PASS** |
| R2 | App WAN open after rollback | **PASS** |
| R3 | App → DB | **PASS** |
| R4 | Exempt WAN | **PASS** |
| R5 | No `s3coach_*` sets | **PASS** |

---

## 8) Report summary

| Field | Value |
|-------|-------|
| Started (UTC) | 2026-12-08T16:52Z |
| Verdict | **REHEARSAL_PASS** |
| Environment | Local isolated `docker:27-dind` only |
| Production touched | **No** |
| Script | `egress/phase3_results/run_rehearsal.sh` |
| Log | `egress/phase3_results/rehearsal.log` |
| IPv6 mode | `disable_on_coaching_networks` |
| Signer / auth | Kenji Kahara Phase 3 approval (chat) |

### Notes

- First V6 attempt failed when Docker reused the same IP (identity still valid).  
  Rehearsal forces a new IP via a holder container on the old address — correct
  H1 window.  
- DinD removed after PASS; no residual host firewall changes on the Mac.

---

## 9) Authorization boundary

| Action | Status |
|--------|--------|
| Phase 3 disposable execution | **Done (PASS)** |
| Production egress apply | **Not authorized** |
| Commit / deploy | **Not authorized** |
