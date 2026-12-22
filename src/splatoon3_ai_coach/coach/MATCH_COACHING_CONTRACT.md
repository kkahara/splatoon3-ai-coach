# M4 contract: match-level coaching

**Status:** M4A contract accepted. This document is the implementation authority for that milestone. U1 and U2 are accepted. Section 2.6 is the evidence-alias order. The determinism test treats identical file bytes and reversed sequence order as separate assertions, so `game_flow_sha256` stays the hash of the exact bytes read.
**Worktree:** `feat/coaching-architecture-redesign`. Game Flow builder is `b9e9127`. Game Flow persistence is `58d1121`.
**Scope of this acceptance:** the M4A design only. It does not implement the context builder, and it does not authorize M4B–M4E. Staging and committing are separate actions.

Labels:

| Label | Meaning |
|-------|---------|
| **Established** | Present in the repository today. The source is named. |
| **Proposed** | An M4 rule or schema. Naming it here does not create it. |
| **Unresolved** | A choice this draft leaves open. Implementation sets no value for it. |

`docs/CoachingArchitectureRedesign.md` remains the architecture proposal. Where this contract narrows that proposal for M4, the narrower rule is the one M4 implements. It does not revoke a later milestone that this contract explicitly leaves in place.

## 0. What exists today

Verified by reading the current tree. This section is not a schema.

| Piece | Established state |
|-------|-------------------|
| Game Flow artifact | `game_flow.json`, written at the end of `write_scenarios` (`analysis/pipeline.py`). `run_analysis` and `refuse_analysis` both reach that writer. Models are `analysis/game_flow/models.py`. |
| Game Flow contents | `analysis_id`, `match` (`domain_start`, `domain_end`, `domain_end_reason`, `battle_mode_id`, `stage_id`), `availability`, `phases`, `segments`, `sequences`, `situations`. `phases` is empty and the model rejects a non-empty list. There is no `game_flow_version` and no segment id. |
| Availability | Eleven kinds in `build.AVAILABILITY_KINDS`. Every row is written with `coaching_allowed=None`. A null flag does not authorize coaching. |
| Sequences actually emitted | `death_recovery` and `splat_cluster`. `objective_exchange` is a legal kind and the builder does not emit it. |
| Objective tracks the builder copies | `zone_control` and score differential are filled only when `battle_mode_id` is `splat_zones`. `tower_control`, `rainmaker_possession`, and `clam_basket` segments are copied from snapshot fields for any match that has snapshots. Those three snapshot fields are not coaching-authorized. |
| Progress | The M3 writer passes `progress_observations=()`. Progress facets stay `unknown` unless a stored observation is later supplied. The writer does not call `splat_zones_objective_observations`. |
| Scenario facts | `ScenarioContext` in `analysis/scenario_context.py`. `objective` is excluded from ordinary serialization and is inspection-only. Relations are temporal associations. `CombatContext.trade_candidate` is a window flag. |
| Evidence envelope | Not implemented. `docs/CoachingArchitectureRedesign.md` section 6 is a proposal. There is no `EvidenceItem` module and no kind registry in code. |
| Knowledge packs | `docs/coaching_knowledge/MODE_COACHING_KNOWLEDGE_TEMPLATE.md` only. No mode entries. No `configs/coaching_knowledge/*.yaml`. No entry has status `accepted`. |
| LLM boundary | `coach/llm_client.py::LLMProvider.complete(system_prompt, user_prompt) -> str`. The current prototype calls it once per selected death unit. `CoachingAssessment` is that per-unit reply. CI does not call a provider. |
| Coaching fingerprint | `coach/artifacts.py::UPSTREAM_COACH_EVIDENCE_FILES` is `vision_manifest.json`, `scenarios.json`, `scenario_contexts.json`. `game_flow.json` is not in that tuple. |
| Match result | No established field. The knowledge template lists match result and overtime as not observable. |

M4 reads these artifacts. It does not extend the Game Flow builder, detector, or fusion.

## 1. Purpose

Given one completed analysis, M4 produces one evidence-grounded coaching assessment of the whole match.

Division of responsibility:

| Layer | Owns | Does not own |
|-------|------|----------------|
| Detection and fusion | What the recording showed | Coaching |
| Game Flow | Match-level mechanics reading of stored evidence | Judgments, principles, advice |
| Context builder | One bounded, deterministic input for that match | New facts, new segments, rankings |
| Knowledge packs | Reviewed principles and their limits | Validators, Game Flow state |
| LLM | The coaching assessment | Game-state facts |

Holistic first. M4 does not add aim, movement, special-use, death, or flanking pipelines. A later lens is data over this same context. M4 stores no lens spec and makes no second coaching call. Decision D15 stays a later rule and is not implemented here.

## 2. Match coaching context

**Proposed** model: `MatchCoachingContext`. Built in `coach/`. `analysis/` does not import it.

The illustrative schema in the M4 proposal, which embedded the whole `GameFlow` plus every `ScenarioContext`, is not the schema. The persisted Game Flow file stays the source artifact. The context is a projection of the authorized parts, with references back to that file.

### 2.1 Identity and versions

| Field | Rule |
|-------|------|
| `context_schema_version` | Accepted literal `m4a-2`. |
| `analysis_id` | Copied from `game_flow.json`. The builder refuses to run when that id is missing or empty. It does not invent one. |
| `battle_mode_id` | Copied from `GameFlow.match`. Null stays null. |
| `stage_id` | Copied from `GameFlow.match`. Null stays null. |
| `game_flow_sha256` | SHA-256 of the exact `game_flow.json` bytes that were read. Reordering a JSON array changes those bytes, so this hash changes. The context includes the hash. |
| `knowledge_pack_sha256` | SHA-256 of the exported pack bytes, or null when no pack file is selected. |
| `prompt_version` | Identifier of the system-prompt file. The prompt text is not copied into the context. |
| `limitations` | Closed codes from section 2.5, plus a short factual note where the code needs one. |

The model identifier is recorded on the execution record at call time. It is not part of the context. A context rebuilt from the same files is byte-identical across models.

There is no match-result field. The context carries limitation `match_result_unavailable`.

### 2.2 Authorized projection

The builder copies Game Flow records whose track or kind is in the allowlist. It drops the others. Dropping a track does not rewrite `game_flow.json`.

| Source | Included |
|--------|----------|
| `match` domain fields | Yes, including nulls. `domain_end_reason` of `hud_loss` is copied as that reason, not as a clock value. |
| Segments on `player_lifecycle`, `roster`, `special_gauge`, `low_ink`, `map_overlay` | Yes. |
| Segments on `zone_control` and `objective_progress` | Yes when `battle_mode_id` is `splat_zones`. For every other mode, including a null mode, they are omitted. |
| `score` availability and `remaining_count_differential` | Yes when the Game Flow situation already carries a differential and the mode is `splat_zones`. The context builder does not recompute it. |
| Sequences `death_recovery` and `splat_cluster` | Yes, including a null `scenario_id` when that is what Game Flow stored. |
| Situations | Facets are copied. Facet fields that belong to an omitted track are set back to the Game Flow unknown or null value for that field. Provenance lists are filtered to references that remain on included records. |
| `phases` | Omitted. Limitation `phases_unavailable`. |
| Segments on `tower_control`, `rainmaker_possession`, `clam_basket` | Omitted. Limitation `track_not_authorized` names each omitted track that had at least one segment. |
| Sequence kind `objective_exchange` | Omitted if a future builder emits one. M4 does not ask the model to invent exchanges. |

`coaching_allowed` on availability rows stays null in the source file. The context does not flip it to true. Authorization for this milestone is the table above. Limitation `coaching_allowed_unset` records that fact.

Special-gauge state in the context comes from Game Flow segments and facets. Those readings were stored gauge observations, not contextualized coaching-validity flags. `ScenarioContext.special` is not copied.

### 2.3 Scenario projection

For each included sequence that has a `scenario_id`, the builder loads that id from `scenario_contexts.json`. A missing id is a context-build failure, not a blank scenario. An id that Game Flow omitted stays out.

Copied fields, when present on the context:

- `scenario_id`
- `death_episode.end_reason`, `death_time`, `respawn_time`, `active_again_time`, `death_to_respawn`, `death_to_active_again`, `numbers_state_at_death`, `is_first_death`, `time_since_previous_splat`, `seconds_since_roster_change`
- relation ids `leads_to_death_episode_id`, `follows_death_episode_id`, `preceded_by_engagement_id`, `next_engagement_id`
- `preceded_by_trade_candidate`, retained as a window flag

The `objective` field is not read. Map ink samples are not copied in this milestone. Limitation `map_ink_not_in_context` is set when `scenario_contexts.json` contains any ink observation. The model receives no ink percentages.

### 2.4 Evidence references

**Accepted** `EvidenceRef` (`m4a-2`):

| Field | Rule |
|-------|------|
| `alias` | `E1`, `E2`, … in the deterministic order of section 2.6. An alias is a prompt handle. It is not an event id and it is not written into `game_flow.json`. |
| `source` | `segment`, `sequence`, `situation`, or `scenario` |
| `track` | Segment track, or null |
| `anchor_time` | Sequence or situation anchor, or null. Video-relative identity and ordering only. |
| `start_earliest`, `end_latest` | Segment edges, or null. Video-relative identity and ordering only. |
| `state` | Copied segment state, or null |
| `scenario_id` | Copied when the source record has one |
| `event_keys` | Copied from Game Flow provenance |
| `snapshot_times` | Copied from Game Flow provenance |
| `evidence_ids` | Copied from Game Flow provenance |
| `game_clock` | Optional observed timer evidence, or null |

`game_clock` is secondary coaching evidence. When present it is an `EvidenceGameClock` whose `seconds_remaining` and `display` are copied from a `GameClockObservation` returned by existing `GameClock.at` rules (raw usable timer detections only). `observation_video_time` is that sample’s own video time. `gap_seconds` is the absolute distance between the lookup time and that sample; it is not a remaining-time estimate. `source` is always `timer_detection`.

Lookup time is `anchor_time` when set, else `start_earliest`. When neither is available, or when `at` returns `None`, `game_clock` stays null. A missing timer lookup is null, never an inferred value. Remaining time is never computed from video time, match duration, opening length, or held/smoothed `GameStateSnapshot.match_time_remaining`. Samples at or after `MATCH_END` are excluded before the clock is built.

Every reference resolves to a record in the `game_flow.json` that `game_flow_sha256` names, or to a `scenario_id` in `scenario_contexts.json`. A reference with no `event_keys`, `scenario_id`, `snapshot_times`, or `evidence_ids` is rejected. `source_frames` alone does not satisfy that rule, matching `GameFlowProvenance`.

The builder creates references only from records it included. It does not manufacture timestamps, event keys, scenario ids, or game-clock values.

### 2.5 Limitation codes

Closed vocabulary:

| Code | When it is present |
|------|--------------------|
| `match_result_unavailable` | Always in M4. |
| `phases_unavailable` | Always, while Game Flow phases are empty. |
| `coaching_allowed_unset` | Always, while every Game Flow availability row has a null flag. |
| `knowledge_pack_empty` | No accepted entry was selected. |
| `progress_not_supplied` | Every included progress facet is `unknown` and no progress segment was included. |
| `track_not_authorized` | One or more unauthorized tracks had segments. The note lists the tracks. |
| `map_ink_not_in_context` | A scenario context contains ink observations. |
| `mode_unresolved` | `battle_mode_id` is null. |
| `domain_end_unobserved` | `domain_end` is null. |

Codes are facts about the input. They are not coaching conclusions.

### 2.6 Determinism

This sort assigns `E1`, `E2`, and the rest. It applies only to evidence records. Knowledge entries stay in their own list, ordered by knowledge id, and receive no `E` alias.

Each evidence record has one ordering timestamp:

| Source | Ordering timestamp |
|--------|--------------------|
| Segment | `start.earliest` |
| Situation | `anchor_time` |
| Sequence | `anchor_time` |
| Scenario | `anchor_time` of the sequence that included the projection |

A scenario projection takes its time from that sequence. The builder does not read a time from `ScenarioContext`, from `death_time`, or from any other scenario field. One sequence with a `scenario_id` produces one scenario record. Two sequences that name the same `scenario_id` produce two scenario records, each ordered by its own sequence anchor.

A timestamp is usable when it is a finite number. A segment with no `start.earliest`, a situation or sequence with no `anchor_time`, and a scenario whose sequence has no `anchor_time` have no usable timestamp. The builder does not replace a missing timestamp with `0`, with the other edge, or with a nearby record.

Sort key, applied in order:

1. Records with a usable timestamp, ascending. Records with no usable timestamp come after all of them.
2. Source rank at the same position: segment, then situation, then sequence, then scenario. A scenario record therefore follows the sequence it came from when they share an anchor.
3. Canonical JSON of the included record, using the serialization rules below.

File order and input order are not part of the key.

Assign aliases after that sort. `E1` is the first record. Serialize the context with the same canonical JSON rules as `serialize_game_flow`: `sort_keys`, compact separators, `ensure_ascii=False`, nulls kept, one trailing newline.

The same `game_flow.json` bytes, `scenario_contexts.json` bytes, knowledge pack bytes, and prompt version produce identical `context.json` bytes. A file that parses to the same records in another order is a different source. Its `game_flow_sha256` differs, and so do the full context bytes. Section 2.6 still assigns the same evidence aliases and the same projected record order.

### 2.7 Knowledge slot

`knowledge` is a list of references defined in section 3. An empty list is valid. The builder does not fill it with principles from the model or from the template's interview questions.

## 3. Knowledge packs

Collection stays on the existing template, `docs/coaching_knowledge/MODE_COACHING_KNOWLEDGE_TEMPLATE.md`. Status meanings in that template stay in force. Decision D13 stays in force for a later production switch: a production practice-focus statement cites an `accepted` entry.

**Proposed for M4:**

- The first pack is Rainmaker, as a small set of principles, not a mode encyclopedia.
- An entry that needs Rainmaker possession, checkpoint position, carrying the Rainmaker, or who took the objective is `blocked_on_evidence`. Those entries are stored for the detector roadmap and are not injected.
- An entry may be injected only when its status is `accepted`, its mode is `rainmaker` or `all`, and every kind named in `observable_evidence.available` is on the M4 allowlist.
- `draft`, `proposed`, `engineering_proposed`, `coach_reviewed`, `contested`, and `retired` entries are not injected. Shadow runs do not relabel them as accepted.
- Exported runtime form, when an accepted entry exists, is `configs/coaching_knowledge/rainmaker.yaml` (decision D11). The context records that file's SHA-256.
- The validator checks that a cited knowledge id is in the context's `knowledge` list. It does not check that the principle is true, and a knowledge id does not make a game fact true.
- With no accepted Rainmaker entries, M4C and M4E still run. Limitation `knowledge_pack_empty` is set. The report may describe the observed flow. `next_match_advice` may be an empty list. Advice text that appears anyway carries `knowledge_grounding: none` and cites no knowledge id.

No other mode pack is required for M4.

## 4. One-call prompt

**Proposed** prompt file: `coach/prompts/coach_match_system.txt`. `prompt_version` is the identifier recorded in the context, not a hash of a provider response.

The user message is the canonical context JSON and nothing else. The system prompt instructs the model to:

1. Read the match as one sequence.
2. Name the turning points that the included records support.
3. Say what the player did well, where the evidence supports it.
4. Name at most one primary improvement opportunity.
5. Relate that opportunity to the match progression.
6. Offer practical next-match advice.
7. Say when the evidence is insufficient, including when the match result is unavailable.

The prompt forbids a loss explanation derived only from the match ending. It forbids ranking a list of mistakes. It forbids claims about omitted tracks, map ink percentages, phases, special activation, positions, assists, teammate actions, and who carried or rode an objective.

One `LLMProvider.complete` call produces the whole report. The call is not split across summary, moments, strengths, or advice.

**U1 — accepted.** The M4 shadow command makes exactly one `complete` call. A schema failure does not cause a second call, does not write a new `report.json`, and is recorded in `execution.json`. A previous valid `report.json` stays in place. Decision D7's repair call remains reserved for the later production validator and is not part of M4.

## 5. Coaching report

**Proposed** model: `MatchCoachingReport`. It is not `CoachingAssessment` and is not rendered by the current public report.

`report_schema_version` is `m4d-1` after acceptance.

| Field | Rule |
|-------|------|
| `match_summary` | Holistic account. May say the evidence is thin. |
| `key_moments` | List of moments. Each has `text`, `role` (`observation` or `interpretation`), and `evidence_aliases`. An `observation` has at least one alias. |
| `strengths` | List of the same shape. Empty is valid. |
| `improvement_opportunity` | One item of the same shape, or null when the model declines. |
| `supporting_evidence` | The aliases the report used. Every alias appears in the context. |
| `next_match_advice` | List of practical actions. Empty is valid. |
| `knowledge_ids` | Ids cited from the context. Empty when none are cited. |
| `knowledge_grounding` | `accepted` when every cited id was injected, otherwise `none`. |
| `limitations` | What the report itself declines to conclude. This list does not replace the context's limitation codes. |
| `lens` | Literal `holistic`. No other value is valid in M4. |

A provider reply is accepted when it is one JSON object, or when its last
top-level JSON object is that report. `report.json` stores that object and
omits any surrounding prose. A prose-only reply, a JSON array, and an object
that fails schema, alias, knowledge-id, or player-facing time checks stay
`report_invalid` (whole-report rejection; the statement-level withholding and
D7 schema-repair retry described in `AGENTS.md` and `EVIDENCE_CONTRACT.md`
remain reserved for the separate future production v2 validator milestone).
Fields are not rewritten, and a validation failure does not
cause another provider call. A player-facing time failure names the statement,
sentence, temporal expression, cited aliases, expected evidence, actual
evidence, and rejection reason. That diagnostic is not stored in
`execution.json`.

Player-facing time is checked against the aliases cited for that statement.
`match_summary`, `next_match_advice`, and `limitations` use
`supporting_evidence`. A time phrase is classified as match time, labeled
video time, unlabeled time, or duration. Match time in `key_moments`,
`strengths`, `improvement_opportunity`, and `limitations` is accepted when at
least one cited alias has that `game_clock.display` or `seconds_remaining`, or
when a `context.evidence` alias has that clock with an `observation_video_time`
inside a cited alias's closed `[start_earliest, end_latest]` interval (since an
`EvidenceRef` carries one clock rather than a separate end clock); a time that
exists only outside the cited aliases and intervals does not support those
statements.
Match time in `match_summary` is accepted when any evidence item in
`context.evidence` has that `game_clock.display` or `seconds_remaining`, because
the summary synthesizes the whole match without enumerating every alias.
Forward-looking `next_match_advice` is exempt from the observed match-time
check (for example, "at 30 seconds remaining, prioritize survival"), while
unlabeled and video-time checks still apply. Other cited aliases may support the
rest of the sentence and do not each need a clock. Labeled video time is accepted
only when a cited alias has that
video timestamp and `game_clock` is null. If the cited alias that owns the
video timestamp has a HUD clock, labeled video time is rejected. Unlabeled
video timestamps are rejected. A duration is accepted when a cited scenario
carries that duration, or when a cited segment's video span
`round(end_latest - start_earliest, 3)` equals that duration. An uncited
segment cannot satisfy the duration claim. Two separate intervals with the
same duration are not interchangeable, and matching durations are not summed
into one period. Numeric equality between a video timestamp and
`seconds_remaining` is not provenance: "35 seconds remaining" may match the
HUD clock, while "at 35.0 seconds" remains an unlabeled video timestamp.
Player-count expressions such as `1-versus-3`, `2-versus-3`, `1v3`, and `2v3`
are roster states, not timestamps.

An `interpretation` may cite evidence aliases. It does not introduce numbers, clock values, counts, or state words that are absent from the cited records. Causal wording is a `qualified_hypothesis` only under the v2 rule already in `coach/EVIDENCE_CONTRACT.md`: the statement cites the observations, states a mechanism, and qualifies uncertainty. Causal and unobservable wording remain a later validator milestone.

## 6. Shadow execution

**Proposed** command: `s3-coach coach-match <analysis_dir>`.

Default behavior writes the context and does not call a provider. `--call-llm` makes the one call defined in section 4.

Output directory: `<analysis_dir>/coach_match/`.

| File | Contents |
|------|----------|
| `context.json` | Canonical `MatchCoachingContext`. |
| `report.json` | Present only after a response validates. |
| `execution.json` | `prompt_version`, prompt hashes from `LLMProvider.input_hashes`, model identifier, call count, success or the failure class. No prompt body, no exception text, no player-facing prose beyond what `report.json` already stores. |

The command creates `coach_match/` if needed. It does not write `game_flow.json`, `scenarios.json`, `scenario_contexts.json`, `vision_manifest.json`, or `match_identity.json`. It does not add `game_flow.json` or `coach_match/` to `UPSTREAM_COACH_EVIDENCE_FILES`.

A provider exception or a schema failure leaves any previous `report.json` untouched and records the failure in `execution.json`. The analysis artifacts stay as they were. A context-only run writes `context.json` and an `execution.json` with `call_count: 0`.

`analyze` and `refuse` do not read `coach_match/` and do not delete it. Re-running `coach-match` replaces `context.json` and `execution.json`. It replaces `report.json` only after the new response validates.

## 7. Acceptance tests

These tests are the gate for each later milestone. CI never calls a provider. A test that needs a completion uses a stub of `LLMProvider.complete`.

| Group | Proves | Milestone |
|-------|--------|-----------|
| Context bytes | Identical input file bytes produce byte-identical `context.json` | M4A |
| Alias order | Reversing the sequence array in `game_flow.json` yields the same evidence aliases and the same projected record order. `game_flow_sha256` is the hash of the reversed bytes, so the full context bytes differ | M4A |
| Evidence integrity | Every alias resolves. A fixture with a dangling `scenario_id` fails the build. Unauthorized tracks are absent from the context and named in `track_not_authorized`. | M4A |
| Missing evidence | Null mode, null domain end, empty phases, empty progress, and a missing knowledge pack appear as the codes in section 2.5. The builder does not fill them. | M4A |
| Knowledge selection | A Rainmaker `accepted` entry is included. A `blocked_on_evidence` entry and an `engineering_proposed` entry are not. A Splat Zones entry is not included for a Rainmaker match. | M4B |
| Prompt construction | The user message equals the canonical context. The system prompt is the versioned file. | M4C |
| LLM boundary | A stub records exactly one `complete` call when `--call-llm` is set, and zero calls otherwise. | M4C, M4E |
| Report validation | A response missing an alias on an observation, or citing an unknown alias or knowledge id, produces no new `report.json`. | M4D, M4E |
| Shadow isolation | After a failed call, hashes of `game_flow.json`, `scenarios.json`, and `scenario_contexts.json` are unchanged. | M4E |
| Insufficient evidence | A fixture with no deaths and `match_result_unavailable` is accepted when the report's opportunity is null and the summary does not state a winner. | M4D |

The current per-unit suites stay in force. M4 does not change `CoachInput`, `claim_basis`, or `coach_system.txt`.

## 8. Out of scope

- Changes to `analysis/game_flow/build.py`, `models.py`, or `GAME_FLOW_CONTRACT.md`.
- Adding `game_flow.json` to the coaching fingerprint.
- Detection or fusion changes.
- A runtime evidence-envelope registry. The redesign's section 6 remains a later design.
- More than one coaching `complete` call, and any lens call.
- Ranking, leaderboards, and the public coaching UI.
- Knowledge packs for Splat Zones, Tower Control, Clam Blitz, or Turf War, except an `all` entry that the Rainmaker selection rules already allow.
- Treating Rainmaker possession, Tower ownership, or Clam basket state as coaching evidence.

## 9. Milestone order after acceptance

1. **M4A — Context.** Implement section 2 and its tests. No prompt file and no provider call.
2. **M4B — Rainmaker knowledge.** Collect entries on the existing template. Export YAML only for entries that meet section 3. An empty accepted pack does not block M4C.
3. **M4C — Prompt and one call.** Implement section 4 against stored analyses. Manual provider runs are outside CI.
4. **M4D — Report schema.** Implement section 5. Validation is schema, alias, and knowledge-id checks.
5. **M4E — Shadow command.** Implement section 6. Compare reports across matches before any production flag.

## 10. Accepted resolutions

| Id | Resolution |
|----|------------|
| U1 | The shadow path makes one `complete` call. Schema failure does not retry, does not write a new `report.json`, and preserves a previous valid report. D7 stays reserved for the later production validator. |
| U2 | Map ink stays out of the M4 context. `map_ink_not_in_context` records that exclusion. The model receives no ink percentages. |

No unresolved choice remains in this revision.
