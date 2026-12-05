# FR/ES production-readiness closure report

**Purpose:** Identify precisely what remains unverified for French and Spanish
game-language recordings on the default production path. This is a **closure**
checklist, not a localization rewrite.

**Baseline tree:** `main` @ `7438233` (2026-12-04, “Restore QA-certified ES/FR
tree…”). Later calibration syncs in that release line: `0f78afd` (stage/death/
lang/respawn), `0897c8e` / `92cd97c` (battle-mode / Ready crops).

**Out of scope for this report:** Rainmaker / Tower / Clam **in-match**
objective detectors (not default-enabled), Review↔gameplay alignment, top-down
research, display-locale copy polish, and any broad detector redesign.

**Two languages that must not be mixed**

| Concept | Meaning | Where |
|---------|---------|--------|
| **Game UI language** | Detected from the recording (`en`/`ja`/`fr`/`es`); selects vision templates | `vision/game_language.py` |
| **Report / site locale** | User-facing EN/JA/ES/FR UI + coaching display | `web/public` i18n, `tools/public_site/localize.py` |

Display FR/ES can be correct while vision FR/ES is wrong, and the reverse.

---

## Verdict

FR/ES are **shipped in the production plumbing**, but **closure-grade accuracy
evidence is incomplete**. The highest-risk unverified gaps for the default
coaching path are:

1. **Spanish local-player death / Ouch** after the Dec template sync (pre-sync
   labeled D1 recall was 0 on canonical crops).
2. **Spanish match-intro stage latch** after the Dec template sync (last full
   suite: **5/25**; no re-probe found after `0f78afd`).
3. **Ready? FR/ES** after Dec Ready crop updates (pre-update ES templates were
   the wrong phrase: `Atención` vs `¿Listos?`).
4. **One end-to-end FR and one ES** analyze → coach-inputs → LLM → soft-empty
   or published report, with telemetry `game_language` recorded.
5. **Production soft-empty rates by `game_language`** (plumbing verified; rates
   unverified).

French stage intro reached **25/25** in a local full suite (2026-12-01). That
does **not** close death/Ready/E2E items.

---

## Evidence index (do not rediscover)

| Evidence | Path / tag | Notes |
|----------|------------|-------|
| Game-language Phase 1 baseline | `analysis/game_language_validation/phase1/` · tag `game-language-phase1-baseline` | EN/JA characterized; **1 FR** unresolved; **0 ES** in that corpus |
| Contract + thresholds | `src/splatoon3_ai_coach/vision/GAME_LANGUAGE.md` | States gates are characterized, not “validated by unit tests” |
| Multilingual A–C audit | `analysis/_multilingual_vision_audit_20261128/` (gitignored) | 13 ES + 13 FR analyze runs; language 13/13 each; **no** TP/FP/FN |
| Spanish death D1 | `…/d1_spanish_death/` | Labeled Ouch; canonical held-out recall **0** @0.70; **not promoted** then; crops later changed in `0f78afd` without a re-score in-repo |
| Stage intro probe | `analysis/_stage_intro_probe_20261130/` (gitignored) | See numbers below |
| ES Ready diagnosis | `…/spanish_match_intro_proposal/READY_CHECK.md` | Wrong phrase / low scores; templates later updated Dec 4 |

### Stage probe numbers (cite carefully)

| Report | FR | ES |
|--------|----|----|
| `REPORT.md` (2026-11-30) | **14**/25 (1 wrong) | **6**/25 |
| `REPORT_fr_retest.md` | **17**/25 | — |
| `REPORT_fr_full.md` (2026-12-01) | **25**/25 | — |
| `REPORT_es_full.md` (2026-12-01) | — | **5**/25 |
| After `0f78afd` (2026-12-03) stage sync | **No new report found** | **No new report found** |

The feature-completion audit’s “FR 14/25, ES 6/25” cites the **first** report
only; FR was later fixed to 25/25 in that local suite. ES remained weak and was
**not** re-probed after the Dec 3 template sync.

---

## Closure matrix (seven required areas)

Status vocabulary:

- **Verified** — production plumbing + real evidence that closes the claim
- **Partially verified** — code/templates present; evidence incomplete or stale
- **Unverified** — no closure-grade evidence on current templates
- **Out of default product scope** — not required to close default coaching

### 1. Death and respawn detection accuracy (FR and ES)

| | |
|--|--|
| **Status** | FR: **Partially verified**. ES: **Unverified** on current crops. |
| **What exists** | Templates under `calibration/templates/death/{ouch,splatted}/{fr,es}/` and `…/respawn/{fr,es}/`; OCR keywords for FR/ES in `vision/respawn.py`; fusion/lifecycle unchanged and language-neutral. |
| **What was measured** | Multilingual baseline: FR **71** DEATH / **70** RESPAWN vs ES **1** / **1** on 13 videos each (`BASELINE_SUMMARY.md`). Counts ≠ accuracy. Annotation rows left unlabeled (`ground_truth=None`). D1 Spanish labeled Ouch: canonical recall **0**; candidates experimental and not promoted. |
| **Stale relative to HEAD** | `0f78afd` replaced ES Ouch (`es-ay.png`) and related death/respawn crops **after** D1. No post-sync labeled re-score found. |
| **Remaining verification** | Re-score D1 (or equivalent labeled ES Ouch/death set) with **current** templates → frame-level and event-level recall/precision. For FR: labeled FN census on a small held-out set (volume exists; labels do not). |

### 2. Ouch / splatted-banner detection

| | |
|--|--|
| **Status** | **Partially verified** (ES failure mode characterized; fix shipped, not re-validated). FR glyph accuracy **Unverified** beyond pipeline volume. |
| **What exists** | One Ouch + one splatted template per language; `ouch_require_glyph: true` in default config. |
| **What was measured** | D1: `¡Ay!` vs `¡Vengan!` confusion risk documented; threshold drop alone called unsafe. FR splatted geometry notes in audit template docs; no labeled FR Ouch/splatted campaign. |
| **Remaining verification** | Same as §1 for ES (held-out confusion matrix on current templates). FR: spot-check labeled Ouch/splatted frames if death events look healthy. |

### 3. Ready? and game-mode recognition

| | |
|--|--|
| **Status** | Battle-mode intro templates: **Partially verified**. Ready FR/ES: **Unverified** after Dec 4 crops. Stage latch: FR suite **25/25** (pre-`0f78afd` final local report); ES **5/25** + **no post-sync re-probe**. |
| **What exists** | `match_intro/{fr,es}/battle_modes/` (5 modes each), `…/stages/` (25 each), `ready/{fr,es}/` (3 each after `92cd97c`). Ready gated on stage identity. |
| **What was measured** | ES Ready check: templates were `Atención` while plate is `¿Listos?` → scores ~0.28. Dec 4 updated Ready crops; **hashes ≠** the one-frame candidate that scored 0.965; **no post-update Ready re-check found**. Game-language Gate 1 unit fixtures are **en/ja only**. |
| **Remaining verification** | (a) Re-run ES (+ confirm FR still) **stage** probe on current templates. (b) One FR + one ES recording: Ready fires on the real Ready plate **and** stage+mode latch. |

### 4. All five game modes

Split the claim — do not treat “five modes” as one verification.

| Layer | Default product? | FR/ES status |
|-------|------------------|--------------|
| Intro **battle_mode_id** latch | Yes (`match_intro`) | Templates for all 5×{fr,es}. **Partially verified** (packs present; no labeled 5-mode FR/ES acceptance suite like EN/JA game-language fixtures). |
| Intro **stage_id** latch | Yes (gates Ready + map ink) | See §3. ES is the open risk. |
| In-match **Splat Zones** score / zone_control | Yes (default enabled) | Language-neutral HUD cues; not an FR/ES template gap. Still no FR/ES held-out accuracy campaign. |
| In-match Rainmaker / Tower / Clam detectors | **No** (opt-in; not in `enabled_detectors`) | **Out of default product scope.** Active packs are `calibration/rainmaker/{en,ja}`, `tower_control/{en,ja}`; FR/ES crops live under backups only. `calibration/templates/rule/` is EN/JP legacy. |
| Coaching consumption of mode objectives | SZ-oriented; `ScenarioContext.objective` not LLM-consumed for non-SZ | **Out of default product scope** for FR/ES closure. |

**Remaining verification (default path only):** labeled mini-set that each of the five **intro mode labels** latches correctly in FR and ES (independent of stage). Do **not** expand this P0 into RM/Tower/Clam detector work.

### 5. EN/JA regression

| | |
|--|--|
| **Status** | **Partially verified.** |
| **Why low risk for template-only FR/ES edits** | Language packs are isolated (`vision/language.py`); no cross-language template fallback. Phase 1 EN/JA probe: 105 EN / 90 JA, **0 wrong**. Unit fixtures cover EN/JA intro×5 modes + callouts. |
| **Residual risk** | Shared matcher / probe bounds / lifecycle / fusion changes affect all languages. No automated re-run of the Phase 1 corpus after the Dec FR/ES template commits is recorded in-repo. |
| **Remaining verification** | After any **shared** `game_language` / `match_intro` primitive change: re-run `tools/diagnostics/game_language_validate.py probe` on an EN/JA subset (or compare to Phase 1 hashes). Pure FR/ES crop edits do not require a full EN/JA rewrite. |

### 6. Soft-empty behavior and telemetry consistency

| | |
|--|--|
| **Status** | Plumbing: **Verified**. Snapshot rates: **Verified** for EN/JA through 2026-11-30 dump; FR/ES + post-`7438233` `no_moments`/retries: **Unverified**. |
| **What exists** | Worker path: detect language → analyze → coach-inputs → `coached` / `no_deaths` / `no_moments`. Telemetry requires `game_language ∈ {en,ja,fr,es}` on completed runs; undetermined → `game_language_undetermined` (failed run, no invented language). Unit tests: `tests/test_public_site.py`, `tests/test_public_telemetry.py`, localization independence tests. |
| **What was measured** | Production dump study: [`SOFT_EMPTY_PRODUCTION_RATES.md`](SOFT_EMPTY_PRODUCTION_RATES.md). Language-required EN/JA completed jobs: **0%** soft-empty (all `coached`). Historical soft-empty was `no_deaths` only on pre-language rows. **0** FR/ES completed rows; **0** `no_moments` in dump (outcome split landed 2026-12-02). |
| **Remaining verification** | Live 30d query after `7438233` for `no_moments`, FR/ES, and `attempt > 1` retries. Soft-empty must remain a completed outcome with language set — never a silent failure. |

### 7. End-to-end coaching output

| | |
|--|--|
| **Status** | Wiring: **Partially verified**. Real FR/ES game-language → LLM → public report: **Unverified**. |
| **What exists** | Same public worker path for all game languages. Site locales include fr/es. Report language is independent of game language (tested). |
| **What was measured** | Local `analysis/fr_*` / `es_*` and multilingual baselines stop at vision artifacts. No archived FR/ES coach-inputs / coaching JSON / published report found under `analysis/`. Worker E2E tests mock language; they do not decode FR/ES gameplay through the LLM. |
| **Remaining verification** | One FR + one ES recording with known local deaths: full path (CLI or worker) → archive `game_language`, outcome (`coached` preferred), and report locale. Soft-empty is acceptable only if deaths truly absent or ranking selects none — document which. |

---

## What is already closed enough (do not reopen)

- Fail-closed game-language detection contract (no user-supplied language; exit 4 / `game_language_undetermined`).
- Template directory layout and pack loading for FR/ES core HUD detectors.
- Soft-empty outcome semantics and telemetry schema allowing `fr`/`es`.
- Display-locale FR/ES shipping (separate from vision accuracy).
- EN/JA Phase 1 probe baseline (regression anchor for shared probe changes).
- French stage full suite **25/25** as of 2026-12-01 local report (still confirm after any later stage-template edit).

---

## Minimal closure project (ordered)

Do these only; stop when the matrix above is Verified for default-path items.

1. **ES stage re-probe** on current `calibration/templates/match_intro/es/stages/` (same methodology as `_stage_intro_probe_20261130`). Pass criterion: document pass/fail per stage; fix only failing crops, then re-probe — no pack rewrite.
2. **ES death/Ouch re-score** on D1 labels (or refreshed equivalent) with current `es-ay.png` / splatted / respawn templates. Pass criterion: event-level recall/precision on held-out videos; publish metrics beside D1 (do not claim production until held-out clears agreed floor).
3. **Ready smoke** — one ES + one FR match with intro: Ready positive on `¿Listos?` / FR Ready plate **and** stage+mode latched.
4. **Intro mode mini-set** — one recording (or crop set) per mode × {fr,es} for battle-mode latch only.
5. **E2E** — one FR + one ES full coaching path; archive artifacts + telemetry fields.
6. **Telemetry slice** — soft-empty / coached / undetermined rates by `game_language`.
7. **EN/JA** — only if step 1–4 touched shared probe/matcher code: Phase 1-style probe subset.

Explicit non-goals for this P0: enabling Rainmaker/Tower/Clam detectors, rewriting game-language gates, expanding localization of report prose, deleting diagnostic tools, or reopening sealed coaching experiments.

---

## Pass / fail summary table

| # | Area | FR | ES | Blocks default coaching? |
|---|------|----|----|---------------------------|
| 1 | Death / respawn accuracy | Partial | Unverified (post-sync) | **Yes** (ES) |
| 2 | Ouch / splatted banner | Partial | Partial → Unverified post-fix | **Yes** (ES) |
| 3 | Ready + mode (+ stage) | Stage OK (local 25/25); Ready unverified | Stage weak; Ready unverified | **Yes** (map ink / Ready gate) |
| 4 | Five modes (intro latch only) | Partial | Partial | Medium (mode identity) |
| 4b | RM/Tower/Clam in-match | Out of scope | Out of scope | No for this P0 |
| 5 | EN/JA regression | Partial (anchor exists) | — | Only if shared code changes |
| 6 | Soft-empty + telemetry | Plumbing verified; rates open | same | Ops / product signal |
| 7 | E2E coaching | Unverified | Unverified | **Yes** (proof of path) |
