# Feature status register

**Canonical register** for what is shipped, opt-in, experimental, operator-ready,
research, frozen, or retired on `main`. Detailed inventories stay in linked
docs; this file is the index.

**Tree reference:** `main` @ `7438233` (+ local verified config cleanup / these
engineering docs).  
**Parent audit:** [`MAIN_BRANCH_FEATURE_COMPLETION_AUDIT.md`](MAIN_BRANCH_FEATURE_COMPLETION_AUDIT.md).

**Production definition:** default `configs/default.yaml` + public-site worker  
`analyze → coach-inputs → coach-prototype` (+ publication/telemetry).  
Existence in the repo ≠ production.

---

## Status vocabulary

| Status | Meaning |
|--------|---------|
| **production** | On the default path with consumers; safe to treat as shipped |
| **opt-in** | Implemented and registered; not in default `enabled_detectors` / defaults off |
| **experimental** | Collection or prototype path; not a production contract |
| **operator-ready** | CLI/ops path complete; **not** consumed by ScenarioContext / CoachInput |
| **research** | Separate branch or study; not production backlog |
| **frozen** | Contract or research lane locked; changes need a new version / explicit unfreeze |
| **retired** | Removed from schema/runtime; leftover config keys ignored if any |

Do not invent Scenario / CoachInput consumers for opt-in or operator-ready
features without an explicit allowlist assignment.

---

## Register

| Feature | Status | Notes | Next milestone (if unfinished) | Links |
|---------|--------|-------|--------------------------------|-------|
| Core HUD detectors (`timer`, `death`, `splat`, `respawn`, `active_gameplay`, `map_overlay`, `player_count`, `special_gauge`, `match_intro`, `ready`, `low_ink`) | **production** | Default `enabled_detectors` | — | `configs/default.yaml` |
| Splat Zones `score` + `zone_control` → coaching facts | **production** | Baseline ranked mode path | — | audit §3.8 |
| Overlay map ink (Lane A) | **production** | `map_ink.enabled`; gated on stage identity; not an `enabled_detectors` entry | — | `vision/MAP_INK.md` |
| MATCH_END `clock_zero` + domain truncation | **production** | Authoritative regulation end | — | `vision/match_end.py` |
| Game-language probe (`en`/`ja`/`fr`/`es`) | **production** | Fail-closed; no supplied language | FR/ES characterization closure | [`FR_ES_PRODUCTION_READINESS_CLOSURE.md`](FR_ES_PRODUCTION_READINESS_CLOSURE.md) |
| Soft-empty outcomes (`no_deaths`, `no_moments`) | **production** | Completed submissions, not failures | Post-`7438233` live rate refresh | [`SOFT_EMPTY_PRODUCTION_RATES.md`](SOFT_EMPTY_PRODUCTION_RATES.md) |
| Public site worker + EN/JA/ES/FR display locales | **production** | Report locale ≠ game language | — | `tools/public_site/` |
| Timeline capture **v1** | **production** + **frozen** | Tag `timeline-capture-v1-frozen` | Gameplay capture quality contract = separate | `capture/CAPTURE_CONTRACT.md` |
| MATCH_END `hud_loss_fallback` | **opt-in** | Default **off**; bare enable forbidden | Only behind FINISH-gated policy | [`MATCH_END_OT_FINISH_DECISION.md`](MATCH_END_OT_FINISH_DECISION.md) |
| MATCH_END `confirmation=finish_screen` | **opt-in** / stub | Field only; no detector | Design done; sensing only if funded | same |
| Rainmaker score / possession / checkpoint | **opt-in** | ScenarioContext `objective`; **no** LLM allowlist | Held-out freeze → enable → CoachInput allowlist | [`RAINMAKER_VS_MATCH_END_FOLLOWUP.md`](RAINMAKER_VS_MATCH_END_FOLLOWUP.md) |
| Clam Blitz score / basket | **opt-in** | Basket team attribution gap; no coach consumer | Score survey re-run; basket limitation doc or fix | audit §3.2 |
| Tower Control HUD | **opt-in** | Checkpoint/marker not production-fused; no coach consumer | EN held-out message/pod metrics | audit §3.3 |
| `report_advice_family_cap` / claim-pattern experiment flags | **experimental** | Annotations only; must not rewrite model output | Keep off in prod unless product asks | coach prototype CLI |
| Capture `top_down` collection | **experimental** | Declared playback rate; no CV; no contract | Lane B research only | `CAPTURE_CONTRACT.md` |
| Review timeline / special-facts / evidence pack | **operator-ready** | Inclusion ≠ consumption | Alignment PASS + explicit consumer allowlist | `review/*` contracts |
| Review ↔ gameplay alignment CLI | **operator-ready** | Held-out **FAIL** | Method revision + new held-out gate | `alignment/ALIGNMENT_CONTRACT.md` |
| Capture packages + `review-import` orchestration | **operator-ready** | Provenance; does not change analyze | Keep; gameplay-capture-v1 draft later | capture docs |
| `s3-coach extract` JPEG dumps | **operator-ready** | Not analyze prerequisite | — | `extraction/` |
| Top-down map ink / battlefront (Lane B) | **research** | Branch `wip/topdown-map-ink-battlefront` | Ink GT / research gates — do not merge as prod | audit §8 |
| Top-down player detection (Lane C) | **research** + **frozen** | Branch `wip/player-detection-map` | Preserve only; do not reopen | audit §8 |
| SPECIAL_USE timing lane | **frozen** | Tag `special-use-timing-frozen` | No semantic change without new lane | `review/SPECIAL_USE_FUSION.md` |
| Scenario ownership grouping | **frozen** | `analysis/scenarios.py` ownership rules | Extend ScenarioContext facts only per AGENTS.md | AGENTS.md |
| `lifecycle.awaiting_control_absent_min_observations` | **retired** | Removed from schema + default YAML; leftover keys ignored | — | config cleanup 2026-12 |
| `vision.map_ink.min_usable_confidence` | **retired** | Never applied to polygon sampling; removed | — | `vision/MAP_INK.md` |

---

## Unfinished → next milestone (summary)

| Track | Next milestone | Priority class |
|-------|----------------|----------------|
| FR/ES vision closure | Ordered steps in FR/ES closure doc (ES stage re-probe → death → Ready → E2E) | P0 |
| Soft-empty monitoring | Live 30d query after `7438233` (FR/ES + `no_moments` + retries) | P0 |
| MATCH_END OT/KO | Spike **done** (keep A, reject bare `hud_loss`); sensing only if funded | P0 spike done / M if build |
| Rainmaker → coaching | Held-out metrics + enablement + CoachInput/LLM allowlist | P1 |
| Clam / Tower | Validation then consumer; do not parallelize with Rainmaker | P1 |
| Alignment → Review bridge | New method + held-out PASS before any CoachInput allowlist | P2 |
| Capture gameplay quality | Draft `gameplay-capture-v1` characterization | P2 |
| Lane B / C | Remain research / frozen; **unchanged** by this register | R |

**Explicit non-goals while working the rows above:** merge research branches; enable Rainmaker/Clam/Tower without held-out + consumer; enable bare `hud_loss`; consume Review/Alignment into coaching; change frozen timeline / SPECIAL_USE / Scenario ownership contracts.

---

## Related docs

| Doc | Role |
|-----|------|
| [`MAIN_BRANCH_FEATURE_COMPLETION_AUDIT.md`](MAIN_BRANCH_FEATURE_COMPLETION_AUDIT.md) | Full inventory + roadmap |
| [`FR_ES_PRODUCTION_READINESS_CLOSURE.md`](FR_ES_PRODUCTION_READINESS_CLOSURE.md) | FR/ES closure matrix |
| [`RAINMAKER_VS_MATCH_END_FOLLOWUP.md`](RAINMAKER_VS_MATCH_END_FOLLOWUP.md) | Rainmaker vs FINISH independence |
| [`SOFT_EMPTY_PRODUCTION_RATES.md`](SOFT_EMPTY_PRODUCTION_RATES.md) | Soft-empty telemetry slice |
| [`MATCH_END_OT_FINISH_DECISION.md`](MATCH_END_OT_FINISH_DECISION.md) | OT/FINISH policy decision |
| [`CONFIG_CLEANUP_VERIFICATION.md`](CONFIG_CLEANUP_VERIFICATION.md) | Retired field verification |

Update this register when a feature changes status; do not duplicate long metrics tables here.
