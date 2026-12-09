# Independent review — egress ACL Phase 2 design-hardening

Date: 2026-12-08  
Reviewer: independent read-only pass against Phase 2 policy + NON-APPLIED
templates (no production SSH; no iptables/ipset apply on any host).  
Scope: design-hardening addendum acceptance against the five criteria below.  
Out of scope: Phase 3 behavioral proof; production apply; Orders 3–5.

**Decision: KEEP OPEN** (historical — superseded for the five criteria by
[2026-12-08_QUEUE_B_ORDER2_EGRESS_HARDENING_REVIEW_R2.md](2026-12-08_QUEUE_B_ORDER2_EGRESS_HARDENING_REVIEW_R2.md)
**ACCEPT** after H1–H5 resolutions)

The hardening addendum improves the prior draft (verified internal peers,
explicit WAN `oif`, IPv6 mode gate, empty-swap refusal, disposable syntax-check).
It does **not** yet meet all five acceptance criteria as an ops-ready design
gate. Gaps are design/ops completeness, not syntax. Phase 3 rehearsal must
close them before any ACCEPT that authorizes disposable behavioral proof
completion — and a later production auth remains separate.

Overall release remains **NO-GO**. No rules applied.

---

## Acceptance criteria

| # | Criterion | Verdict |
|---|-----------|---------|
| 1 | Fail-closed: missing vars, empty source sets, malformed inputs, failed updates cannot create unintended access | **Not met** |
| 2 | Atomicity: no intermediate firewall state exposes traffic during source-set replacement | **Partial** |
| 3 | IPv6 parity: no alternate IPv6 route bypasses intended restrictions | **Partial** (decision only) |
| 4 | Recovery: last-known-good restorable without the failed update mechanism | **Partial** |
| 5 | Operational safety: rehearsal has explicit rollback, verification, and abort criteria | **Not met** |

---

## Evidence reviewed

| Artifact | Role |
|----------|------|
| `docs/audits/2026-12-07_QUEUE_B_ORDER2_EGRESS_POLICY.md` | Policy + §§3.3, 7.5, 13–15 hardening |
| `docs/audits/egress/DOCKER-USER.ipv4.rules.template` | Rule order |
| `docs/audits/egress/ipsets.conf.template` | Set definitions |
| `docs/audits/egress/refresh.env.template` | Knobs (`APP_SRC_*`, `WAN_OIF`, `IPV6_MODE`) |
| `docs/audits/egress/ROLLBACK.md` | Rollback sketch |
| `docs/audits/egress/syntax-check.sample.*` | Syntax fixtures only |
| Policy §15 | Disposable `iptables-restore --test` → `SYNTAX_CHECK_OK` |

**Not present:** refresh implementation, `ip6tables` mirror template, on-disk
LKG path/format, `QUEUE_B_ORDER2_EGRESS_REHEARSAL.md`.

---

## Criterion 1 — Fail-closed behavior — **Not met**

### What the design gets right

- Empty **destination** sets (`dst_https` / `dst_smtp`) tighten deny (fail-closed
  for WAN opens).
- Failed refresh → `REFRESH_FAIL_MODE=keep_last_good`; no automatic allow-all.
- `REQUIRE_CURSOR_HOSTS_IF_PROVIDER_CURSOR=1` refuses apply when Cursor is
  active and hosts are empty.
- Unsubstituted `__WAN_OIF__` should fail `iptables-restore` if left literal
  (syntax reject), rather than silently omitting the match.

### Blocking gap — app identity miss is fail-open

Rule 2:

```text
-m set ! --match-set s3coach_app_src4 src -j RETURN
```

Any source **not** in `s3coach_app_src4` skips the WAN DROP. That is required
so other containers stay untouched, but it means:

| Condition | Effect on app WAN |
|-----------|-------------------|
| Live app IP **absent** from `s3coach_app_src4` | App traffic is treated as non-app → **RETURN** → **unrestricted** |
| Empty `s3coach_app_src4` (if DROP somehow still “active” in intent) | Same: nothing matches as app → fail-open for the real app SIP |
| Recreate: new IP up before refresh adds it | Fail-open window for that SIP |

§7.5 rejects **empty swaps** and prefers last-known-good members, but
**stale members do not classify the new IP**. Union-before-prune only helps
while the old IP still sources traffic; after recreate the old IP is gone and
the new IP is unrestricted until added.

So: “never swap to empty” prevents one failure mode; it does **not** make
missing/malformed/late source membership fail-closed for the app.

### Other fail-closed holes (design-level)

| Gap | Risk |
|-----|------|
| No refresh script yet | Knobs (`APP_SRC_REJECT_EMPTY_SWAP`, validate-before-swap) are not enforceable artifacts |
| `WAN_OIF=` left blank with a hand-edited rules file that drops `-o` | Deny/allow might not bind to uplink as intended |
| Malformed feed/DNS partial merge | Policy says validate-then-swap; no machine-checked schema for “malformed” |
| First apply with empty `dst_internal4` while expecting DB | App→DB denied (fail-closed for DB) — safe for exposure, but not distinguished from “unintended access” on the WAN axis |

### Required before AC1 can pass

1. Define and implement a **bounded** recreate procedure that adds the new app
   IP **before** (or atomically with) the container’s first WAN-capable state,
   **or** accept a documented max fail-open window with measurement in Phase 3
   and an abort if exceeded — reviewers must not call the current model
   fail-closed.
2. Refuse apply when `WAN_OIF` unset/invalid.
3. Codify malformed-input rejection in the refresh tool (not only prose).
4. Prove empty/missing source-set cases do not yield unintended WAN access
   under the chosen model (Phase 3 probes).

---

## Criterion 2 — Atomicity — **Partial**

### Met in design intent

- Per-set `ipset swap old new` is atomic for that set’s membership.
- Validate staging sets before swap; on failure do not swap.

### Not fully met

| Gap | Exposure |
|-----|----------|
| Multi-set refresh (`app_src`, `internal`, `https`, `smtp`) is **sequential** | Intermediate combinations (new https + old smtp, new app_src + stale internal, …) are possible |
| Union-before-prune is **incremental** add/del, not one swap of the whole desired membership | Mid-update membership is a live intermediate state by construction |
| Initial rule install path unspecified (restore vs piecemeal `-A`) | Piecemeal insert can briefly expose DROP without allows, or allows without DROP |

`ipset swap` alone does not satisfy “no intermediate firewall state exposes
traffic during source-set replacement” for the full control plane.

### Required before AC2 can pass

1. Specify a single refresh transaction model (e.g. build all `*_new`, validate
   all, swap in a fixed order with documented safe intermediates — or one
   restore unit).
2. Prefer **swap of a fully populated staging `app_src` set** over live
   add/del where possible; if union grace remains, document why intermediate
   membership cannot grant **unintended** access (stale IP reuse risk).
3. Phase 3: probe during refresh/recreate and show no unintended allow.

---

## Criterion 3 — IPv6 parity — **Partial** (decision only)

### Met

- Explicit binary choice: `disable_on_coaching_networks` **or**
  `mirror_deny_rules`.
- Policy forbids IPv4-only deny while IPv6 remains an open path.
- Default knob in `refresh.env.template` is disable-on-coaching-networks.

### Not met for “no bypass”

| Gap | Notes |
|-----|-------|
| No `DOCKER-USER` IPv6 / ip6tables template | Mirror mode is named, not designed at rule level |
| Disable mode unverified | No checklist proving coaching nets/containers have no v6 |
| Host-wide v6 vs bridge v6 | Bypass can be container v6, docker userland-proxy, or host forward — not enumerated |

### Required before AC3 can pass

1. If disable: Phase 3 evidence that app has no usable IPv6 WAN path.
2. If mirror: ship NON-APPLIED v6 templates with the same identity/allow/deny
   shape and syntax-check them.
3. Record chosen mode in rehearsal + any future prod auth.

---

## Criterion 4 — Recovery — **Partial**

### Met in design intent

- Full rollback to bare `DOCKER-USER` `RETURN` does **not** depend on the
  refresh job (`ROLLBACK.md` + policy §9).
- Failed refresh must not swap; keep last-known-good **in the live sets**.

### Gaps

| Gap | Notes |
|-----|-------|
| On-disk last-known-good | Policy mentions disk copy; **no path, format, or restore command** independent of refresh |
| Emergency bypass (§9.3) | Inserts app `RETURN` or flushes DROP — recovery to “service up,” not to “last good deny policy” |
| Restoring LKG sets after a bad swap that somehow landed | Relies on unspecified disk artifact or re-running refresh (forbidden dependency for this criterion) |

### Required before AC4 can pass

1. Concrete LKG artifact: e.g. `ipset save` + `iptables-save` snippets with
   paths, permissions, and a restore procedure that uses `ipset restore` /
   `iptables-restore` **without** calling the refresh/DNS/feed path.
2. Rehearsal drill: break refresh deliberately → restore LKG → verify deny +
   allows.
3. Distinguish **service bypass** (emergency) from **policy LKG restore**.

---

## Criterion 5 — Operational safety — **Not met**

No `QUEUE_B_ORDER2_EGRESS_REHEARSAL.md`. `ROLLBACK.md` is a design sketch
without rehearsal abort/verification gates.

Missing explicit items:

| Required | Status |
|----------|--------|
| Pre-rehearsal abort criteria (env wrong, IPv6 mode unmet, `WAN_OIF` unknown, Cursor U1 unresolved if in scope) | Absent |
| Step-by-step disposable apply with verification probes (allow, deny, DB, DNS) | Absent |
| Recreate race drill + measured window | Absent |
| Rollback drill + pass/fail | Absent |
| Abort mid-rehearsal (restore baseline, stop) | Absent |
| Explicit “do not proceed to prod auth” unless all checks green | Absent |

Syntax-check (§15) is **not** a rehearsal.

### Required before AC5 can pass

Author and execute Phase 3 rehearsal doc with rollback, verification, and
abort criteria; attach probe transcripts from disposable only.

---

## Findings by severity

### High

| ID | Finding | Blocks |
|----|---------|--------|
| H1 | App SIP ∉ `s3coach_app_src4` → WAN unrestricted (fail-open). Empty-swap refusal does not close recreate/late-refresh windows. | AC1 |

### Medium

| ID | Finding | Blocks |
|----|---------|--------|
| M1 | Multi-set / incremental source updates allow intermediate live states; atomicity not specified end-to-end. | AC2 |
| M2 | IPv6 mirror path has no templates; disable path unproven. | AC3 |
| M3 | LKG on disk is placeholder; restore may fall back to refresh or emergency bypass. | AC4 |
| M4 | No rehearsal runbook with abort/verify/rollback criteria. | AC5 |

### Low

| ID | Finding | Disposition |
|----|---------|-------------|
| L1 | Cursor U1 still OPEN — correct to refuse Cursor apply; does not fix AC1–5 by itself. | Carry to Phase 3 |
| L2 | Syntax-check used Docker Desktop ephemeral container with network for apt only; good non-apply evidence, zero forwarding proof. | Info for Phase 3 |

### Info

| ID | Finding |
|----|---------|
| I1 | Narrowing internal allow to Postgres peer is a real hardening win vs whole-bridge CIDRs. |
| I2 | Explicit `-o __WAN_OIF__` is the right shape once inventory fills it. |
| I3 | This KEEP OPEN does not reopen Accepted S10 app remediation and does not authorize production firewall changes. |

---

## Verdict summary

| Gate | Result |
|------|--------|
| Phase 2 design-hardening prose/templates | Useful; retain |
| Five acceptance criteria (this review) | **KEEP OPEN** |
| Phase 3 disposable behavioral rehearsal | **Not authorized by this document** — needs explicit approval after AC gaps addressed in design/runbook enough to test |
| Production egress apply | **Not authorized** |
| Commit / deploy / release | **Not authorized** (Orders 3–5 unchanged) |

**Explicit verdict: KEEP OPEN.** Do not treat the Phase 2 hardening addendum as
acceptance-complete against fail-closed, atomicity, IPv6 parity, recovery, or
operational safety until the High/Medium gaps above are closed and evidenced.

---

## Suggested closeout order (after approval)

1. Revise policy/templates for H1 (recreate identity) and M1 (refresh
   transaction).
2. Add v6 mirror template **or** disable proof checklist (M2).
3. Specify LKG disk format + restore without refresh (M3).
4. Write rehearsal with abort/verify/rollback (M4) → execute Phase 3 on
   disposable only → re-review these five criteria.
