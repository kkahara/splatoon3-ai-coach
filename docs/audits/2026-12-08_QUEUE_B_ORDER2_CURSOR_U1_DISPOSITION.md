# Cursor U1 — disposition (egress LLM destinations)

Date: 2026-12-08  
Status: **Option A COMPLETE** — live observation recorded; allowlist reconciled  
Related: egress prod apply; execution log; `egress/refresh.env.template`

`PUBLIC_LLM_PROVIDER=cursor` on production.

## Sign-off

| Role | Name | Date | Choice |
|------|------|------|--------|
| Ops / security | Kenji Kahara | 2026-12-08 | **A** (verify) |

## Allowed claim (after this verification)

**Yes:** “LLM egress is allowlisted to the Cursor hosts observed in the
2026-12-08 Option A tool-less `Agent.prompt` plus retained SDK production
origin hostnames listed below.”

**No:** Absolute claim that the Cursor SDK can never need another host, or that
future SDK releases are covered without re-observation.

## Option A evidence (2026-12-08)

| Field | Value |
|-------|-------|
| Method | `cursor_sdk.Agent.prompt` inside `s3-coaching-web` (`tools=[]`, model `gpt-5.6-luna`); `HOME=/tmp` (non-root uid 10001) |
| Capture | `tcpdump` on `s3-coaching_default` bridge, `src host` app IP `172.20.0.2`, `tcp dst port 443` |
| Result | `status finished`, body `pong` (no secrets logged) |
| Host evidence dir | `/root/s3-coach-backups/order2-cursor-u1-verify-20261208T234540Z/` (on prod host only) |

### Live destinations (pcap → IP → hostname map)

| IP | In `dst_https` | Hostname map |
|----|----------------|--------------|
| 52.1.163.242 | Yes | `api.cursor.com` |
| 3.92.129.183 | Yes | `api2.cursor.sh` / `api2direct.cursor.sh` |
| 52.21.130.202 | Yes | `api2.cursor.sh` / `api2direct.cursor.sh` |
| 34.225.159.174 | Yes | `api2.cursor.sh` / `api2direct.cursor.sh` |

No live destination IP was missing from the allowlist after the origin-host
expansion (below).

### Pre-fix finding

Initial allowlist had only `api.cursor.com` / `api2.cursor.sh`. TCP probes to
SDK production strings `api.origin.cursor.com`, `origin.cursor.com`, and
`gitcdn.origin.cursor.com` **timed out** (DROP). Those hostnames were **added**
via atomic `ipset` swap before the successful prompt. The successful tool-less
call did **not** contact them; they are retained as SDK-documented production
candidates.

### Non-network blocker (ops note)

With compose `user=10001:10001`, Cursor SDK tried `mkdir /.cursor/...` until
`HOME=/tmp`. Production coaching workers should set a writable `HOME` (or
equivalent) under the data volume — track as follow-up; not an egress U1 gap.

## Allowlist hostnames (Cursor)

| Hostname | Role |
|----------|------|
| `api.cursor.com` | **Observed** live |
| `api2.cursor.sh` | **Observed** live (incl. `api2direct` CNAME IPs) |
| `api.origin.cursor.com` | SDK string; CONNECT_OK after add; not in this pcap |
| `origin.cursor.com` | SDK string; CONNECT_OK after add; not in this pcap |
| `gitcdn.origin.cursor.com` | SDK string; CONNECT_OK after add; not in this pcap |

Refresh template updated: `docs/audits/egress/refresh.env.template`.

## State axes

| Axis | State |
|------|-------|
| Accepted | Option A procedure Accepted as the close path |
| Applied | Prod `dst_https` includes observed + retained origin Cursor hosts |
| Verified (this call) | Tool-less `Agent.prompt` destinations ⊂ allowlist |
| “Locked forever” | **Not claimed** |
