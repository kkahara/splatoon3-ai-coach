# Main Branch Feature Completion Audit

**Revision under audit:** `7438233` (`main`)  
**Audit date:** 2026-12-05  
**Nature:** READ-ONLY inventory and roadmap. No code, config, detector, or research-branch changes were made as part of this audit (this document only).

**Production definition used here:** default `configs/default.yaml` + public-site worker path  
`analyze → coach-inputs → coach-prototype` (and related publication/telemetry).  
**Not equated with “exists in the repo.”**

---

## 1. Executive summary

`main` at `7438233` is a **working production coaching stack** for gameplay video: vision cadence analysis (default detectors + overlay map ink + MATCH_END `clock_zero`), analysis/ScenarioContext, coach-inputs, LLM coaching, and the public site (including soft-empty `no_deaths` / `no_moments` and EN/JA/ES/FR display + game-language detection).

Alongside that sits a large **opt-in / unfinished** surface:

| Class | Examples |
|-------|----------|
| **Production-complete (default path)** | Core HUD detectors, Splat Zones score/zone_control, overlay map ink, MATCH_END clock_zero, game-language probe, soft-empty outcomes, timeline capture v1 |
| **Started, wired, not default-on** | Rainmaker ×3, Clam score/basket, Tower Control |
| **Operator-complete, no coach consumer** | Review timeline/special-facts/evidence pack, alignment, capture packages |
| **Stub / incomplete** | MATCH_END `finish_screen` confirmation; alignment held-out FAIL; objective progress for non-SZ modes without LLM allowlist |
| **Research (not production backlog)** | Lane B top-down ink/battlefront; Lane C frozen player detection |

**Three highest-value next projects (production engineering, not research):**

1. **P0 — FR/ES game-language / intro characterization** (production reliability for languages already shipped). Closure inventory: [`FR_ES_PRODUCTION_READINESS_CLOSURE.md`](FR_ES_PRODUCTION_READINESS_CLOSURE.md).  

2. **P1 — Finish one ranked mode end-to-end** (likely Rainmaker or Clam): enablement gates + held-out metrics + coaching consumer for objective facts already on ScenarioContext.  
3. **P2 — Review↔gameplay bridge planning** only after alignment method revision (held-out currently FAIL); do not treat capture/review as “done for coaching.”

Independent research (`wip/topdown-map-ink-battlefront`, frozen `wip/player-detection-map`) stays **out** of this production completion backlog.

---

## 2. Production functionality inventory

### 2.1 Analyze pipeline

| Stage | Role | Production? |
|-------|------|-------------|
| `s3-coach analyze` | Decode → game-language probe → detectors → fusion → events → artifacts | **Yes** (public worker + operators) |
| `s3-coach refuse` | Re-fuse from stored frame_results | **Yes** (ops / settings changes) |
| Cadence | `vision.hud_cadence_fps` (default 2.0); detectors do not self-schedule | **Yes** |
| Side effects | Ready gate, team color, **overlay map ink** sampling | **Yes** (map ink when stage known) |

Public worker: `tools/public_site/worker.py` runs `analyze`, then `coach-inputs`, then `coach-prototype`.

### 2.2 Vision detectors (default `enabled_detectors`)

**On in production default:**

`timer`, `death`, `splat`, `respawn`, `active_gameplay`, `map_overlay`, `player_count`, `special_gauge`, `match_intro`, `ready`, `low_ink`, `score`, `zone_control`

**Registered but not default (opt-in):**

`rainmaker_checkpoint`, `rainmaker_score`, `rainmaker_possession`, `clam_score`, `clam_basket_state`, `tower_control`

**Not detectors (important):**

| Mechanism | Role |
|-----------|------|
| Game-language pre-scan | Always; fails closed (exit 4) if undetermined |
| Overlay map ink | Gated by `vision.map_ink.enabled` + stage identity; **not** an `enabled_detectors` entry |
| MATCH_END | Offline from timer readings in `vision/match_end.py` |

### 2.3 Map ink processing (Lane A — production)

- Path: overlay open → `analyze_overlay_map_ink` → sparse `MapObservation` → ScenarioContext `map.ink`  
- Contract: ink **facts only**; no player attribution  
- **Do not conflate** with Lane B top-down research or Lane C player markers  

### 2.4 Coach-input generation and coaching

| Path | Production? |
|------|-------------|
| `s3-coach coach-inputs` | **Yes** |
| `s3-coach coach-prototype` (+ `--call-llm`) | **Yes** (public site) |
| Evidence contract / system prompt | **Yes** |
| Soft-empty: `no_deaths`, `no_moments` | **Yes** (complete submissions, not failures) |
| Experimental `report_advice_family_cap` | Off by default |
| Objective facts for Tower/Rainmaker/Clam in LLM | **No** — ScenarioContext can hold payloads; coaching consumer migration not done (`OBJECTIVE_CONTEXT.md`) |

### 2.5 Public website and worker

- FastAPI public site, payments/vouchers, R2 storage, report publish/expiry  
- Worker stages: analyze → coach-inputs → coach-prototype → publish  
- Locales: EN/JA/ES/FR UI; game language from analyze telemetry  
- Soft-empty notices and report outcomes  

### 2.6 Match-end handling

| Mechanism | Production? |
|-----------|-------------|
| `reason=clock_zero` | **Yes** (authoritative) |
| Domain truncation / no evidence after MATCH_END | **Yes** |
| `hud_loss_fallback` | Wired, **off** by default (OT risk) |
| `confirmation=finish_screen` | Field only; **no detector** |

### 2.7 Multilingual processing

| Layer | Status |
|-------|--------|
| Game UI language detect (en/ja/fr/es) | **Production plumbing**; validation uneven (FR/ES stage latch weak) |
| Template packs under `calibration/templates/**/{en,ja,fr,es}` | Present for shipped release |
| Coaching/report display locales | Production (ES/FR localization release) |
| Mode-message templates for Rainmaker/Tower/Clam | Incomplete for FR/ES (and uneven JA) |

### 2.8 Acquisition / operator paths (not default analyze)

| Path | Status |
|------|--------|
| `s3-coach capture *` | Timeline contract **frozen**; used for Review acquisition |
| `s3-coach review *` | Operator-complete; **no** ScenarioContext/CoachInput consumer |
| `s3-coach align review-clock` | CLI-complete; held-out FAIL; **no** coach consumer |
| `s3-coach extract` | Optional JPEG dumps; not analyze prerequisite |

---

## 3. Incomplete feature matrix

### Legend

| Status | Meaning |
|--------|---------|
| `complete_prod` | Runs on default production path with consumers |
| `wired_opt_in` | Code + registry/fusion present; not default-enabled |
| `partial` | Substantial code; gaps block “done” |
| `stub` | API/field/docs without implementation |
| `research_only` | Must not be treated as production backlog item |

Effort: **S** &lt; ~1 week · **M** ~1–3 weeks · **L** ~1–2 months · **XL** multi-month (order-of-magnitude; confidence noted).

---

### 3.1 Rainmaker (checkpoint, score, possession)

| Field | Assessment |
|-------|------------|
| **Status** | `wired_opt_in` |
| **Modules** | `vision/rainmaker_*.py`; `analysis/rainmaker_objective_progress.py`; `objective_context.py` |
| **Entry** | Add three names to `enabled_detectors` |
| **Registered / wired** | Yes / fused + ScenarioContext objective |
| **Runs in production default** | **No** |
| **Tests** | `test_rainmaker_checkpoint.py`, `test_rainmaker_possession.py`, `test_rainmaker_score.py`, `test_objective_context.py` |
| **GT / surveys** | `calibration/rainmaker/`; `analysis/development/rainmaker/`; fixtures `tests/fixtures/rainmaker` |
| **Measured accuracy** | Dev surveys; **no** promoted held-out production gate found for full stack |
| **Limitations** | Message thresholds / missed frames; FR/ES templates incomplete; score needs team-color calibration; **LLM does not consume** objective payload |
| **Missing** | Held-out metrics; enablement policy; coaching consumer; language packs |
| **Dependencies** | Match intro mode = Rainmaker; game language; Ready/team color |
| **Effort / value** | **L** / **High** |
| **Confidence** | **Medium–high** (code rich; production bar unmet) |

---

### 3.2 Clam Blitz (score, basket)

| Field | Assessment |
|-------|------------|
| **Status** | `wired_opt_in` (detect/fuse); basket temporal helpers = diagnostic |
| **Modules** | `ClamScoreDetector` / `clam_score_fusion`; `clam_basket_state` / fusion; `analysis/clam_objective_progress.py`; `clam_basket_temporal_facts.py` (diag) |
| **Entry** | `clam_score`, `clam_basket_state` in `enabled_detectors` |
| **Registered / wired** | Yes |
| **Runs in production default** | **No** |
| **Tests** | `test_clam_hud.py`, `test_clam_score_fusion.py`, basket/schedule/temporal tests |
| **GT** | `analysis/clam_blitz_score_survey/` (Stage1 both-sides exact **1.000** on 12/12 in REPORT.md); `docs/CLAM_*.md` |
| **Limitations** | Score “development quality”; basket open-state team attribution not validated (`OPEN_STATE_VALIDATED=False`); basket not fully in ScenarioContext coaching path; no score↔basket join |
| **Missing** | Production validation; coaching consumer; team attribution |
| **Dependencies** | Clam mode identity; digit templates |
| **Effort / value** | **M–L** / **High** |
| **Confidence** | **Medium** |

---

### 3.3 Tower Control

| Field | Assessment |
|-------|------------|
| **Status** | `wired_opt_in` (HUD messages/pods); checkpoint/marker helpers parked |
| **Modules** | `tower_control.py`, fusion, messages, state; parked checkpoint/marker modules; `TOWER_CONTROL_HUD.md` |
| **Entry** | `tower_control` in `enabled_detectors` |
| **Registered / wired** | Yes (active slice); checkpoint progress **not** in active fusion |
| **Runs in production default** | **No** |
| **Tests** | Multiple `test_tower_*.py` |
| **GT** | `calibration/tower_control/`; fixtures; limited live analysis dirs (e.g. MakoMart) |
| **Limitations** | EN cue misses → stale hold; JA template coverage thin; FR/ES incomplete; marker/checkpoint not production-fused; **no coaching consumer** |
| **Missing** | Validation campaign; checkpoint progress productization; coaching bridge |
| **Dependencies** | Tower mode; language templates |
| **Effort / value** | **L** / **High** |
| **Confidence** | **Medium** |

---

### 3.4 MATCH_END / finish-screen

| Field | Assessment |
|-------|------------|
| **Status** | `complete_prod` (`clock_zero`); `stub` (`finish_screen`); `wired_opt_in` off (`hud_loss`) |
| **Modules** | `vision/match_end.py`; `analysis/match_bounds.py`; coach load clocks |
| **Runs in production** | **Yes** for clock_zero |
| **Tests** | `test_match_end.py` |
| **Limitations** | Overtime/knockout → often **no** MATCH_END (domain = whole video); finish screen not detected; enabling `hud_loss` cuts OT |
| **Missing** | FINISH detector; safe OT end policy |
| **Effort / value** | **M** / **High** (correct match bounds) |
| **Confidence** | **High** for current clock_zero; **Low** for OT/FINISH until designed |

---

### 3.5 Review timeline, special-facts, evidence pack

| Field | Assessment |
|-------|------------|
| **Status** | `partial` — operator CLI mature; **not** coaching-integrated |
| **Modules** | `review/*`; `SPECIAL_USE_FUSION.md`; `REVIEW_EVIDENCE_PACK.md` |
| **Entry** | `s3-coach review …`; `capture review-import` |
| **Runs in production analyze** | **No** (separate acquisition/evidence path) |
| **Tests** | Large `test_review_*.py` suite |
| **GT / gates** | `analysis/review_validation/`; SPECIAL_USE timing frozen PASS (docs); death-glyph recall gaps; type identity experimental |
| **Limitations** | Inclusion ≠ consumption; no ScenarioContext/CoachInput allowlist; disconnected slot reads alive |
| **Missing** | Explicit bridge assignment after alignment is trustworthy |
| **Effort / value** | **L–XL** for full coaching bridge / **High** long-term |
| **Confidence** | **High** that it is not “done for coaching” |

---

### 3.6 Alignment (`align review-clock`)

| Field | Assessment |
|-------|------------|
| **Status** | `partial` |
| **Modules** | `alignment/*`; `ALIGNMENT_CONTRACT.md` |
| **Entry** | `s3-coach align review-clock` |
| **Runs in production coaching** | **No** |
| **Tests** | `test_alignment.py`, `test_review_gameplay_alignment_tool.py` |
| **Measured** | Held-out alignment **FAIL** (`analysis/review_validation/alignment/REPORT.md`); timer-domain issues |
| **Missing** | Method revision + new freeze; then consumer |
| **Effort / value** | **M–L** / **Med–High** |
| **Confidence** | **High** (failure is documented) |

---

### 3.7 Capture pipeline

| Field | Assessment |
|-------|------------|
| **Status** | `complete_prod` for **timeline-capture-v1** (frozen); gameplay quality contract **absent**; `top_down` experimental collection |
| **Modules** | `capture/*`; `CAPTURE_CONTRACT.md` |
| **Entry** | `s3-coach capture new|add|check|confirm|review-import` |
| **Runs in analyze** | **No** (feeds Review import / provenance) |
| **Tests** | `test_capture_*.py` |
| **GT** | Characterization C1–C4; operator checklist |
| **Missing** | Uploaded/gameplay capture quality contract; measured top_down rates (research) |
| **Effort / value** | **M** (gameplay gate) / **High** for acquisition integrity |
| **Confidence** | **High** for frozen timeline; **Med** for next capture version |

---

### 3.8 Splat Zones (baseline for comparison)

| Field | Assessment |
|-------|------------|
| **Status** | `complete_prod` |
| **Default** | `score` + `zone_control` on |
| **Coaching** | Score/zone facts consumed |
| **Metrics** | Strong survey numbers on disk (e.g. score survey Stage1 exact 1.0; Stage 3.2 trajectory; penalty metric ~0.99 exact on surveyed set) |
| **Caveats** | No zone polygon; some ranking weights still gated; zone_control survey dirs referenced but not always present in tree |

---

## 4. Dead / deprecated code assessment

| Candidate | Classification | Notes |
|-----------|----------------|-------|
| `lifecycle.awaiting_control_absent_min_observations` | **Removed** | Dropped from schema + default YAML; leftover keys in old configs are ignored |
| `vision.map_ink.min_usable_confidence` | **Removed** | Dropped from schema + default YAML; leftover keys in old configs are ignored |
| `special_gauge` “off by default” comment | **Stale comment** | Detector is **on** in default YAML |
| `analysis/observation_inspection.py` | **Diagnostic tooling** | Preserve; not CoachInput |
| `analysis/tower_marker_temporal.py` | **Intentionally dormant / research helper** | Not on active Tower fusion |
| Clam basket temporal → `build_basket_open_runs` | **Diagnostic tooling** | Preserve with Clam work |
| `tools/studies/*` | **Archived experiments** | README: unmaintained; do not delete without retention decision |
| Sealed coaching experiment reports under `tools/reports/` | **Archived experiments** | Historical; not production |
| Battlefront / game-tape diagnostics under `tools/` | **Research / historical** | Not production; Lane B is separate branch |
| Migrations `002_drop_*`, language load compat | **Compatibility / history** | Keep |
| `hud_loss_fallback` | **Intentionally dormant** | Opt-in; dangerous for OT |
| Rainmaker/Clam/Tower stacks | **Intentionally dormant (product)** | Not dead—unfinished |
| Review / alignment / capture | **Intentionally dormant (integration)** | Not dead—awaiting bridge |
| Lane C player detection on other branch | **Frozen research** | Out of scope for main cleanup |

**Do not** delete historical research solely because production does not import it.

---

## 5. Prioritized engineering roadmap

### Priority classes

| Class | Meaning |
|-------|---------|
| **P0** | Production reliability / correctness for what is already shipped |
| **P1** | Complete existing game-mode stacks already in `main` |
| **P2** | Architectural expansion (Review, Alignment, Capture → coaching) |
| **R** | Independent research branches |

### Roadmap table

| Item | Priority | Reasoning | Expected value | Effort | Confidence | First concrete milestone |
|------|----------|-----------|----------------|--------|------------|--------------------------|
| FR/ES game-language & stage-intro characterization | **P0** | Plumbing shipped; see closure report. Stage probe history: FR 14→25/25, ES 6→5/25; **no ES re-probe after `0f78afd`**. ES death/Ready/E2E still open | High | M | Med–High | Follow `FR_ES_PRODUCTION_READINESS_CLOSURE.md` minimal ordered steps |
| Soft-empty / ranking empty-rate monitoring | **P0** | Soft-empty works; EN/JA smoke often `no_moments`—product signal vs bug unclear | Med | S | Med | Telemetry dashboard: rates of `coached` / `no_moments` / `no_deaths` by language |
| MATCH_END OT / FINISH design spike | **P0** | Incorrect domain on OT/knockout without MATCH_END. Finish-screen is a stub only — see [`RAINMAKER_VS_MATCH_END_FOLLOWUP.md`](RAINMAKER_VS_MATCH_END_FOLLOWUP.md) | High | S (spike) / M (detector) | Med | Written decision first; do not enable bare `hud_loss` |
| Rainmaker end-to-end (detect → coach facts) | **P1** | Detect→ScenarioContext.objective done; LLM still SZ-only. Independent of FINISH — see follow-up | High | L | Med | Held-out freeze + CoachInput/LLM allowlist for rainmaker facts only |
| Clam score+basket validation | **P1** | Strong early score survey; basket team gap | High | M–L | Med | Re-run score survey; validate basket open team or document permanent limitation |
| Tower Control productionization | **P1** | Large code surface; higher language/template risk | High | L | Med | EN held-out message/pod metrics; decide checkpoint scope |
| Capture gameplay quality contract | **P2** | Timeline frozen; uploaded gameplay still soft | High | M | Med | Draft `gameplay-capture-v1` checks (characterization first) |
| Alignment method revision | **P2** | Held-out FAIL blocks trustworthy Review bridge | High | M–L | High | New method proposal + new held-out gate (do not consume yet) |
| Review → CoachInput bridge | **P2** | Blocked on alignment + allowlist policy | High | L–XL | Med | Design-only allowlist after alignment PASS |
| Remove dead config fields | Cleanup | Low risk hygiene | Low | S | High | PR dropping unused fields + comment fixes |
| Archive label for `tools/studies` | Cleanup | Reduce confusion | Low | S | High | README index: archive vs active |
| Top-down ink/battlefront (Lane B) | **R** | Separate research; ink GT first | Research | — | — | Tagging + pilot ink GT (already chartered) |
| Top-down player detection (Lane C) | **R** | Indefinitely frozen | — | — | — | Preserve only |

### Three recommended next projects

1. **P0 — Multilingual vision hardening (FR/ES)**  
   Ship already depends on detection; stage/intro weakness is a production risk for ink and mode gating.

2. **P1 — One mode to coaching (prefer Rainmaker)**  
   Avoid spreading across three modes. Close the loop: held-out metrics → enablement criteria → coaching evidence allowlist for that mode only.

3. **P2 — Alignment recovery plan (design + held-out), not consumption**  
   Unblocks Review value later; consuming Review into coaching now would bake in FAIL-grade clock mapping.

---

## 6. Recommended cleanup candidates

| Action | Items | When |
|--------|-------|------|
| Safe config/docs PR | Drop or formally tombstone `awaiting_control_absent_min_observations`, `map_ink.min_usable_confidence`; fix special_gauge comment | Verified + applied locally — see [`CONFIG_CLEANUP_VERIFICATION.md`](CONFIG_CLEANUP_VERIFICATION.md) |
| Indexing only | Mark `tools/studies` and sealed experiment reports as archive in docs index | Anytime |
| Do **not** delete | Rainmaker/Clam/Tower; review/align/capture; migrations; Lane C artifacts | Until product retirement decision |
| Do **not** merge | Lane B / Lane C into `main` as “feature complete” | Until research gates pass (B) / freeze lifted (C) |

---

## 7. Risks and dependencies

| Risk | Dependency |
|------|------------|
| Enabling mode detectors without coaching consumer | Users see no coaching value; telemetry noise |
| Enabling mode detectors without held-out metrics | Silent wrong objective facts if later consumed |
| Consuming Review without alignment PASS | Wrong video intervals for specials/deaths |
| Enabling `hud_loss` MATCH_END | Cuts ranked overtime |
| FR/ES stage miss | Map ink disabled / wrong stage geometry |
| Mixing Lane B top-down ink with overlay map ink | Contract and geometry confusion |
| Reopening Lane C inside P1 mode work | Violates freeze; dilutes roadmap |

**Cross-cutting dependency:** `OBJECTIVE_CONTEXT.md` — ScenarioContext objective payloads for non-SZ modes exist, but **LLM/scoring do not consume them** until an explicit consumer migration.

---

## 8. Research branch boundaries (explicit)

| Lane | Branch / location | Rule |
|------|-------------------|------|
| **A** | Production overlay map ink on `main` | Untouched by this audit’s recommendations for “completion” of research |
| **B** | `wip/topdown-map-ink-battlefront` | Independent ink distribution + battlefront research; **not** an implemented production feature |
| **C** | `wip/player-detection-map` | Indefinitely frozen player/weapon/nameplate/CRAFT; do not reopen |

Capture `top_down` collection may support Lane B without reopening Lane C and without modifying Lane A.

---

## 9. Evidence gaps (insufficient for strong claims)

| Area | Gap |
|------|-----|
| Zone control survey artifacts | Referenced in config/studies; directory often absent (gitignored / not on disk) |
| Rainmaker/Tower/Clam “production accuracy” | Dev surveys ≠ held-out production gates |
| Public soft-empty rates | Closed for pre-`7438233` dump — see [`SOFT_EMPTY_PRODUCTION_RATES.md`](SOFT_EMPTY_PRODUCTION_RATES.md); live post-deploy refresh still open |
| Finish-screen detector | No GT corpus identified |
| Gameplay capture quality | No v1 contract measurements beyond timeline freeze |
| Exact engineering calendar estimates | Effort bands are order-of-magnitude only |

---

## 10. Appendix — Default vs opt-in detector list

**Default (`configs/default.yaml`):**  
`timer`, `death`, `splat`, `respawn`, `active_gameplay`, `map_overlay`, `player_count`, `special_gauge`, `match_intro`, `ready`, `low_ink`, `score`, `zone_control`

**Opt-in (registered, not default):**  
`rainmaker_checkpoint`, `rainmaker_score`, `rainmaker_possession`, `clam_score`, `clam_basket_state`, `tower_control`
