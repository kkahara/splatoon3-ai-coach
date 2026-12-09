# Egress ACL rollback (design)

**NON-APPLIED — DESIGN ONLY**

See policy §9 and [LKG.md](LKG.md).

## Prior observed state

`DOCKER-USER` contained a single passthrough `RETURN` (Order 1 inspect).

## Full rollback (restore passthrough)

1. Ensure a pre-change `iptables-save` / `nft list` backup exists.
2. Flush app-specific rules from `DOCKER-USER` so the chain again ends with
   bare `RETURN` only (or restore from that pre-change backup).
3. Remove `s3coach_*` ipsets only after no rules reference them.
4. Confirm from the app container that a previously denied probe succeeds and
   that required services still work.

## LKG restore (deny policy, not passthrough)

Use [LKG.md](LKG.md) — disk artifacts only; **do not** run refresh/DNS/feeds.

## Emergency app bypass (keep chain, stop denying app)

Prefer full rollback or LKG when unsure. Surgical bypass (availability):

- Insert before WAN DROP rules: `-m set --match-set s3coach_app_src4 src -j RETURN`
  **or** temporarily remove app-matched DROP / unknown DROP (returns toward
  passthrough for WAN).

Do not broaden by emptying sets into RETURN-for-unknown. Record time, operator,
and trigger; restore LKG or full rollback after.
