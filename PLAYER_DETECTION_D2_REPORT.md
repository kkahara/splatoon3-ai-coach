# D2 report — expanded geometric triangle search

**Branch:** `wip/player-detection-map`  
**Date:** 2026-11-18  
**Holdout:** sealed (not used)  
**Temporal filtering:** off

## Method

Same development labels and **24 px** 1:1 match rule as D1. Candidates are **AABB map-cropped CRAFT** with hard outside-quad mask **off** and `max_side=1280` (declared D1). For each nameplate box, a coordinate-relative ROI below the box searches for a downward triangle tip; missing tips fall back to the nameplate-derived estimate.

| Artifact | Path |
|---|---|
| Results JSON | `analysis/battlefront_player_markers_b1/craft_d2_geometry_v1/results.json` |
| Versioned configs | `tools/diagnostics/.../craft_d2_geometry_v1_configs.json` |
| Diagnostics | `analysis/.../craft_d2_geometry_v1/diagnostics/` |
| Code | `tools/diagnostics/battlefront_player_markers_b1/craft_d2_geometry.py` |
| Tests | `tests/test_craft_d2_geometry.py` |

Ablations change **one major geometric factor at a time** where possible. Confidence thresholds were **not** globally lowered.

| Config | Change |
|---|---|
| **A_d1_baseline** | Exact D1 B path (`detect_craft_geometric`): `x_pad=48`, `y_below=72`, baseline shape |
| **B_expand_vertical** | Same width; `y_below` 72 → **120** |
| **C_expand_vertical_horizontal** | `x_pad` 48 → **80**, `y_above` 4 → 6, `y_below=120` |
| **D_expand_relaxed_shape** | C window + wider size / aspect / epsilon + quad approx |
| **E_best_with_team** | Best of A–D; team color recorded when known |
| **E_best_without_team** | Same geometry; team evidence omitted from observation |
| **E_best_require_team** | Same geometry; reject tips without a team-color vote |

## Baseline reproduction

A must equal declared D1 **B_mapcrop**:

| Metric | D1 declared | D2 A |
|---|---:|---:|
| Recall | 44.0% | **44.0%** |
| Precision | 40.0% | **40.0%** |
| Matched / props | 44 / 110 | 44 / 110 |

Evaluation protocol unchanged.

## Results (14 frames, 100 centers)

| Config | Recall | Precision | TP | FP | FN | Tri confirm rate | Loc err median (px) | Runtime / frame (med) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **A_d1_baseline** | **44.0%** | **40.0%** | **44** | **66** | **56** | 0.318 | 6.63 | 0.011 s |
| B_expand_vertical | 41.0% | 37.3% | 41 | 69 | 59 | 0.345 | 6.35 | 0.012 s |
| C_expand_V+H | 35.0% | 31.8% | 35 | 75 | 65 | 0.455 | 6.92 | 0.012 s |
| D_relaxed_shape | 39.0% | 35.5% | 39 | 71 | 61 | 0.664 | 8.06 | 0.012 s |
| E_best_with_team | 44.0% | 40.0% | 44 | 66 | 56 | 0.318 | 6.63 | 0.011 s |
| E_best_without_team | 44.0% | 40.0% | 44 | 66 | 56 | 0.318 | 6.63 | 0.012 s |
| E_best_require_team | 43.0% | 39.1% | 43 | 67 | 57 | 0.218 | 6.92 | 0.011 s |

CRAFT candidates: **110** total across frames (same D1 map-crop set). Wall time for the full ablation run: ~17 s (CRAFT cached once).

## Findings

1. **Expanded search hurts.** Deeper vertical search alone drops matched 44 → 41. Wider+deeper drops further to 35. Confirmation rate rises while recall/precision fall — more wrong tips attach to nameplates.
2. **Relaxed shape does not recover the loss.** D confirms triangles on 66% of nameplates but median localization error worsens (6.6 → 8.1 px) and matched stays below A.
3. **Team evidence is not a lever here.** With/without team labels is identical for match metrics (team never gates B). Requiring team rejects some tips and slightly hurts recall.
4. **Geometry is not the ceiling.** With identical CRAFT candidates, the D1 window already finds the useful tips; expanding the ROI mostly adds false associations.

## D2 verdict / decision gate

**Do not retain expanded geometric search.** Keep **A / D1 B_mapcrop** as the working geometry (`x_pad=48`, `y_below=72`, baseline shape).

Recall remains **near 44%** under identical evaluation conditions. Further triangle-window tuning is not worthwhile.

**Next bottleneck (for approval, not auto-started):** candidate generation — missing or weak CRAFT nameplates, not tip-search geometry. Do **not** proceed to D3 without approval.
