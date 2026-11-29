# Independent-evidence investigation

**Branch:** `wip/player-detection-map`  
**Date:** 2026-11-18  
**Frozen operating point:** D1 **B_mapcrop** — **44% recall / 40% precision** (unchanged; not overwritten)  
**Holdout:** sealed  
**Artifact:** `analysis/battlefront_player_markers_b1/independent_evidence_v1/`

## Questions

1. Can we detect player triangles **without** CRAFT nameplates first?
2. Can known **map geometry** reduce false detections?
3. What **visual characteristics** separate real markers from map decorations?
4. Can we **combine** triangles, nameplates, and weapons as independent evidence?

## Method

Same development set and **24 px** match rule as D1/D2. Map-cropped CRAFT with hard mask off. No temporal filter. Frozen reference re-runs exact `detect_craft_geometric` on D1 map-crop candidates and must reproduce 44%/40%.

| Config | Meaning |
|---|---|
| `frozen_d1_b_mapcrop_44` | Retained CRAFT→optional tip path |
| `T_*` | Direct triangle scan (no CRAFT required to emit a tip) |
| `F_union_*` | Soft union of frozen CRAFT-B with direct tips (NMS 24) |
| `F_dual_evidence_only` | Keep CRAFT-B only with tip or nearby direct tip |
| `F_craft_require_weapon_3frames` | Soft weapon corroboration on 3 prior proposal frames |

Code: `tools/diagnostics/battlefront_player_markers_b1/independent_evidence_investigation.py`  
Tests: `tests/test_independent_evidence_investigation.py`

## Results

| Config | Recall | Precision | TP | FP | FN |
|---|---:|---:|---:|---:|---:|
| **frozen_d1_b_mapcrop_44** | **44.0%** | **40.0%** | **44** | **66** | **56** |
| T_full_shape | 38.0% | 11.0% | 38 | 309 | 62 |
| T_full_shape_polygon | 25.0% | 15.3% | 25 | 138 | 75 |
| T_aabb_shape_polygon | 25.0% | 15.3% | 25 | 138 | 75 |
| T_aabb + layout (structure-like) | 25.0% | 16.8% | 25 | 124 | 75 |
| T_structure_detector | 25.0% | 16.8% | 25 | 124 | 75 |
| F_union_craft_structure | 48.0% | 21.5% | 48 | 175 | 52 |
| F_union_craft_polygon_tips | 48.0% | 20.3% | 48 | 188 | 52 |
| F_dual_evidence_only | 34.0% | 70.8% | 34 | 14 | 66 |
| F_craft_require_weapon (3 frames) | 0.0% | n/a | 0 | 0 | 19 |

## Answers

### 1. Direct triangles without CRAFT?

**Yes, but worse than the frozen path.** Shape-gated tips recover at most **25%** recall (structure-like / `structure_detector`) or **38%** with no spatial gate and catastrophic precision. They do **not** replace CRAFT nameplate candidacy for recall.

Raw historical triangle-recovery finding still holds: loose bright-stroke contours cover humans, but the downward-triangle shape gate is the recall killer for triangle-first detection.

### 2. Map geometry for FP control?

**Yes, useful as a filter; not a recall unlock.**

- Full-frame shape tips: **347** → inside stage polygon: **163** (**~55% FP reduction** vs full shape: 309 → 138 FP).
- Map AABB before contour search: **279** shape tips; same **163** inside polygon (AABB ≈ polygon for this registration).
- Hard outside-quad mask remains **banned** (D1 destroyed candidates).

Geometry should stay as a **gate on proposals**, not as CRAFT input masking.

### 3. Visual characteristics: marker vs decoration?

On AABB + polygon shape tips:

| Cue | TP pool | FP pool | Separates? |
|---|---:|---:|---|
| shape_score median | ~0.83 | ~0.51 | **Yes** |
| CRAFT association ≤80 px | ~92% | ~19% | **Yes (strong)** |
| nameplate_layout median | ~1.0 | ~1.0 | No (saturated) |
| team_color known | ~81% | ~84% | No |

Real markers look like **sharper downward triangles** that sit under a **nearby CRAFT nameplate**. Layout score helps as a **hard gate** (cuts some FPs) but does not rank well once both pools already pass it. Team hue alone does not mark decorations.

### 4. Combine triangle + nameplate + weapon?

| Strategy | Effect |
|---|---|
| Soft **union** CRAFT-B ∪ structure tips | +4 matches (44→48) but precision **40%→21.5%** — not worth adopting |
| **Dual evidence** (CRAFT kept only with tip / nearby tip) | Precision **70.8%**, recall **34%** — high-precision subset mode only |
| **Weapon** soft gate (prior map_original proposals, 40 px, 3 frames) | **0** corroborations of frozen CRAFT centers; agrees with prior ~6/36 standalone failure |

Independent evidence is real, but naive fusion either floods FPs or starves recall. Weapons are not ready as a primary or soft required cue.

## Retained configuration

Keep **`frozen_d1_b_mapcrop_44`** as the working detector:

- Map-cropped CRAFT (`max_side=1280`, mask off)
- Existing triangle window (`x_pad=48`, `y_below=72`)
- Nameplate fallback when no tip

Do **not** replace it with triangle-first detection or union fusion.

## Recommended next step (approval required)

Bottleneck remains **candidate generation for players CRAFT misses**, not tip geometry and not independent triangle scan under current shape gates.

Promising directions to approve next (pick one):

1. **CRAFT-threshold / multi-pass nameplate candidacy** on the map AABB (lower thresholds or second pass), still without holdout tuning.
2. **High-precision dual-evidence subset** as an optional reporting mode (34%/71%), separate from the 44% default.
3. **Learned / template marker head** only if (1) stalls — not auto-started here.

Diagnostics: `independent_evidence_v1/diagnostics/*.png` (GT cross, CRAFT boxes, direct tips, frozen proposals).
