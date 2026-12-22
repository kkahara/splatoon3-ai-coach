"""The offline `s3-coach catalog` command."""

from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console

from splatoon3_ai_coach.analysis.catalog.adapters import (
    CatalogLoadError,
    load_catalog_sources,
)
from splatoon3_ai_coach.analysis.catalog.build import build_catalog_from_sources
from splatoon3_ai_coach.analysis.catalog.clocks import CatalogClock, ClockLookup
from splatoon3_ai_coach.analysis.catalog.serialize import write_catalog
from splatoon3_ai_coach.coach.match_timeline import make_game_clock_lookup

console = Console()


def catalog(
    analysis_dir: Path = typer.Argument(
        ...,
        exists=True,
        file_okay=False,
        dir_okay=True,
        help="Stored analysis directory. Evidence is not regenerated.",
    ),
    out: Path | None = typer.Option(
        None,
        "--out",
        help="Directory for match_catalog.json. Defaults to the analysis directory.",
    ),
) -> None:
    """Write a deterministic match catalog from stored analysis artifacts."""
    try:
        clock_lookup = _catalog_clock_lookup(analysis_dir)
        sources = load_catalog_sources(analysis_dir, clock_lookup=clock_lookup)
        built = build_catalog_from_sources(sources, clock_lookup=clock_lookup)
        path = write_catalog(built, out or analysis_dir)
    except (CatalogLoadError, ValueError, OSError) as exc:
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    console.print(
        f"Wrote [bold]{len(built.items)}[/bold] catalog items to {path}"
    )


def _catalog_clock_lookup(analysis_dir: Path) -> ClockLookup:
    timeline_lookup = make_game_clock_lookup(analysis_dir)

    def lookup(video_time: float) -> CatalogClock | None:
        clock = timeline_lookup(video_time)
        if clock is None:
            return None
        return CatalogClock(
            seconds_remaining=clock.seconds_remaining,
            display=clock.display,
            observation_video_time=clock.observation_video_time,
            gap_seconds=clock.gap_seconds,
            source=clock.source,
        )

    return lookup
