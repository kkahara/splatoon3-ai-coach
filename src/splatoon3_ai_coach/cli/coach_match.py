"""CLI: write a shadow match-coaching context, and call once with --call-llm."""

from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console

from splatoon3_ai_coach.coach.llm_client import LLMProvider, normalize_coach_provider
from splatoon3_ai_coach.coach.llm_runs import build_llm_runs
from splatoon3_ai_coach.coach.match_context_build import MatchContextBuildError
from splatoon3_ai_coach.coach.match_shadow import (
    COACH_MATCH_DIRNAME,
    run_coach_match,
)
from splatoon3_ai_coach.config import load_config
from splatoon3_ai_coach.config.paths import (
    configured_diagnostic_root,
    default_local_diagnostic_root,
    resolve_config_path,
)
from splatoon3_ai_coach.config.settings import CoachSettings
from splatoon3_ai_coach.exceptions import ConfigError, S3CoachError

console = Console()


def resolve_match_provider(
    *,
    config: Path | None,
    provider: str | None,
    model: str | None,
    nvidia_model: str | None,
    cursor_model: str | None,
    openai_model: str | None,
) -> tuple[LLMProvider, str, str]:
    """Build the one provider ``--call-llm`` uses. Tests replace this function."""
    app_config = load_config(resolve_config_path(config))
    settings = CoachSettings()
    provider_name = normalize_coach_provider(
        provider or settings.llm_provider or app_config.coach.provider
    )
    runs = build_llm_runs(
        provider_name=provider_name,
        coach_cfg=app_config.coach,
        settings=settings,
        ollama_model=model,
        nvidia_model_override=nvidia_model,
        also_baseline=False,
        baseline_model_override=None,
        cursor_model_override=cursor_model,
        openai_model_override=openai_model,
    )
    if len(runs) != 1:
        raise ConfigError("coach-match uses one provider")
    return runs[0].provider, runs[0].label, provider_name


def coach_match(
    analysis_dir: Path = typer.Argument(
        ...,
        exists=True,
        file_okay=False,
        dir_okay=True,
        help="Stored analysis directory. Evidence is not regenerated.",
    ),
    config: Path | None = typer.Option(
        None, "--config", "-c", help="Path to YAML config."
    ),
    call_llm: bool = typer.Option(
        False,
        "--call-llm",
        help="Make one provider call. The default writes context only.",
    ),
    provider: str | None = typer.Option(
        None,
        "--provider",
        help="LLM backend: ollama (default), nvidia, cursor, or openai.",
    ),
    model: str | None = typer.Option(
        None, "--model", help="Primary Ollama model (default from config)."
    ),
    nvidia_model: str | None = typer.Option(
        None,
        "--nvidia-model",
        help="NVIDIA model id when --provider nvidia (default from config).",
    ),
    cursor_model: str | None = typer.Option(
        None,
        "--cursor-model",
        help="Cursor model id when --provider cursor (default from config).",
    ),
    openai_model: str | None = typer.Option(
        None,
        "--openai-model",
        help="OpenAI model id when --provider openai (default gpt-5.6-luna).",
    ),
    local_diagnostics: bool = typer.Option(
        True,
        "--local-diagnostics/--no-local-diagnostics",
        help=(
            "Keep Mac-local invalid-report diagnostics. Public-site runs disable "
            "this unless S3_COACH_DIAGNOSTIC_ROOT names a protected store."
        ),
    ),
) -> None:
    """Write coach_match/context.json. Call the provider only with --call-llm."""
    try:
        app_config = load_config(resolve_config_path(config))
        chosen_provider = None
        chosen_model = None
        provider_name = None
        if call_llm:
            chosen_provider, chosen_model, provider_name = resolve_match_provider(
                config=config,
                provider=provider,
                model=model,
                nvidia_model=nvidia_model,
                cursor_model=cursor_model,
                openai_model=openai_model,
            )
        diagnostic_root = _diagnostic_root(local_diagnostics)
        record = run_coach_match(
            analysis_dir,
            call_llm=call_llm,
            provider=chosen_provider,
            provider_name=provider_name,
            model=chosen_model,
            min_usable_confidence=app_config.vision.timer.min_usable_confidence,
            game_clock_max_lookup_gap_seconds=(
                app_config.coach.game_clock_max_lookup_gap_seconds
            ),
            death_timestamp_tolerance_seconds=(
                app_config.coach.death_timestamp_tolerance_seconds
            ),
            payload_format=app_config.coach.payload_format,
            diagnostic_root=diagnostic_root,
        )
    except (
        ConfigError,
        S3CoachError,
        MatchContextBuildError,
        FileNotFoundError,
        OSError,
        ValueError,
    ) as exc:
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    out_dir = analysis_dir / COACH_MATCH_DIRNAME
    console.print(
        f"[bold]Execution[/bold] {record.outcome} calls={record.call_count} in {out_dir}"
    )


def _diagnostic_root(local_diagnostics: bool) -> Path | None:
    """Return the diagnostic store for this CLI invocation.

    ``--no-local-diagnostics`` still writes when a protected root is configured.
    Public-site production leaves that root unset, so those runs store nothing.
    """
    if local_diagnostics:
        return default_local_diagnostic_root()
    return configured_diagnostic_root()
