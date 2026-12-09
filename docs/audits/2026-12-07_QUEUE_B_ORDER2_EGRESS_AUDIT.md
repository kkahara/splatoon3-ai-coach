# Queue B Order 2 — Phase 1 egress dependency audit

Date: 2026-12-08  
**Phase: 1 (read-only audit only)**  
**Order 2 egress residual: Open / Phase 1 complete; Phase 2 design + hardening done (NON-APPLIED)**  
**Overall release: NO-GO**

No egress controls were designed or applied. No production SSH, packet
capture, firewall, Docker, `.env`, DB, commit, or deploy actions were taken
in this phase.

Passwords, API keys, tokens, and request bodies are **not** recorded here.

---

## 1) Scope and authorization boundary

| Allowed | Done |
|---------|------|
| Read application source and package defaults | Yes |
| Inspect Compose / network definitions | Yes |
| Inspect env **names** and non-secret values (local `.env` / `.env.example`) | Yes |
| Cite prior Order 1 non-secret production env observations | Yes (no new prod access) |
| Disposable local observation | **Not performed** (source/config sufficient for Phase 1 inventory) |

| Prohibited | Status |
|------------|--------|
| Production SSH / prod capture / prod firewall / recreate / `.env` | **Not done** |
| Commits, image deploy, DB role changes, app behavior changes | **Not done** |

**In-scope traffic:** outbound (and in-compose) connections initiated from the
`s3-coaching-web` application container (HTTP API + in-process worker).

**Out of scope for a future app egress ACL:** host OS/APT, `docker pull`,
certbot, unrelated containers (`textroute-*`, `podcast-api`), and **browser**
clients using R2 presigned URLs (those leave the user’s device, not the app).

---

## 2) Methodology and inspected sources

| Source | Role |
|--------|------|
| [tools/public_site/storage.py](../../tools/public_site/storage.py) | R2 S3 API client (`urlopen`) + presign helpers |
| [tools/public_site/turnstile.py](../../tools/public_site/turnstile.py) | Turnstile siteverify |
| [tools/public_site/mail.py](../../tools/public_site/mail.py) | SMTP STARTTLS |
| [tools/public_site/stripe_checkout.py](../../tools/public_site/stripe_checkout.py) | Stripe SDK Checkout |
| [tools/public_site/notices.py](../../tools/public_site/notices.py), [contact.py](../../tools/public_site/contact.py), [admin_alerts.py](../../tools/public_site/admin_alerts.py) | SMTP call sites |
| [tools/public_site/settings.py](../../tools/public_site/settings.py), [.env.example](../../.env.example) | Config knobs |
| [src/splatoon3_ai_coach/coach/llm_client.py](../../src/splatoon3_ai_coach/coach/llm_client.py), [llm_runs.py](../../src/splatoon3_ai_coach/coach/llm_runs.py) | LLM providers |
| [tools/public_site/localize.py](../../tools/public_site/localize.py) | Translation LLM (same provider resolution) |
| [tools/public_site/media_probe.py](../../tools/public_site/media_probe.py), [worker.py](../../tools/public_site/worker.py) | Local subprocesses (no WAN) |
| [docker-compose.yml](../../docker-compose.yml) | Networks, DB hostname, edge attach |
| Installed `stripe` package | Default `api_base` |
| Installed `cursor_sdk` package strings | Likely API hostnames |
| Local `.env` (non-secret keys only) | Dev workstation config |
| Order 1 live inspect notes (2026-12-07/08) | Previously observed **production** non-secret env (`PUBLIC_LLM_PROVIDER`, `PUBLIC_SMTP_HOST`, `PUBLIC_STORAGE`) — **not re-read this phase** |

---

## 3) Verified dependency inventory

### 3.1 Application-container dependencies

#### DNS (Docker embedded resolver)

| Field | Value |
|-------|-------|
| Purpose | Resolve all external hostnames used by the app |
| Evidence | Standard Docker userland DNS; Compose services use names `db`, etc. |
| Destination | Inside container netns: typically `127.0.0.11:53` (UDP/TCP) |
| Port / protocol | 53 / UDP+TCP |
| Required? | **Always** whenever any hostname is used |
| How determined | Engine injects `resolv.conf`; not app-configured |
| Published CIDR feeds | N/A (loopback-to-engine) |
| DNS refresh | N/A for the resolver itself; **all hostname allowlists need refresh** of resolved A/AAAA |
| Traffic class | **Application-container** (to Docker DNS), then engine may recurse to host/upstream DNS (**host/engine**, separate) |
| Confidence | High for Docker semantics; exact upstream recursion path not observed this phase |

#### Stripe API (outbound)

| Field | Value |
|-------|-------|
| Purpose | Create/retrieve/expire Checkout sessions |
| Evidence | `StripeCheckout` sets `stripe.api_key` and calls `stripe.checkout.Session.*`; installed SDK `stripe.api_base` = `https://api.stripe.com` |
| Destination | `api.stripe.com` (HTTPS) |
| Port / protocol | 443 / TCP (TLS) |
| Required? | **Conditional** — only when `PUBLIC_STRIPE_SECRET_KEY` is set (Checkout enabled) |
| How determined | Stripe Python SDK default API base (not overridden in-repo) |
| Published CIDR feeds | Stripe publishes IP ranges ([https://stripe.com/docs/ips](https://stripe.com/docs/ips)) — **API vs webhook vs other products are not interchangeable**; use the docs’ API guidance, not “all Cloudflare” |
| DNS refresh | **Yes** — hostname → A/AAAA can change; do not freeze a one-shot resolve |
| Traffic class | **Application-container** |
| Confidence | High |
| Note | Stripe **webhooks are inbound** to the app via nginx; they are **not** app egress |

#### Cloudflare R2 (S3-compatible API)

| Field | Value |
|-------|-------|
| Purpose | Server-side object ops (list/get/put/delete/meta) from the app; also **presign** URLs for browsers |
| Evidence | `R2Storage` default endpoint `https://{account_id}.r2.cloudflarestorage.com`; `_request` uses `urllib.request.urlopen` to `scheme://host/...` |
| Destination | `{PUBLIC_R2_ACCOUNT_ID}.r2.cloudflarestorage.com` (unless custom `endpoint` passed — production path uses default) |
| Port / protocol | 443 / TCP (TLS) |
| Required? | **Conditional on storage/reports** — production uses R2 (`PUBLIC_STORAGE=r2` observed previously); local may use disk |
| How determined | Account id from `PUBLIC_R2_ACCOUNT_ID`; host derived in `R2Storage.__init__` |
| Published CIDR feeds | Cloudflare publishes IP ranges; **R2 hostname is not proven identical to “all CF anycast” for policy purposes** — prefer resolve+refresh of the account endpoint and/or CF’s documented guidance for R2 |
| DNS refresh | **Yes** |
| Traffic class | **Application-container** for server-side API; **browser→R2** for client PUTs using presigned URLs (out of app ACL) |
| Confidence | High for hostname pattern; Medium for which CF CIDR feed (if any) safely covers R2 API only |

#### Cloudflare Turnstile siteverify

| Field | Value |
|-------|-------|
| Purpose | Verify widget tokens before accepting submissions/contact/etc. |
| Evidence | Hard-coded `_SITEVERIFY = "https://challenges.cloudflare.com/turnstile/v0/siteverify"` |
| Destination | `challenges.cloudflare.com` |
| Port / protocol | 443 / TCP (TLS) |
| Required? | **Conditional** — when `PUBLIC_TURNSTILE_SECRET` is set (production); dev may accept token `dev` without network |
| How determined | Constant in source |
| Published CIDR feeds | Same caution as other Cloudflare hostnames — not assumed interchangeable with R2 |
| DNS refresh | **Yes** |
| Traffic class | **Application-container** |
| Confidence | High |

#### SMTP (Brevo in configured examples / prior prod)

| Field | Value |
|-------|-------|
| Purpose | Notices, contact form, admin alerts |
| Evidence | `send_smtp` → `smtplib.SMTP(settings.smtp_host, settings.smtp_port)` + STARTTLS; `.env.example` documents `smtp-relay.brevo.com:587`; local non-secret `.env` has the same host/port; prior Order 1 production env also used that host |
| Destination | Configured `PUBLIC_SMTP_HOST` (documented/observed: `smtp-relay.brevo.com`) |
| Port / protocol | `PUBLIC_SMTP_PORT` (587) / TCP then STARTTLS |
| Required? | **Conditional** — if `PUBLIC_SMTP_HOST` unset, mail goes to local outbox (no SMTP egress) |
| How determined | Env |
| Published CIDR feeds | Brevo/Sendinblue may document SMTP IPs; **not verified in-repo** — treat as hostname + DNS refresh unless Phase 2 finds a feed |
| DNS refresh | **Yes** |
| Traffic class | **Application-container** |
| Confidence | High for mechanism; High for intended Brevo hostname from config docs/local/prior prod notes |

#### LLM providers (configured vs possible)

| Field | Value |
|-------|-------|
| Purpose | Coaching verbalization + presentation translation (`build_translator` uses same provider resolution) |
| Evidence | `PUBLIC_LLM_PROVIDER` → `normalize_coach_provider` → `build_llm_runs` |
| **Production (prior Order 1 observation)** | `PUBLIC_LLM_PROVIDER=cursor` (not re-verified this phase) |
| **Local workstation `.env`** | `PUBLIC_LLM_PROVIDER` **not set** in the allowlisted non-secret read (dev-oriented file) |
| Destinations by provider | See sub-rows |
| Required? | **Conditional** on coaching/translation paths that call the provider; provider choice is env/YAML |
| Traffic class | **Application-container** |
| Confidence | High for code paths; Medium that production still equals prior `cursor` until re-confirmed at cutover |

**Provider: `cursor` (expected production)**

| Field | Value |
|-------|-------|
| Evidence | `CursorProvider` → `cursor_sdk.Agent.prompt`; SDK package strings include `api.cursor.com`, `api2.cursor.sh`, `origin.cursor.com`, etc. |
| Destination | **Not pinned in app code** — SDK-selected hosts; treat `api.cursor.com` / `api2.cursor.sh` as primary candidates pending Phase 2/3 observation |
| Port / protocol | 443 / TCP (assumed HTTPS) |
| Published CIDR feeds | Unknown / none found in-repo |
| DNS refresh | **Yes**; dynamic CDN-like behavior likely |
| Confidence | Medium (hosts from SDK strings, not a live call trace) |

**Provider: `nvidia` (supported, not asserted active in prod)**

| Field | Value |
|-------|-------|
| Evidence | `OpenAICompatibleProvider` default `https://integrate.api.nvidia.com/v1`; overridable via coach YAML `openai_compatible_base_url` |
| Destination | `integrate.api.nvidia.com` (default) |
| Port / protocol | 443 / TCP |
| Required? | Only if provider=`nvidia` |
| DNS refresh | **Yes** |
| Confidence | High for default URL |

**Provider: `ollama` (supported, typically local)**

| Field | Value |
|-------|-------|
| Evidence | Default `http://127.0.0.1:11434/api/chat` |
| Destination | Loopback inside container (or configured `ollama_base_url`) |
| Port / protocol | 11434 / TCP (default) |
| Required? | Only if provider=`ollama` |
| Note | Loopback does not need WAN allowlisting; a remote Ollama URL would |
| Confidence | High |

#### PostgreSQL (internal)

| Field | Value |
|-------|-------|
| Purpose | All durable public-site state |
| Evidence | Compose sets `PUBLIC_DATABASE_URL=...@db:5432/coach`; stores use `psycopg.connect` |
| Destination | Compose DNS name `db` on `s3-coaching_default` (IP from that bridge) |
| Port / protocol | 5432 / TCP |
| Required? | **Always** for production app features that need the DB |
| How determined | Compose service name + env |
| Published CIDR feeds | N/A |
| DNS refresh | Docker internal DNS for `db` |
| Traffic class | **Application-container → same Compose network** (must remain allowed; **not** an Internet allowlist entry) |
| Confidence | High |

---

### 3.2 Dependencies discovered beyond the seed list

| Dependency | Notes |
|------------|-------|
| Cloudflare Turnstile | Seed list implied CF; confirmed as **separate hostname** from R2 |
| Stripe **inbound** webhooks | Not egress; documented to avoid mis-scoping |
| Browser→R2 via presigned URLs | Not app-container egress |
| Cursor SDK multi-host surface | Beyond a single “LLM URL”; SDK may use more than one hostname |
| Coach YAML `openai_compatible_base_url` / `ollama_base_url` | Can redirect NVIDIA/Ollama targets without code changes |
| Local subprocesses (`ffprobe`, `s3-coach` CLI via worker) | **No WAN** by themselves; child may inherit LLM egress when coaching runs |

---

## 4) Internal-network dependencies

From [docker-compose.yml](../../docker-compose.yml) and prior production topology notes:

| Attachment | Role |
|------------|------|
| `s3-coaching_default` (Compose `default`) | App ↔ Postgres (`db`). Prior prod observation: app `172.20.0.2/16`, db `172.20.0.3/16` |
| `textroute_web` (Compose external `edge`) | Nginx (`textroute-nginx-1`) → app `:8770`. Prior prod: nginx `172.19.0.2`, app `172.19.0.4` on `172.19.0.0/16` |

**Must remain reachable for the app (not WAN ACL entries):**

- `db:5432` on `s3-coaching_default`
- Ingress from nginx on `textroute_web` (inbound to app; RETURN/established handling on FORWARD)
- Docker DNS `127.0.0.11` inside the app netns

Hairpin: clients hit nginx on host `:443`; nginx proxies to `s3-coaching-web:8770` on `textroute_web`. That path is **ingress proxy→app**, not app Internet egress.

---

## 5) Host / Docker-engine traffic excluded from app ACL scope

| Traffic | Why excluded |
|---------|----------------|
| `docker pull` / image layer fetches | Engine/host |
| APT/OS updates on the VM | Host |
| `textroute-certbot-1` Let’s Encrypt | Other container / host path |
| `podcast-api` / `textroute-textroute-1` egress | Other products on shared VM |
| Host SSH | Operator access |
| Docker DNS recursion from engine to upstream resolvers | Engine/host (policy may still need host DNS to work for the engine) |

---

## 6) Dynamic destination and DNS considerations

1. **Do not treat a single resolved IP as permanent** for Stripe, Cloudflare hostnames, Brevo, NVIDIA, or Cursor.
2. **Provider CIDR feeds are product-specific.** Cloudflare “everyone” ranges ≠ proof that Turnstile and R2 share a minimal allow set; Stripe’s published ranges must be used per Stripe’s docs for API clients.
3. **Presigned R2 URLs** shift bulk upload/download egress to **clients**; locking down app→R2 still matters for server-side API calls (publish/cleanup/list).
4. **Cursor** lacks an in-repo pinned base URL; Phase 2/3 should confirm live destinations (disposable observation), not invent a single IP.
5. **SMTP 587** is STARTTLS to a configured hostname — allow TCP/587 to that name’s refreshed addresses (or provider feed if verified).
6. Future app ACL design (Phase 2) should assume **hostname allowlist + ipset refresh** and/or verified provider feeds, with last-good set on refresh failure.

---

## 7) Unresolved dependencies and evidence gaps

| ID | Gap |
|----|-----|
| U1 | Exact Cursor SDK destination set under production load (candidates only from package strings) |
| U2 | Whether production `PUBLIC_LLM_PROVIDER` is still `cursor` (last seen Order 1; not re-read) |
| U3 | Whether Brevo publishes a stable SMTP IP feed suitable for ACL use |
| U4 | Whether R2 API IPs are safely covered by a documented Cloudflare subset feed |
| U5 | TLS certificate revocation / OCSP traffic from Python/`ssl` (if any) not characterized |
| U6 | Docker engine’s upstream DNS servers on the production host (for engine recursion) |
| U7 | No disposable local packet observation performed this phase |

---

## 8) Recommended questions for Phase 2

1. Enforce app egress only on **`s3-coaching_default` FORWARD** (and how to identify the app veth/bridge stably across recreate)?
2. Allowlist strategy: **provider CIDR feeds vs resolve-and-refresh hostnames vs both** (especially Cursor)?
3. Should **SMTP** and **Stripe API** be mandatory allows even when keys temporarily unset (fail-open vs fail-closed policy)?
4. How to allow **Docker DNS** and **Postgres** without opening WAN?
5. Refresh cadence and **last-good ipset** behavior when resolution/feed fetch fails?
6. Rollback: restore prior `DOCKER-USER` (`RETURN` only) — confirm emergency procedure and ownership (ops host state, not git)?
7. Is a one-time **disposable** observe of Cursor/Stripe/R2 destinations required before freezing the allow set?

---

## Completion (Phase 1)

| Item | Result |
|------|--------|
| Files inspected | Listed in §2 |
| Seed deps verified | DNS, Stripe API, R2, Turnstile, SMTP, LLM providers, Postgres |
| Beyond seed | Turnstile host split; Cursor multi-host; presign vs server R2; inbound webhook clarification |
| Local observation | None |
| Unresolved | U1–U7 |
| Files created | This document |
| Files updated | Queue B egress residual → Phase 1 in progress |
| Production touched | **No** |

**Stop.** Phase 2 (policy design) requires explicit approval.
