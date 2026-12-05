# Deprecated configuration cleanup verification

**Date:** 2026-12-05  
**Scope:** Verify audit cleanup candidates; remove only fields proven safe.  
**Production runtime behavior of detectors/fusion:** unchanged (fields were unused or comments-only).

---

## Candidates (from audit §4 / §6)

| Field | Claim | Verdict |
|-------|-------|---------|
| `vision.lifecycle.awaiting_control_absent_min_observations` | Unused; RESPAWNED arms `awaiting_control` directly | **Safe to retire** — removed |
| `vision.map_ink.min_usable_confidence` | Deprecated / never applied to polygon sampling | **Safe to retire** — removed |
| `special_gauge` “off by default” comment | Stale; detector is on in default YAML | **Docs/comment only** — comment fixed; config kept |
| `hud_loss_fallback` | Intentionally dormant | **Do not remove** |
| Rainmaker / Clam / Tower / Review / Alignment / capture / migrations | Product unfinished or history | **Do not remove** |

---

## Evidence checklist

| Check | Result |
|-------|--------|
| Runtime references to `awaiting_control_absent_min_observations` | **None** under `src/`, `tests/`, `tools/`, `configs/` after cleanup (docs mention retirement only) |
| Runtime reads of `MapInkAnalyzerConfig.min_usable_confidence` | **None** — map ink path never consulted it for production sampling (`MAP_INK.md`) |
| Other `min_usable_confidence` fields (timer, death, …) | **Retained** — still used by detectors/fusion |
| Operator tooling | VMV lifecycle defaults + explain label updated to match plate-end arming |
| Migrations | N/A (YAML schema, not Postgres) |
| Tests | Dropped dead kwargs/assignments; `tests/test_vision_lifecycle.py` + `tests/test_vision_a1_calibration_window.py` **53 passed** |
| Backward compatibility | Pydantic v2 default `extra` ignore: leftover keys in old operator YAMLs **load successfully** (validated with temp YAML containing both retired keys) |
| Default + player_count_validate YAML | Retired keys removed; `load_config(configs/default.yaml)` OK |

---

## Files touched (cleanup only)

- `src/splatoon3_ai_coach/config/models.py` — drop two fields  
- `configs/default.yaml`, `configs/player_count_validate.yaml` — drop keys; fix special_gauge comment; clarify map_ink enabled comment  
- `src/splatoon3_ai_coach/vision/MAP_INK.md`, `docs/follow-ups/POLYGON_REGISTRATION_IMPLEMENTATION.md` — document removal  
- `tests/test_vision_lifecycle.py`, `tests/test_vision_a1_calibration_window.py`  
- `tools/vision_manifest_viewer/{loader,explain}.py`

**Not touched:** Rainmaker, Clam, Tower, Review, Alignment, top-down research, `hud_loss_fallback`, migrations.

---

## Completion decision

| | |
|--|--|
| **Task** | Verify cleanup candidates; remove only fields proven safe. |
| **Decision** | **Complete.** Both named dead fields **retired**; stale special_gauge comment fixed; intentionally dormant / unfinished surfaces left alone. |
| **Production coaching/analyze semantics** | **Unchanged** (no fusion/detector policy change). |
| **Commit** | Left for operator approval (local working tree). |
