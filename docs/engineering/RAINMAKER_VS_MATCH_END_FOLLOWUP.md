# Follow-up: Rainmaker E2E vs MATCH_END finish-screen

Read-only comparison against
[`MAIN_BRANCH_FEATURE_COMPLETION_AUDIT.md`](MAIN_BRANCH_FEATURE_COMPLETION_AUDIT.md).
Tree: `main` @ `7438233` (+ local docs/cleanup only). **No code changes.**

---

## Short recommendation

**Do not treat finish-screen confirmation as a small prerequisite that should
precede Rainmaker.** They are independent. Finish-screen is still a **stub
field** with **no detector and no GT**; turning it into a safe OT/knockout
boundary is a **policy + sensing** project, not a one-day glue job.

**Order if both stay on the roadmap:**

1. Keep **FR/ES closure** and **soft-empty telemetry by language** as the real
   small/high-value production items (already P0 in the parent audit).
2. Do a **MATCH_END OT/FINISH design spike (docs-only, ~0.5–2 days)** when you
   next need correct overtime domain bounds — decide keep-none vs FINISH-gated
   end vs never enabling bare `hud_loss`. Do **not** enable `hud_loss` or ship
   a FINISH detector from this spike alone.
3. Treat **Rainmaker → coaching** as a **multi-week P1 product slice**
   (held-out freeze → opt-in→default enablement → CoachInput/LLM allowlist),
   not as the next “small” win.

Finish-screen does **not** unblock Rainmaker coaching. Rainmaker does **not**
need finish-screen. Prefer finishing the design spike before investing in a
FINISH detector; prefer Rainmaker only when you are ready to fund held-out
metrics **and** an explicit consumer migration.

---

## 1. Rainmaker end-to-end coaching completion

### Exact current implementation state

```text
opt-in enabled_detectors
  → rainmaker_score / rainmaker_possession / rainmaker_checkpoint (registry)
  → cadence_scan (+ Ready/team-color → score association)
  → fuse into GameStateSnapshot (mode-gated; NO GameEvents)
  → ScenarioContext.objective (mode=rainmaker) via objective_context.py
       + rainmaker_objective_progress.py
  ✗ CoachInput / llm_view / claims / production prompts
```

| Layer | State |
|-------|--------|
| Detectors | Implemented; registered; **not** in `configs/default.yaml` `enabled_detectors` |
| Fusion | Score / possession / checkpoint on snapshots; map-open suppresses score; phase/mode gates |
| GameEvents | **None** for Rainmaker (zone_control-style transitions not emitted) |
| ScenarioContext | `objective` Rainmaker payload built for DEATH_EPISODE / ENGAGEMENT / MAP_CHECK; serialized in `scenario_contexts.json`; excluded from default `model_dump` |
| Legacy SZ fields | `objective_progress` / coach score facts stay **Splat Zones only** |
| Coaching | LLM path ignores `ScenarioContext.objective` (`OBJECTIVE_CONTEXT.md`: explicit consumer migration required) |
| Languages | Active message packs **EN+JA only** under `calibration/rainmaker/`; FR/ES intro mode label exists, not in-match message packs |

### What is already tested

| Suite | Coverage |
|-------|----------|
| `tests/test_rainmaker_score.py` (2) | Fixture digit crops; team-color association; fusion gates; progress adapter; refusion |
| `tests/test_rainmaker_possession.py` (9) | EN/JA survey templates; grouping; hold; neutral at match start; refusion |
| `tests/test_rainmaker_checkpoint.py` (5) | Labeled EN/JA breakthroughs; latch; registry/refusion |
| `tests/test_objective_context.py` (10) | Rainmaker streams + progress; provenance; **LLM/scoring dumps unchanged** with vs without `objective` |
| Coach tests | `rainmaker` used as **non-SZ** gate-off for score/zone facts — not a Rainmaker consumer |

No `test_coach_rainmaker_*` allowlist suite.

### Ground truth available

| Asset | Role | Gap |
|-------|------|-----|
| `calibration/rainmaker/{en,ja}/` (16 files) | Production-shaped templates for opt-in | No FR/ES active packs |
| `tests/fixtures/rainmaker/` (4 HUD crops) | Dev digit checks | Not accuracy |
| `analysis/development/rainmaker/` (possession survey, checkpoint_development, JA control messages) | Operator crops + documented misses | Self-near-source; README: **not** independent accuracy |
| Held-out production gate | **None** | Audit: “Dev surveys ≠ held-out” |

### Exact remaining engineering tasks

1. Freeze held-out metrics for score / possession / checkpoint (EN/JA): recall, precision, known miss modes (animation neighbors, map open, threshold).
2. Enablement criteria → add three detectors to production `enabled_detectors` only after (1); keep FR/ES message detectors out until packs exist.
3. Harden dependencies in practice: `battle_mode_id=rainmaker`, Ready → team-color calibration (score association fails closed without it).
4. **Consumer migration:** CoachInput facts and/or project selected `objective` leaves; update `llm_view`, claims, `evidence_limits`, `EVIDENCE_CONTRACT.md`, `coach_system.txt` for Rainmaker vocabulary (counts / possession / checkpoint / optional temporal progress) — forbid carrier identity and causal push/loss invention.
5. Regression tests that authorize Rainmaker facts appear (invert today’s “LLM dump unchanged” guard for the allowlisted subset).
6. Optional later: FR/ES packs; GameEvents only if product needs transition-owned scenarios.

### Remaining validation requirements

- Held-out EN/JA recordings with labeled possession cues, checkpoint breakthroughs, and remaining-count samples (train/dev split by video).
- Post-enable smoke: default analyze on non-RM modes must not emit Rainmaker state; RM matches without calibration must leave counts null rather than invent teams.
- Coach golden: one RM death unit with allowlisted facts in `CoachLlmView` and none of the forbidden claims.

### Dependencies and regression risks

| Dependency / risk | Note |
|-------------------|------|
| Mode latch | Wrong/missing `rainmaker` → fusion off or wrong builder |
| Ready + team color | Without calibration, pods may fire but ally/opponent remaining unset |
| Enabling detectors without consumer | Cost/noise, no coaching value |
| Enabling + consuming without held-out | **Silent wrong objective facts in LLM** |
| Shared digit templates / Ready | Touch carefully; SZ score path is separate but calibration is shared |
| FR/ES | Intro OK; in-match RM messages not ready |

### Effort estimate

| Slice | Effort |
|-------|--------|
| Held-out labeling + metric freeze | **M** (days–1+ week depending on corpus) |
| Default enablement after freeze | **S** |
| Coach consumer migration + contract/tests | **M** |
| **End-to-end to production coaching** | **L** (order **1–3 weeks** calendar if focused; not a small cleanup) |

---

## 2. MATCH_END finish-screen confirmation

### Exact current implementation state

| Piece | State |
|-------|--------|
| `clock_zero` | **Production.** Offline over raw usable timer readings in `vision/match_end.py`; wired in `vision/pipeline.py`; truncates coaching domain via `analysis/match_bounds.py` |
| Config | `match_end.enabled: true`; `hud_loss_fallback: false` (default.yaml) |
| `hud_loss` | Implemented fallback; **opt-in off** — last timer then HUD gone > `match_context_hold_seconds`; would cut ranked overtime |
| `GameEvent.confirmation` | Field `Literal["finish_screen"] \| None` on events; **`match_end_event` never sets it**; always `None` in tests |
| FINISH detector | **Does not exist** (comment in `match_end.py` / models: “no detector yet”) |
| OT / knockout today | No trustworthy 0:00 → **no MATCH_END** → domain = whole video (post-match / results chrome can enter coaching clocks unless filtered elsewhere) |

Authoritative policy today: **0:00 is the boundary**; FINISH would be **secondary confirmation**, not the clock substitute — unless a new policy explicitly says otherwise.

### What is already tested

`tests/test_match_end.py` (**18** tests), including:

- Clock-zero happy path and golden fixture `fixtures/traces/match_end_2059.json` (Clam Blitz death near 0:00).
- Overtime banner → **no** MATCH_END by default.
- Held 0:00 / knockout → MATCH_END only with `hud_loss` opted in.
- Mid-match 0:00 misread ignored; disabled config; scenario/coach evidence truncation after MATCH_END; `confirmation is None`.

Strong unit/integration coverage for **clock_zero + hud_loss policy**. Zero coverage for finish-screen sensing.

### Ground truth available

| Asset | Role |
|-------|------|
| Synthetic timer traces + one real-ish golden JSON | clock_zero / OT / KO behavior |
| Contract text in AGENTS.md / match_end.py / EVIDENCE_CONTRACT.md | Policy |
| Finish-screen crops / labeled FINISH corpus | **None identified** (parent audit evidence gap) |

### Exact remaining engineering tasks

**Spike (docs-only, recommended first):**

1. Decide among: (A) keep no MATCH_END on OT/KO; (B) FINISH-confirmed end time; (C) `hud_loss` only behind FINISH (or other) gate; (D) something else.
2. Define what FINISH confirms: visual confirmation of an already chosen `clock_zero`, vs authority to place MATCH_END when clock never hits 0:00.
3. List negative cases: results screen vs FINISH, disconnect, Salmon, mid-match overlays.

**If building sensing after spike:**

4. Language-neutral or multilingual FINISH templates/ROI; detector reading; wire into `detect_match_end` or post-pass.
5. Set `confirmation="finish_screen"` when co-observed; decide whether confirmation alone can create MATCH_END.
6. Tests for OT end, knockout end, false FINISH, interaction with `hud_loss`.
7. Re-validate coaching domain truncation and death `end_reason=match_end`.

### Remaining validation requirements

- Labeled FINISH onset times on EN/JA (then FR/ES if text-dependent) ranked OT and knockout recordings.
- Prove FINISH does not fire during gameplay; measure lead/lag vs true end.
- If used as OT boundary: show it does not cut ongoing overtime play (hud_loss failure mode).

### Dependencies and regression risks

| Risk | Note |
|------|------|
| Enable bare `hud_loss` | Cuts real OT — explicitly rejected by current defaults |
| Wrong FINISH → early MATCH_END | Truncates coaching evidence; closes open deaths as `match_end` |
| Late/missing FINISH | Same as today (domain too long) or missed KO end |
| Language-dependent FINISH glyph | New localization surface |
| Shared timer / lifecycle | clock_zero path must stay bit-stable |

### Effort estimate

| Slice | Effort |
|-------|--------|
| Design spike + written decision | **S** (~0.5–2 days) |
| FINISH detector + GT + safe OT policy | **M** (several days–2 weeks) |
| “Just set confirmation when we somehow know FINISH” without sensing | **Not meaningful** — no evidence source |

Finish-screen is **not** a small independent production improvement until the spike chooses a sensing+policy design. The **spike** is small; the **detector** is not.

---

## 3. Should finish-screen precede Rainmaker?

| Question | Answer |
|----------|--------|
| Does Rainmaker coaching depend on FINISH? | **No.** Mode facts fuse from in-match HUD; MATCH_END only bounds the domain. |
| Does FINISH depend on Rainmaker? | **No.** |
| Is FINISH a small unblocker for production quality? | **Only the design spike** is small. The stub field alone changes nothing. |
| Should FINISH come first? | **No as an implementation project.** Optional: run the OT/FINISH **decision spike** in parallel with other P0 work because it is cheap and prevents a bad `hud_loss` enable. Do **not** delay Rainmaker for a FINISH detector. |

---

## 4. Other similarly small, high-value production improvements (overlooked-ish)

Relative to these two large-ish items, these remain better “next small” production moves:

| Item | Why | Effort |
|------|-----|--------|
| **Soft-empty / outcome rates by `game_language`** | Plumbing done; product vs bug unclear on `no_moments` | **S** (telemetry query + note) |
| **FR/ES closure steps** (ES stage re-probe, ES death re-score, Ready smoke, one E2E) | Already shipped languages; see `FR_ES_PRODUCTION_READINESS_CLOSURE.md` | **S–M** per step |
| **Commit pending config cleanup** (dead fields + comment fixes already applied locally) | Hygiene, zero behavior change | **S** |
| **MATCH_END OT/FINISH written decision** | Prevents unsafe `hud_loss`; clarifies whether FINISH is worth building | **S** |
| Index `tools/studies` as archive | Confusion reduction only | **S** |

Not small / do not sneak in ahead of Rainmaker as “glue”: Clam/Tower productionization, Review↔align bridge, Lane B/C research.

---

## 5. Side-by-side

| | Rainmaker → coaching | MATCH_END finish-screen |
|--|----------------------|-------------------------|
| Production today | Opt-in inspect path; coaching ignores | `clock_zero` prod; confirmation stub |
| Code completeness | High through ScenarioContext | High for timer policy; **0%** FINISH sensing |
| Tests | Strong detector/context; no coach consumer | Strong clock_zero/hud_loss; no FINISH |
| GT | Dev EN/JA surveys; no held-out gate | No FINISH corpus |
| Remaining | Metrics + enable + **consumer migration** | Policy spike + detector + GT |
| Effort to “done” | **L** | Spike **S**; full **M** |
| Blocks the other? | No | No |
| Value if finished | Ranked-mode coaching content | Correct domain on OT/KO |

**Bottom line:** Finish-screen confirmation is **not** a small independent improvement that should precede Rainmaker. Prefer other P0 small wins (telemetry, FR/ES closure steps, MATCH_END **decision** spike). Schedule Rainmaker only as a funded P1 with held-out metrics and an explicit CoachInput/LLM allowlist.
