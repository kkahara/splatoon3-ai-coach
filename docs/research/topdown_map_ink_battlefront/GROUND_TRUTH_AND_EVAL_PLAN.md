# Milestone 0 — Ground-truth and evaluation plan (proposal)

**Prerequisite:** accept `INVENTORY.md`.  
**Rule:** validate **ink classification** before any battlefront estimator.  
**Rule:** ink boundary ≠ battlefront by assumption.

## 1. Annotation units

### 1.1 Frame selection

- Sample **sparse** frames per recording (e.g. every 10–15 s in-match, plus a few contested mid-fight moments).  
- Exclude pre-GO / post-match chrome if the map is not the active plainview battle map.  
- Split by **recording ID**, never by shuffling frames across train/val from the same match for the first metrics freeze.

### 1.2 Ink label set (per pixel inside the map polygon)

| Label | Meaning |
|-------|---------|
| `ally_ink` | Clearly ally team paint |
| `opponent_ink` | Clearly opponent team paint |
| `uninked` | Walkable/map floor with no team paint |
| `contested_or_mixed` | Ambiguous / overlapping / transitional paint |
| `non_ink_ui` | Icons, nameplates, HUD chrome, borders — **not** scored as ink |
| `unknown` | Annotator cannot decide |

`non_ink_ui` and `unknown` are **excluded** from ink accuracy denominators (or reported separately). They must not be forced into ally/opponent.

Optional later: soft labels / dual annotator agreement on `contested_or_mixed`.

### 1.3 Battlefront labels (only after ink GT exists)

Annotate **polylines or bands**, not player dots:

| Label | Meaning |
|-------|---------|
| `battlefront_band` | Region where opposing influence meets in a fight-relevant way |
| `ink_contact_only` | Ink colors meet but no fight/front interpretation |
| `no_front` | No meaningful front on this frame |
| `uncertain_front` | Annotator will not commit |

Preserve the distinction: many ink contacts are **not** battlefronts.

## 2. Geometry / registration review (before bulk labels)

Independently check for each pilot recording:

1. Can a stable map polygon be drawn or transferred?  
2. Does any `configs/stage_maps/<stage>/stage_mask.yaml` overlay polygon align to **Review top-down** (likely no without a new transform)?  
3. Record decision: **new top-down polygon**, **similarity warp from overlay**, or **manual per-frame quad** for v0.

Do not call production `analyze_overlay_map_ink` as the research API. If color logic is later reused, wrap it behind Lane B–named helpers and pin config hashes in the study JSON.

## 3. Proposed pilot set

| Role | Recordings | Purpose |
|------|------------|---------|
| Pilot annotate | `RJIG-LYDA-ASPU-VCHF` + 2 stage-diverse clips once tagged | Tooling + label protocol |
| Validation | 2 recordings never used for thresholds | Ink metrics freeze |
| Holdout | ≥1 recording sealed | Final ink check before battlefront work |
| Deferred | Short clips + `other_topdown` | Quality gate later |

Exact non-RJIG IDs chosen after a 30–60 minute stage/mode tagging pass over `review_topdown/`.

## 4. Metrics (ink) — define before coding a classifier

Report all of the following on validation recordings:

| Metric | Definition |
|--------|------------|
| Per-class IoU | ally / opponent / uninked (excluding UI/unknown) |
| Pixel accuracy | Overall on scored pixels |
| Ally/opponent recall & precision | Per class |
| Contested handling | Rate of GT `contested_or_mixed` predicted as hard ally/opponent (should be low or explicitly soft) |
| Calibration / confidence | e.g. reliability of a per-pixel or per-region confidence vs agreement |

Confidence must be a **separate** channel from the hard class. Unknown/contested remain available.

## 5. Metrics (battlefront) — only after ink validation

| Metric | Definition |
|--------|------------|
| Band IoU / Hausdorff to GT front band | When GT is `battlefront_band` |
| False front rate | Predicted front where GT is `ink_contact_only` or `no_front` |
| Missed front rate | No prediction where GT is `battlefront_band` |
| Uncertainty quality | `uncertain_front` / model abstain agreement |

Battlefront confidence is **independent** of ink confidence (a sharp ink edge can still be low-confidence as a “front”).

## 6. Explicit non-goals in the annotation UI

- No player triangles, weapon icons, or nameplate boxes as required labels.  
- UI chrome may be painted as `non_ink_ui` only to **mask it out**.  
- No CoachInput / Scenario fields.

## 7. Acceptance gate to start implementation

Lane B may begin a **research-only** ink classifier prototype when:

1. Pilot GT exists for ≥1 full recording (~20–40 frames) with documented protocol.  
2. Registration decision is written for that stage.  
3. Validation recording IDs are sealed.  
4. Metric definitions above are unchanged for the first freeze.  

Battlefront estimator work starts only after ink validation metrics are recorded on the sealed validation set.

## 8. Suggested next actions (human)

1. Tag stage/mode for all 16 `review_topdown` files (spreadsheet or JSON sidecar).  
2. Choose pilot + val + holdout IDs.  
3. Sketch annotation tool (external or thin local viewer) supporting the ink label set.  
4. Annotate pilot; revise protocol once; then freeze protocol version `ink-gt-v0`.
