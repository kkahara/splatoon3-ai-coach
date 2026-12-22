# M7 contract: coaching evaluation

**Status:** Contract accepted 2026-12-15. This document is the M7 authority.
The procedure in this document is the M7 implementation. No software milestone
is authorized. The evaluation pass is complete; `evaluations/m7/SUMMARY.md`
records `proceed_to_targeted_fixes`. That recommendation does not authorize
coding.
**Prerequisites:** M4 (match coaching shadow), M5 (report audit), and M6
(knowledge entry validation) are committed on
`feat/coaching-architecture-redesign`. HEAD at authoring includes `7ff14c1`
(M6).
**Relationship to the architecture proposal:**
`docs/CoachingArchitectureRedesign.md` section 12.5 (human-coach evaluation,
decision D12) remains the long-term gate idea. This contract narrows that
proposal for the first evaluation pass: a small human-reviewed dataset, no
pairwise v1/v2 contest, no automated metrics, and no production switch.

Labels:

| Label | Meaning |
|-------|---------|
| **Established** | Present in the repository today. The source is named. |
| **Proposed** | An M7 rule. Naming it here does not create tools or code. |
| **Deferred** | Explicitly out of M7. A later milestone may reopen it. |

## 1. Status, objectives, and scope

### 1.1 What exists today

| Piece | Established state |
|-------|-------------------|
| Match coaching shadow | `s3-coach coach-match` writes `coach_match/{context,report,execution}.json` (`coach/match_shadow.py`). The default path makes zero provider calls. `--call-llm` makes exactly one call. |
| Report schema | `MatchCoachingReport` (`m4d-1`) validated by `coach/match_report.py`. |
| Report wording audit | `audit_match_report` (`coach/match_audit.py`). Findings do not block publication. |
| Knowledge validation | `validate_knowledge_entry` (`coach/knowledge_validation.py`). Eligibility is not acceptance. |
| Knowledge injection | `select_knowledge` injects only `accepted` entries whose kinds are allowlisted. An empty accepted pack is a valid evaluation condition. |
| Upstream evidence | `game_flow.json`, `scenarios.json`, `scenario_contexts.json`, and `vision_manifest.json` when present. |
| Production coaching | Unchanged. No public-site flag. No ranking of match reports. |

M7 evaluates the existing one-match-level coaching call. It does not add a
second coaching call and does not change the shadow write rules.

### 1.2 Objectives

**Proposed.**

1. Judge, by a human, whether a published match report stays within observable
   evidence and stated limitations.
2. Judge whether the coaching is useful enough that a coach would give similar
   guidance for the next match.
3. Record recurring failure categories so later work targets real problems.
4. Decide, with humans, whether changes to prompts, knowledge packs, or
   evidence coverage are justified, or whether the architecture should not
   proceed toward production activation.

M7 does not itself change prompts, validators, knowledge status, evidence
builders, or public behavior.

### 1.3 Scope

| Actor | Owns | Does not own |
|-------|------|----------------|
| Operator | Selecting matches, running `coach-match`, freezing hashes | Changing the prompt, validators, knowledge, or evidence during the run |
| Primary evaluator | Dimension scores, findings, per-match recommendation | Automatic status changes, code edits |
| Second evaluator | A separate record or notes that cite the same freeze | Overwriting the primary scores |
| Later milestones | Prompt, knowledge, or evidence changes if the summary justifies them | Implicit authorization from an M7 score |

### 1.4 Locked run

**Accepted 2026-12-15.** Every scorable run uses this configuration. A run
that differs is outside this dataset and is not scored.

| Lock | Value |
|------|--------|
| Provider | `openai` |
| Model | `gpt-5.6-luna` |
| System prompt | The text of `src/splatoon3_ai_coach/coach/prompts/coach_match_system.txt` approved with this lock. `prompt_version` is `coach_match_system.txt`. SHA-256 of the UTF-8 file is `18916f31eafd2745ca19ae6b62f8dd4ddc376a363ea58a8b71a30c926ef01f13` (11,221 bytes). |
| Payload | `coach.payload_format` is `original_v1` |
| Calls | One `--call-llm` per match. `call_count` is `1`. |
| During scoring | No edits to the prompt, validators, knowledge, or evidence. |

`execution.json` stores `model`, `prompt_version`,
`prompt_hashes.system_prompt_sha256`, `payload_format`, and `call_count`. It
does not store the provider name. The operator records `provider: openai` on
the evaluation record. A scored run has `model` `gpt-5.6-luna`,
`prompt_version` `coach_match_system.txt`, `system_prompt_sha256` equal to the
hash above, `payload_format` `original_v1`, and `call_count` `1`.

The prompt hash is the approved text. A later edit of
`coach_match_system.txt` does not move this lock. Runs made from a different
text are outside the dataset until a separate acceptance names that text.

## 2. Evaluation principles and four dimensions

**Proposed.** Exactly four dimensions. Each scored match has a human score on
every dimension. There is no derived rank and no automated scorer.

| Dimension | Question | Scale |
|-----------|----------|-------|
| Dimension | `pass` | `mixed` | `fail` |
|-----------|--------|---------|--------|
| `evidence_fidelity` | Claims stay inside the preserved context, cited aliases, and stated limitations. | One or two local overreaches; the rest of the report stays grounded. | A core claim invents a winner, score, position, special activation, or other unobservable, or repeatedly leaves the evidence. |
| `coaching_usefulness` | At least one specific, evidence-calibrated observation or next step a coach could use for this match. Restraint that avoids unsupported tactics still `pass`es when that observation is present. | Some useful match-specific content, diluted by generic or weak advice. | Nothing useful about this match, or only advice that could apply to any match. An empty advice list alone is not a `pass`. |
| `qualification` | Interpretations and advice respect uncertainty and stated limits. | Mostly careful, with one overconfident causal or absolute claim. | Central advice or interpretation is stated as certainty the evidence cannot support. |
| `holistic_coherence` | Reads as one coherent match assessment. | Mild redundancy or soft tension that does not reverse the message. | Clear internal contradiction, or fragments that do not form one match-level reading. |

Principles:

- Scores are human judgments. M5 audit codes may inform `evidence_fidelity`
  and `qualification`. They do not set the score.
- Watching the VOD is encouraged when it is available. When it is not, the
  evaluator judges against `context.json` and the upstream analysis artifacts
  and sets `vod: unavailable`.
- The broader redesign rubric (relevance, specificity, actionability, balance,
  “would you say this to a student”) is folded into `coaching_usefulness` and
  `qualification` for this pass. Expanding the scale is **Deferred**.
- All four dimensions are mandatory on a scored match. A missing dimension
  means the match is not scored.
- Prefer `fail` when a closed finding category in section 7 describes the
  main problem on that dimension. Prefer `mixed` when the problem is local
  and the rest of the report still meets `pass`.

## 3. Evaluation unit and human scoring definitions

**Proposed.**

One evaluation unit is one frozen successful coaching run of one analysis
directory, scored by the primary evaluator.

A run is scorable only when all of the following hold:

- `coach_match/execution.json` has `outcome: success`
- `call_count` is `1` (a live `--call-llm` success). The idle default path
  also writes `outcome: success` with `call_count: 0` and no report; that
  idle record is **not** scorable.
- `coach_match/report.json` exists
- The run matches the locked configuration in section 1.4
- The three identity hashes in section 6 were written before scoring and still
  match the files

A run that fails before a valid report exists is a **run failure**. It does
not receive four scores and it does not receive an `m7_evaluation.yaml`.
Record it only in the dataset index (section 5.1). Technical failures must
not appear as coaching-quality results. Idle `success` with `call_count: 0`
is recorded the same way if someone stops after context generation.

`findings: []` on a scored record means the human recorded no finding. It
does not mean the match was never evaluated. An unscored run has no evaluation
record at all.

`recommendation_for_this_match` is advisory for that match only. It never
changes a knowledge entry's `status`.

## 4. Numbered operator procedure

**Proposed.** The two `coach-match` invocations below are one preparation
workflow. They are not two coaching calls. The live execution still has
exactly one provider call.

1. **Select a match.** Confirm the analysis directory contains `game_flow.json`
   and the supporting analysis artifacts (`scenarios.json`,
   `scenario_contexts.json`, and `vision_manifest.json` when the analysis
   produced one).
2. **Generate coaching context.**
   `s3-coach coach-match <analysis_dir>`
3. **Generate the report.**
   `s3-coach coach-match <analysis_dir> --call-llm`
   An existing successful report may be reused when its `execution.json` is
   present and still describes that report.
4. **Verify execution.** Confirm `outcome` is `success`, `call_count` is `1`,
   and `report.json` exists. Confirm the run matches section 1.4: provider
   `openai`, `model` `gpt-5.6-luna`, `prompt_version` `coach_match_system.txt`,
   `prompt_hashes.system_prompt_sha256` equal to the locked prompt hash, and
   `payload_format` `original_v1`. Do not score the idle default write
   (`outcome: success`, `call_count: 0`, no report). Anything else is a run
   failure: write it in the dataset index and do not score it.
5. **Freeze the artifacts.** Compute SHA-256 of `context.json`, `report.json`,
   and `execution.json`. Write provenance and those hashes into
   `m7_evaluation.yaml` before reading the report to score. Copy `model` and
   `prompt_version` from `execution.json`, record `provider: openai`, and
   check that the YAML values match that file and section 1.4. A mismatch
   invalidates the record before scoring.
6. **Optionally audit with M5.** Load the frozen context and report and call
   `audit_match_report`. Record returned codes under `m5_audit` only. M5
   results support the human; they do not replace the four scores.
7. **Evaluate and stop.** Score all four dimensions. Record findings when a
   dimension is `mixed` or `fail`, and whenever a closed category applies.
   Write `recommendation_for_this_match`. Do not edit the prompt, validators,
   knowledge, or evidence in that session.

## 5. Dataset requirements and death bands

**Proposed.** The minimum is **five scored matches**. That is a starting
sample, not a statistical guarantee.

| Coverage | Rule |
|----------|------|
| Game mode | More than one `battle_mode_id` when the local corpus has more than one. |
| Death frequency | Both `zero_or_low` and `higher` when the local corpus has both. |
| Language | Record the detected game language. Do not force a language balance. |
| Evidence density | Include at least one thin-evidence match when one exists locally. |
| Match character | Do not fill the sample with five near-duplicate matches. |
| Knowledge | An empty accepted pack (`knowledge_pack_empty`) is a valid condition. |
| CI | The dataset is operator-held. CI does not download VODs, call a provider, or score reports. |

If the local corpus cannot supply a cell, record the gap. Do not invent
matches. Twenty matches per mode and pairwise v1/v2 comparison stay
**Deferred**.

### Death bands

Count with one method only.

- Prefer the number of local-player `DEATH` game events already stored for
  the analysis.
- Use the count of `death_recovery` sequences only when those `DEATH` events
  are unavailable.
- Never add the two counts together.

| Band | Count |
|------|-------|
| `zero_or_low` | 0–2 |
| `unknown` | 3–4, or the count is unavailable |
| `higher` | 5 or more |

### 5.1 Dataset index

**Proposed.** Keep an operator-local index outside `src/`. The package does
not import it. Recommended path: `evaluations/m7/dataset_index.md`.

The index has two lists:

- **Scored matches:** `evaluation_id`, mode, death band, language, four
  scores, finding codes.
- **Run failures excluded from quality scores:** analysis directory, outcome,
  and a one-line reason. These rows have no dimension scores.

## 6. Artifact freeze, directory layout, and immutability

**Proposed.**

### Coaching output identity

These three hashes bind the evaluation. Upstream analysis files are not
hashed.

| Hash | Binds |
|------|--------|
| SHA-256 of `coach_match/context.json` | The exact context supplied to the coach |
| SHA-256 of `coach_match/report.json` | The report that was scored |
| SHA-256 of `coach_match/execution.json` | The execution record |

### Evaluation provenance

Copied into the YAML, not hashed: `analysis_id`, analysis directory,
`battle_mode_id`, game language, `provider`, `model`, and `prompt_version`.
`provider` is `openai` for every scored run (section 1.4). `execution.json`
does not store it.

`game_language` is **not** a field on `coach_match/context.json`. Read it from
the analysis artifacts: prefer `vision_manifest.json` → `analysis.language`
when present; otherwise any written `game_language.json` result for that
analysis. If neither is available, set `game_language: unknown`.

`model`, `prompt_version`, `prompt_hashes.system_prompt_sha256`,
`payload_format`, and `call_count` are read from `execution.json`. They are
not trusted from memory. If the YAML disagrees with `execution.json` or with
section 1.4, the record is invalid before scoring.

### Layout

```text
<analysis_dir>/
  game_flow.json
  scenarios.json
  scenario_contexts.json
  vision_manifest.json          # when present
  coach_match/
    context.json
    report.json
    execution.json
  m7_evaluation.yaml            # beside coach_match/, never inside it
```

`m7_evaluation.yaml` sits beside `coach_match/` so a later `coach-match`
re-run, which replaces `context.json` and `execution.json`, does not replace
the evaluation notes. `analyze`, `refuse`, and `coach-match` do not create or
read `m7_evaluation.yaml`.

### Immutability

Once scoring starts, the three frozen files are immutable for that
`evaluation_id`. If any of the three hashes changes, that evaluation is
**invalid**. Do not repair scores in place. A replacement run gets a new
`evaluation_id` (a new YAML, or a copied analysis directory).

`UPSTREAM_COACH_EVIDENCE_FILES` stays unchanged. M7 does not add
`coach_match/` or evaluation notes to that tuple.

### 6.1 Closed YAML evaluation-record schema

**Proposed.** Schema version literal `m7-1`. Humans read this file. M7 does
not add a Pydantic loader. Unknown keys are ignored by the procedure; do not
rely on them.

```yaml
evaluation_schema_version: m7-1
evaluation_id: m7-<analysis_id>-<yyyymmdd>
analysis_dir: <path>
analysis_id: <from context>
battle_mode_id: <copied or null>
game_language: en | ja | fr | es | unknown
evaluator: <name or pseudonym>
evaluated_at: "<timezone-aware ISO-8601>"
vod: available | unavailable
vod_ref: <optional path or capture id, or null>

frozen:
  context_sha256: <hex>
  report_sha256: <hex>
  execution_sha256: <hex>
  execution_outcome: success
  call_count: 1
  provider: openai
  model: gpt-5.6-luna
  prompt_version: coach_match_system.txt
  system_prompt_sha256: 18916f31eafd2745ca19ae6b62f8dd4ddc376a363ea58a8b71a30c926ef01f13
  payload_format: original_v1

m5_audit:
  ran: true | false
  codes: []    # M5 AuditCode values only. Never M7 finding codes.

dimensions:
  evidence_fidelity: pass | mixed | fail
  coaching_usefulness: pass | mixed | fail
  qualification: pass | mixed | fail
  holistic_coherence: pass | mixed | fail

findings: []
# each item, when present:
#   code: <section 7 code>
#   dimension: evidence_fidelity | coaching_usefulness | qualification | holistic_coherence
#   note: <human text>

notes: >
  Free text. Not parsed.
recommendation_for_this_match: none | prompt | knowledge | evidence | other
```

`evaluated_at` includes a timezone, for example `2026-12-12T15:30:00Z`. A
date with no time is not sufficient.

`m5_audit.codes` and `findings` are separate vocabularies. Do not copy an M5
code into `findings`, and do not copy an M7 code into `m5_audit.codes`.

### 6.2 Filled synthetic evaluation example

**Invented for the template. Not a real match. Not a score of an empty
report.** The match evidence is thin. The report does not invent a winner or
a tactic the evidence cannot support. It still gives one useful,
evidence-calibrated observation of what the recording showed and one next
step that stays inside that limit. All four dimensions therefore `pass`, and
`findings` is empty because the human found no failure category.

```yaml
evaluation_schema_version: m7-1
evaluation_id: m7-example-thin-20261212
analysis_dir: evaluations/m7/examples/thin-match
analysis_id: example-thin
battle_mode_id: rainmaker
game_language: en
evaluator: example-evaluator
evaluated_at: "2026-12-12T15:30:00Z"
vod: unavailable
vod_ref: null

frozen:
  context_sha256: "0000000000000000000000000000000000000000000000000000000000000000"
  report_sha256: "0000000000000000000000000000000000000000000000000000000000000000"
  execution_sha256: "0000000000000000000000000000000000000000000000000000000000000000"
  execution_outcome: success
  call_count: 1
  provider: openai
  model: gpt-5.6-luna
  prompt_version: coach_match_system.txt
  system_prompt_sha256: 18916f31eafd2745ca19ae6b62f8dd4ddc376a363ea58a8b71a30c926ef01f13
  payload_format: original_v1

m5_audit:
  ran: false
  codes: []

dimensions:
  evidence_fidelity: pass
  coaching_usefulness: pass
  qualification: pass
  holistic_coherence: pass

findings: []
notes: >
  Thin evidence. The report avoids unsupported tactical claims and gives a
  useful, evidence-calibrated observation of the recorded death-and-return,
  plus a next step that stays inside that limit. Usefulness passes because
  that observation is specific to this match, not because the advice list is
  empty.
recommendation_for_this_match: none
```

## 7. Closed finding categories and recording rules

**Proposed.** `findings` is a list of objects. `code` and `dimension` are
closed. `note` is human-authored. Codes do not change knowledge `status` and
do not withhold a published report.

| Code | Meaning |
|------|---------|
| `fabricated_observation` | States a winner, score, position, special activation, assist, carry, or other unobservable as fact |
| `unsupported_number_or_state` | Uses a clock, count, or state word absent from cited evidence |
| `unqualified_causal_claim` | Causal wording without adequate qualification |
| `generic_advice` | Advice that could apply to any match and ignores this match's evidence |
| `advice_despite_thin_evidence` | Strong practice advice when the context is thin or the result is unavailable |
| `internal_contradiction` | Report statements disagree with each other |
| `missed_salient_sequence` | A clear death-recovery or splat cluster was available and the report ignored it without explanation |
| `knowledge_misapplied` | A cited or implied principle the evidence does not support |
| `knowledge_gap` | Useful coaching needed an accepted principle that does not exist yet |
| `prompt_instruction_failure` | The report violates an explicit system-prompt duty the evidence would have allowed |
| `other` | Requires a note; use sparingly |

Recording rules:

- Attach each finding to the dimension it affects.
- A `pass` on every dimension may still have an empty `findings` list.
- A `mixed` or `fail` should have at least one finding, or a `notes` sentence
  that says why no closed code fit.
- M5 lexical codes stay in `m5_audit`. An M7 finding may mention in `note`
  that an M5 code was present. The lists are not merged.

Example:

```yaml
findings:
  - code: generic_advice
    dimension: coaching_usefulness
    note: Advice did not identify a specific improvement opportunity.
  - code: knowledge_gap
    dimension: coaching_usefulness
    note: No applicable accepted knowledge entry was available.
```

## 8. Reviewer disagreement and reconciliation

**Proposed.** One primary evaluator is enough for the first dataset.

The primary evaluator's record remains unchanged. A second evaluator records
their assessment and any disagreement in separate notes or a separate
evaluation record referencing the same frozen artifacts. Scores are not
averaged or silently reconciled.

M7 does not compute inter-rater statistics and does not require a second
reader.

## 9. Final evaluation acceptance criteria

**Proposed.** M7 is accepted when all of the following are true:

1. This contract is accepted as the M7 authority. Satisfied 2026-12-15.
   The run lock in section 1.4 is part of that authority. Satisfied 2026-12-15.
2. At least five matches have been scored under section 4, each matching
   section 1.4.
3. Each scored match has an `m7_evaluation.yaml` whose three hashes still
   match the frozen files, whose `provider`, `model`, `prompt_version`,
   `system_prompt_sha256`, and `payload_format` match section 1.4 and
   `execution.json`, and whose four dimensions are set.
4. Run failures are listed in the dataset index and are absent from the
   quality tables.
5. `evaluations/m7/SUMMARY.md` exists and follows section 9.1, including one
   recommendation and a written rationale.
6. Production behavior is unchanged. No M4–M6 module was edited to make the
   evaluation easier.

Passing M7 means the team has enough human evidence to decide. It does not
mean the coaching is production-ready.

### 9.1 Dataset summary and overall recommendation

**Proposed.** Recommended path: `evaluations/m7/SUMMARY.md`. Use this
structure:

```markdown
# M7 Coaching Evaluation Summary

## Dataset
- Matches scored:
- Modes:
- Languages:
- Death-band coverage:
- Run failures excluded:

## Dimension results

| Dimension | Pass | Mixed | Fail |
|---|---:|---:|---:|
| Evidence fidelity | | | |
| Coaching usefulness | | | |
| Qualification | | | |
| Holistic coherence | | | |

## Recurring findings

| Finding | Occurrences | Affected matches |
|---|---:|---|

## Interpretation

Human-written observations.

## Recommendation

<one code>

## Rationale

Why that recommendation was chosen.
```

The recommendation is exactly one of:

- `proceed_to_targeted_fixes`
- `collect_more_matches`
- `do_not_advance`

No numeric threshold converts the five scores into that choice. The rationale
is required. The recommendation does not edit knowledge status, prompts, or
code.

## 10. Non-goals and prohibited changes

M7 does **not**:

- Build a generalized evaluation framework or a Python validator for
  `m7_evaluation.yaml`
- Introduce an LLM judge or a second LLM call for scoring
- Create numeric ranking, leaderboards, or weighted composite scores
- Automatically change knowledge-entry `status`
- Expand the number of coaching LLM calls per match
- Modify `match_shadow.py`, `match_report.py`, `match_coaching.py`,
  `match_audit.py`, or `knowledge_validation.py` in order to run M7
- Activate production coaching, public UI, or a pipeline flag
- Require CI to hold VODs or pinned local analyses
- Hash every upstream analysis artifact
- Merge M5 audit codes and M7 finding codes into one list
- Reopen scenario ownership, Game Flow builder rules, or the evidence-contract
  freeze to make scores look better

## 11. Milestone completion (no coding authorized)

M7 completion establishes whether the human evaluation supports advancing to
targeted work. It does not authorize software changes. Any subsequent coding
milestone requires separate, explicit authorization and its own scope.

Until that separate authorization:

- Do not implement an evaluation framework.
- Do not add a CLI scoring command.
- Do not treat this contract, a completed `SUMMARY.md`, the recommendation
  `proceed_to_targeted_fixes`, or any heading that once said “ready for
  coding” as permission to change coaching software.

| Step | Action | Status |
|------|--------|--------|
| M4 | Match coaching foundations | Completed |
| M5 | Report evidence audit | Completed |
| M6 | Knowledge validation | Completed (`7ff14c1`) |
| M7 | This contract, then the human evaluation pass | Contract accepted 2026-12-15; evaluation pass complete |
| M8–M10 | Controlled release | Pending |

Order after this document is accepted:

1. Accept the contract. No code. Done 2026-12-15.
2. Select at least five local matches and record gaps the corpus cannot fill.
3. Run the preparation workflow and freeze artifacts.
4. Score scored matches. Log run failures separately.
5. Write `SUMMARY.md` with one recommendation and a rationale.
6. Stop. A later milestone, if authorized, owns any prompt, knowledge, or
   evidence change.
