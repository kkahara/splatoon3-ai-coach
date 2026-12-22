"""One LLM call for a whole-match coaching assessment.

The user message is a configured deterministic context serialization. A
provider failure propagates and is not retried. This module does not validate
or store a report.
"""

from __future__ import annotations

from splatoon3_ai_coach.coach.llm_client import LLMProvider
from splatoon3_ai_coach.coach.match_context import PROMPT_VERSION, MatchCoachingContext
from splatoon3_ai_coach.coach.match_context_build import serialize_match_coaching_context
from splatoon3_ai_coach.coach.prompts import load_match_system_prompt


class MatchPromptVersionError(ValueError):
    """The context names a prompt file this call does not load."""


def generate_match_coaching(
    context: MatchCoachingContext,
    provider: LLMProvider,
    *,
    user_prompt: str | None = None,
    system_prompt: str | None = None,
) -> str:
    """Return the raw completion from one ``provider.complete`` call.

    The system prompt is ``coach_match_system.txt`` unless ``system_prompt`` is
    supplied (used by ``timeline_v1``). The user message is ``user_prompt``
    when supplied, and ``serialize_match_coaching_context(context)`` when it is
    omitted. Neither form adds a preamble.
    """
    if system_prompt is None and context.prompt_version != PROMPT_VERSION:
        raise MatchPromptVersionError(
            f"context prompt_version {context.prompt_version!r} is not {PROMPT_VERSION}"
        )
    active_system_prompt = (
        load_match_system_prompt() if system_prompt is None else system_prompt
    )
    prompt = (
        serialize_match_coaching_context(context)
        if user_prompt is None
        else user_prompt
    )
    return provider.complete(active_system_prompt, prompt)
