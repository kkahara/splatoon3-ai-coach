# Production MVP closeout: R1+R5 payload and language pass

**Date:** 2026-12-22  
**Status:** Production path implemented locally. Local QA gates L1–L3
passed. L4 accepted as PASS WITH DOCUMENTED LIMITATIONS. Ryzen QA is
serving `r1_r5_v1`. Hetzner / public production remains a separate
sign-off.  
**Authorization:** Product decision 2026-12-22 to serve the smaller LLM
payload in production.

This charter closes the local payload-usefulness investigation for
production activation. Payload size is an efficiency means. Coaching
quality remains the success measure.

## Decision

- Production LLM view: **`r1_r5_v1`** (frozen R1+R5 presentation of the
  ID-pool payload).
- Validation and stored `coach_match/context.json` stay on the full
  `MatchCoachingContext`.
- `id_pool_v1` and `original_v1` remain explicit rollbacks.
- Serving prompt: `coach_match_system.txt` after the human-eval language
  pass recorded below.

The closed controlled pilot closeout remains a historical record. It
did not itself authorize production. This charter is the production
activation record. Prior evaluation folders were left untouched.

## Why this is enough

Blind human review of the eight-call pilot did not show R1+R5 better or
worse than `id_pool_v1` on the four closeout matches. Frozen candidate
user prompts are about 80% smaller. That reduction is useful. It is
not a reason to continue payload experiments.

## Non-goals for this milestone

- R2–R7 and further offline payload reductions
- Catalog-backed payload activation
- Vision roster HUD dropout repair
- A second four-match live Mac evaluation
- Validator strictness changes
- Scenario / evidence-contract changes

## Investigation closure

| Workstream | Disposition |
|---|---|
| Current-path live QA (`evaluations/current_path_qa_complete_20261221/`) | Closed. Not reopened. |
| Controlled R1+R5 pilot | Closed. Production activation is this charter, not a rewrite of the pilot folder. |
| Coaching-quality completeness / death-selection design review | Parked as the next architecture review. Not a Ryzen QA blocker. |
| H15 `1:11` | Deferred. |
| Death narrative selection | Deferred. Confirmed deaths remain in the evidence registry. |
| Vision roster dropout (`match_1` E96 / E98 / E102) | Deferred data-quality limitation. |

## Language pass applied 2026-12-22

Source notes:
`evaluations/payload_usefulness_20261221/r1_r5_controlled_evaluation/human_score/LANGUAGE_FEEDBACK.md`
(left unchanged). Applied in:

- `src/splatoon3_ai_coach/coach/prompts/coach_match_system.txt`
- `src/splatoon3_ai_coach/coach/prompts/coach_translate_ja.txt` (`ja-prompt-4`)
- `src/splatoon3_ai_coach/coach/glossaries/splatoon3_ja.yaml` (`ja-glossary-5`)
- `src/splatoon3_ai_coach/coach/COACHING_LANGUAGE_GUIDE_JA.md` (`ja-guide-4`)

System prompt SHA-256 after the pass:
`5d569ff68acf29cc89a31b2c1bb569efb039fd3a7a4907f5e1b1e6bbcad2c8cb`

User-prompt hashes stay the frozen R1+R5 candidate hashes. Prompt edits
do not change payload bytes.

## Local QA

Record:
`evaluations/ryzen_qa_r1_r5_production_20261222/LOCAL_QA_CLOSEOUT.md`

## Ryzen QA

Procedure:
`evaluations/ryzen_qa_r1_r5_production_20261222/DEPLOYMENT.md`

Closeout:
`evaluations/ryzen_qa_r1_r5_production_20261222/RYZEN_QA_CLOSEOUT.md`

Hetzner / public production deploy is a separate sign-off.
