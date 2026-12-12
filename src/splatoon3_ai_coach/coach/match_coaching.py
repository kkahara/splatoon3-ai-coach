"""One LLM call for a whole-match coaching assessment.

The user message is the canonical context JSON. A provider failure propagates
and is not retried. This module does not validate or store a report.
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
) -> str:
    """Return the raw completion from one ``provider.complete`` call.

    The system prompt is ``coach_match_system.txt``. The user message is
    ``serialize_match_coaching_context(context)`` with no preamble.
    """
    if context.prompt_version != PROMPT_VERSION:
        raise MatchPromptVersionError(
            f"context prompt_version {context.prompt_version!r} is not {PROMPT_VERSION}"
        )
    system_prompt = load_match_system_prompt()
    user_prompt = serialize_match_coaching_context(context)
    return provider.complete(system_prompt, user_prompt)
