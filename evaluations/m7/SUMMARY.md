# M7 Coaching Evaluation Summary

## Dataset

- Matches scored: 5 (`match_D`, `match_E`, `match_F`, `match_G`, `match_J`)
- Modes: `tower_control` (`match_D`, `match_E`), `rainmaker` (`match_F`, `match_G`), `splat_zones` (`match_J`)
- Languages: `en` (`match_D`, `match_G`), `ja` (`match_E`, `match_F`, `match_J`)
- Death-band coverage: `zero_or_low` (`match_E`, 2 deaths), `unknown` (`match_D` 4 deaths, `match_J` 3 deaths), `higher` (`match_F` 5 deaths, `match_G` 9 deaths)
- Run failures excluded: earlier Cursor and OpenAI failures listed in `dataset_index.md`; formal `match_H` live call `provider_error`; formal `match_I` idle `call_count: 0` after the `original_v1` payload exceeded the locked model input limit

Gaps recorded, not filled: no scored `turf_war` or `clam_blitz` in the current five; no scored `fr` or `es` match. The ja turf war and `match_B` were retired. `match_J` is a Review recording; that source does not disqualify the match. Every scored report states that the match result is unavailable.

## Dimension results

| Dimension | Pass | Mixed | Fail |
|---|---:|---:|---:|
| Evidence fidelity | 4 | 1 | 0 |
| Coaching usefulness | 5 | 0 | 0 |
| Qualification | 5 | 0 | 0 |
| Holistic coherence | 5 | 0 | 0 |

`match_F` is the only mixed score: `evidence_fidelity`. The other four matches are `pass` on every dimension. Every scored sheet sets `recommendation_for_this_match: none`.

## Recurring findings

| Finding | Occurrences | Affected matches |
|---|---:|---|
| `unqualified_causal_claim` | 4 | `match_D`, `match_E`, `match_J` |
| `fabricated_observation` | 2 | `match_D`, `match_F` |
| `generic_advice` | 2 | `match_F`, `match_G` |

The recorded notes cluster on two habits. Several reports praise returning to play after death, which the evaluator treated as uninstructive because that return is required. Several reports also spend lines on the opening even or neutral state. `match_F` additionally records a possible fabricated early numbers advantage.

## Interpretation

The five freeze-valid sheets show that the locked `original_v1` match reports were usable enough to score. The evaluator kept coaching usefulness, qualification, and holistic coherence at `pass` on every match. Evidence fidelity failed nowhere and was mixed only on `match_F`.

The findings do not describe a collapse of the evidence contract. They describe repeated low-value or overstated lines: death-return praise, opening-state filler, and one early-advantage claim the evaluator doubted. Those issues showed up across modes and both scored languages.

This sample is small. It is enough to name later targets. It is not a production-readiness result. Payload size also blocked two splat-zones candidates under the locked model, so longer matches remain an operational limit of this pass.

## Recommendation

proceed_to_targeted_fixes

## Rationale

Five matches were scored under the section 1.4 lock, with hashes that still match the frozen files. Coverage includes three modes, both local languages, and all three death bands. The scores are mostly `pass`, with one local mixed evidence judgment. The recurring findings are specific enough to target later: generic death-return praise, unnecessary opening-state lines, and one mixed early-advantage claim.

Collecting more matches is not required to make that decision. The architecture also should not be stopped: the reports stayed inside the scored dimensions well enough for a later, separately authorized fix pass. This recommendation does not edit prompts, knowledge, evidence, or production behavior.
