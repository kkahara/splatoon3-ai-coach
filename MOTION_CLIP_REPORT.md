# Motion-cue clip investigation

**Branch:** `wip/player-detection-map`  
**Experiment:** `motion_clip_v1`  
**Clip:** 120.0s → 121.9s @ 10.0 FPS (20 frames)  
**Anchor GT:** m08_f07200 @ 120.0s  
**Baseline detector:** unchanged (frozen D1 B_mapcrop 44%/40%)  
**Holdout:** unused

## Artifacts

`analysis/battlefront_player_markers_b1/motion_clip_v1/`

| Output | Path pattern |
|---|---|
| Original frames | `frames/tXX_original.png` |
| Frame-difference heatmaps | `frames/tXX_diff.png` |
| Difference masks | `frames/tXX_diff_mask.png` |
| Optical-flow viz | `frames/tXX_flow.png` |
| Moving-object overlays | `frames/tXX_candidates.png` |
| Side-by-side panels | `panels/tXX_panel.png` |
| Candidates JSON | `candidates.json` |
| Results JSON | `results.json` |

## Findings

- Warmup previous frame at **119.9s** (not emitted) so the annotated 120.0s sample has real diff/flow.
- Mean polygon-gated moving candidates / frame: **4.6** (median 3.5, max 11).
- At 120.0s: **1/4** GT centers have a motion candidate within 24 px; only **2** polygon-gated candidates; median nearest distance **237 px**.
- Side-by-side panel `panels/t00_panel.png` shows frame-diff / flow energy dominated by the center HUD notification (“They lost the tower!”) and nameplate glyph flicker—not clean player-only blobs.
- Spatial gate: map AABB + stage polygon; hard outside-quad mask off.
- Parameters fixed (not swept): diff threshold 18, Farneback winsize 15, blob area 20–2500.

## Answers

| Question | Observation |
|---|---|
| Do diff/flow blobs coincide with annotated players at 120s? | Weakly: **1/4** within 24 px under fixed gates. |
| How many extra moving blobs inside the stage polygon? | Sparse after gating (~1–11 / frame), but many are UI/ink-adjacent rather than players. |
| Worth denser-label D3 now? | **Not yet as a primary cue.** Motion is usable only after suppressing notification/UI churn; do not replace frozen CRAFT 44%. |

## Verdict

Raw motion on this clip is **UI- and notification-heavy**. Keep frozen D1 B_mapcrop. Treat motion as a possible soft prior only after a UI-aware filter—do **not** auto-start D3 from this clip alone.
