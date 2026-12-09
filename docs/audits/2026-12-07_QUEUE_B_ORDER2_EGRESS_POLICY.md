# Queue B Order 2 — Phase 2 application egress ACL policy (design only)

Date: 2026-12-08  
**Phase: 2 (design only — NON-APPLIED)**  
**Addendum: H1–H5 finding resolution (not Phase 3)**  
Prerequisite: [2026-12-07_QUEUE_B_ORDER2_EGRESS_AUDIT.md](2026-12-07_QUEUE_B_ORDER2_EGRESS_AUDIT.md)  
Prior review (KEEP OPEN): [2026-12-08_QUEUE_B_ORDER2_EGRESS_HARDENING_REVIEW.md](2026-12-08_QUEUE_B_ORDER2_EGRESS_HARDENING_REVIEW.md)  
Re-review: [2026-12-08_QUEUE_B_ORDER2_EGRESS_HARDENING_REVIEW_R2.md](2026-12-08_QUEUE_B_ORDER2_EGRESS_HARDENING_REVIEW_R2.md)  
**Order 2 egress residual: Open / Phase 3 disposable PASS + Phase 4 ACCEPT; prod apply not authorized**  
**Overall release: NO-GO**  
Phase 3 auth: [2026-12-08_QUEUE_B_ORDER2_EGRESS_PHASE3_AUTHORIZATION.md](2026-12-08_QUEUE_B_ORDER2_EGRESS_PHASE3_AUTHORIZATION.md)  
Phase 3 results: [2026-12-08_QUEUE_B_ORDER2_EGRESS_REHEARSAL.md](2026-12-08_QUEUE_B_ORDER2_EGRESS_REHEARSAL.md)  
Phase 4 review: [2026-12-08_QUEUE_B_ORDER2_EGRESS_REVIEW.md](2026-12-08_QUEUE_B_ORDER2_EGRESS_REVIEW.md)

No firewall, iptables, nftables, ipset, Docker, Compose, application, or
production configuration was changed for apply purposes. Templates under
[egress/](egress/) remain **NON-APPLIED — DESIGN ONLY**.

Disposable syntax validation uses ephemeral containers with
`iptables-restore --test` / `ip6tables-restore --test` and container-local
`ipset restore` only.

Do not invent destination CIDRs. Unverified destinations stay open for Phase 3
observation.

---

## 1) Objective and boundary

Constrain **Internet egress from `s3-coaching-web`** (API + in-process worker)
to destinations required by Phase 1, while preserving:

- Postgres on `s3-coaching_default` (verified peer only)
- Nginx → app on `textroute_web` (ingress; not app WAN egress)
- Docker embedded DNS behavior for the app netns
- **Explicitly exempted** other containers’ WAN (via `s3coach_exempt_src*`)

| In scope | Out of scope |
|----------|----------------|
| FORWARD path when the app opens WAN sockets | Host APT, `docker pull`, SSH |
| Allowlisting WAN destinations for that app | Unlisted products except via exempt set |
| Refresh of dynamic sets + LKG | Browser → R2 via presigned URLs |
| Documented rollback / LKG restore | Commits, image deploy, Orders 3–5 |

---

## 2) Traffic classification

| Class | Direction | Match idea | Policy |
|-------|-----------|------------|--------|
| C1 App → Postgres | East-west | `dip ∈ dst_internal`, tcp/5432 | **Allow** |
| C2 Nginx → App | Ingress | not app WAN | Unaffected |
| C3 App → Docker DNS | Often not FORWARD | — | Must not break |
| C4 App → WAN HTTPS | `sip ∈ app_src`, `-o WAN_OIF`, dst allow | **Allow** listed only |
| C5 App → WAN SMTP | same | **Allow** listed only |
| C6 Known app, other WAN | `sip ∈ app_src`, `-o WAN_OIF` | **DROP** |
| C7 Exempt containers WAN | `sip ∈ exempt_src`, `-o WAN_OIF` | **RETURN** (unchanged) |
| C8 **Unknown** SIP WAN | `-o WAN_OIF`, not app, not exempt | **DROP** (H1 fail-closed) |
| C9 Established / related | conntrack | **RETURN** |
| C10 Non-WAN forward | no WAN oif match | **RETURN** → Docker |

---

## 3) Application-container traffic boundary

### 3.1 Identity (H1)

Maintain two mutually exclusive source sets:

| Set | Members |
|-----|---------|
| `s3coach_app_src4` (`.6`) | IPs of `s3-coaching-web` on **all** attached networks |
| `s3coach_exempt_src4` (`.6`) | IPs of **other** containers that keep unrestricted WAN |

**Invariant:** `app_src ∩ exempt_src = ∅`. Refuse apply/refresh on overlap.
Never place the app container’s addresses in exempt.

**WAN semantics (fail-closed):**

1. Known app + allowlist → RETURN  
2. Known app otherwise → DROP  
3. Exempt → RETURN  
4. **Any other SIP on `-o __WAN_OIF__` → DROP** (missing identity denies; does
   **not** RETURN into unrestricted policy)

Recreate window: until refresh swaps `app_src` to the new IP, the new SIP hits
step 4 → **denied** (availability blip, not a security fail-open).

### 3.2 What “egress” means here

WAN egress = forwarded packets leaving via **explicit** host uplink
`-o __WAN_OIF__`. Refuse apply if `WAN_OIF` unset/invalid.

### 3.3 IPv6 (H3)

Exactly one mode before apply:

| Mode | Artifacts |
|------|-----------|
| `disable_on_coaching_networks` | All rows Pass in [egress/IPV6_DISABLE_CHECKLIST.md](egress/IPV6_DISABLE_CHECKLIST.md) |
| `mirror_deny_rules` | [egress/DOCKER-USER.ipv6.rules.template](egress/DOCKER-USER.ipv6.rules.template) + [egress/ipsets.ipv6.conf.template](egress/ipsets.ipv6.conf.template) |

Do not invent v6 ranges. Do not apply IPv4-only deny with an open v6 path.

---

## 4) Proposed rule flow (`DOCKER-USER`)

Observed baseline (Order 1): single `RETURN`.

```text
DOCKER-USER
  1. ESTABLISHED,RELATED                              -j RETURN
  2. tcp/5432 + dst_internal                          -j RETURN
  3. (optional) DNS if FORWARD-proven                 -j RETURN
  4. -o WAN_OIF -p tcp 443 -m set app_src -m set https -j RETURN
  5. -o WAN_OIF -p tcp 587 -m set app_src -m set smtp  -j RETURN
  6. -o WAN_OIF -m set app_src                         -j DROP
  7. -o WAN_OIF -m set exempt_src                      -j RETURN
  8. -o WAN_OIF                                        -j DROP   # H1 unknown
  9.                                                   -j RETURN # non-WAN
```

Templates: [egress/DOCKER-USER.ipv4.rules.template](egress/DOCKER-USER.ipv4.rules.template)
(and IPv6 mirror when required).

---

## 5) Explicit allowances (from Phase 1 evidence only)

### 5.1 Always

| Allow | Mechanism |
|-------|-----------|
| → Postgres :5432 | `dst_internal` peer only |
| ESTABLISHED,RELATED | Rule 1 |
| Other containers WAN | Membership in `exempt_src` only (not “not in app_src”) |

Do **not** allow whole docker bridge CIDRs as internal allow.

### 5.2 WAN HTTPS (`s3coach_dst_https`) — dual population

| Channel | Status |
|---------|--------|
| **A. Provider CIDR feeds** | Stripe API ranges only if Phase 3 validates feed; no invented CIDRs in git |
| **B. Hostname resolve** | Required without a verified feed |

Hostnames (no IPs invented): `api.stripe.com`;
`{PUBLIC_R2_ACCOUNT_ID}.r2.cloudflarestorage.com`; `challenges.cloudflare.com`;
`integrate.api.nvidia.com` if nvidia; Cursor **OPEN (U1)**.

### 5.3 WAN SMTP

`PUBLIC_SMTP_HOST` / port 587 via hostname resolve until a feed is validated.

### 5.4 DNS

App → `127.0.0.11:53` typically not host FORWARD; engine upstream is host
traffic. Phase 3 confirms no false WAN DROP on DNS.

### 5.5 Conditional slots

Keep hostname slots; empty members for disabled features are fine. Do not
fail-open the ACL. Refuse apply if Cursor provider active and Cursor hosts empty.

---

## 6) Cursor SDK destination uncertainty (retained open)

| Item | Decision |
|------|----------|
| Invent CIDRs? | **No** |
| In allow set now? | **No** — OPEN (U1) |
| Apply if provider=cursor and hosts empty? | **Refuse** |

---

## 7) Dynamic set management

### 7.1 Sets

| Set | Contents |
|-----|----------|
| `s3coach_app_src4` | App IPs |
| `s3coach_exempt_src4` | Other container IPs (unrestricted WAN) |
| `s3coach_dst_internal4` | Postgres peer only |
| `s3coach_dst_https` / `_smtp` | WAN allow destinations |
| `*_new` staging | Built offline; swapped; never live add/del replace |

### 7.2 Refresh cadence

Timer (default 300s); immediate after app/DB recreate or start; operator manual.

### 7.3 Validation before any swap

Refuse swap/apply if any fail:

- `WAN_OIF` set and valid  
- `app_src_new` member count ≥ `APP_SRC_MIN_MEMBERS` (1)  
- `app_src_new ∩ exempt_src_new = ∅`  
- If other containers exist: `exempt_src_new` non-empty  
- Required hostnames resolve (or documented exception); feeds parse if enabled  
- IPv6 mode gate satisfied (§3.3)  
- Cursor rule if applicable  

### 7.4 Atomic multi-set transitions (H2)

`REFRESH_MEMBERSHIP_MODE=staging_swap_only`:

1. Build **all** `*_new` sets to completion (no partial publish).  
2. Validate the whole batch (§7.3).  
3. On failure: **swap nothing**; live sets unchanged; alert.  
4. On success, swap in this order (each `ipset swap` is atomic):

| Order | Set | Rationale |
|------:|-----|-----------|
| 1 | `dst_https`, `dst_smtp` | Destination policy; atomic replace (no empty-then-fill) |
| 2 | `dst_internal` | Peer allow |
| 3 | `app_src` | App identity |
| 4 | `exempt_src` | Last — unknowns remain DROP until classified |

**Forbidden:** in-place `ipset add`/`del` loops as the membership-replace
mechanism; “union-before-prune” on the **live** set. Overlap during recreate is
expressed only inside the staging set that is swapped as one unit.

**Permissive intermediate elimination:** because unknown WAN is DROP, a SIP
missing from both app and exempt is **never** unrestricted during transitions.
Widening `dst_*` only occurs via one atomic swap of a fully validated staging
set (never an empty live set followed by incremental fills).

5. After successful swaps: write on-disk LKG ([egress/LKG.md](egress/LKG.md)).

### 7.5 Recreate behavior (H1 + H2)

| Phase | Enforcement |
|-------|----------------|
| New app IP not yet in `app_src` | WAN **DROP** (unknown) |
| Inspect empty mid-recreate | **Do not swap** empty; keep prior `app_src`; alert |
| Refresh with new IP in staging | Validate batch; swap `app_src` atomically |

Availability may deny app WAN until refresh completes; that is intentional
fail-closed.

### 7.6 Failure alerting

Log `s3coach-egress-refresh-fail`; never auto allow-all.

---

## 8) `textroute_web`, Nginx, and DB

| Path | Policy |
|------|--------|
| Nginx → app | Ingress / established; nginx SIP must be in **exempt** for any nginx-sourced WAN |
| App → DB | `dst_internal` :5432 |
| App dual-home | Both app IPs in `app_src`; WAN via allowlists + `WAN_OIF` |
| Other edge containers | Must appear in `exempt_src` or their WAN is DROP |

---

## 9) Rollback and recovery

### 9.1 Baseline

Order 1: `DOCKER-USER` → single `RETURN`.

### 9.2 Full rollback

Restore passthrough; destroy `s3coach_*` after unlink. [egress/ROLLBACK.md](egress/ROLLBACK.md).

### 9.3 Emergency app bypass

Temporary app `RETURN` or flush toward passthrough for availability; incident
required; restore LKG or full rollback after.

### 9.4 Last-known-good restore (H4)

On-disk artifact and procedure: [egress/LKG.md](egress/LKG.md).

- Path: `$LKG_DIR/CURRENT/` → `ipsets.v4.txt`, `docker-user.v4.rules`, `meta.json`
  (+ v6 if mirror).  
- Restore uses `ipset restore` + `iptables-restore --noflush` **only**.  
- **Must not** call refresh, DNS, or provider feeds.  
- Distinct from full passthrough rollback and from emergency bypass.

---

## 10) Security limitations

- Allowlisted APIs remain reachable from a compromised app.  
- Poisoned refresh DNS can widen `dst_*` — pin resolvers; validate before swap.  
- Cursor U1 unresolved → do not claim LLM egress locked.  
- Exempt set errors (app IP in exempt) are refuse-to-apply bugs if checks skip.  
- Fail-closed recreate denies app WAN until identity refresh (ops impact).  
- Does not replace authn, webhook verify, or R2 credential scope.

---

## 11) Unresolved questions (carry to Phase 3)

| ID | Question |
|----|----------|
| U1 | Live Cursor connect targets |
| U2 | Confirm `PUBLIC_LLM_PROVIDER` |
| U3–U5 | Brevo / R2 feeds / OCSP |
| U6 | Default-route iface + DNS FORWARD path; confirm `WAN_OIF` |
| P3-1 | Live DB / exempt inventories on disposable |
| P3-2 | LOG rate under load |
| P3-3 | nft vs iptables-nft |
| P3-4 | Execute IPv6 mode proof on disposable |

---

## 12) Prerequisites for Phase 3

1. Five-criterion re-review ACCEPT (design).  
2. **Explicit** Phase 3 authorization.  
3. Execute [2026-12-08_QUEUE_B_ORDER2_EGRESS_REHEARSAL.md](2026-12-08_QUEUE_B_ORDER2_EGRESS_REHEARSAL.md) on disposable only.  
4. No production apply.

Syntax-check ≠ Phase 3.

---

## 13) Finding resolution map (H1–H5)

| Finding | Resolution artifact |
|---------|---------------------|
| H1 Fail-closed | §3.1 / §4 unknown WAN DROP; exempt set; templates |
| H2 Atomicity | §7.4 staging_swap_only + ordered swaps |
| H3 IPv6 | §3.3 + ipv6 templates + disable checklist |
| H4 Recovery | §9.4 + [egress/LKG.md](egress/LKG.md) |
| H5 Operational safety | [2026-12-08_QUEUE_B_ORDER2_EGRESS_REHEARSAL.md](2026-12-08_QUEUE_B_ORDER2_EGRESS_REHEARSAL.md) runbook (not executed) |

---

## 14) Hardening notes

### 14.1 Verified internal peers only

`dst_internal` = Postgres IPs only; no whole-bridge allow.

### 14.2 Explicit WAN `oif`

All WAN allow/deny rules use `-o __WAN_OIF__`.

### 14.3 Why exempt exists

Other containers must not rely on “not in app_src → RETURN” (that was H1
fail-open). Unrestricted WAN requires **positive** exempt membership.

---

## 15) Disposable syntax-check (non-apply)

| Field | Value |
|-------|-------|
| IPv4 (prior) | 2026-12-08T02:37Z — SYNTAX_CHECK_OK (pre-H1 shape) |
| IPv4+IPv6 (H1 shape) | 2026-12-08T08:41Z — **SYNTAX_CHECK_OK_V4_V6** |
| Environment | Ephemeral `debian:bookworm-slim`; `--rm`; not production |
| Inputs | `syntax-check.sample.ipset` / `.rules` + `.ipv6.ipset` / `.ipv6.rules` |
| Commands | `ipset restore`; `iptables-restore --test`; `ip6tables-restore --test` |
| Sets seen | `app_src4/6`, `exempt_src4/6`, `dst_internal4/6`, `dst_https4/6`, `dst_smtp4/6` |
| Host impact | None on Mac filter tables; none on Hetzner |

Syntax-check ≠ forwarding proof ≠ Phase 3.

---

## 16) Artifacts

| Path | Role |
|------|------|
| This file | Policy |
| [egress/README.md](egress/README.md) | Index |
| [egress/DOCKER-USER.ipv4.rules.template](egress/DOCKER-USER.ipv4.rules.template) | H1 IPv4 rules |
| [egress/DOCKER-USER.ipv6.rules.template](egress/DOCKER-USER.ipv6.rules.template) | H3 mirror rules |
| [egress/ipsets.conf.template](egress/ipsets.conf.template) | IPv4 sets |
| [egress/ipsets.ipv6.conf.template](egress/ipsets.ipv6.conf.template) | IPv6 sets |
| [egress/refresh.env.template](egress/refresh.env.template) | Knobs |
| [egress/LKG.md](egress/LKG.md) | H4 LKG |
| [egress/IPV6_DISABLE_CHECKLIST.md](egress/IPV6_DISABLE_CHECKLIST.md) | H3 disable proof |
| [egress/ROLLBACK.md](egress/ROLLBACK.md) | Passthrough rollback |
| [egress/syntax-check.sample.*](egress/) | Syntax fixtures |
| [2026-12-08_QUEUE_B_ORDER2_EGRESS_REHEARSAL.md](2026-12-08_QUEUE_B_ORDER2_EGRESS_REHEARSAL.md) | H5 runbook |

**Stop.** Phase 3 disposable proof complete (**PASS**). Production apply requires
a separate signed authorization. No Hetzner firewall changes in this pass.
