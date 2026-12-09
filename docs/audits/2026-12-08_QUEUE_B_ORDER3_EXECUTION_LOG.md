# Queue B Order 3 — execution log

Date: 2026-12-08  
Auth: **Approved** — [ORDER3_AUTHORIZATION.md](2026-12-08_QUEUE_B_ORDER3_AUTHORIZATION.md)  
Base: `f0a8e72510ba5a6c49785e704c05eb58b94fff5f`  
R2 Deployed: **deferred** (not in A–C).  
Orders 4–5: **not** authorized. No image activate / prod changes under this auth.

---

## Commits

| Commit | Short | Full hash | Subject |
|--------|-------|-----------|---------|
| A | `206488a` | `206488ac7d86920b3856cb0250f76470e97e9a45` | public-site: ship Accepted security remediations and dual-URL DB roles |
| B | `1bbfe95` | `1bbfe958c227d65b1b4bfed82a8fa92a59b33d9b` | chore: add C1 contributor CI lane and C4 license docs |
| C | `995ad01` | `995ad01e107f4b364a01f803883a9c9b8b4d3fa9` | docs: record Queue B Order 2–3 audit evidence and ship authorization |

---

## Verification (post-commit)

- Boundary exclude list remains uncommitted (tower / `config/models.py` / FR–ES).  
- `origin/main` published through hygiene tip `dfc7b3e…` (and follow-on docs).  
- No production image activation of the Accepted ship set under Order 3.

## Three-state (Accepted ship set code)

| Work | Accepted | Committed | Deployed |
|------|----------|-----------|----------|
| S1–S10, R1, S8 UI, S9, dual-URL helpers | Yes | **Yes** (A) | **No** (await Order 4–5) |
| C1, C4 | Yes | **Yes** (B) | **No** |
| R2 WT | Yes CLOSED | **No** (deferred) | **No** |
| Audit docs | — | **Yes** (C) | n/a |

**Order 3 complete.** Order 4 **build-only** signed — see
[ORDER4_AUTHORIZATION.md](2026-12-08_QUEUE_B_ORDER4_AUTHORIZATION.md).
Activation and Order 5 remain separate. Built ≠ Activated.
Do not treat `dual-url-latest` as the final release image.
