"""M4C one-call match prompt tests. The provider is always a stub."""

from __future__ import annotations

from importlib.resources import files

import pytest

from splatoon3_ai_coach.coach.llm_client import LLMProvider
from splatoon3_ai_coach.coach.match_coaching import (
    MatchPromptVersionError,
    generate_match_coaching,
)
from splatoon3_ai_coach.coach.match_context import PROMPT_VERSION, MatchCoachingContext
from splatoon3_ai_coach.coach.match_context_build import serialize_match_coaching_context
from splatoon3_ai_coach.coach.prompts import load_match_system_prompt


class _Stub(LLMProvider):
    """In-process provider. It does not open a network connection."""

    def __init__(self, *, error: Exception | None = None) -> None:
        self.calls: list[tuple[str, str]] = []
        self._error = error

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        self.calls.append((system_prompt, user_prompt))
        if self._error is not None:
            raise self._error
        return "one assessment"


def _context(**updates: object) -> MatchCoachingContext:
    payload: dict[str, object] = {
        "analysis_id": "m4c-test",
        "battle_mode_id": "rainmaker",
        "stage_id": "stage-a",
        "game_flow_sha256": "abc",
        "match": {
            "domain_start": None,
            "domain_end": None,
            "domain_end_reason": None,
            "battle_mode_id": "rainmaker",
            "stage_id": "stage-a",
        },
    }
    payload.update(updates)
    return MatchCoachingContext.model_validate(payload)


def test_system_prompt_is_the_versioned_file() -> None:
    packaged = files("splatoon3_ai_coach.coach.prompts").joinpath(PROMPT_VERSION)
    text = load_match_system_prompt()

    assert PROMPT_VERSION == "coach_match_system.txt"
    assert text == packaged.read_text(encoding="utf-8")
    assert "one chronological sequence" in text
    assert "at most one primary improvement opportunity" in text
    assert "Map ink percentages" in text
    assert "Who carried or rode an objective" in text
    assert "game_clock.display" in text
    assert "at video time 35.0 seconds" in text
    assert "do not cite its video timestamp" in text
    assert "last cited observation of that control" in text
    assert "last observed observation of that control" in text
    assert "first subsequent observation of a different state" in text
    assert "1-versus-3" in text
    assert "every single HUD time named in that statement" in text
    assert "Player-facing coaching quality" in text
    assert "No routine respawn praise" in text
    assert "Contextual survival" in text
    assert "Suppress routine opening narration" in text
    assert "Suppress ordinary clock narration" in text
    assert "whether the team is ahead, even, or behind" in text
    assert "do not treat respawn duration as a strength" in text
    assert "Describe meaningful sequences, not disconnected telemetry" in text
    assert "Prefer player language for a wipe" in text
    assert "Describe sustained control as a period" in text
    assert "Do not exaggerate a short control interval" in text
    assert "Do not narrate evidence coverage unless it changes a conclusion" in text
    assert "Distinguish survival from passivity" in text
    assert "observed at 3:17 and 3:16" in text
    assert "Copy each player-facing HUD clock exactly" in text
    assert "do not interpolate a clock between two observed values" in text
    assert "cited local-player death observation for that clock" in text
    assert "attach each death to its own clock" in text
    assert "the 1:19 remaining death" in text


def test_user_message_is_only_the_canonical_context() -> None:
    context = _context()
    provider = _Stub()

    assert context.prompt_version == PROMPT_VERSION
    result = generate_match_coaching(context, provider)

    assert result == "one assessment"
    assert provider.calls == [
        (load_match_system_prompt(), serialize_match_coaching_context(context))
    ]


def test_provider_failure_is_not_retried() -> None:
    provider = _Stub(error=RuntimeError("provider down"))

    with pytest.raises(RuntimeError, match="provider down"):
        generate_match_coaching(_context(), provider)

    assert len(provider.calls) == 1


def test_mismatched_prompt_version_does_not_call_the_provider() -> None:
    provider = _Stub()

    with pytest.raises(MatchPromptVersionError):
        generate_match_coaching(_context(prompt_version="other.txt"), provider)

    assert provider.calls == []
