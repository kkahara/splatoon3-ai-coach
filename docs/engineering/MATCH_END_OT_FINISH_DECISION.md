# MATCH_END OT / FINISH decision spike (docs-only)

**Date:** 2026-12-05  
**Nature:** Design decision only. **No FINISH detector. No `hud_loss` enablement. No production behavior change.**  
**Inputs:** `vision/match_end.py`, `AGENTS.md` Match end section, `coach/EVIDENCE_CONTRACT.md`,  
[`RAINMAKER_VS_MATCH_END_FOLLOWUP.md`](RAINMAKER_VS_MATCH_END_FOLLOWUP.md) §2, `tests/test_match_end.py`.

---

## Distinctions (closed vocabulary)

| Concept | What it is | What it is not | Production today |
|---------|------------|----------------|------------------|
| **`clock_zero`** | First usable timer reading of **0:00** whose previous usable reading was ≤ `zero_max_previous_seconds`, with no usable timer reading more than `zero_tail_seconds` later. Authoritative **MATCH_END** boundary for regulation time expiry. | Not overtime. Not a visual FINISH. Not fused/held `match_time_remaining`. | **On** (`match_end.enabled: true`) |
| **Overtime (ranked)** | After regulation, digits are replaced by an OVERTIME banner: clock path typically goes **1 → no reading**, and **never** a trustworthy 0:00, while play continues for tens of seconds. | Not proof the match has ended. Not a reason to invent remaining time. | **No MATCH_END** by default → coaching domain = whole video |
| **Knockout** | Match ends with **time still on the clock** (no 0:00). | Not `clock_zero`. | Same as OT: **no MATCH_END** by default |
| **`hud_loss`** | Opt-in fallback: last usable timer reading, then timer absent longer than `lifecycle.match_context_hold_seconds`. Implemented in `detect_match_end`. | **Not** a clock reading. Must never be presented as observed remaining time. | Wired, **`hud_loss_fallback: false`** |
| **`confirmation="finish_screen"`** | Secondary **visual confirmation** field on `GameEvent` (`Literal["finish_screen"] \| None`). | Not a detector. Not authority to place MATCH_END by itself today. | Field always `None`; **no FINISH detector** |

Invariant (unchanged): **no coaching evidence may originate at or after MATCH_END** (`analysis/match_bounds.py`). Without MATCH_END, the domain is the whole video (post-match chrome can enter clocks unless filtered elsewhere).

```text
Regulation ends at 0:00 ──► clock_zero MATCH_END (authoritative)
         │
         ▼
Ranked OT / knockout ──► no trustworthy 0:00
         │
         ├─ default: no MATCH_END (domain = whole video)
         ├─ bare hud_loss: FORBIDDEN for enable (cuts real OT)
         └─ future: only a FINISH-gated (or equally safe) policy may end domain
```

---

## Options considered

| ID | Policy | Pros | Cons |
|----|--------|------|------|
| **A** | Keep **no MATCH_END** on OT/KO (today) | Safe; no false early truncation; matches current tests/defaults | Post-match / results chrome can inflate domain |
| **B** | FINISH onset alone creates MATCH_END when clock never hits 0:00 | Fixes OT/KO domain if sensing is good | Wrong/early FINISH truncates coaching; closes open deaths as `match_end`; needs GT |
| **C** | Non-`clock_zero` MATCH_END **only** when FINISH confirms an end candidate (e.g. gated `hud_loss` or explicit end cue) | Avoids bare timer-loss cutting OT | Requires FINISH detector + policy tests; still not “small glue” |
| **D** | Enable bare `hud_loss` now | Shortens some KO/OT videos | **Rejected:** cuts ranked overtime play (documented failure mode) |

---

## Decision

**Adopt A for production until a FINISH (or equivalently safe) sensing+GT package exists. Explicitly reject D.**

When OT/KO domain correctness is funded as an implementation project:

1. Prefer **C over B**: any non-`clock_zero` MATCH_END must be **FINISH-gated** (or another positive end confirmation), never bare `hud_loss`.
2. Keep **`clock_zero` authoritative** for regulation expiry. FINISH may set `confirmation="finish_screen"` on an existing `clock_zero` MATCH_END without changing its time.
3. FINISH alone creating MATCH_END (pure **B**) is allowed only after labeled OT and knockout corpora show FINISH does not fire during gameplay and lead/lag vs true end is acceptable — that bar is **not** met today (no FINISH corpus).

**Out of scope for this spike (do not implement from this doc):**

- FINISH / yellow-screen detector or templates  
- Enabling `vision.match_end.hud_loss_fallback`  
- Changing `clock_zero` thresholds  
- Rainmaker / Clam / Tower / Review / Alignment / top-down research  

---

## Negative cases any future FINISH work must list

- Results / Rewards screens after FINISH (late fire → domain still too long, or second false end)
- Disconnect / “communication error” chrome
- Salmon Run / non-Vs modes (out of Vs MATCH_END contract)
- Mid-match overlays or banners that are not match end
- Language-dependent “FINISH” glyph vs language-neutral cue
- Interaction with open `DEATH_EPISODE` (`end_reason=match_end`, outcome `incomplete` — never invent respawn)

---

## Next milestone (only if product funds OT/KO bounds)

| Step | Deliverable |
|------|-------------|
| 1 | Labeled FINISH onset on EN/JA ranked OT + knockout recordings (held-out split) |
| 2 | Detector reading + wiring that can set `confirmation` and/or gate non-clock ends per **C** |
| 3 | Tests: OT end, knockout end, false FINISH, no bare `hud_loss` default |
| 4 | Re-validate coaching truncation + death `end_reason=match_end` |

Until then, the written decision is: **keep current defaults; do not enable bare `hud_loss`; do not ship a FINISH detector from this spike.**

---

## Completion decision

| | |
|--|--|
| **Task** | Docs-only MATCH_END OT/FINISH decision spike; distinguish clock_zero / overtime / finish-screen; no FINISH impl; no bare `hud_loss`. |
| **Decision** | **Complete.** Production policy remains **A** + reject **D**; future non-clock ends require **C**. |
| **Production behavior** | **Unchanged.** |
