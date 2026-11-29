# CRAFT-anchored geometric detection — experiment report

**Worktree:** `/Users/kenjikahara/splatoon3-ai-coach-player-detection`  
**Branch:** `wip/player-detection-map`  
**Date:** 2026-11-18  
**Primary artifact:** `analysis/battlefront_player_markers_b1/craft_geometric_abc_v1/results.json`  
**Baseline:** `PLAYER_DETECTION_BASELINE.md`

Holdout (150s / 160s) was not used for tuning. No production, R2, or coaching code was changed.

---

## What was implemented

| Piece | Location |
|---|---|
| Import fix `_annotation_matches_source` | `tools/diagnostics/battlefront_player_markers_b1/review_server.py` |
| CRAFT A/B/C detector + eval | `tools/diagnostics/battlefront_player_markers_b1/craft_geometric_detector.py` |
| `PlayerObservation` research schema | same module (position, confidence, evidence, timestamp, optional tip/team) |
| Regression tests | `tests/test_craft_geometric_detector.py` (5 tests) |
| CRAFT ONNX (local, not committed) | `models/craft.onnx` (HF `KvaytG/craft-mlt-25k-onnx`; different SHA from the earlier saved probe model) |

**Stage A:** permissive CRAFT regions, filtered to stage polygon; position = nameplate bottom-center + 22 px down.  
**Stage B:** for each nameplate, constrained triangle search below the box; tip replaces the offset when found; team hue is optional.  
**Stage C:** nearest-neighbor association across consecutive annotated frames (max 45 px/s, max 15 s gap); keep only temporally linked detections.

---

## Three-way comparison (primary run)

Parameters: `text_threshold=0.5`, `low_text=0.3`, `link=0.3`.  
Dataset: **14** completed development frames, **100** clear human centers, **24 px** match rule. Runtime ≈ **28 s**.

| Config | Recall | Precision | Matched | FP | Missed | Mean loc error (matched) |
|---|---:|---:|---:|---:|---:|---:|
| **A** CRAFT alone | **37.0%** | 33.0% | 37 | 75 | 63 | 8.50 px |
| **B** CRAFT + geometry | **42.0%** | **37.5%** | **42** | 70 | 58 | **7.00 px** |
| **C** B + temporal filter | 34.0% | 36.2% | 34 | 60 | 66 | 6.93 px |

### Evidence (config B)

- 112 nameplate candidates after map filter (~6–9 / frame)
- **39 / 112** also found a triangle tip
- **28 / 112** carried a known team-color vote

### Context vs prior baselines (same 14-frame / 24 px protocol where applicable)

| Prior | Recall | Precision-like | Notes |
|---|---:|---:|---|
| B1 color blobs | 35.0% | 2.6% | 1,352 proposals |
| B2 structure-only | 25.0% | 16.8% | mean loc 5.14 px on matches |
| **This B** | **42.0%** | **37.5%** | 112 proposals; mean loc 7.00 px |

---

## Sensitivity (not used for declared winner)

Lower CRAFT gates (`text=0.4`, `low=0.25`, `link=0.25`) →  
`results_text0p4.json`: **B recall 47.0% / precision 40.9%** (47/100).  
Still well below the 80% / 90% engineering targets. Shows Stage A recall remains the main ceiling.

---

## Answers to the success criteria

### Which configuration performed best?

**B (CRAFT + geometric confirmation).** It improved recall and precision over A, and beat B1/B2 on the same development center protocol with far fewer proposals than B1.

### Was ~80% recall achieved?

**No.** Best primary recall **42%** (sensitivity **47%**).

### Was ~90% precision achieved?

**No.** Best primary precision **37.5%** (sensitivity **40.9%**).

### Which visual cues contributed most?

1. **CRAFT nameplates** — necessary candidate generator; without them there is no Stage A/B.  
2. **Constrained triangles** — present on ~35% of candidates; account for A→B gains (+5 matched centers, better localization when tip is used).  
3. **Team color** — optional corroboration only; not required for a hit.  
4. **Temporal (sparse annotated timeline)** — **hurt** recall: multi-second gaps between development frames make nearest-neighbor confirmation discard true singles.

### Where detections still fail

- **120 s** notification frame: **0** matches (overlay still blocks usable nameplates / tips).  
- Many players with weak/occluded labels never enter the CRAFT set (≈6–9 map boxes vs up to 8 players plus HUD leakage still after polygon filter).  
- Remaining FPs are mostly non-name text that maps inside the stage polygon or nameplates whose offset/tip miss the human center by >24 px.  
- Config C cannot bridge short gameplay motion on a **10–60 s** annotated cadence.

### Is more sophisticated tracking justified?

**Not yet as the next step.** Sparse labeled times do not support DeepSORT/Kalman/Hungarian evaluation. First need either denser frame sampling for temporal study, or higher single-frame recall/precision from Stage A/B. Tracking would mostly amplify whatever Stage B already gets wrong.

---

## Recommended next experiment

1. **Raise CRAFT nameplate recall on-map** without flooding HUD: map-only ROI crop before CRAFT, notification mask, and a small threshold/scale grid on development only (holdout sealed).  
2. **Loosen triangle geometry only inside the CRAFT-anchored ROI** (recovery cascade showed raw tips cover humans; shape_scale was the killer globally — local search may tolerate weaker shapes).  
3. **Add visibility tags** (nameplate / triangle / occluded) on a fresh development revision so fully occluded players are scored separately.  
4. Only after single-frame B ≥ ~60% recall with ≥ ~70% precision, collect a **1 Hz** clip around a few fights and re-test simple temporal association.

---

## Tests run

```text
pytest tests/test_craft_geometric_detector.py \
       tests/test_triangle_recovery_experiment.py \
       tests/test_marker_diagnosis_triangle_review_api.py -q
# 11 passed
```

Reproduce primary run:

```bash
cd /Users/kenjikahara/splatoon3-ai-coach-player-detection
source /Users/kenjikahara/splatoon3-ai-coach/.venv/bin/activate
export PYTHONPATH=tools:tests
python -m tools.diagnostics.battlefront_player_markers_b1.craft_geometric_detector \
  --model models/craft.onnx \
  --out analysis/battlefront_player_markers_b1/craft_geometric_abc_v1/results_rerun.json
```

---

## Definition of success (this round)

We have a **reproducible** CRAFT-anchored detector and a fair A/B/C comparison. Geometry helps; the **80% / 90% targets are not met**, with reliable evidence that **nameplate candidate recall** and **overlay/occlusion**, not tip localization or fancy tracking, are the binding constraints.
