# ID-pool Preference Decision

## Decision

Adopt Experiment 1 ID-pool as the **preferred compact evidence representation for future payload and direct-API coaching experiments**.

This decision applies to the experiment path only. It does not adopt ID-pool in production or establish coaching equivalence with the full original payload.

## Criterion 1 — Information preservation

**Evidence**

Experiment 1 (`experiment_1/NOTES.md`) demonstrated structural losslessness across all five matches:

- Exact ordered provenance equality, including order and duplicates.
- Exact round-trip preservation of non-provenance fields.
- No pool collisions.
- Source-record and alias provenance independently verified.

**Finding**

ID-pool retains the coaching-relevant evidence structure at the machine level. Provenance strings remain reconstructible, and aliases and non-provenance fields remain unchanged.

**Limit**

Experiment 1 establishes structural fidelity only. It does not claim LLM semantic equivalence. The model must still interpret the pool and integer-reference representation correctly.

## Criterion 2 — Coaching quality

**Evidence**

The direct OpenAI Rainmaker ID-pool pilot (`RESULTS.md`) passed:

- Machine M4D-1 validation.
- Evidence alias validation.
- All four human M7 dimensions:
  - Evidence fidelity: pass
  - Coaching usefulness: pass
  - Qualification: pass
  - Holistic coherence: pass

The human evaluation was recorded but not SHA-frozen.

Reviewer note: prefer game clock over video clock.

**Counter-evidence**

The Cursor Experiment 4 original-versus-ID-pool comparison was inconclusive because original-payload ingestion was not verified.

There is no fair A/B comparison proving that ID-pool coaching equals coaching from the full original payload under the same provider.

**Finding**

Compression preserved useful coaching quality for the standalone Rainmaker pilot. Insights, qualification, and holistic coherence cleared human review.

Equivalence to the uncompressed original remains **unproven**.

The game-clock note is a prompt/wording issue, not an identified ID-pool failure.

## Criterion 3 — Operational efficiency

**Evidence**

Rainmaker payload:

| Representation | Size |
|---|---:|
| Original | 2,273,878 bytes |
| ID-pool | 1,095,014 bytes |
| ID-pool / original | 0.482 |

Across the five Experiment 1 matches, size ratios were approximately 0.34–0.50.

The direct OpenAI pilot reported:

- Provider `prompt_tokens`: 463,238.
- Derived cost estimate: approximately $0.095.
- Cost classification: `derived_estimate_not_invoice`.
- Local `o200k_base` estimate delta: −1 token versus provider usage.

**Finding**

The reduction is substantial and the token estimate is billing-credible for this request, given its close agreement with provider-reported usage.

This justifies preferring ID-pool for further experiments and for experimental paths that would otherwise transmit duplicated provenance strings.

The cost estimate is not an invoice.

## Scope and non-decisions

This decision does not:

- Switch production `MatchCoachingContext` serialization.
- Change public coaching behavior.
- Claim proven coaching equivalence to the full original payload.
- Authorize additional API calls or spending.
- Adopt Experiment 2 interval representation.

Production adoption and a fair original-versus-ID-pool A/B remain separate decisions requiring explicit authorization.

## Follow-ups

- Treat the game-clock wording issue as a prompt/guidance fix when the next coaching prompt change is authorized.
- Use ID-pool as the preferred compact representation for future payload and direct-API coaching experiments.
- Do not initiate additional paid calls without separate explicit authorization.

## Decision summary

ID-pool is the preferred compact evidence representation for future experiments because it demonstrated lossless structural reconstruction, supported a successful standalone coaching pilot, and substantially reduced payload size.

This is an experiment-path preference, not production adoption or a claim of semantic equivalence.
