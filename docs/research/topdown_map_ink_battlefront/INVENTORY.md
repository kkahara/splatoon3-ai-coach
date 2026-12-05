# Milestone 0 — Top-down recording and artifact inventory

**Date:** 2026-12-05  
**Machine-readable listing:** [`recording_inventory.json`](recording_inventory.json)  
**Scope:** availability and suitability for Lane B (ink + battlefront). No detector.

## Sources scanned

| Location | Role |
|----------|------|
| `~/Movies/review_topdown/` | Primary Review plainview top-down MOVs |
| `~/Movies/*topdown*.mov` (loose) | Additional `en_review_other_topdown_*` clips |
| Production overlay map-ink path | **Not** an input source for Lane B (Lane A) |
| Lane C player-marker `analysis/**` | Historical only; do not depend on for GT of players |

No `top_down_*.mov` capture-package artifacts were required for this inventory;
Lane B may later add capture-package collection under the existing experimental
`top_down` kind without reopening Lane C.

## Recording corpus (Mac, 2026-12-05)

| Bucket | Count | Approx. size | Notes |
|--------|------:|-------------:|-------|
| `review_topdown/` | 16 | ~1.5 GiB | Named `en_review_topdown_<CODE>_….mov` |
| Movies loose `*other_topdown*` | 3 | ~0.27 GiB | One filename contains a non-ASCII lookalike in the code segment — treat path carefully |
| **Total** | **19** | **~1.75 GiB** | Durations mostly ~3–6 min; two short clips (~1.5–2.5 min) |

### Primary set (`review_topdown/`)

| Review code (from filename) | Duration (s) | Size (MiB) | Prior research use |
|-----------------------------|-------------:|-----------:|--------------------|
| R22V-DFY6-1TGK-21KP | 326 | 83 | — |
| R94W-549S-M4E7-NXPG | 364 | 109 | — |
| RBKS-6Q6Q-R1UE-YXVW | 322 | 75 | — |
| RBVT-G5T8-6ARS-7BFN | 98 | 52 | Short — prefer for timing edge cases only |
| RDOY-377D-02D3-EAXT | 361 | 111 | — |
| REH6-EAV9-NUJ6-C5E6 | 249 | 83 | — |
| RFIK-MMLC-UURL-UC8F | 154 | 55 | Short |
| **RJIG-LYDA-ASPU-VCHF** | **329** | **103** | Scorch Gorge M08 used in Lane C baseline / early frontline notes |
| RLMP-P6NK-SK5T-HFER | 206 | 63 | — |
| RRTO-V8LC-L095-BUVR | 351 | 158 | — |
| RSC1-56SG-4JMW-ASQN | 327 | 100 | — |
| RTSO-5GLH-MRT3-UX3P | 317 | 132 | — |
| RUFR-4DNC-75RK-DJHN | 328 | 99 | — |
| RUMN-WLGX-LQQX-07YW | 269 | 100 | — |
| RWDG-P67A-5P2V-2B40 | 324 | 85 | — |
| RYYN-7U9N-1TRB-PEOQ | 360 | 116 | — |

### Loose Movies

| Name pattern | Duration (s) | Note |
|--------------|-------------:|------|
| `en_review_other_topdown_RMQ2-…` | 211 | Path has unusual code character — verify before hashing/annotating |
| `en_review_other_topdown_ROK5-ME16-JB9D-3999_…` | 312 | |
| `en_review_other_topdown_RUFO-JMFG-D1A7-KX9G_…` | 356 | |

## Related artifacts (reference only)

| Artifact | Suitability for Lane B |
|----------|------------------------|
| Production `map_observations.json` | Aggregates only (fractions). **No spatial mask.** Cannot train/eval spatial ink alone. |
| Overlay `configs/stage_maps/*/stage_mask.yaml` | Candidate registration for **overlay** geometry. Must be **re-reviewed** for top-down Review framing before reuse. |
| Lane C reports / CRAFT inventories | Player/icon focused. **Do not** use as ink GT or as a dependency. |
| Historical frontline design notes under Lane C docs | Conceptual only; paint-only contour idea aligns with Lane B charter but implementation must live here, separate from overlay APIs. |

## Suitability assessment

**Good for Lane B**

- Dedicated Review top-down framing (plainview map fills the frame).  
- Enough clips (~16 clean) for a small train / val / holdout split by **recording**, not by random frames alone.  
- One known Scorch Gorge clip (`RJIG-…`) already used in prior map studies — useful as a **pilot** for annotation tooling, not as the only stage.

**Risks / gaps**

- Stage/mode labels are **not** in the filename; need a short per-recording identity pass (intro/stage plate or manual tag).  
- Team-color appearance may differ from overlay HUD calibration; do not assume Lane A classifier/config transfers.  
- Player icons and UI chrome sit on the same pixels as ink — GT protocol must label **ink under / ignoring icons**, not “player presence.”  
- Short clips and `other_topdown` should stay out of the first validation set until quality is checked.  
- Debian may not have this Movies corpus; keep Mac paths authoritative until copied.

## Recommendation

1. Treat `~/Movies/review_topdown/` as the **v0 corpus**.  
2. Pilot annotation on **RJIG-LYDA-ASPU-VCHF** (known stage) + **2–3 other stages** once identified.  
3. Hold out ≥2 full recordings never used for threshold tuning.  
4. Proceed to the plan in `GROUND_TRUTH_AND_EVAL_PLAN.md` before any detector work.
