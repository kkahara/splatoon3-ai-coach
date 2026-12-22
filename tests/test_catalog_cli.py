"""Offline catalog command writes match_catalog.json only."""

from __future__ import annotations

from pathlib import Path

from catalog_fixtures import H_CASES
from typer.testing import CliRunner

from splatoon3_ai_coach.cli.app import app

runner = CliRunner()


def test_catalog_command_writes_artifact(tmp_path: Path) -> None:
    analysis_dir = H_CASES["H14"]
    if not analysis_dir.is_dir():
        return
    result = runner.invoke(
        app, ["catalog", str(analysis_dir), "--out", str(tmp_path)]
    )
    assert result.exit_code == 0, result.output
    artifact = tmp_path / "match_catalog.json"
    assert artifact.is_file()
    text = artifact.read_text(encoding="utf-8")
    assert '"schema_version":"catalog-v0"' in text
    assert "alive_stretch" in text


def test_catalog_command_output_files_are_byte_identical(tmp_path: Path) -> None:
    analysis_dir = H_CASES["H14"]
    if not analysis_dir.is_dir():
        return
    first_dir = tmp_path / "first"
    second_dir = tmp_path / "second"
    first = runner.invoke(
        app, ["catalog", str(analysis_dir), "--out", str(first_dir)]
    )
    second = runner.invoke(
        app, ["catalog", str(analysis_dir), "--out", str(second_dir)]
    )
    assert first.exit_code == 0, first.output
    assert second.exit_code == 0, second.output
    assert (first_dir / "match_catalog.json").read_bytes() == (
        second_dir / "match_catalog.json"
    ).read_bytes()
