# M7 dataset index

Operator-local. Not imported by `src/`.

## Current formal set

| analysis directory | mode | language | DEATH events | death band | coaching status |
|---|---|---|---:|---|---|
| `evaluations/m7/formal/match_D` | tower_control | en | 4 | unknown | scored |
| `evaluations/m7/formal/match_E` | tower_control | ja | 2 | zero_or_low | scored |
| `evaluations/m7/formal/match_F` | rainmaker | ja | 5 | higher | scored |
| `evaluations/m7/formal/match_G` | rainmaker | en | 9 | higher | scored |
| `evaluations/m7/formal/match_J` | splat_zones | ja | 3 | unknown | scored |
| `evaluations/m7/formal/match_H` | splat_zones | ja | 2 | zero_or_low | live `--call-llm` failed: `provider_error`; no `report.json` |
| `evaluations/m7/formal/match_I` | splat_zones | ja | 4 | unknown | analysis ready; idle `call_count: 0`; `original_v1` payload about 1.16M estimated input tokens, above Luna's 922,000 limit |

Death bands use local-player `DEATH` counts: `zero_or_low` 0–2, `unknown`
3–4, `higher` 5 or more.

Scored coverage: modes `tower_control`, `rainmaker`, and `splat_zones`;
languages `ja` and `en`; death bands `zero_or_low` (`match_E`), `unknown`
(`match_D`, `match_J`), and `higher` (`match_F`, `match_G`). `match_J` is
a Review recording; that source does not disqualify it. No scored
`turf_war` or `clam_blitz` remains in the current five.

## Scored matches (contract-valid `m7_evaluation.yaml`)

Five formal sheets match the frozen files, the section 1.4 lock, and the
four required dimensions. Finding codes are copied from those sheets.

| evaluation_id | mode | death band | language | evidence_fidelity | coaching_usefulness | qualification | holistic_coherence | findings |
|---|---|---|---|---|---|---|---|---|
| `m7-4601451a906671d977892abf533faf01b99bc3b12736fbe9656ee0a6034b8a70-20261216` | tower_control | unknown | en | pass | pass | pass | pass | `unqualified_causal_claim`, `fabricated_observation` |
| `m7-e30f24faf02ec627dddfbae3d3c158a58677e92379a9288345773f60a26be881-20261216` | tower_control | zero_or_low | ja | pass | pass | pass | pass | `unqualified_causal_claim` |
| `m7-87c78cd702cb05ec9aacd7afbcc2571486c379369297b4cc06ff8ae5c6d7932f-20261217` | rainmaker | higher | ja | mixed | pass | pass | pass | `fabricated_observation`, `generic_advice` |
| `m7-a063c5c916c91e0e8d603a17c1ebfd84f7afa472548abcdd701009e77e5728ca-20261216` | rainmaker | higher | en | pass | pass | pass | pass | `generic_advice` |
| `m7-f5c7701d14f4e894ab4c0596566460fdc477fad95fd353f42c0572ae6ea9bac4-20261217` | splat_zones | unknown | ja | pass | pass | pass | pass | `unqualified_causal_claim`, `unqualified_causal_claim` |

`evaluations/m7/SUMMARY.md` records the overall recommendation
`proceed_to_targeted_fixes`.

## Retired from the formal set

| analysis directory | reason |
|---|---|
| `evaluations/m7/retired/match_B` | Operator retired this ja rainmaker (`ja_2026-11-07 11-13-14.mov`) and replaced it with `match_F`. The retired folder and its evaluation sheet are kept for provenance and are not part of the five-match M7 set. |
| `evaluations/m7/retired/ja_2026-10-31_11-11-19` | Operator retired this ja turf war (`ja_2026-10-31 11-11-19.mov`) and replaced it with `match_H`. The retired folder and its evaluation sheet are kept for provenance and are not part of the five-match M7 set. |

## Human prose reviews (diagnostic `.raw.txt`, not freeze-valid)

Judgments of the captured Luna prose, keyed by VOD. All four dimensions
were marked `pass`. One finding: `generic_advice` on the Turf War match.

| VOD / review file | mode (from form) | language | dimensions | findings |
|---|---|---|---|---|
| `ja_2026-10-31 11-11-19.mov` → `human_reviews/ja_2026-10-31_11-11-19.m7_evaluation.yaml` | turf_war | ja | all pass | `generic_advice` |
| `en_playerview_RCWX-…2026-11-05….mov` → `human_reviews/en-playerview-rcwx-2026-11-05.m7_evaluation.yaml` | rainmaker | en | all pass | none |
| `en-2026-10-18 23-26-44.mov` → `human_reviews/en-2026-10-18_23-26-44.m7_evaluation.yaml` | splat_zones† | en | all pass | none |

† Analysis identity for that VOD is `clam_blitz`; the form said `splat_zones`.

## Run failures excluded from quality scores

| analysis directory | outcome | reason |
|---|---|---|
| `analysis/en-playerview-rcwx-2026-11-05` | `report_invalid` | One Cursor `gpt-5.6-luna` call; response failed report validation; no `report.json` |
| `analysis/ja_2026-10-31_11-11-19` | `report_invalid` | One Cursor `gpt-5.6-luna` call; response failed report validation; no `report.json` |
| `analysis/ja_2026-10-26_22-55-21` | `report_invalid` | One Cursor `gpt-5.6-luna` call after reset; response failed report validation; no `report.json` |
| `analysis/en_2026-10-25_23-03-15` | `report_invalid` | One Cursor `gpt-5.6-luna` call after reset; response failed report validation; no `report.json` |
| `analysis/en-2026-10-18_23-26-44` | `report_invalid` | One Cursor `gpt-5.6-luna` call; response failed report validation; no `report.json` |
| `analysis/en-playerview-rcwx-2026-11-05` | `provider_error` | One OpenAI `gpt-5.6-luna` call; provider failed; leftover `report.json` is not that call |
| `evaluations/m7/formal/match_H` | `provider_error` | One OpenAI `gpt-5.6-luna` call; `call_count: 1`; no `report.json`. CLI discarded the provider error text. Payload is 2,467,629 bytes / about 1.23M estimated input tokens, above Luna's published 922,000 input-token limit. |
| `evaluations/m7/formal/match_I` | idle `success` | Context written; `call_count: 0`; no `report.json`. Estimated input about 1,164,507 tokens, above Luna's 922,000 limit, so no live call was made. |
