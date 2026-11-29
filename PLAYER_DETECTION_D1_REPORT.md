# D1 report — map-cropped CRAFT

**Branch:** `wip/player-detection-map`  
**Date:** 2026-11-18  
**Holdout:** sealed (not used)

## Method

Run CRAFT on the **axis-aligned crop** of the reviewed map screenshot quad (`registration.screenshot_points`), then map boxes back to full-frame coordinates. Same development labels and **24 px** match rule as the ABC baseline.

| Artifact | Setting |
|---|---|
| `craft_d1_mapcrop_v1/results.json` | Crop + **black outside-quad mask** (ablation) |
| `craft_d1_mapcrop_v1/results_nomask.json` | Crop, no mask |
| `craft_d1_mapcrop_v1/results_declared.json` | **Declared D1:** crop, no mask, `max_side=1280` |
| `craft_d1_mapcrop_v1/results_hires1920.json` | Crop, no mask, `max_side=1920` |
| `craft_d1_mapcrop_v1/results_pad64.json` | Crop + mask + pad 64 (ablation) |

Code: `tools/diagnostics/battlefront_player_markers_b1/craft_d1_mapcrop.py`

## Results (14 frames, 100 centers)

| Config | Recall | Precision | Matched | Props |
|---|---:|---:|---:|---:|
| A_full (baseline) | 37.0% | 33.0% | 37 | 112 |
| **A_mapcrop (declared)** | **37.0%** | **33.6%** | **37** | 110 |
| B_full (baseline) | 42.0% | 37.5% | 42 | 112 |
| **B_mapcrop (declared)** | **44.0%** | **40.0%** | **44** | 110 |
| A/B mapcrop + hard mask | 7–9% | 12–16% | 7–9 | ~56 |
| A/B mapcrop hires 1920 | 35–41% | 29–35% | 35–41 | 119 |

## Findings

1. **Hard outside-quad masking destroys candidates** (recall collapses to ~7–9%). Do not use it.
2. **AABB map crop without masking** is safe: A is unchanged; B gains a small, reproducible lift (**+2 matched**, precision **37.5% → 40.0%**).
3. Polygon filtering after full-frame CRAFT already removed most HUD text, so crop alone does not unlock a large new nameplate set (~110 vs 112 regions).
4. Raising crop CRAFT `max_side` to 1920 did **not** help; it added FPs.

## D1 verdict

D1 delivers a **small, real B improvement** and a clear negative result on hard masking. It does **not** move us near the 80% recall target. Candidate generation remains the bottleneck; pure spatial cropping of this recording is insufficient.

## Next

Proceed to **D2 (expanded geometric search)** on top of declared map-crop candidates (or full-frame candidates — nearly equivalent). Keep mask-outside-quad off.
