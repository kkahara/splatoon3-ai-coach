# CRAFT-miss recovery report

**Branch:** `wip/player-detection-map`  
**Date:** 2026-11-18  
**Baseline (frozen):** D1 **B_mapcrop** — **44% recall / 40% precision**  
**Holdout:** sealed  
**Artifact:** `analysis/battlefront_player_markers_b1/craft_miss_recovery_v1/`

## Goal

Recover players the frozen CRAFT path missed, using **independent** triangle + map geometry. CRAFT proximity is supporting evidence only.

## Method

1. Reproduce frozen D1 B_mapcrop on development frames (must hit 44%/40%).
2. List unmatched GT centers (56 FN) and split them into:
   - **CRAFT generation misses** — no CRAFT box within 80 px of the GT tip/estimate
   - **Localization / competition misses** — CRAFT nearby, but baseline still unmatched
3. Scan map-AABB bright triangles; keep tips inside the **stage polygon**.
4. Rank / filter by **shape_score**; optionally tag soft CRAFT proximity (not required).
5. Add only tips that are **not** duplicates of baseline proposals (24 px NMS).
6. Score recoveries against missed GT and fused recall/precision.

Code: `tools/diagnostics/battlefront_player_markers_b1/craft_miss_recovery.py`  
Configs: `craft_miss_recovery_v1_configs.json`  
Tests: `tests/test_craft_miss_recovery.py`

## Miss inventory

| Set | Count |
|---|---:|
| Certain GT centers | 100 |
| Baseline FN | **56** |
| CRAFT generation misses | **36** |
| Localization / competition misses | **20** |

Most misses are true missing nameplate candidates, not tip-search failures next to an existing CRAFT box.

## Results

| Config | Missed recovered | Of which CRAFT-gen | New FP (additive) | Fused recall | Fused precision |
|---|---:|---:|---:|---:|---:|
| baseline | 0 | 0 | 0 | **44.0%** | **40.0%** |
| R shape≥0.00 | 5 | 2 | 126 | 48.0% | 20.3% |
| R shape≥0.50 | 5 | 2 | 68 | 48.0% | 27.0% |
| R shape≥0.65 | 5 | 2 | 41 | 48.0% | 31.8% |
| **R shape≥0.75** | **5** | **2** | **32** | **48.0%** | **33.8%** |
| R shape≥0.83 | 4 | 2 | 24 | 47.0% | 35.3% |
| R shape≥0.00 + soft CRAFT | 3 | 0 | 18 | 46.0% | 36.5% |
| R shape≥0.50 + soft CRAFT | 3 | 0 | 9 | 46.0% | 39.3% |
| **R shape≥0.65 + soft CRAFT** | **3** | **0** | **6** | **46.0%** | **40.4%** |
| R shape≥0.75 + soft CRAFT | 3 | 0 | 6 | 46.0% | 40.4% |
| R shape≥0.83 + soft CRAFT | 2 | 0 | 4 | 45.0% | 40.5% |

## Answers

### How many previously missed players can we recover?

- **At most 5 / 56** FN with independent polygon triangles (shape≥0.75).
- Only **2 / 36** true **CRAFT generation** misses are recovered by that path.
- Soft-CRAFT variants recover **3** FN, all from the localization/competition subset (**0 / 36** generation misses).

Independent triangle search barely reaches players CRAFT never proposed.

### How many false detections do we introduce?

| Config | New additive FP |
|---|---:|
| Best recovery count (shape≥0.75) | **+32** (FP 66→94 fused) |
| Precision-safe soft CRAFT (shape≥0.65) | **+6** |

Recovering a handful of misses without soft CRAFT costs tens of false tips.

### Can we improve recall without destroying precision?

**Smallly, yes — only with soft CRAFT proximity as a filter (still not used to invent candidates).**

| Point | Recall | Precision |
|---|---:|---:|
| Frozen baseline | 44.0% | 40.0% |
| `R_shape_ge_0.65_soft_craft` | **46.0%** | **40.4%** |
| Max-recovery `R_shape_ge_0.75` | 48.0% | 33.8% (precision destroyed) |

`R_shape_ge_0.65_soft_craft` is the only family that gains recall while keeping precision within ~2 pp (here slightly up). It does **not** fix CRAFT generation misses; it mostly rescues tips near existing nameplates the baseline under-used.

## Verdict

1. **Keep frozen D1 B_mapcrop as the default** (44%/40%).
2. Independent triangle + polygon recovery is a **weak** CRAFT-miss fixer (**2/36** generation misses).
3. Optional additive mode `shape≥0.65` + soft CRAFT proximity gives **+2 matched** at **~same precision** (46%/40.4%) — retain only as an optional overlay, not a replacement.
4. Closing the remaining gap still requires **better nameplate / candidate generation**, not more triangle search.

Diagnostics: `craft_miss_recovery_v1/diagnostics/` (red = missed GT, green = additive recovery).
