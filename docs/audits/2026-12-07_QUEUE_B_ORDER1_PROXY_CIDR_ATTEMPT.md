# Queue B Order 1 — Production proxy CIDR verification attempt

Date: 2026-12-07 (live re-run after SSH key recovery)  
Operator environment: development Mac → `root@62.238.8.101` via
`ssh -o BatchMode=yes -o IdentitiesOnly=yes -i /Users/kenjikahara/programming/keys/hetzner`  
Host observed: `debian-4gb-hel1-1` at `2026-12-07T21:54:58Z` (UTC)  
**Order 1 status: Closed** (ops sign-off recorded 2026-12-08)  
**Overall release: NO-GO** (Queue B Orders 2–5 still Open)  
Commit / deploy / application-image authorization: **not granted**  
Queue A: **frozen**  
No application code changes. No commits.  
Production `.env` allowlist correction applied 2026-12-08 (see §6–§7).

## Milestone steps

| Step | Result |
|-----:|--------|
| 1. Inspect live production ingress topology | **Done** — see Topology |
| 2. Identify actual peer CIDRs reaching the app | **Done** — immediate peer `172.19.0.2` on `172.19.0.0/16` |
| 3. Verify against production `PUBLIC_TRUSTED_PROXIES` | **Done** — initial **mismatch / fail-closed** (allowlist empty) |
| 4. Record evidence in Queue B checklist | **Done** — this file + `QUEUE_B_PREREQUISITES.md` evidence fields |
| 5. Authorized configuration correction | **Done** — `PUBLIC_TRUSTED_PROXIES=172.19.0.2/32` (see §6) |
| 6. Running configuration reverified | **Done** — env + peer still `172.19.0.2` (see §7) |
| 7. Explicit ops sign-off | **Done** — Kenji Kahara (operator), 2026-12-08 |

## Access

| Probe | Result |
|-------|--------|
| `ssh -o BatchMode=yes -o IdentitiesOnly=yes -i ~/programming/keys/hetzner root@62.238.8.101 true` | Authenticated (publickey). Key fingerprint `SHA256:TVVFE88FRWKBRM7lJysFr1ecKt0AyQrWSYCQztJCjR0` |
| Prior attempt (same day) | Blocked: default `~/.ssh/id_ed25519` rejected; no Host alias for working key |

## 1) Live ingress topology

Traffic path observed:

```text
Internet :80/:443
  → textroute-nginx-1 (0.0.0.0:80, 0.0.0.0:443) on network textroute_web
  → upstream s3_coaching_app = s3-coaching-web:8770
  → s3-coaching-web (also bound 127.0.0.1:8770 on host for local ops)
```

| Container | Role | Published ports | `textroute_web` address |
|-----------|------|-----------------|-------------------------|
| `textroute-nginx-1` | TLS terminator / reverse proxy | `0.0.0.0:80`, `0.0.0.0:443` | `172.19.0.2/16` |
| `s3-coaching-web` | Public site app (uvicorn) | `127.0.0.1:8770` | `172.19.0.4/16` |
| `textroute-textroute-1` | Other product on same edge net | (internal) | `172.19.0.5/16` |
| `podcast-api` | Other product on same edge net | `127.0.0.1:8000` | `172.19.0.3/16` |

Network:

| Fact | Value |
|------|-------|
| Edge network name | `textroute_web` (Compose external network `edge`) |
| Subnet / gateway | `172.19.0.0/16` / `172.19.0.1` |
| App also on | `s3-coaching_default` (`172.20.0.2/16`) with `s3-coaching-db` |

nginx coaching vhost (`/etc/nginx/local.d/s3-coaching.conf`):

- `upstream s3_coaching_app { server s3-coaching-web:8770; }`
- `server_name s3-coach.com` (and redirects from `www` / `s3-coaching.1000texts.com`)
- `location /` → `proxy_pass http://s3_coaching_app` + `snippets/proxy.conf`
- Proxy headers set: `X-Real-IP`, `X-Forwarded-For`, `X-Forwarded-Proto` (no `real_ip` module rewriting)

Host listeners (`ss -lntp`): `0.0.0.0:80`, `0.0.0.0:443` (docker-proxy → nginx); app/db only on loopback.

## 2) Actual peer CIDRs reaching the application

**Immediate reverse-proxy peer** (what the app’s TCP `request.client` sees on the
ingress path) is the nginx container on `textroute_web`, not the browser IP.

| Evidence | Observation |
|----------|-------------|
| `docker network inspect textroute_web` | `textroute-nginx-1 172.19.0.2/16`, `s3-coaching-web 172.19.0.4/16` |
| nginx container `ip addr` | `inet 172.19.0.2/16` on `eth0` |
| nginx → upstream error line | `upstream: "http://172.19.0.4:8770/..."` (confirms L3 path on `textroute_web`) |
| Live `/proc/net/tcp` capture inside `s3-coaching-web` during nginx `wget` to `s3-coaching-web:8770` | **ESTABLISHED from `172.19.0.2`** (nginx) to app `:8770` |
| Same capture during disposable probe on `textroute_web` | ESTABLISHED from `172.19.0.6` (probe only; removed after) |

**CIDR to allowlist for immediate peer trust:** at minimum the nginx address
`172.19.0.2/32`, or the stable edge bridge `172.19.0.0/16` if ops intentionally
trusts the whole `textroute_web` network (also hosts podcast/textroute peers).

nginx access logs show **client** `remote_addr` values (public crawler/user IPs
such as `207.178.99.19`, `66.249.64.109`, …). Those are **not** the app’s
immediate TCP peers; they are what nginx would place in `X-Real-IP` /
`X-Forwarded-For` after the connection from `172.19.0.2`.

## 3) Configured trust vs observed peers

Commands (values only; no other env dumped into this record):

```bash
docker exec s3-coaching-web sh -c \
  'echo TRUST_PROXY=$PUBLIC_TRUST_PROXY; echo TRUSTED_EMPTY=$([ -z "${PUBLIC_TRUSTED_PROXIES:-}" ] && echo yes || echo no)'
grep -E '^PUBLIC_TRUST' /srv/www/s3-coaching/.env
```

| Setting | Live value |
|---------|------------|
| `PUBLIC_TRUST_PROXY` | `1` (set in running container and in `/srv/www/s3-coaching/.env`) |
| `PUBLIC_TRUSTED_PROXIES` | **unset / empty** (`TRUSTED_PROXIES_LEN=0`; not present in `.env`) |

**Match result: mismatch → fail-closed**

App contract (`tools/public_site/app.py` `_client_ip` / `_trusted_proxy_peer`):
forwarded client headers are honored only when `trust_proxy` is on **and** the
immediate peer is in `trusted_proxy_cidrs`. An empty allowlist makes
`_trusted_proxy_peer` return `False`, so nginx’s `X-Real-IP` /
`cf-connecting-ip` are **not** trusted despite `PUBLIC_TRUST_PROXY=1`. Abuse /
identity IP then falls back to the immediate peer (`172.19.0.2`), i.e. all
proxied clients collapse to the proxy address for those controls.

`.env.example` documents the intended pattern (`PUBLIC_TRUSTED_PROXIES=172.18.0.0/16`
style). Live production has not set a corresponding edge CIDR.

## 4) Evidence pointers

- This attempt log (replaces the earlier SSH-blocked note).
- Checklist evidence fields: `docs/audits/2026-12-07_QUEUE_B_PREREQUISITES.md` Order 1.
- Key used for access: `/Users/kenjikahara/programming/keys/hetzner` (not
  `~/.ssh/id_ed25519`).

## 5) Allowlist choice (`/32` vs `/16`)

Operator preference: **`172.19.0.2/32`**, not `172.19.0.0/16`.

Rationale recorded here: the `/16` would trust unrelated containers on
`textroute_web` (`podcast-api` `172.19.0.3`, `textroute-textroute-1`
`172.19.0.5`, plus future joins). The `/32` limits trust to the observed
reverse-proxy peer.

### Nginx address stability check (pre-correction)

| Check | Result |
|-------|--------|
| Current nginx IP | `172.19.0.2` |
| Container created | `2026-08-29T05:49:37Z` (same long-lived container still at `.2`) |
| Docker IPAM | default bridge allocator on `172.19.0.0/16`; **no** fixed `ipv4_address` in `textroute` `docker-compose.prod.yml` |
| Compose pinning | **Absent** — recreate of `textroute-nginx-1` can assign a different address |

**Stability verdict:** Address is **stable for the current long-lived nginx
container**, but **not pinned**. `/32` is accepted with the ops caveat that any
nginx recreate must re-check the peer IP and update `PUBLIC_TRUSTED_PROXIES` if
it moves.

## 6) Authorized configuration correction

When: `2026-12-08T01:57:12Z` UTC on `debian-4gb-hel1-1`  
Scope: production `/srv/www/s3-coaching/.env` + app container recreate only
(no image rebuild, no application code change).

| Action | Detail |
|--------|--------|
| Backup | `/srv/www/s3-coaching/.env.bak-order1-20261208T015712Z` |
| Change | Inserted `PUBLIC_TRUSTED_PROXIES=172.19.0.2/32` immediately after `PUBLIC_TRUST_PROXY=1` |
| Activate | `docker compose up -d --no-build --no-deps --force-recreate app` in `/srv/www/s3-coaching` |

## 7) Running configuration reverified

| Check | Result |
|-------|--------|
| Running `PUBLIC_TRUST_PROXY` | `1` |
| Running `PUBLIC_TRUSTED_PROXIES` | `172.19.0.2/32` |
| `GET http://127.0.0.1:8770/api/config` | HTTP 200 |
| Immediate TCP peer during nginx→app probe | **ESTABLISHED from `172.19.0.2`** |
| nginx `textroute_web` IP after app recreate | still `172.19.0.2` |
| app `textroute_web` IP | still `172.19.0.4` |
| Match vs allowlist | **match** — peer `172.19.0.2` ∈ `172.19.0.2/32` |

## 8) Ops sign-off

| Field | Value |
|-------|-------|
| Signer | Kenji Kahara (operator) |
| Date | 2026-12-08 |
| Scope acknowledged | Live peer `172.19.0.2`; allowlist `172.19.0.2/32`; nginx IP not compose-pinned (recreate → re-check) |
| Order 1 row | **Closed** in `QUEUE_B_PREREQUISITES.md` |

## Governance

Operational verification and this allowlist correction do **not** authorize
commit, application deployment, or production enablement of the accepted ship
set. Closing Order 1 does **not** flip Orders 2–5.
