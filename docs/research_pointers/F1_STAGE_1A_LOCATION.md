# F1 Stage 1A artifacts live in the player-detection worktree

Cursor is often opened on `splatoon3-ai-coach`, but Stage 1A was written under:

`/Users/kenjikahara/splatoon3-ai-coach-player-detection/analysis/first_person_player_position_inference_f1/`

(`analysis/**` is gitignored, so it will not show up as a normal tracked folder.)

## Preferred 18 (match_001–match_018)

Contact sheets:

`/Users/kenjikahara/splatoon3-ai-coach-player-detection/analysis/first_person_player_position_inference_f1/research_dataset/clips/match_XXX/contact_sheet_eligible.jpg`

All-in-one mid-match strip:

`/Users/kenjikahara/splatoon3-ai-coach-player-detection/analysis/first_person_player_position_inference_f1/research_dataset/review_strips/eligible_midmatch_review.jpg`

Original Movies files are still under `~/Movies/` (referenced, not copied).

## Stage 1B/1C overlays (preferred 18)

`/Users/kenjikahara/splatoon3-ai-coach-player-detection/analysis/first_person_player_position_inference_f1/research_dataset/clips/match_XXX/candidates/`

- `candidates.json` — boxes + `team` / `team_color`
- `overlay_tNNNN.jpg` — drawn proposals

Report:

`/Users/kenjikahara/splatoon3-ai-coach-player-detection/analysis/first_person_player_position_inference_f1/reports/F1_PLAYER_CANDIDATE_PROBE.md`

## Eligibility v2 + annotation v1 + appearance eval

- Eligibility v2: `…/research_dataset/clips/match_XXX/selected_frames_v2.json`
- Annotation set: `…/dataset/annotation_set_v1.json` + `frames/`
- GT boxes: `…/annotations/other_players/`
- Appearance eval: `…/reports/F1_APPEARANCE_CUE_EVAL.md`
- Path decision: `…/reports/F1_PATH_DECISION.md`

## Player Appearance Feasibility Study (pre-proposer)

- Report: `…/reports/F1_PLAYER_APPEARANCE_FEASIBILITY.md`
- Audit JSON: `…/reports/F1_APPEARANCE_AUDIT.json`
- Visual overrides: `…/reports/appearance_feasibility_overrides.json`
- Gallery: `…/reports/appearance_feasibility_gallery/` (`favorable_sheet.jpg`, `unfavorable_sheet.jpg`, per-box crops)
- Script: `…/scripts/appearance_feasibility_study_f1.py`

Study only — A1/A2 proposers not implemented yet.
