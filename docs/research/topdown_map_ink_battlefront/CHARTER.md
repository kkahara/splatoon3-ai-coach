# Lane B charter — Top-down map ink and battlefront

**Branch:** `wip/topdown-map-ink-battlefront`  
**Worktree:** `~/programming/splatoon3-ai-coach-topdown-map-ink-battlefront`  
**Forked from:** `main` @ `7438233` (2026-12-05)  
**Status:** research only — no production integration

## Objective

Pursue **plainview / Versailles / Review top-down** map analysis for:

1. Team ink classification and spatial ink distribution  
2. Derived **battlefront** geometry, with explicit uncertainty  

without reopening indefinitely frozen top-down **player** detection (Lane C).

## Three lanes (non-negotiable)

| Lane | Topic | Rule |
|------|--------|------|
| **A** | Overlay-map ink (`analyze_overlay_map_ink`, `MapObservation`) | Production. **Do not touch, refactor, or migrate.** |
| **B** | This project | Independent research. Separate modules, APIs, artifacts. |
| **C** | Player triangles, markers, weapons, nameplates, CRAFT | Frozen on `wip/player-detection-map`. **No dependency.** |

## In scope

- Team ink classification on registered top-down map pixels  
- Spatial ink distribution summaries and masks (research artifacts)  
- Battlefront / influence-boundary estimates **derived from ink**, not from players  
- Independent metrics and confidence for ink and for battlefront  
- Contested / unclassified / unknown regions preserved as first-class labels  
- Suitability review before reusing stage registration / polygon assets  
- Experimental `top_down` capture collection as input only  

## Out of scope

- Player icons, weapon icons, nameplates, identity, CRAFT localization  
- CoachInput / Scenario / ScenarioContext fields for this research  
- Changing production `MapObservation` or overlay map-ink code  
- Shipping experimental top-down ink into production  
- Assuming every ink boundary is a battlefront  

## Sequencing

1. **Milestone 0 (this checkout):** inventory recordings/artifacts; propose ground-truth and evaluation plan.  
2. **Next:** annotated ink GT on a small held-out set; validate classification metrics **before** battlefront estimation.  
3. **Later:** battlefront geometry with separate metrics and uncertainty; still research-only.  

Do not start large-scale detector implementation until the research baseline in
`INVENTORY.md` and `GROUND_TRUTH_AND_EVAL_PLAN.md` is accepted.
