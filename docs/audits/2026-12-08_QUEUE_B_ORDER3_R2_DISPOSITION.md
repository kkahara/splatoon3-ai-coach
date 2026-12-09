# Order 3 — R2 disposition (formal defer)

Date: 2026-12-08  
Mode: Release-prep decision. Does **not** reopen Queue A Accepted CLOSED.  
Does **not** authorize commit/deploy.

Finding: **R2 — Tower same-frame cue eligibility/backdating**  
Accepted remediation: **CLOSED** (`BAND0_INDEPENDENT_REVIEW.md`)  
This document decides **Deployed / Order 3 commit** scope only.

---

## Decision

**Formally defer R2 from Orders 3–5 ship commits A–C.**

Path chosen: **Defer and document release-gate impact**  
(not “extract now”; not “silently ship score fusion”).

Rationale:

1. Working-tree R2 refactor (`same_frame_control_results`, took/lost callers,
   fuser `step` → 3-tuple quality) is co-mingled with **non-Accepted** tower
   score fusion (`TowerScoreFuser`, score snapshot fields, FR/ES packs).
2. Including current tower diffs would ship an experimental dependency (C5
   adjacency / score fusion) without Accepted remediation or an exception.
3. `HEAD` (`f0a8e725…`) already clears ownership on `len(cues) != 1` in
   `tower_control_state.py`. The WT delta is not required to keep that
   baseline behavior in the public-site ship image.
4. Disentangle remains a valid **future** path (independently testable R2-only
   patch against `HEAD` without `tower_score_fusion`). It is **not** part of
   the authorized A/B/C commit boundary for this release prep.

---

## Release-gate impact

| Axis | State after this disposition |
|------|------------------------------|
| Accepted (Queue A) | **Unchanged — CLOSED** (do not reopen) |
| Committed in Order 3 A–C | **No** (R2 WT excluded) |
| Deployed by Orders 4–5 ship image | **No** for WT R2 delta |
| Production-Authorized for WT R2 | **No** |
| 23-finding GO gate | R2 remains **evidence-approved Accepted**; undeployed Accepted is allowed by freeze rule — **not** an exception-packet finding |
| Ship-set wording | Orders 3–5 ship set for **code commit** = S1–S10, R1, C1, C4 (+ S8 UI/S9). **R2 Deployed deferred.** S11 scope-only. |

Explicit non-actions:

- Do **not** commit `tower_score_fusion.py` / score fields / FR–ES packs.  
- Do **not** claim R2 Deployed when only public-site commits ship.  
- Do **not** reopen R2 on Queue A because Deployed=No.

---

## Paths not taken (recorded)

| Path | Status |
|------|--------|
| Extract R2 into independently testable change | **Deferred engineering** — allowed later; not blocking public-site Order 3 |
| Ship entangled WT tower tree | **Rejected** |

---

## Sign-off (prep recommendation)

| Role | Name | Date | Decision |
|------|------|------|----------|
| Release prep | (agent) | 2026-12-08 | **Recommend DEFER R2 Deployed** for A–C |
| Release / Vision owner | __________________ | ______ | Approve defer / instead authorize disentangle |

Unsigned owner line ⇒ treat as prep recommendation only; still exclude R2/tower
from any unauthorized commit.
