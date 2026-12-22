"""Player-facing time checks against cited match evidence.

A time phrase is accepted only when a cited alias actually carries that HUD
clock, labeled video timestamp, or duration. Numeric resemblance is not
provenance.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

from splatoon3_ai_coach.coach.match_context import (
    EvidenceGameClock,
    EvidenceRef,
    MatchCoachingContext,
)

TimeKind = Literal["match_time", "video_time", "unlabeled_time", "duration"]

_SENTENCE = re.compile(r"(?<=[.!?])(?<!\bvs\.)(?<!\bv\.)\s+")
_CLOCK = re.compile(r"\b\d{1,2}:\d{2}\b")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_SECONDS_REMAINING = re.compile(
    r"\b(\d+(?:\.\d+)?)\s+seconds?(?:\s+or\s+(?:less|fewer|under|more))?"
    r"\s+(?:remaining|left)\b",
    re.I,
)
_VIDEO_HEAD = re.compile(r"\bvideo[\s-]+(?:times?|timestamps?|seconds?)\b", re.I)
_VIDEO_SECONDS = re.compile(
    r"((?:\d+(?:\.\d+)?)(?:\s*(?:,|and|through|to|-|–)\s*\d+(?:\.\d+)?)*)"
    r"\s+video seconds\b",
    re.I,
)
_DURATION_HYPHEN = re.compile(r"\b(\d+(?:\.\d+)?)-seconds?\b", re.I)
_FOLLOWED_BY_SECONDS = re.compile(
    r"\bfollowed by\s+(\d+(?:\.\d+)?)\s+seconds\b",
    re.I,
)
_FOR_SECONDS = re.compile(
    r"\bfor\s+(\d+(?:\.\d+)?)\s+seconds\b(?!\s+(?:remaining|left)\b)",
    re.I,
)
_DURATION_LIST = re.compile(
    r"(?<![\d.:])("
    r"\d+(?:\.\d+)?"
    r"(?:"
    r"(?:\s*,\s*\d+(?:\.\d+)?)+(?:\s*,?\s*(?:and|or)\s*\d+(?:\.\d+)?)?"
    r"|"
    r"\s+(?:and|or)\s+\d+(?:\.\d+)?"
    r")"
    r")\s+seconds\b",
    re.I,
)
_DURATION_LIST_NON_DURATION_PREFIX = re.compile(
    r"\b(?:at|around|by|until|till|since|near|from|between|during)\s+$",
    re.I,
)
_DURATION_LIST_NON_DURATION_SUFFIX = re.compile(
    r"\s+(?:remaining|left|into|in\s+the\s+video|of\s+the\s+video|video)\b",
    re.I,
)
_SECONDS = re.compile(r"\b(\d+(?:\.\d+)?)\s+seconds\b", re.I)
# One bare number: decimals allowed, optional trailing ``s``; never part of a
# clock (``1:42``), a longer token, or the integer part of a longer decimal.
_NUM = r"(\d+(?:\.\d+)?)(?:s\b)?(?!\w|:|\.\d)"
_UNLABELED_AT = re.compile(
    rf"\b(?:at|around|by|until|till|since|near)\s+{_NUM}(?:\s+seconds\b)?",
    re.I,
)
_UNLABELED_RANGE = re.compile(
    rf"\b(?:from|between|during)\s+{_NUM}\s*(?:through|to|until|and|-|–)\s*{_NUM}",
    re.I,
)
_UNLABELED_DECIMAL = re.compile(r"(?<![\d.:])(\d+\.\d+)(?:s\b)?(?!\w|:|\.\d)")
# What follows a number when it is a count, score or roster state, not a time:
# ``1-versus-3``, ``4 vs. 3``, ``1v3``, ``3-on-4``, ``3 players``, ``10 points``.
_COUNT_TAIL = re.compile(
    r"\s*(?:-|–)?\s*(?:versus\b|vs\b\.?|v[\s.]*\d|on[\s-]*\d|%|percent\b|x\b|"
    r"(?:more|fewer|less|of|alive|players?|teammates?|opponents?|allies|enemies|"
    r"deaths?|kills?|splats?|points?|zones?|members?|times?)\b)",
    re.I,
)
_SECONDS_TAIL = re.compile(r"\s*-?\s*seconds?\b", re.I)
_DURATION_HINT = re.compile(
    r"\b(?:lasted|took|recovery|recoveries|respawn|duration|later|gap|"
    r"from death|to active|seconds from|about)\b",
    re.I,
)
_LIST_SEP = re.compile(r"\s*(?:,|and|through|to|-|–)\s*", re.I)
_DURATION_FIELDS = (
    "death_to_respawn",
    "death_to_active_again",
    "time_since_previous_splat",
    "seconds_since_roster_change",
)
_SCENARIO_VIDEO_FIELDS = ("death_time", "respawn_time", "active_again_time")


class PlayerTimeValidationError(ValueError):
    """A player-facing time does not match the cited evidence."""

    def __init__(
        self,
        *,
        statement: str,
        sentence: str,
        temporal_expression: str,
        cited_aliases: list[str],
        expected_evidence: str,
        actual_evidence: str,
        reason: str,
    ) -> None:
        self.statement = statement
        self.sentence = sentence
        self.temporal_expression = temporal_expression
        self.cited_aliases = list(cited_aliases)
        self.expected_evidence = expected_evidence
        self.actual_evidence = actual_evidence
        self.reason = reason
        super().__init__(self._message())

    def _message(self) -> str:
        aliases = ", ".join(self.cited_aliases) if self.cited_aliases else "(none)"
        return (
            f"statement={self.statement}; sentence={self.sentence!r}; "
            f"temporal_expression={self.temporal_expression}; "
            f"cited_aliases={aliases}; expected_evidence={self.expected_evidence}; "
            f"actual_evidence={self.actual_evidence}; reason={self.reason}"
        )


@dataclass(frozen=True)
class TimeExpression:
    """One classified time or duration phrase in a sentence."""

    kind: TimeKind
    token: str
    start: int
    end: int
    seconds: float | None = None
    display: str | None = None


def require_cited_player_times(
    report: Any,
    context: MatchCoachingContext,
    *,
    alias_durations: dict[str, list[float]] | None = None,
    alias_end_clocks: dict[str, list[EvidenceGameClock]] | None = None,
) -> None:
    """Reject player-facing times that the cited aliases do not support."""
    all_evidence = list(context.evidence)
    by_alias = {item.alias: item for item in all_evidence}
    scenarios = {
        str(item.get("scenario_id")): item
        for item in context.scenarios
        if item.get("scenario_id")
    }
    durations = alias_durations or {}
    end_clocks = alias_end_clocks or {}
    for site, text, aliases in _time_sites(report):
        cited = [by_alias[alias] for alias in aliases if alias in by_alias]
        for sentence in _sentences(text):
            for expression in extract_time_expressions(sentence):
                _check_expression(
                    site,
                    sentence,
                    aliases,
                    expression,
                    cited,
                    all_evidence,
                    scenarios,
                    durations,
                    end_clocks,
                )


def extract_time_expressions(sentence: str) -> list[TimeExpression]:
    """Return classified time and duration phrases from one sentence."""
    found: list[TimeExpression] = []
    occupied: list[tuple[int, int]] = []
    _collect_video_times(sentence, found, occupied)
    _collect_seconds_remaining(sentence, found, occupied)
    _collect_clocks(sentence, found, occupied)
    _collect_durations(sentence, found, occupied)
    _collect_unlabeled(sentence, found, occupied)
    return sorted(found, key=lambda item: item.start)


def _time_sites(report: Any) -> list[tuple[str, str, list[str]]]:
    rows: list[tuple[str, str, list[str]]] = [
        ("match_summary", report.match_summary, list(report.supporting_evidence))
    ]
    rows.extend(_item_sites("key_moments", report.key_moments))
    rows.extend(_item_sites("strengths", report.strengths))
    opportunity = report.improvement_opportunity
    if opportunity is not None:
        rows.extend(_item_sites("improvement_opportunity", [opportunity]))
    for index, advice in enumerate(report.next_match_advice):
        rows.append(
            (f"next_match_advice[{index}]", advice, list(report.supporting_evidence))
        )
    for index, limitation in enumerate(report.limitations):
        rows.append(
            (f"limitations[{index}]", limitation, list(report.supporting_evidence))
        )
    return rows


def _item_sites(name: str, items: list[Any]) -> list[tuple[str, str, list[str]]]:
    return [
        (f"{name}[{index}]", item.text, list(item.evidence_aliases))
        for index, item in enumerate(items)
    ]


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE.split(text) if part.strip()]


def _collect_video_times(
    sentence: str,
    found: list[TimeExpression],
    occupied: list[tuple[int, int]],
) -> None:
    for match in _VIDEO_HEAD.finditer(sentence):
        _add_number_run(sentence, match.end(), "video_time", found, occupied)
    for match in _VIDEO_SECONDS.finditer(sentence):
        _add_numbers_in_span(
            sentence, match.start(1), match.end(1), "video_time", found, occupied
        )
        occupied.append((match.start(), match.end()))


def _collect_seconds_remaining(
    sentence: str,
    found: list[TimeExpression],
    occupied: list[tuple[int, int]],
) -> None:
    for match in _SECONDS_REMAINING.finditer(sentence):
        if _overlaps(match.start(), match.end(), occupied):
            continue
        seconds = float(match.group(1))
        found.append(
            TimeExpression(
                kind="match_time",
                token=match.group(0),
                start=match.start(),
                end=match.end(),
                seconds=seconds,
            )
        )
        occupied.append((match.start(), match.end()))


def _collect_clocks(
    sentence: str,
    found: list[TimeExpression],
    occupied: list[tuple[int, int]],
) -> None:
    for match in _CLOCK.finditer(sentence):
        if _overlaps(match.start(), match.end(), occupied):
            continue
        display = match.group(0)
        found.append(
            TimeExpression(
                kind="match_time",
                token=display,
                start=match.start(),
                end=match.end(),
                seconds=_clock_seconds(display),
                display=display,
            )
        )
        occupied.append((match.start(), match.end()))


def _collect_durations(
    sentence: str,
    found: list[TimeExpression],
    occupied: list[tuple[int, int]],
) -> None:
    for match in _DURATION_HYPHEN.finditer(sentence):
        _add_duration(match.group(1), match.start(), match.end(), found, occupied)
    _collect_duration_lists(sentence, found, occupied)
    _collect_followed_by_seconds(sentence, found, occupied)
    _collect_for_seconds(sentence, found, occupied)
    for match in _SECONDS.finditer(sentence):
        if _overlaps(match.start(), match.end(), occupied):
            continue
        window = sentence[max(0, match.start() - 32) : match.end() + 16]
        if _DURATION_HINT.search(window):
            _add_duration(match.group(1), match.start(), match.end(), found, occupied)


def _collect_followed_by_seconds(
    sentence: str,
    found: list[TimeExpression],
    occupied: list[tuple[int, int]],
) -> None:
    """Classify ``followed by N seconds`` as a duration, not unlabeled time."""
    for match in _FOLLOWED_BY_SECONDS.finditer(sentence):
        _add_duration(match.group(1), match.start(), match.end(), found, occupied)


def _collect_for_seconds(
    sentence: str,
    found: list[TimeExpression],
    occupied: list[tuple[int, int]],
) -> None:
    """Classify ``for N seconds`` as a duration unless remaining/left follows."""
    for match in _FOR_SECONDS.finditer(sentence):
        _add_duration(match.group(1), match.start(), match.end(), found, occupied)


def _collect_duration_lists(
    sentence: str,
    found: list[TimeExpression],
    occupied: list[tuple[int, int]],
) -> None:
    """Classify numeric lists ending in ``seconds`` (e.g. ``9.5, 9, and 8.5 seconds``)."""
    for match in _DURATION_LIST.finditer(sentence):
        if _overlaps(match.start(), match.end(), occupied):
            continue
        prefix = sentence[max(0, match.start() - 16) : match.start()]
        if _DURATION_LIST_NON_DURATION_PREFIX.search(prefix):
            continue
        if _DURATION_LIST_NON_DURATION_SUFFIX.match(sentence, match.end()):
            continue
        _add_numbers_in_span(
            sentence, match.start(1), match.end(1), "duration", found, occupied
        )
        occupied.append((match.start(), match.end()))


def _collect_unlabeled(
    sentence: str,
    found: list[TimeExpression],
    occupied: list[tuple[int, int]],
) -> None:
    _collect_unlabeled_at(sentence, found, occupied)
    _collect_unlabeled_range(sentence, found, occupied)
    _collect_unlabeled_seconds(sentence, found, occupied)
    _collect_unlabeled_decimals(sentence, found, occupied)


def _collect_unlabeled_at(
    sentence: str,
    found: list[TimeExpression],
    occupied: list[tuple[int, int]],
) -> None:
    for match in _UNLABELED_AT.finditer(sentence):
        if _overlaps(match.start(1), match.end(), occupied):
            continue
        if _is_count_not_time(sentence, match.end(1)):
            continue
        _add_unlabeled(match.group(1), match.start(1), match.end(), found, occupied)
        _add_number_run(sentence, match.end(), "unlabeled_time", found, occupied)


def _is_count_not_time(sentence: str, number_end: int) -> bool:
    """Return True when a bare number is a count, score, or roster state."""
    return _COUNT_TAIL.match(sentence, number_end) is not None


def _collect_unlabeled_range(
    sentence: str,
    found: list[TimeExpression],
    occupied: list[tuple[int, int]],
) -> None:
    for match in _UNLABELED_RANGE.finditer(sentence):
        spans = [(match.start(g), match.end(g)) for g in (1, 2)]
        if any(_overlaps(a, b, occupied) for a, b in spans):
            continue
        if _is_count_not_time(sentence, match.end(2)):
            continue
        if "." not in match.group(2) and _SECONDS_TAIL.match(sentence, match.end(2)):
            continue  # ``from 8 to 10 seconds`` is a duration
        for group in (1, 2):
            _add_unlabeled(
                match.group(group),
                match.start(group),
                match.end(group),
                found,
                occupied,
            )


def _collect_unlabeled_seconds(
    sentence: str,
    found: list[TimeExpression],
    occupied: list[tuple[int, int]],
) -> None:
    for match in _SECONDS.finditer(sentence):
        if _overlaps(match.start(), match.end(), occupied):
            continue
        prefix = sentence[max(0, match.start() - 12) : match.start()]
        if re.search(r"\b(?:at|around|by)\s+$", prefix, re.I):
            _add_unlabeled(
                match.group(1), match.start(), match.end(), found, occupied
            )


def _collect_unlabeled_decimals(
    sentence: str,
    found: list[TimeExpression],
    occupied: list[tuple[int, int]],
) -> None:
    """Flag any remaining decimal: HUD clocks are ``m:ss`` and counts are integers."""
    for match in _UNLABELED_DECIMAL.finditer(sentence):
        if _overlaps(match.start(1), match.end(1), occupied):
            continue
        if _is_count_not_time(sentence, match.end(1)):
            continue
        if _SECONDS_TAIL.match(sentence, match.end()):
            continue  # a decimal duration; checked by the duration rules
        _add_unlabeled(match.group(1), match.start(1), match.end(1), found, occupied)


def _add_duration(
    token: str,
    start: int,
    end: int,
    found: list[TimeExpression],
    occupied: list[tuple[int, int]],
) -> None:
    if _overlaps(start, end, occupied):
        return
    found.append(
        TimeExpression(
            kind="duration",
            token=token,
            start=start,
            end=end,
            seconds=float(token),
        )
    )
    occupied.append((start, end))


def _add_unlabeled(
    token: str,
    start: int,
    end: int,
    found: list[TimeExpression],
    occupied: list[tuple[int, int]],
) -> None:
    found.append(
        TimeExpression(
            kind="unlabeled_time",
            token=token,
            start=start,
            end=end,
            seconds=float(token),
        )
    )
    occupied.append((start, end))


def _add_number_run(
    sentence: str,
    start: int,
    kind: TimeKind,
    found: list[TimeExpression],
    occupied: list[tuple[int, int]],
) -> None:
    cursor = start
    while cursor < len(sentence):
        while cursor < len(sentence) and sentence[cursor].isspace():
            cursor += 1
        separator = _LIST_SEP.match(sentence, cursor)
        if separator is not None and separator.end() > cursor:
            cursor = separator.end()
            continue
        number = _NUMBER.match(sentence, cursor)
        if number is None or _is_count_not_time(sentence, number.end()):
            break
        if not _overlaps(number.start(), number.end(), occupied):
            found.append(
                TimeExpression(
                    kind=kind,
                    token=number.group(0),
                    start=number.start(),
                    end=number.end(),
                    seconds=float(number.group(0)),
                )
            )
            occupied.append((number.start(), number.end()))
        cursor = number.end()
        tail = re.match(r"\s+seconds\b", sentence[cursor:], re.I)
        if tail is not None:
            cursor += tail.end()


def _add_numbers_in_span(
    sentence: str,
    start: int,
    end: int,
    kind: TimeKind,
    found: list[TimeExpression],
    occupied: list[tuple[int, int]],
) -> None:
    for match in _NUMBER.finditer(sentence, start, end):
        if _overlaps(match.start(), match.end(), occupied):
            continue
        found.append(
            TimeExpression(
                kind=kind,
                token=match.group(0),
                start=match.start(),
                end=match.end(),
                seconds=float(match.group(0)),
            )
        )
        occupied.append((match.start(), match.end()))


def _check_expression(
    site: str,
    sentence: str,
    aliases: list[str],
    expression: TimeExpression,
    cited: list[EvidenceRef],
    all_evidence: list[EvidenceRef],
    scenarios: dict[str, dict[str, Any]],
    alias_durations: dict[str, list[float]] | None = None,
    alias_end_clocks: dict[str, list[EvidenceGameClock]] | None = None,
) -> None:
    if expression.kind == "unlabeled_time":
        _reject(
            site,
            sentence,
            aliases,
            expression,
            cited,
            expected=_expected_for_unlabeled(
                expression, cited, all_evidence, scenarios
            ),
            reason="unlabeled_time",
        )
        return
    if expression.kind == "match_time":
        if site.startswith("next_match_advice["):
            return
        if site == "match_summary":
            pool, scope = all_evidence, "context evidence"
        else:
            pool = _cited_interval_pool(cited, all_evidence)
            scope = "cited alias"
        _require_match_time(
            site, sentence, aliases, expression, cited, pool, scope, alias_end_clocks
        )
        return
    if expression.kind == "video_time":
        _require_video_time(site, sentence, aliases, expression, cited, scenarios)
        return
    if site.startswith("next_match_advice[") and _advice_for_seconds_without_prior_cue(
        sentence, expression
    ):
        return
    _require_duration(
        site, sentence, aliases, expression, cited, scenarios, alias_durations
    )


def _advice_for_seconds_without_prior_cue(
    sentence: str,
    expression: TimeExpression,
) -> bool:
    """Return True when advice uses new ``for N seconds`` coverage only."""
    for match in _FOR_SECONDS.finditer(sentence):
        span = [(match.start(), match.end())]
        if not _overlaps(expression.start, expression.end, span):
            continue
        window = sentence[max(0, match.start(1) - 32) : match.end() + 16]
        return _DURATION_HINT.search(window) is None
    return False


def _cited_interval_pool(
    cited: list[EvidenceRef],
    all_evidence: list[EvidenceRef],
) -> list[EvidenceRef]:
    """Return cited refs plus context refs whose clock lies inside a cited interval."""
    intervals = [
        (ref.start_earliest, ref.end_latest)
        for ref in cited
        if ref.start_earliest is not None and ref.end_latest is not None
    ]
    if not intervals:
        return cited
    extra = [
        ref
        for ref in all_evidence
        if ref.game_clock is not None
        and ref.game_clock.observation_video_time is not None
        and any(
            start - 1e-6 <= ref.game_clock.observation_video_time <= end + 1e-6
            for start, end in intervals
        )
    ]
    return [*cited, *extra]


def _require_match_time(
    site: str,
    sentence: str,
    aliases: list[str],
    expression: TimeExpression,
    cited: list[EvidenceRef],
    pool: list[EvidenceRef],
    scope: str,
    alias_end_clocks: dict[str, list[EvidenceGameClock]] | None = None,
) -> None:
    end_map = alias_end_clocks or {}
    supported = [
        ref.alias
        for ref in pool
        if _clock_supports(ref, expression)
        or any(
            _clock_obj_supports(clk, expression) for clk in end_map.get(ref.alias, ())
        )
    ]
    if supported:
        return
    _reject(
        site,
        sentence,
        aliases,
        expression,
        cited,
        expected=(
            f"{scope} with game_clock.display or seconds_remaining "
            f"matching {expression.token}"
        ),
        reason="match_time_not_on_cited_hud_clock",
    )


def _require_video_time(
    site: str,
    sentence: str,
    aliases: list[str],
    expression: TimeExpression,
    cited: list[EvidenceRef],
    scenarios: dict[str, dict[str, Any]],
) -> None:
    assert expression.seconds is not None
    owners = [
        ref
        for ref in cited
        if _has_video_time(ref, expression.seconds, scenarios)
    ]
    if not owners:
        _reject(
            site,
            sentence,
            aliases,
            expression,
            cited,
            expected="cited alias with that video timestamp and game_clock null",
            reason="video_time_not_on_cited_evidence",
        )
    if any(ref.game_clock is not None for ref in owners):
        _reject(
            site,
            sentence,
            aliases,
            expression,
            cited,
            expected="HUD clock of the cited alias that owns this video timestamp",
            reason="video_time_when_hud_clock_exists",
        )


def _require_duration(
    site: str,
    sentence: str,
    aliases: list[str],
    expression: TimeExpression,
    cited: list[EvidenceRef],
    scenarios: dict[str, dict[str, Any]],
    alias_durations: dict[str, list[float]] | None = None,
) -> None:
    assert expression.seconds is not None
    dur_map = alias_durations or {}
    if any(
        _has_duration(ref, expression.seconds, scenarios)
        or any(_same_time(val, expression.seconds) for val in dur_map.get(ref.alias, ()))
        for ref in cited
    ):
        return
    _reject(
        site,
        sentence,
        aliases,
        expression,
        cited,
        expected=(
            "cited scenario or segment duration matching "
            f"{expression.token}"
        ),
        reason="duration_not_on_cited_evidence",
    )


def _reject(
    site: str,
    sentence: str,
    aliases: list[str],
    expression: TimeExpression,
    cited: list[EvidenceRef],
    *,
    expected: str,
    reason: str,
) -> None:
    raise PlayerTimeValidationError(
        statement=site,
        sentence=sentence,
        temporal_expression=expression.token,
        cited_aliases=aliases,
        expected_evidence=expected,
        actual_evidence=_actual_evidence(cited),
        reason=reason,
    )


def _expected_for_unlabeled(
    expression: TimeExpression,
    cited: list[EvidenceRef],
    all_evidence: list[EvidenceRef],
    scenarios: dict[str, dict[str, Any]],
) -> str:
    cited_displays = _owner_displays(expression, cited, scenarios)
    if cited_displays:
        return "HUD display " + ", ".join(cited_displays)
    uncited = [ref for ref in all_evidence if ref not in cited]
    hidden = _owner_displays(expression, uncited, scenarios, with_alias=True)
    if hidden:
        return (
            "cite the alias that owns this video timestamp and use its HUD display: "
            + ", ".join(hidden)
        )
    return f"labeled video time for {expression.token}"


def _owner_displays(
    expression: TimeExpression,
    refs: list[EvidenceRef],
    scenarios: dict[str, dict[str, Any]],
    *,
    with_alias: bool = False,
) -> list[str]:
    if expression.seconds is None:
        return []
    return [
        f"{ref.game_clock.display} ({ref.alias}, not cited)"
        if with_alias
        else ref.game_clock.display
        for ref in refs
        if ref.game_clock is not None
        and ref.game_clock.display
        and _has_video_time(ref, expression.seconds, scenarios)
    ]


def _actual_evidence(cited: list[EvidenceRef]) -> str:
    if not cited:
        return "(no cited aliases)"
    return "; ".join(_alias_snapshot(ref) for ref in cited)


def _alias_snapshot(ref: EvidenceRef) -> str:
    clock = ref.game_clock
    display = None if clock is None else clock.display
    seconds = None if clock is None else clock.seconds_remaining
    return (
        f"{ref.alias}(anchor_time={ref.anchor_time}, "
        f"start_earliest={ref.start_earliest}, "
        f"game_clock.display={display}, seconds_remaining={seconds})"
    )


def _clock_supports(ref: EvidenceRef, expression: TimeExpression) -> bool:
    clock = ref.game_clock
    if clock is None:
        return False
    return _clock_obj_supports(clock, expression)


def _clock_obj_supports(
    clock: EvidenceGameClock, expression: TimeExpression
) -> bool:
    if expression.display and clock.display == expression.display:
        return True
    if expression.seconds is None:
        return False
    if clock.seconds_remaining == int(expression.seconds) and float(
        expression.seconds
    ).is_integer():
        return True
    if clock.display and _clock_seconds(clock.display) == expression.seconds:
        return True
    return False


def _has_video_time(
    ref: EvidenceRef,
    seconds: float,
    scenarios: dict[str, dict[str, Any]],
) -> bool:
    values = [
        ref.anchor_time,
        ref.start_earliest,
        ref.end_latest,
        *ref.snapshot_times,
    ]
    episode = _death_episode(ref, scenarios)
    if episode is not None:
        values.extend(episode.get(field) for field in _SCENARIO_VIDEO_FIELDS)
    return any(_same_time(value, seconds) for value in values)


def _has_duration(
    ref: EvidenceRef,
    seconds: float,
    scenarios: dict[str, dict[str, Any]],
) -> bool:
    if _segment_span_matches(ref, seconds):
        return True
    episode = _death_episode(ref, scenarios)
    if episode is None:
        return False
    return any(
        _same_time(episode.get(field), seconds) for field in _DURATION_FIELDS
    )


def _segment_span_matches(ref: EvidenceRef, seconds: float) -> bool:
    """Return True when a cited segment's video span equals ``seconds``."""
    if ref.source != "segment":
        return False
    if ref.start_earliest is None or ref.end_latest is None:
        return False
    span = round(ref.end_latest - ref.start_earliest, 3)
    return _same_time(span, seconds)


def _death_episode(
    ref: EvidenceRef,
    scenarios: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    if not ref.scenario_id:
        return None
    scenario = scenarios.get(ref.scenario_id)
    if not isinstance(scenario, dict):
        return None
    episode = scenario.get("death_episode")
    return episode if isinstance(episode, dict) else None


def _clock_seconds(display: str) -> float:
    minutes, seconds = display.split(":")
    return float(int(minutes) * 60 + int(seconds))


def _same_time(value: object, seconds: float) -> bool:
    if not isinstance(value, int | float):
        return False
    return abs(float(value) - seconds) < 1e-6


def _overlaps(start: int, end: int, occupied: list[tuple[int, int]]) -> bool:
    return any(
        start < other_end and end > other_start
        for other_start, other_end in occupied
    )
