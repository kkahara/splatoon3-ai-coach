# Deterministic catalog contract

**Status:** Offline catalog builder, read-only adapters, tests, and
`s3-coach catalog` are implemented. Prompt, payload, ID-pooling,
validator, live LLM, and production-default changes remain unauthorized.  
**Date:** 2026-12-20  
**Artifact name (when a later assignment writes it):** `match_catalog.json`  
**Depends on:** frozen `Scenario` ownership, `game_flow.json`,
`timeline-v1`, `DeathEpisodeContext`, `analysis/match_bounds.py`.

Labels:

| Label | Meaning |
|-------|---------|
| **Established** | Present in the repository today. The source is named. |
| **Contract** | A catalog rule this document freezes. Naming it here does not create a builder. |
| **Unresolved** | A value this contract refuses to invent. |

The catalog constructs named temporal facts. It does not judge tactics,
regroup `Scenario.event_ids`, emit `GameEvent`s, or replace timeline
continuity.

## 1. Layer responsibilities

| Layer | Owns |
|-------|------|
| Vision | Observations |
| Fusion | Deterministic state and `GameEvent`s |
| Scenario | Frozen ownership (`DEATH_EPISODE`, `ENGAGEMENT`, `MAP_CHECK`) |
| Game Flow | Match-level mechanics segments and sequences |
| Timeline | Significant events and continuity intervals |
| Catalog | Named intervals, transitions, and family-consecutive patterns |
| LLM | Coaching interpretation of cited facts |

Catalog items reference existing producers. They do not take ownership
away from those producers.

## 2. Availability classes

| Class | Meaning | v0 builder |
|-------|---------|------------|
| **A** | Existing authorized evidence | May emit |
| **A-opt-in** | Stored Tower / Rainmaker / Clam HUD facts, not coaching-authorized | Contract ids only |
| **B** | Needs a new or unauthorized detector | Contract ids only |
| **C** | Derived fusion over A facts | Later, after A items exist |

v0 emits class A items only. Tower, Rainmaker, Clam, spatial placement,
battle line, engagement geometry, painting action, special activation,
and Salmon Run stay out of the v0 builder.

## 3. Record kinds

Every item is one occurrence.

| Kind | Required fields |
|------|-----------------|
| `interval` | closed video bounds, duration, per-edge basis and certainty, state, coverage |
| `transition` | video time, `state_before`, `state_after` |
| `event_pattern` | ordered member refs and timestamps; derived counts are extra |

Shared envelope:

- `catalog_id`
- `catalog_type` (closed vocabulary)
- `kind`
- `availability_class`
- `start_video_time` / `end_video_time` / `video_time` as applicable
- optional `start_clock` / `end_clock` / `clock`
- `evidence_basis`
- coverage fields copied from the source when present
- canonical provenance
- `MATCH_END` clipping flags when applicable

`catalog_type` names the definition. `catalog_id` names the occurrence.

## 4. Interval boundary semantics

**Contract.**

1. The video interval is closed: `[start_video_time, end_video_time]`.
2. `duration = end_video_time - start_video_time`. Duration is never
   `300 - video_time`, and never copied from a different interval.
3. `MATCH_END` evidence stays exclusive, matching
   `analysis/match_bounds.py::before_match_end`: no catalog item starts
   at or after `MATCH_END`. An interval clipped at `MATCH_END` ends at
   that timestamp with `end_time_observed=false`.
4. Each edge carries `start_boundary_basis` or `end_boundary_basis`:

   | Basis | Meaning |
   |-------|---------|
   | `observed_event` | An established event sits at the edge |
   | `fused_state` | The edge is a fused lifecycle or state boundary |
   | `state_transition` | The edge is a confirmed state change |
   | `coverage_gap` | Observation stopped or a hard gap split the interval |
   | `match_end_clip` | The edge is `MATCH_END` clipping |
   | `observation_end` | The observation stream ended |
   | `unknown` | The source does not establish the edge |

5. Each edge carries certainty `exact`, `bounded`, or `uncertain`, copied
   from the timeline interval when that source exists.
6. Start and end event refs are optional provenance. If the source has a
   deterministic boundary and no event at that timestamp, keep the
   boundary and leave the event ref empty. Do not manufacture an event.
7. Item-level `evidence_basis` does not replace per-edge basis. The two
   edges may differ.
8. Unknown gaps stay unknown. Held intervals stay labeled `held`.

## 5. Identity and provenance

**Contract.** A catalog item represents one occurrence, not one type.

Two ally-control intervals keep different `catalog_id`s even when state,
duration, basis, and nearby events look similar. Two `3v2` roster states
at different times are two observations.

`catalog_id` is deterministic from:

- `analysis_id`
- `catalog_type`
- the source occurrence key (timeline interval id, event key, scenario
  id, or pattern member keys plus bounds)

`catalog_id` is not derived from payload aliases such as `E85`. Alias
assignment may change; catalog identity must not.

Canonical provenance refs:

| Ref | Established source |
|-----|--------------------|
| `event_key` | `analysis/scenarios.py::event_id` |
| `scenario_id` | `Scenario.scenario_id` |
| `timeline_interval_id` | `ContinuityInterval.id` (`int_…`) |
| `timeline_event_id` | `SignificantEvent.id` (`evt_…`) |
| `game_flow_segment_ref` | `track:state:start..end` as already used by timeline interval linkage. `GameFlowSegment` has no separate id. |

A later payload builder may map these refs to LLM aliases. The catalog
artifact stores the canonical refs.

H14 diagnostic mapping: the 27-second alive stretch is the timeline
interval whose video bounds are the stored `4:02` → `3:35` occurrence
and whose duration is `27`. Stored payload alias `E85` identifies that
occurrence in the historical timeline payload only.

## 6. HUD clocks

**Contract.** Chosen approach: optional injected clock resolver.

The core builder is video-time-first. It accepts
`clock_lookup: Callable[[float], CatalogClock | None] | None` and does
not import `coach/`. Clock construction from `vision_manifest.json`
happens outside the core function, the same split timeline already uses
with `ClockLookup`.

Rules:

- Video time is the canonical coordinate.
- HUD clock is an optional annotation.
- Attach a clock only when the resolver returns an observed timer
  sample.
- Retain that sample's own `video_time` and gap. Association with an
  edge does not mean the clock was observed at the edge.
- If the resolver returns `None`, the clock field stays absent.
- No interpolation that synthesizes a clock between missing timer
  observations.
- No clock from `300 - video_time`.
- No clock from held or smoothed `GameStateSnapshot.match_time_remaining`.
- `hud_loss` is not a clock reading.

Golden tests must show that any displayed clock is supported by an
observed sample. H13 `4:06` and H14 `4:02` / `3:35` are diagnostic
examples of that rule.

## 7. Alive stretches

| `catalog_type` | Definition |
|----------------|------------|
| `alive_stretch` | One bounded `player_lifecycle=alive` interval |
| `final_observed_alive_stretch` | The last observed alive interval in the match |
| `alive_at_match_end` | Emitted only when evidence supports that the player was alive at `MATCH_END` |

`final_observed_alive_stretch` does not claim survival until match end.

Start is the lifecycle interval's actual start bound. Attach
`match_started` or `player_active_again` when that event exists at the
bound. Do not require an event the source does not provide. Respawn
alone is not return of control; `ACTIVE_AGAIN` remains a separate
death-episode duration (`respawn_to_next_death` versus
`active_again_to_next_death`).

End at the next death, `MATCH_END`, or the supported observation
boundary, whichever the source interval already uses.

A closed source interval may have duration `0` when one sample is
bounded by the next state or quality change. Such an occurrence remains
an `alive_stretch` (and `final_observed_alive_stretch` /
`alive_at_match_end` when those classifications apply). The catalog
marks it with `values.point_observation=true`. Coaching-facing
consumers must treat that marker as a point observation, not a period.
The marker does not change the source interval, its bounds, or its
copied certainty. Positive-duration stretches omit the marker.

## 8. Absence and coverage

**Contract.** A zero count is valid only when all four hold:

1. The interval has known start and end boundaries.
2. The governing detector coverage spans the entire interval.
3. There are no unknown coverage gaps.
4. The count is computed from the relevant event population.

Otherwise the count is unknown, not zero. Apply this to `splats`,
`deaths`, `no_splat`, `no_death`, `no_special`, and
`no_control_change`. `special_activations` is always unknown. An omitted
event is not evidence that nothing happened.

This matches the timeline absence rule in
`SIGNIFICANT_EVENTS_CONTINUITY_CONTRACT.md` §3.6.

## 9. Consecutive families

**Contract.** Consecutive means consecutive within one event family.

Example: roster transition, local death, special-gauge change, roster
transition. The two roster transitions are consecutive roster
transitions.

v0 death patterns, deterministic and overlapping:

| `catalog_type` | Emission rule |
|----------------|---------------|
| `consecutive_deaths_2` | Every contiguous pair of local `DEATH` events |
| `consecutive_deaths_3` | Every contiguous triple |
| `consecutive_deaths_4plus` | Every contiguous run of length `>= 4`, starting at each eligible index |

A four-death run emits three pairs, two triples, and one 4-plus
pattern. Each occurrence keeps member `event_key`s and timestamps.

The same family rule applies to `consecutive_roster_transitions` and
`consecutive_zone_control_changes`. Unrelated events between family
members do not break consecutiveness.

These patterns are temporal sequences. They are not collapses, throws,
or fight outcomes.

## 10. Special-ready termination

Gauge state is not special activation. `special_activated` remains
unobservable.

| `catalog_type` | When it may be emitted |
|----------------|------------------------|
| `special_ready_through_match_end` | Ready was observed continuously through `MATCH_END` |
| `special_ready_then_unknown` | Ready was observed, then an unknown interval followed |
| `special_ready_observation_ended` | Ready was the last available observation, or held, when the stream ended |

Only `special_ready_through_match_end` supports remaining ready through
match end. A ready interval that ends because observation stopped is not
a match-long ready interval.

## 11. v0 class A vocabulary

Closed `catalog_type` values the v0 builder may emit. Each type still
needs occurrence identity, sources, and tests.

### Player lifecycle

- `alive_stretch`
- `final_observed_alive_stretch`
- `alive_at_match_end`
- `match_start_to_first_death`
- `death_to_respawn`
- `death_to_active_again`
- `respawn_to_next_death`
- `active_again_to_next_death`
- `death_to_next_death`
- `consecutive_deaths_2` / `_3` / `_4plus`
- `deaths_in_rolling_window` — **Unresolved:** `death_rolling_window_seconds` is not set. v0 does not emit this type until a later contract revision names the window.
- `death_without_preceding_splat` — only under the absence rule
- `splat_to_death`
- `active_again_to_next_authorized_event`
- `map_check_count`
- `map_check_to_death`
- `map_check_to_splat_cluster`
- `map_check_to_zone_control_change` (Splat Zones only)
- `lifecycle_time_proportions`

`map_check_before_death` keeps its established unbounded lookback.

### Combat

- `local_splat_cluster` — frozen `ENGAGEMENT` splat cluster, not a 1v1 fight
- `no_splat_interval` — only under the absence rule

### Special gauge

- `special_gauge_reached_ready`
- `special_ready_interval`
- `special_ready_through_match_end`
- `special_ready_then_unknown`
- `special_ready_observation_ended`

### Sparse map ink

- `map_ink_sample` — sparse whole-polygon fractions while the map is open
- `map_ink_sample_delta` — difference between two consecutive samples

No interpolation between openings. No live turf-share claim.

### Splat Zones control and score

- `zone_neutral_to_ally` / `zone_neutral_to_opponent`
- `zone_ally_to_neutral` / `zone_opponent_to_neutral`
- `zone_ally_to_opponent` / `zone_opponent_to_ally`
- `zone_neutral_duration` / `zone_ally_control_duration` / `zone_opponent_control_duration`
- `zone_control_change_count`
- `consecutive_zone_control_changes`
- `zone_time_to_regain_control`
- `zone_time_to_lose_control`
- `zone_control_at_death`
- `zone_control_at_match_end`
- `sz_remaining_count_sample`
- `sz_penalty_sample` — `not_shown` is not zero
- `sz_penalty_applied` / `sz_penalty_cleared` / `sz_penalty_clear_duration` — observed samples only

Held control stays `held`. "Zone contested" is not a current
`ZoneControlState`.

### Roster

- `roster_transition` with `numbers_state_before` / `numbers_state_after` and counts
- same-class transitions (`advantage`→`advantage`, `disadvantage`→`disadvantage`, `tie`→`tie`)
- `roster_state_duration`
- `consecutive_roster_transitions`
- `roster_ally_count_zero` / `roster_opponent_count_zero` — roster observations, not identified teammate deaths
- `living_roster_counts`

Advantage is `numbers_state` relative to the local player's team.

## 11.1 Catalog type relationships

**Contract.** Catalog items are not automatically independent evidence.
The machine-readable map is
`analysis/catalog/relationships.py`. Each declared pair has a
relationship and a payload behavior:

| Relationship | Payload behavior |
|--------------|------------------|
| Independent facts | May both be cited |
| Identical alternative projections | Select one canonical item |
| More-specific classification | Prefer the appropriate specific or general item |
| Related but distinct facts | May both be cited |

Unpaired types are independent facts.

Identical alternative projections currently share one source occurrence
and the same payload except `catalog_id` / `catalog_type`. Canonical
preference:

| Non-canonical type | Canonical type |
|--------------------|----------------|
| `living_roster_counts` | `roster_state_duration` |
| `roster_same_class_transition` | `roster_transition` |

A later payload builder selects one item from each identical pair. A
statement specifically about living counts may select
`living_roster_counts`. A statement specifically about a same-class
change may select `roster_same_class_transition`. That is a semantic
selection rule. It is not permission to cite both identical items.

More-specific classifications keep the general item as canonical unless
the statement is specifically about the narrower classification.
`final_observed_alive_stretch` and `alive_at_match_end` classify an
`alive_stretch`. `roster_ally_count_zero` and
`roster_opponent_count_zero` classify a roster interval.

Related but distinct facts may both be cited. `alive_stretch` and
`no_splat_interval` may share a source interval: one is lifecycle
duration, the other is an absence-gated splat count.

## 12. Named but not emitted in v0

These ids are reserved so later families do not collide. The v0 builder
does not emit them.

**B / unobservable:** special activation and every activation-relative
pattern; engagement composition, geometry, assists, disengage; battle
line and distances; objective-relative placement (distance / in front /
behind tower, Rainmaker, or Splat Zone); who pops the Rainmaker shield;
large-clam carry duration; painting-action intervals; regional paint;
Salmon Run.

**A-opt-in inspection later:** Tower ownership and checkpoint-reached
after Phase 3b; Rainmaker `rainmaker_reset` distinct from a drop;
Rainmaker / Clam HUD facts after allowlist.

**C later:** sequences that join v0 A items, still temporal only.

Objective-relative "in front" / "behind" need a documented stage axis
before any builder. HUD pods and possession messages are not map
coordinates.

## 13. Core builder shape

When a later assignment implements the builder:

```text
build_catalog(
    events,
    scenarios,
    game_flow,
    timeline,
    clock_lookup=None,
) -> MatchCatalog
```

The core function is a pure transformation. Filesystem loading, clock
construction, and artifact writing sit outside it. Source adapters are
read-only and do not change existing producers.

Same inputs produce identical bytes.

## 14. H12–H18 diagnostic mappings

These cases audit temporal identity. They are not a success checklist
and not a requirement that every historical sentence become a v0 type.

| ID | Historical failure | Catalog mapping |
|----|--------------------|-----------------|
| H12 | Named death-to-active durations `9.5` / `9` / `8.5` with no duration-bearing cited interval | v0 emits `death_to_active_again` from `DeathEpisodeContext`. Duration belongs to that recovery occurrence. An unrelated `8.5` roster interval is a different item. |
| H13 | Named `4:06` while citing later aliases from `4:03` | Emit the `4:06` `3v4`→`3v3` transition and the `4:06`–`4:03` `3v3` interval as distinct occurrences, each with its own clock when observed. The later `3v3`→`2v2` tie-to-tie transition stays a separate item. |
| H14 | Named duration `27` without the alive interval that carries it | Emit `alive_stretch` for that occurrence, duration `27`, clocks only if observed. Do not attach `27` to the later roster window. |
| H15 | Named `14`-second ally control without the interval that carries it | Emit `zone_ally_control_duration` for that occurrence. A later death does not inherit `14`. |
| H16 | Named neutral at `4:02` without the alias that carries it | Emit the Splat Zones neutral occurrence at that observation. `id_pool_v1` history; mapping is diagnostic. |
| H17 | Named `9`-second ally control with no deaths, citing a different `7`-second interval | Keep the `9`-second and `7`-second ally-control intervals as separate occurrences. `deaths: 0` only under the absence rule. |
| H18 | Merged two ally-control spans into one `3:50`→`3:16` claim | Keep the two ally-control intervals separate. Do not merge across the neutral gap. |

H19 remains a parser false positive and is outside this catalog mapping.
H20 remains an `id_pool_v1` video-time wording failure.

## 15. Required tests (when the builder is authorized)

Golden:

- H13 distinct `4:06` and `4:03` roster occurrences, each with its own
  observed clock, source event, and catalog id; no merged `3v4`→`2v2`
  transition
- H14 `alive_stretch` duration `27` with supported clocks
- H15 `14`-second ally control stays on `int_38e9c6ddc0c45e5b`, clocks
  `3:02` → `2:48`; a later death does not inherit `14`
- H17 `9`-second and `7`-second ally-control intervals stay separate
  occurrences, each with its own clocks and death count
- H18 unmerged ally-control intervals: `3:50` → `3:20` stays separate
  from the later `3:16` → `3:00` return, with the neutral gap preserved
- H12 `death_to_active_again` durations on the recovery occurrence
- H16 neutral occurrence, diagnostic
- H14 duration-0 `alive_stretch` items carry `point_observation=true`
- H14 has no `MATCH_END`; last alive stretch ends at `observation_end`
- H14 emitted types stay inside the v0 allowlist
- Two H14 catalog output files are byte-identical
- H12–H18 CLI rebuilds are byte-identical and leave frozen sources
  unchanged
- Present H12–H18 clocks name stored timer samples

Negative:

| Test | Expected |
|------|----------|
| Roster interval has an unknown gap | Do not bridge the gap |
| Control interval is held | Preserve held status |
| Two same-state intervals have different boundaries | Emit two items |
| HUD timer observation is missing | Do not invent a clock |
| Ready gauge ends at observation boundary | Do not claim ready through match end |
| Splat coverage is incomplete | Do not emit `splats: 0` |
| Events occur after match end | Exclude them |
| Two family transitions have unrelated events between them | Preserve family-consecutive sequence |
| Duration exists on a different interval | Never transfer it |

Architecture: catalog code stays in `analysis/`, does not import
`coach/`, and does not change `Scenario.event_ids`.

## 16. Out of scope

- Catalog-backed LLM payload
- Prompt, validator, live-call, or production-default changes
- Reopening Scenario ownership
- Inferring special use from gauge drop or death
- Emitting unauthorized Tower / Rainmaker / Clam items into coaching
- Spatial, battle-line, and positioning builders
- Salmon Run

## 17. Stop

The offline builder writes `match_catalog.json`. H12–H18 catalog
acceptance is recorded in
`evaluations/catalog_cross_case_acceptance_20261220/CROSS_CASE_ACCEPTANCE.md`.
The H15 `1:11` timer-quality issue stays a separate open finding.
Payload design is the next architectural milestone and is not
authorized by this closeout. Production coaching stays on the existing
`id_pool_v1` / `unit_v1` path.
