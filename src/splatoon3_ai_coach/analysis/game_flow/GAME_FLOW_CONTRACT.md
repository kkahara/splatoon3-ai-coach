# Game Flow contract

**Status:** M1A design. Not implemented. No module, model, test, or command exists.
**Worktree:** `feat/coaching-architecture-redesign` at `49c4e48`.
**Reviewed source set:** `m1a_basis_review.zip` in this worktree. Tower transition drafts outside that archive are not sources.
**Artifact name:** `game_flow.json`, named by `AGENTS.md`. The file is not written by `analyze`. This milestone does not add a writer.

Labels used below:

| Label | Meaning |
|-------|---------|
| **Established** | A class, helper, or field that exists in the repository today. The source is named. |
| **Proposed** | A Game Flow structure that does not exist in code. Naming it here does not create it. |
| **Unresolved** | An approved open decision. This contract sets no value for it. |

`docs/CoachingArchitectureRedesign.md` section 4.12 is an illustration. It does not establish field names, requiredness, or serialization. Nothing in this contract is inferred from that JSON.

This milestone does not move `coach/game_clock.py` or `coach/playback_clock.py`.

## 1. Established inputs

Game Flow, when implemented, may only read these objects. It may not change them.

### Events and scenarios

`GameEvent` (`vision/models.py`) has no identity field. The deterministic key is `analysis/scenarios.py::event_id`. It does not mutate the event. The format is `{event_type}:{start_time:.3f}:{reason or '-'}:{splat_fingerprint or '-'}`.

`Scenario.scenario_id` (`analysis/scenario_models.py`) is assigned in `scenarios._scenario` as `{scenario_type.value}:{start_time:.3f}`.

Implemented scenario types (`scenario_context._IMPLEMENTED`) are `death_episode`, `engagement`, and `map_check`. `Scenario.event_ids` is the ownership list. `ScenarioRelations` holds temporal associations only: `leads_to_death_episode_id`, `follows_death_episode_id`, `preceded_by_engagement_id`, `next_engagement_id`.

`CombatContext.trade_candidate` is an established window flag, not a trade.

### Time and match end

Canonical times are video times: `GameEvent.start_time`, `Scenario.start_time` / `end_time`, `GameStateSnapshot.timestamp`.

`analysis/match_bounds.py::match_end_time` is the `start_time` of the first `MATCH_END` event, or `None` when there is no such event. `before_match_end` keeps items strictly before that time. `GameEventReason.CLOCK_ZERO` identifies a `MATCH_END` detected from the raw timer reaching zero. It is not itself a clock observation. `GameEventReason.HUD_LOSS` identifies the fallback based on HUD loss and is not a clock reading. `GameEvent.confirmation` may be `finish_screen` or `None`. There is no finish detector.

Observed countdown samples are `GameClockObservation` (`coach/game_clock.py`): `video_time`, `seconds_remaining`, `confidence`, `display`, `source="timer_detection"`. `GameClock.at` returns the nearest sample inside `max_gap_seconds` and does not invent values. `GameStateSnapshot.match_time_remaining` is held or smoothed state. It is not an observed clock sample.

`ObjectiveStopBounds` (`coach/objective_temporal_facts.py`) is the established bounded-stop model. Its fields are `last_progress_observed_at`, `first_no_progress_observed_at`, and `no_progress_confirmed_through`. Game Flow does not rename it and does not use it as the general interval-edge type.

### State Game Flow may segment

These are snapshot and evidence fields, not Game Flow fields.

Four established source definitions support the roster, special, and low-ink rows. They are not Game Flow types.

| Definition | Kind | What it establishes |
|------------|------|---------------------|
| `NumbersState` in `analysis/player_count_series.py` | `Literal` type alias, not a Pydantic model or class | `"even"`, `"advantage"`, `"disadvantage"` |
| `PlayersEvidence` in `analysis/scenario_evidence.py` | Pydantic model | Nested `PlayerCountPoint` trajectory, `at_anchor`, `at_death`, and `unreliable_intervals` |
| `SpecialEvidence` in `analysis/scenario_evidence.py` | Pydantic model | Nested gauge observations, `ready_onsets`, and `state_at_anchor` derived from one reading |
| `LowInkInterval` in `analysis/low_ink_context.py` | Pydantic model | `event_id` from `scenarios.event_id(event)`. Bounds come from `interval_bounds`. `end_time_observed` is false when the source event never closed; the bounds are then a single instant. Overlap is closed-interval intersection (`overlaps_scenario`); touching endpoints count. |

| Established source | Fields |
|--------------------|--------|
| `GameStateSnapshot` | `player_lifecycle` (`unknown`, `alive`, `dead`, `countdown`, `respawned`, `awaiting_control`); `match_phase`; `ally_alive_count`; `opponent_alive_count`; `low_ink_present`; `map_overlay_present`; `evidence_ids`; `source_frame` |
| `PlayersEvidence` / `PlayerCountPoint` (`analysis/scenario_evidence.py`) | `video_time`, `ally_alive_count`, `opponent_alive_count`, `reliable`; `unreliable_intervals` |
| `DeathEpisodeContext.numbers_state_at_death` | Established field whose value is the `NumbersState` type alias above. |
| `SpecialEvidence` | Established model above. A ready onset is not a `SPECIAL_READY` or `SPECIAL_USED` event. |
| `LowInkInterval` | Established model above, including `end_time_observed`. `LOW_INK` is not a scenario member. |
| `MapContext` | Overlay facts and `map_check_status`. `MapInkEvidence.observations` are sparse samples while the map is open. Ink does not set overlay fields. |
| `ZoneControlState` | `neutral`, `ally_control`, `opponent_control`, `unknown` |
| `ZoneControlQuality` | `observed`, `held`, `unknown` |
| `ZoneControlSample` | `video_time`, `state`, `quality`, `evidence_ids` |
| `ZoneControlTransition` | `video_time`, `from_state`, `to_state`, `evidence_ids`. No `quality` field. |
| `ScoreSample` | `ally_remaining`, `opponent_remaining`, per-side `ScoreQuality`, penalties and `PenaltyQuality`. A value is present only when that side's quality is `observed`. `not_shown` is not zero. |
| `ObjectiveProgressObservation` | `game_mode_id`, `team`, `video_time`, `value_kind`, `value_label`, `original_value`, `progress_state_from_previous` (`progress`, `no_progress`, `unknown`), `normalized_progress_amount`, `objective_evidence_ids` |
| `MatchIntroReading` | `stage_id`, `battle_mode_id`. Either may be `None`. This is not a `GameEvent`. |

Splat Zones score and zone-control samples are mode-gated in the existing builders. A match whose mode is not `splat_zones` has no those samples.

### Objective snapshot fields that are not coaching-authorized

These fields exist on `GameStateSnapshot`. Presence in the snapshot is not `coaching_allowed: true`.

| Established field | Values in code |
|-------------------|----------------|
| `tower_control_state` | `ally_control`, `opponent_control`, `returning`, `unknown` |
| `rainmaker_possession_state` | `unknown`, `neutral`, `ally_possession`, `opponent_possession` |
| `basket_state` | `open`, `closed`, `unknown` |
| `clam_score` | `ClamScoreObservation` or `None` |

`GameEventType` has `ZONE_CONTROL_CHANGED`. No Tower Control transition event type exists in the reviewed source set. `TOWER_DETECTED` is a detection event and does not establish Tower ownership or a control transition. `GameEventType` has no Rainmaker or Clam event type. This contract does not add those types and does not describe Tower transitions from any document outside the review archive.

## 2. Proposed artifact

`game_flow.json` is one object per analysis. Every key below is **proposed**. Requiredness is proposed and is not taken from section 4.12.

| Proposed key | Role |
|--------------|------|
| `analysis_id` | Copy of the existing `AnalysisIdentity.analysis_id`. Established source field, proposed location in this file. |
| `match` | Identity and domain. See below. |
| `availability` | One row per evidence kind the builder considered. |
| `phases` | Clock intervals. Boundaries are unresolved. |
| `segments` | Maximal same-state intervals on one track. |
| `sequences` | Chains that reference existing scenarios or `event_id` strings. |
| `situations` | Facet vectors at sequence anchors and segment edges. |

Proposed `match` keys:

| Proposed key | Source it may copy | Rule |
|--------------|--------------------|------|
| `battle_mode_id` | `MatchIntroReading.battle_mode_id` | `None` stays unresolved. No default mode. |
| `stage_id` | `MatchIntroReading.stage_id` | `None` stays unresolved. |
| `domain_start` | First in-match snapshot `timestamp`, when one exists | Proposed selection rule. |
| `domain_end` | `match_bounds.match_end_time` | `None` means the domain is the rest of the video. |
| `domain_end_reason` | `GameEvent.reason` of that `MATCH_END` | `clock_zero` or `hud_loss` only. `hud_loss` is not a clock value. |

Proposed availability row: `kind` (string naming an established producer), `coaching_allowed` (boolean or absent), `coverage_note` (text, not a required fraction). A row is coaching-authorized only when `coaching_allowed` is exactly `true`. Missing, `null`, `false`, or any other value means not authorized. A row may exist so a reviewer can see that a detector ran. That visibility does not authorize coaching use.

No `game_flow_version` key is established. A version field may be added later as its own proposal. It is not required by this contract.

Rebuild determinism is **proposed**: the same stored analysis should produce the same bytes. It is not a property of current code, because no builder exists.

## 3. Phases

**Unresolved — D4.** No phase boundary is a contract value.

The redesign document proposes clock windows (`opening`, `mid`, `final_minute`, and `post_regulation_unclassified` for ranked modes). Those names and cutovers stay proposals under D4. This contract does not adopt 5:00, 4:00, 3:00, 2:30, or 1:00 as settled edges.

When a later decision sets boundaries, each edge must be a **proposed** `IntervalEdge`, not an `ObjectiveStopBounds`:

| Proposed field | Meaning |
|----------------|---------|
| `earliest` | Earliest video time still consistent with the observations |
| `latest` | Latest video time still consistent with the observations |

`earliest <= latest` is a proposed invariant. The pair is not a rename of `ObjectiveStopBounds` and does not replace it. An observed game clock on an edge, if attached, is the `GameClockObservation` returned by `GameClock.at`. `at` returns the nearest qualifying observation inside `max_gap_seconds` and does not guarantee that the observation occurred at the requested time. The observation's original `video_time` must be retained. Associating it with an `IntervalEdge` does not mean the clock was observed at the edge. If `at` returns `None`, the clock is absent. Remaining time is not computed from video time.

`post_regulation_unclassified`, if that proposed name is later adopted, means play after the last usable timer reading when `match_end_time` is `None`. It does not mean overtime. Overtime is not detected.

`MatchPhase.opening_countdown` is the frozen pre-GO plate. It is not a Game Flow phase and not `PlayerLifecycle` `countdown`.

## 4. Segments

A **proposed** segment is one track, one state value, and two `IntervalEdge` values. Unknown gaps are segments whose state is the established `unknown` (or `None` where the source uses `None`). They are not filled in.

| Proposed track | Established state it may copy | Coaching use |
|----------------|--------------------------------|--------------|
| `player_lifecycle` | `GameStateSnapshot.player_lifecycle` | Only if that kind's availability row is exactly `coaching_allowed: true` |
| `roster` | `PlayerCountPoint` counts and `reliable` | Same rule. Unreliable intervals are not counted as observed counts. |
| `special_gauge` | `SpecialEvidence` readings | State only. A segment ending is not a special activation. |
| `low_ink` | `LowInkInterval`, including `end_time_observed` | The interval is the event interval, not a new event. |
| `map_overlay` | `MAP_OVERLAY` events and `MapContext.map_check_status` | Ink samples stay points (`MapInkEvidence.observations`), not a track. |
| `zone_control` | `ZoneControlSample.state` and `quality` | Splat Zones only, and only when authorized. `held` is continuity, not a new observation at that timestamp. |
| `objective_progress` | `ObjectiveProgressObservation.progress_state_from_previous` | Per team. `unknown` stays `unknown` across gaps. |
| `tower_control` | `GameStateSnapshot.tower_control_state` | **Proposed** inspection segment only. Not coaching-authorized. No transition events are defined here. |
| `rainmaker_possession` | `GameStateSnapshot.rainmaker_possession_state` | Same: inspection only, not authorized. |
| `clam_basket` | `GameStateSnapshot.basket_state` | Same. Team attribution is not an established field of `basket_state`. |

An unclosed `LowInkInterval` (`end_time_observed: false`) represents an observed instant, not a sustained interval. Game Flow must preserve that status and must not extend the low-ink state beyond the observed instant.

`ScoreSample` counts are samples, not a segment track. A proposed count comparison may cite two samples. It may not invent the difference as a source field. `score_context` does not store a remaining difference. That comparison is the section 5 facet `remaining_count_differential`. It is not a lead.

## 5. Situations and mode definitions

A **proposed** situation is a facet vector at one video time. A principle does not need a named situation, and a knowledge entry cannot create one.

| Proposed facet | Established input | If the input is missing |
|----------------|-------------------|-------------------------|
| `lifecycle` | `player_lifecycle` | `unknown` |
| `numbers_state` | Counts on a reliable `PlayerCountPoint`, using the existing `NumbersState` vocabulary | Absent. Do not invent `even`. |
| `ally_alive_count`, `opponent_alive_count` | Those count fields | `None` |
| `zone_control` | `ZoneControlState` when the mode is Splat Zones and the sample quality is `observed` or `held` | `unknown`. `held` must stay labeled `held`. |
| `remaining_count_differential` | **Proposed** arithmetic `ally_remaining - opponent_remaining` when both `ScoreSample` sides are `observed`. | Absent unless both sides are `observed`. |
| `special_gauge` | `SpecialEvidence.state_at_anchor` or the reading's own state | `not_observed` when the gauge is hidden or missing. That is not `not_ready`. |
| `low_ink` | Overlap with a `LowInkInterval` | Absent. Absence is not "ink was fine." |
| `progress` | `progress_state_from_previous` | `unknown` |

Amendment 2026-12-10: `remaining_count_differential` supersedes the proposed `count_lead` facet. The artifact field is `remaining_count_differential`. `count_lead` is not an artifact field. Positive means the ally team has more remaining points. Negative means the opponent has more remaining points. Zero means equal remaining counts. The value does not establish which team has the in-game lead. Game Flow produces no lead-owner field. It is allowed only when both inputs exist. It is not a judgment and not a cause.

Mode objective tracks:

| Mode | Established objective vocabulary in this archive | Proposed Game Flow use |
|------|--------------------------------------------------|------------------------|
| Turf War | No objective counter on `GameStateSnapshot` | No objective track. Facets that need a holder stay absent. |
| Splat Zones | `ZoneControlState`, `ScoreSample`, `ObjectiveProgressObservation` for `game_mode_id` `splat_zones`, `ZONE_CONTROL_CHANGED` | Usable for coaching only with `coaching_allowed: true` on those kinds. |
| Rainmaker | `rainmaker_possession_state` and rainmaker count fields on the snapshot | Inspection segments only. Not coaching-authorized. No possession event type exists. |
| Tower Control | `tower_control_state` including `returning` | Inspection segments only. Not coaching-authorized. No Tower Control transition event type exists in the reviewed source set. `TOWER_DETECTED` is a detection event and does not establish Tower ownership or a control transition. Checkpoint and marker fields are not given transition meaning here. |
| Clam Blitz | `basket_state`, `clam_score` | Inspection segments only. Not coaching-authorized. `basket_state` has no team. |

A mode may later define a mechanics label as a closed mapping from facet values. That label is **proposed**, reviewed as mechanics, and must exist before a coaching principle may cite it. No such label is defined in this contract.

## 6. Sequences

A **proposed** sequence references established ids. It does not add `Scenario.event_ids` and does not create a `GameEvent`.

| Proposed kind | Required established reference | If the reference is missing |
|---------------|--------------------------------|-----------------------------|
| `death_recovery` | One `Scenario` with `scenario_type` `death_episode`, plus its `scenario_id` | The sequence is omitted. |
| `splat_cluster` | One `Scenario` with `scenario_type` `engagement`, plus its `scenario_id` | The sequence is omitted. |
| `objective_exchange` | Two or more `ZoneControlTransition` values, or `GameEvent`s whose `event_id` is for `zone_control_changed`, in time order | The sequence is omitted. It is not emitted with a guessed holder. |

`death_recovery` may list the member keys already stored on that scenario by calling `event_id` for each owned event. It may copy `DeathEpisodeContext.end_reason`, including `match_end`. `match_end` is a terminal end, not a respawn.

`map_check` scenarios are not sequences. Map overlays stay on the `map_overlay` track.

A splat followed by a death is not a new sequence kind. The established link is `ScenarioRelations.leads_to_death_episode_id` and, separately, `CombatContext.trade_candidate`. Neither is causation.

`objective_exchange` is specified for Splat Zones `ZONE_CONTROL_CHANGED` only. Tower, Rainmaker, and Clam exchanges are not defined. Their snapshot fields do not become exchanges.

## 7. Uncertainty

**Unresolved — D5.** This contract defines no gap seconds, bound width, or coverage fraction.

Established quality words stay as they are: `ZoneControlQuality`, `ScoreQuality`, `PenaltyQuality`, and `PlayerCountPoint.reliable`. `held` is not `observed`. `unknown` is not a holder and not a lost objective.

The redesign's support words `confirmed`, `strongly_supported`, `possible`, `mixed`, and `unknown` are **proposed** labels for a future builder. They are not fields on current models. Until D5 sets the mapping from established quality onto those labels, a Game Flow item copies the established quality and does not invent a support label.

**Unresolved — D9.** Pattern-count minimums are not Game Flow rules. This contract defines none.

## 8. Provenance

Every proposed segment, sequence, and situation carries at least one reference. A reference is one of:

| Proposed reference | Established value it holds |
|--------------------|----------------------------|
| `event_key` | Return value of `scenarios.event_id(event)` |
| `scenario_id` | `Scenario.scenario_id` |
| `snapshot_time` | `GameStateSnapshot.timestamp` |
| `evidence_ids` | The `evidence_ids` already stored on that event, sample, or snapshot |

`GameEvent.source_frames` may be copied. They are not new frames. Game Flow does not mint an event key, does not edit `event_ids`, and does not persist a second ownership list.

Items at or after `match_bounds.match_end_time` are not included, using the same strict `<` test as `before_match_end`.

## 9. What Game Flow cannot own or infer

- Coaching principles, advice, fight quality, or causal conclusions.
- A special activation from a gauge reading or from a gauge segment ending.
- Player attribution for a zone, score, Tower, Rainmaker, or Clam change.
- Match result, overtime, or a finish time other than `MATCH_END`.
- Interpolated ink, position, roster, or objective state across an unknown gap.
- Remaining time computed from video time, or `match_time_remaining` presented as an observed clock.
- New `GameEvent`s, including Tower, Rainmaker, and Clam events.
- Regrouping of `Scenario.event_ids` or a change to scenario type.
- Coaching use of any kind whose `coaching_allowed` is not exactly `true`.

## 10. Open decisions recorded here

| Id | Status in this contract |
|----|-------------------------|
| D4 | Phase names and clock boundaries are unresolved. |
| D5 | Support thresholds and gap tolerances are unresolved. Established quality fields are copied instead. |
| D9 | No pattern-count rule. |
| Clock module move | Not part of M1A. |
| `coaching_allowed` registry | The flag rule is approved in `AGENTS.md`. The registry module does not exist. Until it does, objective snapshot fields for Tower, Rainmaker, and Clam are not exactly `true`. |
