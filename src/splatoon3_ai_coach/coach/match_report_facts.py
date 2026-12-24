"""Factual checks that cited evidence supports claimed local-player deaths.

A HUD clock on a cited alias is not enough. If a statement places a death at
that clock, the cited records must include a local-player death observation
whose clock is the same or within the death timestamp tolerance. Roster,
wipeout, and other non-death evidence never establish a death.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from loguru import logger

from splatoon3_ai_coach.coach.match_context import EvidenceRef, MatchCoachingContext
from splatoon3_ai_coach.coach.match_report_time import (
    PlayerTimeValidationError,
    TimeExpression,
    _sentences,
    _time_sites,
    extract_time_expressions,
)

_DEATH_CLAIM = re.compile(
    r"\b(?:deaths?|died|dead|eliminated|elimination)\b",
    re.I,
)
_DYING_AT_CLOCK = re.compile(
    r"\bdying(?=\s+(?:at|around)\s+\d{1,2}:\d{2}\b)",
    re.I,
)
_DYING_NEGATION_PREFIX = re.compile(
    r"\b(?:avoid|without|prevent(?:ing)?|risk of|kept from)\s+$",
    re.I,
)
_ATTACHED_CLOCK = re.compile(
    r"\b(?:at|around|with)\s+(\d{1,2}:\d{2})\b",
    re.I,
)
_ATTACHED_WITH = re.compile(r"\bwith\s+\d{1,2}:\d{2}\b", re.I)
_LISTED_CLOCK = re.compile(
    r"(?:,|and)\s+(?:(?:at|around|with)\s+)?(\d{1,2}:\d{2})\b",
    re.I,
)
_FOLLOWED_BY = re.compile(r"\bfollowed(?:\s+\w+){0,2}\s+by\b", re.I)
_WINDOW_STOP = re.compile(
    r"\b(?:followed(?:\s+\w+){0,2}\s+by|roster|state|wipeouts?|wipe|"
    r"active again|deaths?|died|dead|eliminated|elimination)\b",
    re.I,
)
_RECOVERY_CUE = re.compile(
    r"\b(?:active again|becoming active|respawn(?:ed)?|recovery)\b",
    re.I,
)
_NON_DEATH_OWNER = re.compile(
    r"\b(?:wipeouts?|wipe|roster|state|control|active|respawn(?:ed)?|"
    r"recovery|returned|return|alive|survived|surviving)\b",
    re.I,
)
_ROSTER_COUNT = re.compile(
    r"\b\d+\s*(?:v|vs\.?|versus|-versus-)\s*\d+\b",
    re.I,
)
_NEXT_CLOCK = re.compile(r"\d{1,2}:\d{2}")
_FROM_INTERVAL_START = re.compile(
    r"\bfrom\s+(\d{1,2}:\d{2})(?:\s+remaining)?\s+(?:to|until|till)\b",
    re.I,
)
_FROM_INTERVAL_END = re.compile(
    r"\bfrom\s+\d{1,2}:\d{2}(?:\s+remaining)?\s+(?:to|until|till)\s+"
    r"(?:(?:your|the|a)\s+)?(\d{1,2}:\d{2})\b",
    re.I,
)
_UNTIL_SURVIVAL_CLOCK = re.compile(
    r"\b(?:alive|survived|surviving|active)\b.{0,48}?\buntil\s+"
    r"(?:(?:your|the|a)\s+)?(\d{1,2}:\d{2})\b",
    re.I,
)
_CLOCK_BEFORE_DEATH = re.compile(r"(\d{1,2}:\d{2})\s+$")
_ANAPHORIC_DEATH_PREFIX = re.compile(
    r"\b(?:the|that|this)\s+(?:same\s+)?$",
    re.I,
)


class _AmbiguousDeathClocks(Exception):
    """Raised when a death-clock assertion has more than one unowned clock."""

    def __init__(self, clocks: list[TimeExpression]) -> None:
        self.clocks = clocks
        super().__init__("ambiguous death-clock ownership")


@dataclass(frozen=True)
class _SentenceClockOwners:
    """Clock ownership for one sentence after the four-step precedence."""

    explicit: dict[int, list[TimeExpression]]
    unowned: list[TimeExpression]


def resolve_death_timestamp_tolerance_seconds(value: int | None = None) -> int:
    """Return the configured death-clock tolerance, loading YAML when omitted."""
    if value is not None:
        return value
    from splatoon3_ai_coach.config import load_config
    from splatoon3_ai_coach.config.paths import default_config_path

    return load_config(default_config_path()).coach.death_timestamp_tolerance_seconds


def require_cited_death_clocks(
    report: Any,
    context: MatchCoachingContext,
    *,
    death_timestamp_tolerance_seconds: int | None = None,
) -> None:
    """Reject a death-at-clock claim that cited evidence does not support."""
    tolerance = resolve_death_timestamp_tolerance_seconds(
        death_timestamp_tolerance_seconds
    )
    by_alias = {item.alias: item for item in context.evidence}
    for site, text, aliases in _time_sites(report):
        if site.startswith("next_match_advice["):
            continue
        cited = [by_alias[alias] for alias in aliases if alias in by_alias]
        pool = list(context.evidence) if site == "match_summary" else cited
        for sentence in _sentences(text):
            _check_sentence_deaths(
                site, sentence, aliases, cited, pool, context, tolerance
            )


def _check_sentence_deaths(
    site: str,
    sentence: str,
    aliases: list[str],
    cited: list[EvidenceRef],
    pool: list[EvidenceRef],
    context: MatchCoachingContext,
    tolerance: int,
) -> None:
    expressions = extract_time_expressions(sentence)
    clocks = [item for item in expressions if item.kind == "match_time"]
    if not clocks:
        return
    deaths = _death_claim_matches(sentence)
    owners = _sentence_clock_owners(sentence, clocks, deaths)
    established: list[TimeExpression] = []
    for death in deaths:
        try:
            bound = _clocks_for_death(sentence, death, established, owners)
        except _AmbiguousDeathClocks as exc:
            _reject_ambiguous_death_clocks(site, sentence, aliases, cited, context, exc)
        for clock in bound:
            matched = _death_claim_match(clock, pool, context, tolerance)
            if matched is not None:
                ref, signed_delta = matched
                if signed_delta != 0:
                    logger.info(
                        "death timestamp tolerance: claim={} evidence={} "
                        "signed_delta_seconds={} alias={}",
                        clock.display or clock.token,
                        None if ref.game_clock is None else ref.game_clock.display,
                        signed_delta,
                        ref.alias,
                    )
                established.append(clock)
                continue
            raise PlayerTimeValidationError(
                statement=site,
                sentence=sentence,
                temporal_expression=clock.token,
                cited_aliases=aliases,
                expected_evidence=(
                    "cited local-player death observation within "
                    f"{tolerance}s of HUD clock {clock.token}"
                ),
                actual_evidence=_death_actual(cited, context),
                reason="death_not_on_cited_evidence",
            )


def _reject_ambiguous_death_clocks(
    site: str,
    sentence: str,
    aliases: list[str],
    cited: list[EvidenceRef],
    context: MatchCoachingContext,
    exc: _AmbiguousDeathClocks,
) -> None:
    clock = exc.clocks[0]
    raise PlayerTimeValidationError(
        statement=site,
        sentence=sentence,
        temporal_expression=clock.token,
        cited_aliases=aliases,
        expected_evidence=(
            "unambiguous ownership of a death clock; "
            "multiple unowned clocks cannot be assigned by proximity"
        ),
        actual_evidence=_death_actual(cited, context),
        reason="ambiguous_death_clock_ownership",
    ) from exc


def _death_claim_matches(sentence: str) -> list[re.Match[str]]:
    found = list(_DEATH_CLAIM.finditer(sentence))
    found.extend(
        match
        for match in _DYING_AT_CLOCK.finditer(sentence)
        if not _dying_is_negated(sentence, match)
    )
    found.sort(key=lambda match: match.start())
    return found


def _dying_is_negated(sentence: str, dying: re.Match[str]) -> bool:
    return bool(_DYING_NEGATION_PREFIX.search(sentence[: dying.start()]))


def _clocks_for_death(
    sentence: str,
    death: re.Match[str],
    established: list[TimeExpression],
    owners: _SentenceClockOwners,
) -> list[TimeExpression]:
    explicit = owners.explicit.get(death.start(), [])
    if explicit:
        return explicit
    if established and _death_refers_to_established_event(sentence, death):
        return []
    if not owners.unowned:
        return []
    if len(owners.unowned) > 1:
        raise _AmbiguousDeathClocks(owners.unowned)
    nearest = owners.unowned[0]
    if _clock_belongs_elsewhere(sentence, death, nearest):
        return []
    return [nearest]


def _sentence_clock_owners(
    sentence: str,
    clocks: list[TimeExpression],
    deaths: list[re.Match[str]],
) -> _SentenceClockOwners:
    explicit: dict[int, list[TimeExpression]] = {}
    claimed: set[int] = set()
    for death in deaths:
        bound = _explicit_death_clocks(sentence, death, clocks)
        explicit[death.start()] = bound
        claimed.update(clock.start for clock in bound)
    interval = _interval_owned_starts(sentence, clocks, claimed)
    non_death = _non_death_owned_starts(sentence, clocks, claimed | interval)
    owned = claimed | interval | non_death
    unowned = [clock for clock in clocks if clock.start not in owned]
    return _SentenceClockOwners(explicit=explicit, unowned=unowned)


def _explicit_death_clocks(
    sentence: str,
    death: re.Match[str],
    clocks: list[TimeExpression],
) -> list[TimeExpression]:
    preceding = _clock_immediately_before_death(sentence, death, clocks)
    if preceding is not None:
        return [preceding]
    return _listed_death_clocks(sentence, death, clocks)


def _clock_immediately_before_death(
    sentence: str,
    death: re.Match[str],
    clocks: list[TimeExpression],
) -> TimeExpression | None:
    match = _CLOCK_BEFORE_DEATH.search(sentence[: death.start()])
    if match is None:
        return None
    token = match.group(1)
    for clock in clocks:
        if (clock.display or clock.token) == token:
            return clock
    return None


def _death_refers_to_established_event(sentence: str, death: re.Match[str]) -> bool:
    return bool(_ANAPHORIC_DEATH_PREFIX.search(sentence[: death.start()]))


def _listed_death_clocks(
    sentence: str,
    death: re.Match[str],
    clocks: list[TimeExpression],
) -> list[TimeExpression]:
    window = _death_window(sentence, death.end())
    attached = _ATTACHED_CLOCK.search(window)
    if attached is None:
        return []
    if _with_clock_belongs_elsewhere(sentence, death, attached, clocks):
        return []
    tokens = [attached.group(1)]
    tokens.extend(match.group(1) for match in _LISTED_CLOCK.finditer(window))
    by_display = {item.display or item.token: item for item in clocks}
    return [by_display[token] for token in tokens if token in by_display]


def _with_clock_belongs_elsewhere(
    sentence: str,
    death: re.Match[str],
    attached: re.Match[str],
    clocks: list[TimeExpression],
) -> bool:
    if _ATTACHED_WITH.search(attached.group(0)) is None:
        return False
    clock = _clock_for_token(clocks, attached.group(1), death.end() + attached.start(1))
    if clock is None:
        return False
    between = sentence[death.end() : clock.start]
    return bool(_NON_DEATH_OWNER.search(between) or _FOLLOWED_BY.search(between))


def _interval_owned_starts(
    sentence: str,
    clocks: list[TimeExpression],
    claimed: set[int],
) -> set[int]:
    owned: set[int] = set()
    for match in _FROM_INTERVAL_START.finditer(sentence):
        _own_interval_clock(clocks, match.group(1), match.start(1), claimed, owned)
    for match in _FROM_INTERVAL_END.finditer(sentence):
        _own_interval_clock(clocks, match.group(1), match.start(1), claimed, owned)
    for match in _UNTIL_SURVIVAL_CLOCK.finditer(sentence):
        _own_interval_clock(clocks, match.group(1), match.start(1), claimed, owned)
    return owned


def _own_interval_clock(
    clocks: list[TimeExpression],
    token: str,
    index: int,
    claimed: set[int],
    owned: set[int],
) -> None:
    clock = _clock_for_token(clocks, token, index)
    if clock is None or clock.start in claimed:
        return
    owned.add(clock.start)


def _non_death_owned_starts(
    sentence: str,
    clocks: list[TimeExpression],
    claimed: set[int],
) -> set[int]:
    owned: set[int] = set()
    for clock in clocks:
        if clock.start in claimed:
            continue
        if _clock_owned_by_non_death(sentence, clock):
            owned.add(clock.start)
    return owned


def _clock_owned_by_non_death(sentence: str, clock: TimeExpression) -> bool:
    if _death_follows_clock(sentence, clock):
        return False
    if _nearest_left_owner_is_non_death(sentence, clock):
        return True
    if _roster_count_near_clock(sentence, clock):
        return True
    return _right_owner_is_non_death(sentence, clock)


def _death_follows_clock(sentence: str, clock: TimeExpression) -> bool:
    right = sentence[clock.end :]
    next_clock = _NEXT_CLOCK.search(right)
    window = right if next_clock is None else right[: next_clock.start()]
    return bool(_DEATH_CLAIM.search(window))


def _roster_count_near_clock(sentence: str, clock: TimeExpression) -> bool:
    left = sentence[max(0, clock.start - 24) : clock.start]
    right = sentence[clock.end : clock.end + 24]
    return bool(_ROSTER_COUNT.search(left) or _ROSTER_COUNT.search(right))


def _right_owner_is_non_death(sentence: str, clock: TimeExpression) -> bool:
    right = sentence[clock.end : clock.end + 40]
    owner = _NON_DEATH_OWNER.search(right)
    if owner is None:
        return False
    death = _DEATH_CLAIM.search(right)
    return death is None or owner.start() < death.start()


def _nearest_left_owner_is_non_death(sentence: str, clock: TimeExpression) -> bool:
    nearest_end = -1
    non_death = False
    for match in _DEATH_CLAIM.finditer(sentence[: clock.start]):
        if match.end() > nearest_end:
            nearest_end = match.end()
            non_death = False
    for match in _NON_DEATH_OWNER.finditer(sentence[: clock.start]):
        if match.end() > nearest_end:
            nearest_end = match.end()
            non_death = True
    return non_death


def _clock_for_token(
    clocks: list[TimeExpression],
    token: str,
    index: int,
) -> TimeExpression | None:
    for clock in clocks:
        if (clock.display or clock.token) == token and clock.start == index:
            return clock
    for clock in clocks:
        if (clock.display or clock.token) == token:
            return clock
    return None


def _death_window(sentence: str, start: int) -> str:
    rest = sentence[start:]
    stop = _WINDOW_STOP.search(rest)
    return rest if stop is None else rest[: stop.start()]


def _clock_belongs_elsewhere(
    sentence: str,
    death: re.Match[str],
    clock: TimeExpression,
) -> bool:
    left, right = sorted((death.end(), clock.start))
    between = sentence[left:right]
    return bool(
        _RECOVERY_CUE.search(between)
        or _FOLLOWED_BY.search(between)
        or _NON_DEATH_OWNER.search(between)
    )


def death_matches_claim(
    claim_seconds: int,
    evidence_seconds: int,
    *,
    tolerance_seconds: int,
) -> bool:
    """True when a death observation is within the death-only clock tolerance."""
    return abs(claim_seconds - evidence_seconds) <= tolerance_seconds


def _claim_seconds(clock: TimeExpression) -> int | None:
    if clock.seconds is None:
        return None
    if float(clock.seconds).is_integer():
        return int(clock.seconds)
    return None


def _death_claim_match(
    clock: TimeExpression,
    pool: list[EvidenceRef],
    context: MatchCoachingContext,
    tolerance: int,
) -> tuple[EvidenceRef, int] | None:
    """Return the unique death observation that supports ``clock``, if any."""
    claim_seconds = _claim_seconds(clock)
    if claim_seconds is None:
        return None
    candidates = _death_candidates(claim_seconds, pool, context, tolerance)
    if not candidates:
        return None
    exact = [item for item in candidates if item[1] == 0]
    chosen = exact or candidates
    clusters = _death_event_clusters([item[0] for item in chosen], tolerance)
    if not exact and len(clusters) > 1:
        return None
    ref, signed_delta = min(chosen, key=lambda item: abs(item[1]))
    return ref, signed_delta


def _death_candidates(
    claim_seconds: int,
    pool: list[EvidenceRef],
    context: MatchCoachingContext,
    tolerance: int,
) -> list[tuple[EvidenceRef, int]]:
    found: list[tuple[EvidenceRef, int]] = []
    for ref in pool:
        if not _alias_supports_death(ref, context) or ref.game_clock is None:
            continue
        evidence_seconds = int(ref.game_clock.seconds_remaining)
        if death_matches_claim(
            claim_seconds, evidence_seconds, tolerance_seconds=tolerance
        ):
            found.append((ref, claim_seconds - evidence_seconds))
    return found


def _death_event_clusters(
    refs: list[EvidenceRef], tolerance: int
) -> list[list[EvidenceRef]]:
    clusters: list[list[EvidenceRef]] = []
    for ref in refs:
        placed = False
        for cluster in clusters:
            if any(_same_death_event(ref, other, tolerance) for other in cluster):
                cluster.append(ref)
                placed = True
                break
        if not placed:
            clusters.append([ref])
    return clusters


def _same_death_event(left: EvidenceRef, right: EvidenceRef, tolerance: int) -> bool:
    if left.scenario_id and left.scenario_id == right.scenario_id:
        return True
    if left.game_clock is None or right.game_clock is None:
        return False
    return death_matches_claim(
        int(left.game_clock.seconds_remaining),
        int(right.game_clock.seconds_remaining),
        tolerance_seconds=tolerance,
    )


def _alias_supports_death(ref: EvidenceRef, context: MatchCoachingContext) -> bool:
    if (
        ref.source == "segment"
        and ref.track == "player_lifecycle"
        and ref.state == "dead"
    ):
        return True
    if ref.source == "situation":
        situation = _situation_for(ref, context)
        facets = {} if situation is None else situation.get("facets") or {}
        return facets.get("lifecycle") == "dead"
    if ref.source == "sequence":
        return _sequence_kind(ref, context) == "death_recovery"
    if ref.source == "scenario":
        scenario = _scenario_for(ref, context)
        return bool(scenario and scenario.get("death_episode"))
    return False


def _situation_for(
    ref: EvidenceRef, context: MatchCoachingContext
) -> dict[str, Any] | None:
    for situation in context.situations:
        provenance = situation.get("provenance") or {}
        ids = list(provenance.get("evidence_ids") or [])
        if ref.evidence_ids and ids == list(ref.evidence_ids):
            return situation
        if not ref.evidence_ids and situation.get("anchor_time") == ref.anchor_time:
            return situation
    return None


def _sequence_kind(ref: EvidenceRef, context: MatchCoachingContext) -> str | None:
    for sequence in context.sequences:
        if sequence.get("anchor_time") != ref.anchor_time:
            continue
        if ref.scenario_id and sequence.get("scenario_id") != ref.scenario_id:
            continue
        kind = sequence.get("kind")
        return kind if isinstance(kind, str) else None
    return None


def _scenario_for(
    ref: EvidenceRef, context: MatchCoachingContext
) -> dict[str, Any] | None:
    if not ref.scenario_id:
        return None
    for scenario in context.scenarios:
        if scenario.get("scenario_id") == ref.scenario_id:
            return scenario
    return None


def _death_actual(cited: list[EvidenceRef], context: MatchCoachingContext) -> str:
    if not cited:
        return "(no cited aliases)"
    parts = []
    for ref in cited:
        clock = None if ref.game_clock is None else ref.game_clock.display
        death = _alias_supports_death(ref, context)
        parts.append(
            f"{ref.alias}(death={death}, game_clock.display={clock}, "
            f"track={ref.track}, state={ref.state})"
        )
    return "; ".join(parts)
