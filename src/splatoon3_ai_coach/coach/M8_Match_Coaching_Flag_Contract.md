# M8 Match Coaching Flag Contract

**Contract draft for acceptance. No software milestone is authorized.**

**Target:** `src/splatoon3_ai_coach/coach/M8_Match_Coaching_Flag_Contract.md`

**Authority:** This contract narrows the M8 proposal in `docs/CoachingArchitectureRedesign.md`, Section 13. Where this contract conflicts with the broader architecture proposal, this narrower M8 contract takes precedence.

## Labels

| Label | Meaning |
|---|---|
| **Established** | Present in the accepted earlier milestone contracts or existing architecture. The source is named. |
| **Proposed** | A rule introduced by this M8 contract. Naming it here does not implement it. |
| **Deferred** | Explicitly reserved for a later milestone or separate decision. |

This document is an M8 contract draft. Acceptance of this document does not authorize implementation. Implementation requires a separate milestone authorization.

## 0. Established baseline and prerequisites

This section records the existing boundaries on which M8 depends. It does not claim that M7 has passed.

| Area | Established state |
|---|---|
| Match coaching | M4 defines one holistic match-level `MatchCoachingReport`, produced through one provider call. |
| Shadow execution | `s3-coach coach-match` writes `context.json` and `execution.json`; `--call-llm` requests the provider call. |
| Report publication | `report.json` is written only after the response passes existing report validation. |
| Failure behavior | A provider failure or schema failure does not cause a second call or fabricate a valid report. |
| Validation | M5/M6 validation and knowledge boundaries remain in force. |
| Human evaluation | M7 is the human go/no-go gate for public use. This draft does not assert M7 acceptance. |
| Existing public path | The current public worker uses the v1 sequence: `analyze → coach-inputs → coach-prototype`. |
| Existing Analysis Tool | Its current v1 coaching buttons remain unchanged. |

The M4 shadow command and report contract remain authoritative for match-level execution and report shape. M8 does not redefine them. See `MATCH_COACHING_CONTRACT.md`.

## 1. Objective

**Proposed.**

Introduce the match-level coaching path into the public-site worker behind an explicit deployment configuration flag.

The flag selects between:

- `unit_v1`: the existing per-unit coaching path.
- `match_v2`: the existing holistic match-level coaching path.

The default remains `unit_v1`.

M8 makes the two paths selectable without changing the default production behavior. It does not authorize a default switch, general public rollout, or retirement of v1.

## 2. Authority and milestone relationship

**Established:** `docs/CoachingArchitectureRedesign.md`, Section 13, defines M8 as the public site behind `coach.pipeline: unit_v1 | match_v2`, defaulting to `unit_v1`, with statement rendering and the telemetry decision applied. It identifies opt-in per deployment and rollback by flipping the flag.

**Proposed:** This contract supplies the narrower operational rules for that M8 change.

**Deferred:**

- M9 owns changing the default to `match_v2`.
- M10 owns retiring v1 generation.
- Any change to the Analysis Tool coaching buttons requires a separate assignment.
- Any additional provider call or schema-repair behavior requires separate authorization.

M7 remains the human go/no-go gate. This contract does not claim M7 acceptance or authorize bypassing that gate.

## 3. Scope

| Area | M8 scope |
|---|---|
| Configuration | Add `coach.pipeline` with two closed values. |
| Default | `unit_v1`. |
| Public worker | Select one coaching path after analysis. |
| v1 execution | Preserve the existing v1 command sequence and behavior. |
| v2 execution | Use the existing match-level coaching command and one provider call. |
| Presentation | Render the appropriate output for the selected path. |
| Telemetry | Record `pipeline_version` and apply the settled D8 outcome rules. |
| Deployment | Opt-in only, with separate approval. |
| Rollback | Change the flag to `unit_v1`. |

No detector, fusion, analysis, Game Flow, context-builder, prompt, or validator redesign is part of M8.

## 4. Pipeline selection

**Proposed.**

The public-site worker selects exactly one coaching pipeline for a submission.

```mermaid
flowchart TD
    analyze[analyze] --> flag{coach.pipeline}
    flag -->|unit_v1 default| v1[coach-inputs]
    v1 --> v1call[coach-prototype --call-llm]
    v1call --> pubv1[v1 results rendering]

    flag -->|match_v2 opt-in| v2[coach-match --call-llm]
    v2 --> pubv2[validated MatchCoachingReport rendering]
```

### 4.1 `unit_v1`

The existing sequence remains:

1. `analyze`
2. `coach-inputs`
3. `coach-prototype --call-llm`

**Proposed invariant:** With `unit_v1` selected, the worker preserves the current v1 command sequence, arguments, ordering, and coaching behavior.

The v1 path does not acquire match-level report generation, new ranking behavior, or new prompt behavior as part of M8.

### 4.2 `match_v2`

The worker invokes the existing match-level command for the analysis:

`s3-coach coach-match <analysis_dir> --call-llm`

The invocation performs the existing context-write behavior and makes exactly one provider call.

**Proposed invariants:**

- One match context is written.
- One provider call is made.
- The call produces the existing `MatchCoachingReport` format.
- Existing report validation remains authoritative.
- A failed or invalid response does not trigger a second provider call.
- The worker does not invoke the v1 coaching path for the same submission.
- The worker does not silently substitute v1 results when v2 fails.

The holistic-first, one-call-per-match design remains unchanged.

## 5. Configuration contract

**Proposed.**

Configuration key:

`coach.pipeline`

Closed values:

| Value | Meaning |
|---|---|
| `unit_v1` | Existing per-unit coaching path. |
| `match_v2` | Holistic match-level coaching path. |

Default:

`unit_v1`

### 5.1 Configuration source

The flag is read at the public-site settings/configuration boundary already used by the public site.

Detectors and analysis stages do not read this flag.

The flag selects the coaching path only. It does not change analysis, vision, fusion, or Game Flow behavior.

### 5.2 Missing or unknown values

**Proposed fail-closed rule:**

- A missing value resolves to `unit_v1`.
- An unknown value resolves to `unit_v1`.
- Neither condition may select `match_v2`.

The system must not enter v2 because of a missing, malformed, or unexpected configuration value.

### 5.3 Per-deployment selection

A deployment may explicitly select `match_v2` only through its deployment configuration.

There is no user-facing pipeline selector in M8.

## 6. Execution and failure behavior

**Proposed.**

The selected pipeline is fixed for the lifetime of a submission.

The worker must not switch pipelines midway through a job.

### 6.1 v1 behavior

The existing v1 path and its current outcomes remain unchanged.

In particular, the meanings of `no_deaths` and `no_moments` remain unchanged for `unit_v1`.

### 6.2 v2 behavior

The v2 path uses the existing match-level execution and validation rules.

| Condition | Required behavior |
|---|---|
| Context written, provider call succeeds, report validates | Continue to v2 report rendering. |
| Provider failure | Record the existing failure outcome. Do not fall back to v1. |
| Response fails report validation | Record report failure. Do not retry or fall back to v1. |
| Report is missing | Do not publish coaching. Do not substitute v1 output. |
| Worker is interrupted | Preserve the existing interrupted behavior. Do not switch pipelines. |

No automatic fallback, retry, or schema-repair call is permitted in M8.

A failure is visible as a failure. It must not become a silent empty coaching page or fabricated coaching result.

## 7. Public presentation

**Proposed.**

### 7.1 `unit_v1`

Keep the current v1 results presentation:

- Existing `results.py` behavior.
- Existing evidence-line behavior.
- Existing handling of v1 statuses and soft-empty outcomes.

No v1 presentation redesign is included.

### 7.2 `match_v2`

Render the validated `MatchCoachingReport` (`m4d-1`) from:

`coach_match/report.json`

The presentation uses the existing report structure.

A report is eligible for publication only after the existing validation accepts it.

Withheld, invalid, or missing reports must not be presented as valid coaching.

The v2 path must not invent v1 units, evidence lines, or recommendations as a substitute for a missing match report.

### 7.3 Analysis Tool

The Analysis Tool / `vmv-site` stays on its current v1 coaching buttons.

M8 does not change its coaching actions or introduce a match-v2 selection control there.

## 8. Telemetry decision D8

**Proposed and settled by this contract for M8.**

The public-site telemetry records:

`pipeline_version: unit_v1 | match_v2`

This field identifies which coaching pipeline handled the submission.

It must be available on the job/report telemetry used by dashboards so v1 and v2 rates can be distinguished.

### 8.1 v1 outcomes

For `unit_v1`:

- `no_deaths` retains its existing meaning.
- `no_moments` retains its existing meaning.
- Existing v1 ready, coached, failed, and interrupted meanings remain unchanged.

### 8.2 v2 outcomes

For `match_v2`:

- A successful validated match report is recorded as `coached` (or the existing equivalent ready/coached value, with an explicit mapping to the established vocabulary).
- The v1 soft-empty outcomes `no_deaths` and `no_moments` are not emitted as coaching outcomes for the v2 match path.
- Provider failure, report validation failure, and a missing report map to the existing failed/interrupted vocabulary.
- A failure must not be represented as a successful empty coaching result.

The implementation must explicitly map each v2 execution outcome to the existing telemetry vocabulary. It must not create ambiguous or silently repurposed status meanings.

No new telemetry outcome vocabulary is introduced by this contract.

### 8.3 Compatibility

Adding `pipeline_version` must not change the meaning of existing v1 outcomes.

Dashboards must be able to distinguish v1 and v2 before comparing rates across the two pipelines.

The telemetry implementation must not import coaching internals into the telemetry layer. It records the selected pipeline and the established job/report outcome.

## 9. Deployment and rollout boundary

**Proposed.**

M8 implementation may make the v2 path selectable, but production deployments remain on `unit_v1` unless all of the following are true:

1. The M7 human evaluation has produced an explicit go decision.
2. The deployment operator explicitly selects `match_v2`.
3. Separate rollout approval identifies the environment and the intended flag value.

Acceptance of this M8 contract is not production rollout approval.

Acceptance of M8 implementation is not production rollout approval.

A deployment must not enter v2 merely because the code supports it.

## 10. Rollback

**Proposed.**

Rollback from v2 to v1 is performed by changing:

`coach.pipeline: match_v2`

to:

`coach.pipeline: unit_v1`

The dual-path implementation remains in place.

Rollback does not require:

- A code revert.
- Removal of v2 report artifacts.
- Rewriting prior job telemetry.
- Regenerating previously completed analyses.

New submissions use the selected pipeline after the configuration change takes effect.

An in-flight job does not switch pipelines midway through execution.

## 11. Acceptance criteria

M8 implementation is accepted only when all criteria below pass.

| # | Acceptance criterion |
|---|---|
| 1 | This contract is accepted as the M8 authority. |
| 2 | The public-site configuration exposes `coach.pipeline` with the closed values `unit_v1` and `match_v2`. |
| 3 | Missing and unknown values fail closed to `unit_v1`. |
| 4 | The default configuration is `unit_v1`. |
| 5 | With `unit_v1`, the worker preserves the existing v1 command sequence, arguments, ordering, and coaching behavior. |
| 6 | With `match_v2`, the worker invokes the existing match-coaching path once, writes one context, and makes exactly one provider call. |
| 7 | A v2 execution failure, invalid report, or missing report does not trigger v1 fallback, a second provider call, or fabricated coaching. |
| 8 | The selected pipeline remains fixed for the lifetime of a submission. |
| 9 | v1 presentation remains unchanged. |
| 10 | v2 presentation renders only a validated `MatchCoachingReport`. |
| 11 | The Analysis Tool / `vmv-site` coaching buttons remain unchanged. |
| 12 | Telemetry records `pipeline_version` and implements the D8 outcome rules in Section 8. |
| 13 | Tests demonstrate that v1 `no_deaths` and `no_moments` meanings remain unchanged. |
| 14 | Tests demonstrate that v2 does not emit those v1 soft-empty outcomes. |
| 15 | Tests demonstrate that changing the flag back to `unit_v1` restores the v1 path without a code revert. |
| 16 | Production remains on `unit_v1` until separate approval names the deployment environment and explicitly authorizes `match_v2`. |

### 11.1 M7 gate

The M7 human evaluation remains a prerequisite for public v2 use.

This contract does not mark M7 accepted, infer a go decision, or replace the human evaluation.

A no-go decision prevents public v2 rollout even if the M8 implementation is technically complete.

## 12. Explicit non-goals

M8 does not:

- Change the default to `match_v2`.
- Retire v1 generation, ranking, claim catalogs, or per-death prompts.
- Dual-run both pipelines for one submission.
- Add automatic fallback or retry behavior.
- Add schema-repair LLM calls.
- Weaken report validation to force publication.
- Change detection, fusion, Game Flow, or analysis behavior.
- Change the match context schema or coaching prompt.
- Expand beyond the holistic coaching lens.
- Change the Analysis Tool / `vmv-site` coaching buttons.
- Add user-facing pipeline selection.
- Approve a general public rollout.
- Authorize M9 or M10 work.

## 13. Deferred decisions and later milestones

| Item | Owner |
|---|---|
| Change the default from `unit_v1` to `match_v2` | M9 |
| Stable dual-run period and default-switch decision | M9 |
| Retire v1 ranking, claim catalog, and per-death prompt generation | M10 |
| Remove v1 readers or revalidation for stored v1 artifacts | M10 or separate contract |
| Any schema-repair call | Separate future authorization; not M8 |
| Changes to Analysis Tool coaching buttons | Separate assignment |
| Additional coaching lenses | Separate future contract |

## 14. Completion boundary

M8 is the controlled-availability milestone.

Its purpose is to make the existing match-level coaching path selectable without changing the production default or weakening the established execution and validation boundaries.

The flag is the selection mechanism. The validated report is the publication boundary. Telemetry records which path ran. Explicit deployment approval controls whether v2 is used publicly.

**Contract acceptance authorizes no software changes.**

A separate coding milestone must explicitly authorize implementation of the flag, worker branch, rendering, and telemetry.
