# M7 operator evaluation helpers

Operator-local material. Not imported by `src/`. Not a coaching CLI.

## Feedback form

Open the form in a browser:

```bash
open evaluations/m7/feedback_form.html
```

Or from the worktree root:

```bash
open /Users/kenjikahara/programming/splatoon3-ai-coach-coaching-redesign/evaluations/m7/feedback_form.html
```

The form is preloaded with VODs under `~/Movies`. The scored formal
matches are:

- `en_--2026-10-21 20-24-49.mov` → `evaluations/m7/formal/match_D`
- `ja_2026-11-07 12-35-57.mov` → `evaluations/m7/formal/match_E`
- `ja_2026-12-16 17-48-38.mp4` → `evaluations/m7/formal/match_F`
- `en_--2026-10-21 20-13-29.mov` → `evaluations/m7/formal/match_G`
- `ja_2026-12-16 19-43-24.mp4` → `evaluations/m7/formal/match_J`

`match_B` (`ja_2026-11-07 11-13-14.mov`) and the ja turf war
(`ja_2026-10-31 11-11-19.mov`) are retired. `match_H` failed the live
call and is not scorable. `match_I` is over the locked model input limit.

The earlier recordings remain in the list as well:

- `en_playerview_RCWX-8B5F-8MSH-CC7R_2026-11-05 17-14-21.mov`
- `ja_2026-10-26 22-55-21.mov`
- `en_2026-10-25 23-03-15.mov`
- `en-2026-10-18 23-26-44.mov`

### Workflow

1. Run `s3-coach coach-match <analysis_dir>` then
   `s3-coach coach-match <analysis_dir> --call-llm`.
2. Confirm `execution.json` has `outcome: success` and `call_count: 1`.
3. Compute SHA-256 for `coach_match/context.json`, `report.json`, and
   `execution.json`.
4. Fill the form (recording, hashes, four dimensions, findings, notes).
5. Click **Download YAML** and save the file as
   `<analysis_dir>/m7_evaluation.yaml`.

The downloaded file follows schema `m7-1` from
`src/splatoon3_ai_coach/coach/M7_Coaching_Evaluation_Contract.md`.
A `# death_band` comment is appended for `dataset_index.md`; it is not part of
the scored schema.
