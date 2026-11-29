# TC1 — Temporal coverage study

**Branch:** `wip/player-detection-map`  
**Detector:** frozen D1 B_mapcrop (unchanged)  
**Clip:** 120.0s–121.9s @ 10.0 FPS (20 frames)  
**Holdout:** 150s / 160s untouched  
**Artifact:** `analysis/cumulative_coverage_10fps_v1/results/cumulative_coverage_v1.json`

## 1. Per-frame recall (frozen detector)

| Metric | Value |
|---|---:|
| Clear GT markers | 104 |
| Matched | 4 |
| False positives | 102 |
| Missed | 100 |
| Recall | 3.8% |
| Precision | 3.8% |

This is the detector’s normal instantaneous performance on the dense clip.

## 2. Cumulative GT-instance coverage (primary)

No trajectory association is required. Each annotated clear marker in each frame is one instance.

| Metric | Value |
|---|---:|
| Total GT instances | 104 |
| Detected instances | 4 |
| Instantaneous instance recall | 3.8% |

Prefix / sliding horizons:

- K=1: instance prefix 0.0%; trajectory prefix 0.0%; instance sliding mean 5.4%; trajectory sliding mean 5.4%
- K=2: instance prefix 12.5%; trajectory prefix 25.0%; instance sliding mean 5.2%; trajectory sliding mean 6.6%
- K=5: instance prefix 13.6%; trajectory prefix 14.3%; instance sliding mean 4.2%; trajectory sliding mean 5.3%
- K=10: instance prefix 8.2%; trajectory prefix 10.0%; instance sliding mean 2.8%; trajectory sliding mean 6.0%
- K=20: instance prefix 3.8%; trajectory prefix 7.7%; instance sliding mean 3.8%; trajectory sliding mean 7.7%

Diagnostic: `results/diagnostics/gt_instance_hit_matrix.png`  
Rows = GT marker instances; columns = frames 0…19; green = detected, red = missed, gray = not that instance’s frame.

## 3. Cumulative player-trajectory coverage (secondary)

Depends on high-confidence GT associations (velocity + team gate).

| Metric | Value |
|---|---:|
| Trajectories | 13 |
| Detected ≥1 frame | 1 (7.7%) |
| Detected ≥2 frames | 1 |
| Detected ≥3 frames | 1 |

Diagnostic: `results/diagnostics/trajectory_hit_matrix.png`

## 4. Tracking / association quality

| Metric | Value |
|---|---:|
| Mean trajectory length (frames) | 8.0 |
| Median trajectory length | 7.0 |
| Singleton trajectories | 3 |
| Team-conflict trajectories | 0 |
| Link speed median (px/s) | 10.7 |
| Link speed p90 (px/s) | 101.3 |

Association parameters: max_speed=45.0 px/s, max_gap=0.3 s, match=24.0 px.  
Association looks usable: no team conflicts; median link speed ~11 px/s; median track length 7 frames. Treat section 3 as informative.

## Answers to the temporal-coverage hypothesis

| Question | Result |
|---|---|
| Low instantaneous recall but much higher temporal coverage? | **No on this clip.** Instantaneous instance recall is **3.8%**; full-sequence instance coverage stays **3.8%** (only 4 hits exist). |
| Do missed players appear in later frames? | Only **one** trajectory (`P04`, purple) is ever hit, on 4 of 20 frames. The other **12** trajectories are never detected. |
| Prefix/sliding horizons | Short windows can look higher (prefix K=5 instance **13.6%**) only because they concentrate the same few hits; they do not unlock new players. |

## Context vs sparse D1 baseline

Sparse development D1 B_mapcrop was **44%/40%** over 14 widely spaced frames. This dense 2 s window around 120 s is a **harder local regime** for the same frozen detector (nameplate estimates often 35–90 px from tips; many frames 0 matches). TC1 does **not** rewrite that sparse score; it shows temporal pooling alone does not fix candidate generation here.

## Verdict

Frozen D1 B_mapcrop on this 10 FPS clip has **very low instantaneous recall**, and **temporal union does not materially raise GT-instance coverage**. The interesting temporal pattern is limited to one intermittently detected player. Next work should still target **candidate generation**, not multi-frame OR-pooling of this detector.
