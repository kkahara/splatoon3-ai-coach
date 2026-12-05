# Lane C — Top-down player detection (indefinitely frozen)

**Branch:** `wip/player-detection-map`  
**Worktree:** `~/programming/splatoon3-ai-coach-player-detection`  
**Status:** **INDEFINITE FREEZE** (2026-12-05)

## Scope frozen

Do **not** resume experiments involving:

- player triangles / player markers
- weapon icons
- nameplates / nametags
- player identity or track IDs as GameEvent identity
- CRAFT-based player localization on the top-down / hop-down map

Preserve existing code, reports, and `analysis/**` artifacts as **historical research**.
Do **not** merge this player-detection implementation into production.

## Related lanes (do not reopen C for these)

| Lane | Topic | Location |
|------|--------|----------|
| **A** | Overlay-map ink (production) | `main` — leave untouched |
| **B** | Top-down ink distribution + battlefront research | `wip/topdown-map-ink-battlefront` |

Lane B must **never** depend on Lane C. Capture collection for Lane B does not reopen this freeze.

Canonical pause write-up for the prior marker line:

- `PLAYER_DETECTION_TOPDOWN_PAUSED.md`
- `analysis/battlefront_player_markers_b1/TOPDOWN_PLAYER_DETECTION_PAUSED.md`
