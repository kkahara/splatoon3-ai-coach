# Player detection baseline (top-down / hop-down map)

**Worktree:** `/Users/kenjikahara/splatoon3-ai-coach-player-detection`  
**Branch:** `wip/player-detection-map` @ `0cfd259`  
**Baseline date:** 2026-11-18  
**Scope:** inspection / research only. No production detector, fusion, ScenarioContext, or CoachInput consumer.

This document freezes the pre-change inventory and reproducible measurements for the next CRAFT-anchored geometric experiment. Annotation definitions and the 24 px match rule are unchanged.

---

## Environment check

| Check | Result |
|---|---|
| Working directory | `…/splatoon3-ai-coach-player-detection` |
| Branch | `wip/player-detection-map` |
| HEAD | `0cfd259` (from `main`) |
| Main worktree | untouched |
| Study artifacts | Restored into this worktree’s `analysis/` from the main checkout’s existing analysis tree **without overwriting** files already present here |

---

## Shared dataset and evaluation protocol

| Item | Value |
|---|---|
| Recording | Scorch Gorge M08 `en_review_topdown_RJIG-LYDA-ASPU-VCHF_2026-10-24 14-09-38.mov` |
| Recording SHA-256 | `640368895f93ac129beb93025b81d24c5eb740137b310922ad87dbee5ff3aaaf` |
| Stage | `scorch_gorge`; polygon SHA `4da7193f…0f6f` |
| Development centers | 14 annotated frames (30–270 s, excluding holdout); **100** human centers |
| Nameplate boxes | Frames 120 / 130 / 145 s (`m08_f07200`, `m08_f07800`, `m08_f08700`); **22** complete human nameplates |
| Temporal holdout (**sealed**) | 150 / 160 s (`m08_f09000`, `m08_f09600`) — do not tune against |
| Match rule (player centers) | Inclusive **24 px** one-to-one nearest-first in 1920×1080 source pixels (`LOCALIZATION_TOLERANCE_PX`) |
| Nameplate match rule (this baseline) | Axis-aligned IoU, greedy one-to-one; reported at IoU ≥ 0.3 unless noted |
| Reserved recordings | `inventory_diagnostic_recordings.py` → `candidate_reserved_evaluation` — do not decode for tuning |

---

## Detector / experiment inventory

### 1. B1 — compact team-color blobs

| Field | Detail |
|---|---|
| Attempt | HSV team-color components inside registered polygon; human centers |
| Location | `build_study.py`, `review_server.py`, `review.html`; `raw_detector_outputs.json` |
| Dataset / eval | 14 development frames; 24 px center match |
| Measured | **35/100** recall (35.0%); precision-like **2.6%** (35/1352); mean loc **17.4** px on matches (`EVALUATION.md`) |
| Reusable? | **Partial** — human centers, registration, match protocol. Color blobs are a weak prior for nameplate→tip chains |
| Limits | Massive ink/UI FPs; no occlusion mask; scores uncalibrated |

### 2. B2 — triangle + nameplate-layout structure detector

| Field | Detail |
|---|---|
| Attempt | Bright low-chroma downward triangles + horizontal glyph layout above tip; optional team hue |
| Location | `structure_detector.py` (`detect_structure_markers`, `StructureProposal`); `structure_v1/proposals.json` |
| Dataset / eval | Same 14 development frames vs saved centers |
| Measured | **25/100** recall (25.0%); precision **16.8%**; mean loc **5.14** px; team known **17/19** (89.5%) (`STRUCTURE_PROTOTYPE_RESULTS.md`) |
| Reusable? | **Yes** for constrained tip search + layout score + optional team vote after a nameplate anchor |
| Limits | Brittle shape gates; 75% miss; development-informed design |

### 3. Holdout structure score (frozen; already revealed)

| Field | Detail |
|---|---|
| Attempt | Unchanged structure detector on 150/160 s |
| Location | `build_holdout_structure_proposals.py`, `evaluate_marker_conditions.py` |
| Measured | Dev subset 120/130/145 s: **1/19** recall; historical holdout: **3/13** recall (`marker_evaluation_v1/results.json`). Status: previously revealed — **not** an independent sealed score |
| Reusable? | **Partial** — procedure only; do not retune on these numbers |
| Limits | Small N; holdout already examined |

### 4. Triangle recovery cascade

| Field | Detail |
|---|---|
| Attempt | Ablate `raw → shape_scale → stage_polygon → nameplate_context` |
| Location | `triangle_recovery_experiment.py`, `trace_marker_gates.py`, `marker_diagnosis_server.py`, VMV `MarkerDiagnosis.jsx` |
| Measured | Development: raw covers **19/19** humans but **10,070** candidates; after `shape_scale` covered **1** (lost **18**). Holdout: raw **13/13** → shape **3** → polygon/nameplate **1** (`triangle_recovery_v1/results.json`) |
| Reusable? | **Yes** — proves shape/scale gate is the main geometric recall killer |
| Limits | Raw is extremely noisy; MarkerDiagnosis not wired into `App.jsx` |

### 5. DBNet nameplate regions

| Field | Detail |
|---|---|
| Attempt | OpenCV DBNet TD500 ResNet-18 text regions (no OCR) |
| Location | `run_text_model_investigation.py`; `text_roster_investigation/dbnet_text_regions.json` |
| Measured (historical + reproduced) | Qualitative HUD/notification FPs. **Reproduced IoU≥0.3 vs 22 nameplates: 2/22** (matches prior table) |
| Reusable? | **Partial** — text-region idea; prefer CRAFT for short/multilingual labels |
| Limits | Weights external; many UI text boxes |

### 6. CRAFT nameplate probe

| Field | Detail |
|---|---|
| Attempt | Pretrained CRAFT MLT ONNX → text-shaped boxes on 120/130/145 s |
| Location | `run_craft_nameplate_probe.py` (`craft_regions`); artifact `craft_nameplate_regions.json` |
| Parameters | text 0.7, low_text 0.4, link 0.4, long side 1280 |
| Measured | **61** regions (22/21/18). **Reproduced IoU≥0.3 vs 22 nameplates: 11/22** (matches prior table). IoU≥0.1: 13/22 |
| Reusable? | **Yes — primary Stage A candidate generator** |
| Limits | Needs external ONNX; regions ≠ player names; no OCR; permissive thresholds not yet swept |

### 7. Human nameplate rectangles

| Field | Detail |
|---|---|
| Attempt | Annotate name-text boxes (style tags, no transcription) |
| Location | `nameplate_annotations/*.json`; UI `nameplate_review.html` |
| Measured | 22 complete boxes on 3 frames (used for CRAFT/DBNet IoU above) |
| Reusable? | **Yes** — GT for nameplate recall |
| Limits | `review_server.py` currently **lacks** `/api/nameplate-*` routes expected by the HTML |

### 8–9. Weapon templates (clean / HUD / map-derived)

| Field | Detail |
|---|---|
| Attempt | Clean Leanny PNGs vs raw HUD vs map-derived templates |
| Location | `build_clean_weapon_*.py`, `build_map_weapon_template_step3.py`, `docs/evidence/CLEAN_WEAPON_TEMPLATE_FEASIBILITY_PLAN.md`; `analysis/battlefront_clean_weapon_templates_v1/` |
| Measured | Original/raw HUD-like **6/36** or **5/36**; clean PNG **2/36**; edges **0/36**; background-reduced often empty (`STEP2` / step3 automatic metrics) |
| Reusable? | **Partial** — optional corroboration near a CRAFT box; **not** required for a valid player |
| Limits | Failed as standalone position proof under tested settings |

### 10. Recording inventory

| Field | Detail |
|---|---|
| Attempt | Partition top-down recordings; reserve evaluation set |
| Location | `inventory_diagnostic_recordings.py` |
| Reusable? | **Yes** for multi-recording holdout design |
| Limits | Possible Cyrillic `Н` typo in one code |

---

## Output schemas (current)

| Name | Status |
|---|---|
| `PlayerObservation` | **Does not exist** yet |
| B1 candidate dict | Implemented (`center_px`, `map_xy`, …) |
| `StructureProposal` | Implemented (research) |
| Minimal hypothesis JSON | **Proposed** in clean-weapon plan §4 (`estimated_position`, evidence fields, unknown team/identity) |
| Production | `MapObservation` = ink only; capture `top_down` = no CV |

---

## Reproduction commands

```bash
cd /Users/kenjikahara/splatoon3-ai-coach-player-detection
source /Users/kenjikahara/splatoon3-ai-coach/.venv/bin/activate
export PYTHONPATH="tools:tests:${PYTHONPATH:-}"

# Review UI (B1 comparison + text-roster page)
python -m tools.diagnostics.battlefront_player_markers_b1.review_server --port 8776

# CRAFT (requires local ONNX weights)
python -m tools.diagnostics.battlefront_player_markers_b1.run_craft_nameplate_probe \
  --model /path/to/craft_mlt_25k.onnx

# Structure / holdout / triangle cascade (need working imports; see blockers)
python -m tools.diagnostics.battlefront_player_markers_b1.structure_detector
python -m tools.diagnostics.battlefront_player_markers_b1.evaluate_marker_conditions
python -m tools.diagnostics.battlefront_player_markers_b1.triangle_recovery_experiment

# Tests
pytest tests/test_battlefront_player_markers_b1.py \
  tests/test_triangle_recovery_experiment.py \
  tests/test_marker_diagnosis_triangle_review_api.py -q
```

### Baseline test run (2026-11-18)

| Suite | Result |
|---|---|
| `test_marker_diagnosis_triangle_review_api.py` | **3 passed** |
| `test_battlefront_player_markers_b1.py` | **4 passed, 1 failed** — `test_review_queue_selects_clear_dev_frame_and_preserves_pins` expects a smaller pin set than current `review_queue_v2.json` (queue grew; test not updated) |
| `test_triangle_recovery_experiment.py` | **Collection error** — `structure_detector` imports `_annotation_matches_source` from `review_server`, but that symbol is **missing** in the current `review_server.py` |

### Dependency / wiring blockers

1. **CRAFT ONNX weights** not in repo or local cache searched at baseline time — CRAFT metrics below use the **saved** `craft_nameplate_regions.json`, not a fresh inference.
2. **`_annotation_matches_source` missing** breaks structure/triangle runners until restored (small helper; do not redesign review_server).
3. Many HTML review pages expect APIs not present in current `review_server.py` (nameplate / structure / clean-weapon / map-weapon).
4. MarkerDiagnosis UI is not registered in `web/vmv/src/App.jsx`.

---

## Historical results (context) vs reproduced

| Experiment | Historical (instructions) | Reproduced this baseline |
|---|---:|---:|
| DBNet nameplate | 2/22 | **2/22** @ IoU≥0.3 |
| CRAFT nameplate | 11/22 | **11/22** @ IoU≥0.3 (saved CRAFT artifact) |
| Triangle development | 1/19 | **1/19** (`marker_evaluation_v1` development) |
| Triangle historical holdout | 3/13 | **3/13** (already revealed; sealed for tuning) |
| Triangle structural matching (14-frame) | 25/100 | **25/100** (`structure_v1`) |
| Original / raw-like weapon templates | 6/36 | Documented in clean-weapon study artifacts |
| Clean PNG weapon templates | 2/36 | Documented |
| Grayscale edge templates | 0/36 | Documented |
| Team classification (matched structure) | 17/19 | **17/19** |

**Hypothesis retained:** when a triangle is found, localization is already tight (≈5 px). Bottlenecks are **candidate generation** and **visual recognition gates**, not tip geometry.

---

## Evaluation limitations (do not paper over)

- Point annotations lack per-pixel occlusion masks; fully covered players are not separately labeled in the 100-center set.
- Unmatched proposals are geometric non-matches, not verified non-player objects.
- Structure / CRAFT designs were informed by the same development recording.
- Holdout structure scores are previously revealed.
- No `PlayerObservation` production schema yet; keep research outputs under `analysis/`.

---

## Next experiment (planned; not started in this baseline)

**CRAFT-anchored geometric detection** with a three-way comparison on identical development frames/annotations:

- **A:** CRAFT alone → position from nameplate geometry  
- **B:** CRAFT + constrained triangle/layout confirmation  
- **C:** B + lightweight nearest-neighbor temporal association  

Holdout remains sealed. Weapon/team cues optional. No YOLO / DeepSORT / Kalman / Hungarian in this round.
