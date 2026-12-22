"""LLM provider run factory and skip helpers for coaching verbalization."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime

from splatoon3_ai_coach.coach.artifacts import RunProvenance
from splatoon3_ai_coach.coach.llm_client import (
    CoachingAssessment,
    CursorProvider,
    LLMProvider,
    OllamaProvider,
    OpenAICompatibleProvider,
    OpenAIProvider,
)
from splatoon3_ai_coach.config.models import CoachConfig
from splatoon3_ai_coach.config.settings import CoachSettings
from splatoon3_ai_coach.exceptions import ConfigError

_EMPTY_ASSESSMENT_TEXT = (
    "This coaching candidate was not selected for LLM verbalization "
    "(below top-N importance rank)."
)


@dataclass(frozen=True)
class LlmRun:
    """One LLM invocation label + provider (same system/user bytes)."""

    label: str
    provider: LLMProvider


def utc_timestamp() -> str:
    """ISO-8601 UTC timestamp for ``RunProvenance.executed_at``."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def run_provenance(
    run: LlmRun,
    *,
    provider_name: str,
    system_prompt: str,
    user_prompt: str,
    llm_view_bytes: bytes | None,
    importance_config_hash: str | None,
    executed_at: str,
) -> RunProvenance:
    """Record what one call actually sent (settings, exact-input hashes)."""
    settings = run.provider.generation_settings()
    return RunProvenance(
        provider=provider_name,
        model=run.label,
        temperature=settings["temperature"],
        seed=settings["seed"],
        input_hashes=run.provider.input_hashes(system_prompt, user_prompt),
        llm_view_sha256=(
            hashlib.sha256(llm_view_bytes).hexdigest()
            if llm_view_bytes is not None
            else None
        ),
        importance_config_hash=importance_config_hash,
        executed_at=executed_at,
    )


def should_skip_llm(
    *,
    selected_for_llm: bool,
    force_llm: bool,
    has_llm_runs: bool,
) -> bool:
    """True when top-N ranking excluded this candidate (unless forced)."""
    return bool(has_llm_runs) and (not force_llm) and (not selected_for_llm)


def empty_coaching_assessment() -> CoachingAssessment:
    """Successful empty result when candidate was not selected for LLM."""
    return CoachingAssessment(
        assessment=_EMPTY_ASSESSMENT_TEXT,
        evidence_used=[],
        limitations=[
            "Candidate not in top-N by importance_score; skipped LLM "
            "verbalization for this unit."
        ],
        recommendations=[],
        selected_claim_ids=[],
    )


def approx_token_count(text: str | None) -> int | None:
    """Rough token estimate (``len // 4``). ``None`` when text was not built."""
    if text is None:
        return None
    return max(0, len(text) // 4)


def build_llm_runs(
    *,
    provider_name: str,
    coach_cfg: CoachConfig,
    settings: CoachSettings,
    ollama_model: str | None,
    nvidia_model_override: str | None,
    also_baseline: bool,
    baseline_model_override: str | None,
    cursor_model_override: str | None = None,
    openai_model_override: str | None = None,
) -> list[LlmRun]:
    """Build primary (+ optional Ollama baseline) runs. Never logs API keys."""
    ollama_base = settings.ollama_base_url or coach_cfg.ollama_base_url
    baseline = baseline_model_override or coach_cfg.baseline_model
    runs: list[LlmRun] = []

    if provider_name == "ollama":
        primary = ollama_model or coach_cfg.model
        runs.append(
            LlmRun(
                label=primary,
                provider=OllamaProvider(
                    primary, base_url=ollama_base, **_sampling(coach_cfg)
                ),
            )
        )
    elif provider_name == "nvidia":
        runs.append(_nvidia_run(coach_cfg, settings, nvidia_model_override))
    elif provider_name == "cursor":
        runs.append(_cursor_run(coach_cfg, settings, cursor_model_override))
    elif provider_name == "openai":
        runs.append(_openai_run(coach_cfg, settings, openai_model_override))
    else:  # pragma: no cover — normalize_coach_provider already validates
        raise ConfigError(f"Unsupported provider: {provider_name}")

    if (
        provider_name == "ollama"
        and also_baseline
        and baseline not in {run.label for run in runs}
    ):
        runs.append(
            LlmRun(
                label=baseline,
                provider=OllamaProvider(
                    baseline, base_url=ollama_base, **_sampling(coach_cfg)
                ),
            )
        )
    return runs


def _require_key(value: str | None, provider: str, env_name: str) -> str:
    """Return a non-blank API key or raise a ConfigError naming the variable."""
    if value and value.strip():
        return value
    raise ConfigError(
        f"provider={provider} requires {env_name}. "
        "Put it in a gitignored .env in the repo root "
        f"({env_name}=...) or export it in the same "
        "process that runs s3-coach. Do not put the key in YAML. "
        "Note: exporting in one terminal does not apply to Cursor "
        "Debug launches."
    )


def _nvidia_run(
    coach_cfg: CoachConfig, settings: CoachSettings, model_override: str | None
) -> LlmRun:
    """NVIDIA NIM through the OpenAI-compatible chat completions API."""
    api_key = _require_key(settings.nvidia_api_key, "nvidia", "S3_COACH_NVIDIA_API_KEY")
    model = model_override or coach_cfg.nvidia_model
    return LlmRun(
        label=model,
        provider=OpenAICompatibleProvider(
            model,
            api_key=api_key,
            base_url=coach_cfg.openai_compatible_base_url,
            **_sampling(coach_cfg),
        ),
    )


def _openai_run(
    coach_cfg: CoachConfig, settings: CoachSettings, model_override: str | None
) -> LlmRun:
    """Direct OpenAI chat completions. One provider, no baseline run."""
    api_key = _require_key(settings.openai_api_key, "openai", "S3_COACH_OPENAI_API_KEY")
    model = model_override or coach_cfg.openai_model
    return LlmRun(
        label=model,
        provider=OpenAIProvider(
            model,
            api_key=api_key,
            base_url=coach_cfg.openai_base_url,
            max_completion_tokens=coach_cfg.openai_max_completion_tokens,
        ),
    )


def _cursor_run(
    coach_cfg: CoachConfig, settings: CoachSettings, model_override: str | None
) -> LlmRun:
    """Cursor-hosted model through the Cursor SDK."""
    api_key = _require_key(settings.cursor_api_key, "cursor", "S3_COACH_CURSOR_API_KEY")
    model = model_override or coach_cfg.cursor_model
    return LlmRun(
        label=model,
        provider=CursorProvider(model, api_key=api_key, **_sampling(coach_cfg)),
    )


def _sampling(coach_cfg: CoachConfig) -> dict[str, float | int | None]:
    """Requested temperature / seed; each provider decides what it sends."""
    return {"temperature": coach_cfg.llm_temperature, "seed": coach_cfg.llm_seed}


# Backward-compatible aliases.
_LlmRun = LlmRun
_build_llm_runs = build_llm_runs
