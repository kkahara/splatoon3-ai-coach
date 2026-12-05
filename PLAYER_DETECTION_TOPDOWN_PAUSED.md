# Top-down player detection — INDEFINITE PAUSE

Canonical status document (on disk; under gitignored `analysis/**`):

`analysis/battlefront_player_markers_b1/TOPDOWN_PLAYER_DETECTION_PAUSED.md`

Absolute path:

`/Users/kenjikahara/splatoon3-ai-coach-player-detection/analysis/battlefront_player_markers_b1/TOPDOWN_PLAYER_DETECTION_PAUSED.md`

## Three-lane architecture (2026-12-05)

This branch is **Lane C** only (player/weapon/nameplate/CRAFT localization on
the top-down map). See `LANE_C_PLAYER_DETECTION_FROZEN.md`.

- **Lane A** — production overlay-map ink on `main` (untouched).
- **Lane B** — top-down ink distribution + battlefront research on
  `wip/topdown-map-ink-battlefront` (independent; must not depend on Lane C).

New research direction pointer (first-person localization notes; not Lane B):

`FIRST_PERSON_PLAYER_POSITION_INFERENCE.md`
