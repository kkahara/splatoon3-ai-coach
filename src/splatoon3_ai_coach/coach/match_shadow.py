"""Shadow execution for one whole-match coaching run.

The default path writes the context and does not call a provider. ``--call-llm``
uses the existing one-call function and writes a report only after validation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from splatoon3_ai_coach.coach.llm_client import LLMProvider
from splatoon3_ai_coach.coach.match_coaching import (
    MatchPromptVersionError,
    generate_match_coaching,
)
from splatoon3_ai_coach.coach.match_context import PROMPT_VERSION, MatchCoachingContext
from splatoon3_ai_coach.coach.match_context_build import (
    build_match_coaching_context,
    canonical_json_bytes,
    serialize_match_coaching_context,
)
from splatoon3_ai_coach.coach.match_report import (
    MatchReportValidationError,
    validate_match_coaching_report,
)
from splatoon3_ai_coach.coach.prompts import load_match_system_prompt

COACH_MATCH_DIRNAME = "coach_match"
CONTEXT_FILENAME = "context.json"
REPORT_FILENAME = "report.json"
EXECUTION_FILENAME = "execution.json"

MatchOutcome = Literal[
    "success",
    "provider_error",
    "report_invalid",
    "prompt_version_mismatch",
]


class MatchExecutionRecord(BaseModel):
    """One shadow run. It stores no prompt body and no exception text."""

    model_config = ConfigDict(extra="forbid")

    prompt_version: str
    prompt_hashes: dict[str, str] | None
    model: str | None
    call_count: int
    outcome: MatchOutcome


def run_coach_match(
    analysis_dir: Path,
    *,
    call_llm: bool,
    provider: LLMProvider | None = None,
    model: str | None = None,
) -> MatchExecutionRecord:
    """Write ``coach_match`` for one stored analysis.

    A context-build failure leaves the directory untouched. A provider or
    validation failure replaces ``execution.json`` and leaves ``report.json``
    unread.
    """
    context = build_match_coaching_context(analysis_dir)
    out_dir = Path(analysis_dir) / COACH_MATCH_DIRNAME
    out_dir.mkdir(parents=True, exist_ok=True)
    _replace(
        out_dir / CONTEXT_FILENAME,
        serialize_match_coaching_context(context).encode("utf-8"),
    )
    if not call_llm:
        return _commit(out_dir, _idle_record(context.prompt_version))
    if provider is None:
        raise ValueError("call_llm requires a provider")
    return _call_once(out_dir, context, provider, model)


def _idle_record(prompt_version: str) -> MatchExecutionRecord:
    return _record(prompt_version, prompt_hashes=None, model=None, call_count=0)


def _mismatch_record(prompt_version: str) -> MatchExecutionRecord:
    return _record(
        prompt_version,
        prompt_hashes=None,
        model=None,
        call_count=0,
        outcome="prompt_version_mismatch",
    )


def _call_once(
    out_dir: Path,
    context: MatchCoachingContext,
    provider: LLMProvider,
    model: str | None,
) -> MatchExecutionRecord:
    if context.prompt_version != PROMPT_VERSION:
        return _commit(out_dir, _mismatch_record(context.prompt_version))
    user_prompt = serialize_match_coaching_context(context)
    hashes = provider.input_hashes(load_match_system_prompt(), user_prompt)
    label = _model_label(provider, model)
    try:
        raw = generate_match_coaching(context, provider)
    except MatchPromptVersionError:
        return _commit(out_dir, _mismatch_record(context.prompt_version))
    except Exception:
        return _commit(
            out_dir,
            _record(
                context.prompt_version,
                prompt_hashes=hashes,
                model=label,
                call_count=1,
                outcome="provider_error",
            ),
        )
    return _accept_or_keep(out_dir, context, raw, hashes, label)


def _accept_or_keep(
    out_dir: Path,
    context: MatchCoachingContext,
    raw: str,
    hashes: dict[str, str],
    label: str | None,
) -> MatchExecutionRecord:
    try:
        validate_match_coaching_report(raw, context)
    except MatchReportValidationError:
        outcome: MatchOutcome = "report_invalid"
    else:
        _replace(out_dir / REPORT_FILENAME, raw.encode("utf-8"))
        outcome = "success"
    return _commit(
        out_dir,
        _record(
            context.prompt_version,
            prompt_hashes=hashes,
            model=label,
            call_count=1,
            outcome=outcome,
        ),
    )


def _model_label(provider: LLMProvider, model: str | None) -> str | None:
    if model is not None:
        return model
    value = getattr(provider, "model", None)
    return value if isinstance(value, str) else None


def _record(
    prompt_version: str,
    *,
    prompt_hashes: dict[str, str] | None,
    model: str | None,
    call_count: int,
    outcome: MatchOutcome = "success",
) -> MatchExecutionRecord:
    return MatchExecutionRecord(
        prompt_version=prompt_version,
        prompt_hashes=prompt_hashes,
        model=model,
        call_count=call_count,
        outcome=outcome,
    )


def _commit(out_dir: Path, record: MatchExecutionRecord) -> MatchExecutionRecord:
    payload = record.model_dump(mode="json", exclude_none=False)
    _replace(out_dir / EXECUTION_FILENAME, canonical_json_bytes(payload))
    return record


def _replace(path: Path, payload: bytes) -> None:
    temporary = path.parent / f".{path.name}.tmp"
    temporary.write_bytes(payload)
    temporary.replace(path)
