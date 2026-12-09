# Last-known-good (LKG) artifacts — design (H4)

**NON-APPLIED — DESIGN ONLY**

Recovery of deny policy must work **without** the refresh job (no DNS, no
provider feeds, no docker-driven rebuild). See policy §9.4.

## Directory layout

Default `LKG_DIR=/var/lib/s3coach-egress/lkg` (from `refresh.env.template`).

```text
$LKG_DIR/
  CURRENT                     # symlink → generation id
  generations/
    <UTC>-<nonce>/
      meta.json               # wan_oif, ipv6_mode, created_at, content hashes
      ipsets.v4.txt           # `ipset save` subset for s3coach_* inet sets
      ipsets.v6.txt           # optional; mirror mode only
      docker-user.v4.rules    # iptables-save -c filter DOCKER-USER fragment
      docker-user.v6.rules    # optional; mirror mode only
```

`meta.json` fields (no secrets): `created_at`, `wan_oif`, `ipv6_mode`,
`app_src_count`, `exempt_src_count`, `sha256` per file.

## When to write LKG

After a **successful** apply or successful refresh swap batch, before deleting
staging sets:

1. `ipset save` → filter lines for `s3coach_` → `ipsets.v4.txt` (+ v6 if mirror).
2. Save DOCKER-USER chain rules actually installed → `docker-user.v4.rules`.
3. Write `meta.json`; flip `CURRENT` symlink atomically (`ln -sfn`).

Retain `LKG_KEEP_GENERATIONS` (default 5). Refuse to delete the generation
`CURRENT` points at.

## Deterministic restore (no refresh)

Abort restore if any file missing or `sha256` mismatch.

```text
# 1) Load sets from disk (creates/updates s3coach_* names used by rules)
ipset restore < $LKG_DIR/CURRENT/ipsets.v4.txt
# if meta.ipv6_mode == mirror_deny_rules:
#   ipset restore < $LKG_DIR/CURRENT/ipsets.v6.txt

# 2) Install DOCKER-USER from saved fragment (iptables-restore)
#    Use a wrapper table file that only replaces DOCKER-USER, not whole filter.
iptables-restore --noflush < docker-user.v4.rules.wrapper
# ip6tables-restore --noflush < docker-user.v6.rules.wrapper  # mirror only
```

Wrapper shape (design): `*filter` / `:DOCKER-USER - [0:0]` / `-A ...` / `COMMIT`
identical to the hardened template with live `WAN_OIF` already substituted as
saved. **Do not** call hostname resolve or feed fetch during restore.

## Verification after restore

1. `ipset list -n` includes expected `s3coach_*` sets; `app_src` count ≥ 1.
2. `iptables -S DOCKER-USER` shows unknown-WAN `DROP` (not bare RETURN-only
   unless intentional full rollback).
3. Probe plan (disposable/rehearsal): exempt container WAN OK; app allowlisted
   OK; app non-allowlisted denied; SIP absent from both sets denied on WAN.

## Distinct from full rollback

| Action | Goal | Uses LKG? |
|--------|------|-----------|
| LKG restore | Return to last good **deny policy** | Yes |
| Full rollback (`ROLLBACK.md`) | Passthrough `RETURN` only | No (flush to baseline) |
| Emergency app bypass | Service up, policy off for app | No |

## Failure of refresh

On refresh validation failure: **do not swap**, leave live sets/rules unchanged,
alert. Live state already is LKG-equivalent; optionally re-copy live → new
generation without changing enforcement.
