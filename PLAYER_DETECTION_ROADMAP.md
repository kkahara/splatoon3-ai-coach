# Player detection development roadmap

**Branch:** `wip/player-detection-map`  
**Basis:** `PLAYER_DETECTION_EXPERIMENT_REPORT.md` (B best at 42% / 37.5%; 80%/90% not met)

Holdout (150s / 160s) stays **sealed** until Final validation. Do not tune on it.

| Step | Goal | Why now |
|---|---|---|
| **D1** Map-cropped CRAFT | Improve candidate generation | **Done** — see `PLAYER_DETECTION_D1_REPORT.md`. AABB crop (no hard mask): B 42%→44% / 37.5%→40%. Hard mask fails. Not enough for 80% recall. |
| **D2** Expanded geometric search | Improve confirmation + position | **Done** — see `PLAYER_DETECTION_D2_REPORT.md`. Expanding tip search hurt; keep D1 geometry. |
| **Inv** Independent evidence | Triangle-first, map gates, cues, fusion | **Done** — see `PLAYER_DETECTION_INDEPENDENT_EVIDENCE_REPORT.md`. Direct triangles ≤25–38% recall; union 48%/21%; dual-evidence 34%/71%. **Retain frozen 44%/40%.** |
| **Rec** CRAFT-miss recovery | Independent triangle+polygon on FN | **Done** — see `PLAYER_DETECTION_CRAFT_MISS_RECOVERY_REPORT.md`. 56 FN (36 generation / 20 loc). Max recover 5 FN (+32 FP). Precision-safe soft-CRAFT: 46%/40.4% (+3 FN, +6 FP; 0/36 generation). |
| **Mot** Motion-cue clip | 2s @ 10 FPS diff/flow probe | **Done** — see `MOTION_CLIP_REPORT.md` / `motion_clip_v1/`. At 120s only 1/4 GT within 24 px; UI notification dominates flow. |
| **TC1** Temporal coverage | 20-frame @ 10 FPS cumulative coverage | **Done** — see `PLAYER_DETECTION_CUMULATIVE_COVERAGE_REPORT.md`. Frozen D1 on 120.0–121.9s: per-frame **3.8%** recall; instance union stays **3.8%**; 1/13 trajectories ever hit. Temporal pooling does not rescue candidate generation here. |
| **D3** Denser sampling | Test whether temporal helps | TC1 already stress-tested dense 10 FPS on this window with a negative temporal-union result — **do not auto-start** broader D3 without a new candidacy idea. |
| **E** Re-evaluate complete detector | Compare vs A and B with the same 24 px / development protocol | Fair measurement only after D1–D3 stabilize |
| **Final validation** | Sealed holdout once | Only after development metrics are stable; no threshold retuning on reveal |

Each step: record commands, parameters, and metrics under a new versioned `analysis/…` artifact; do not overwrite prior results.
