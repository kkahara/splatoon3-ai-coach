"""FR/ES rainmaker and tower packs load under the closed English cue vocabulary."""

from pathlib import Path

import pytest

from splatoon3_ai_coach.config.models import (
    RainmakerCheckpointConfig,
    RainmakerPossessionConfig,
)
from splatoon3_ai_coach.config.paths import PROJECT_ROOT
from splatoon3_ai_coach.vision.rainmaker_checkpoint import (
    RainmakerCheckpointDetector,
    _team_from_stem,
)
from splatoon3_ai_coach.vision.rainmaker_possession import (
    RainmakerPossessionDetector,
    _cue_from_stem,
)
from splatoon3_ai_coach.vision.tower_control_messages import (
    TowerControlMessageDetector,
    _cue_type_from_stem,
)

_POSSESSION_CUES = {
    "ally_acquired_rainmaker",
    "opponent_acquired_rainmaker",
    "ally_lost_rainmaker",
    "opponent_lost_rainmaker",
    "rainmaker_reset",
}
_TOWER_CUES = {"ally_took", "opponent_took", "ally_lost", "opponent_lost"}


@pytest.mark.parametrize(
    ("stem", "cue"),
    [
        ("fr-ally_acquired_rainmaker", "ally_acquired_rainmaker"),
        ("es-opponent_acquired_rainmaker", "opponent_acquired_rainmaker"),
        ("es-rainmaker_reset", "rainmaker_reset"),
        ("ally_acquired_rainmaker", "ally_acquired_rainmaker"),
        ("fr-ally_took_lead", None),
        ("fr-ally_took_rainmaker", None),
    ],
)
def test_possession_cue_from_canonical_stem(stem: str, cue: str | None) -> None:
    assert _cue_from_stem(stem) == cue


@pytest.mark.parametrize(
    ("stem", "team"),
    [
        ("ally__en_dev", "ally"),
        ("fr-ally_reached_checkpoint", "ally"),
        ("es-opponent_passed_checkpoint", "opponent"),
    ],
)
def test_checkpoint_team_from_stem(stem: str, team: str) -> None:
    assert _team_from_stem(stem) == team


@pytest.mark.parametrize(
    ("stem", "cue"),
    [
        ("ally_took", "ally_took"),
        ("ally_took__hammer", "ally_took"),
        ("fr-ally_took_tower", "ally_took"),
        ("es-opponent_took_tower", "opponent_took"),
        ("fr-clam_blitz", None),
    ],
)
def test_tower_cue_from_stem(stem: str, cue: str | None) -> None:
    assert _cue_type_from_stem(stem) == cue


def test_fr_es_possession_packs_load_full_cue_set() -> None:
    for language in ("fr", "es"):
        detector = RainmakerPossessionDetector(
            RainmakerPossessionConfig(), language=language
        )
        assert {name for name, _, _ in detector.templates} == _POSSESSION_CUES


def test_fr_es_checkpoint_packs_load() -> None:
    for language in ("fr", "es"):
        detector = RainmakerCheckpointDetector(
            RainmakerCheckpointConfig(), language=language
        )
        teams = {team for team, _, _ in detector.templates}
        assert teams == {"ally", "opponent"}


def test_fr_es_tower_control_packs_load_full_cue_set() -> None:
    root = PROJECT_ROOT / "calibration" / "tower_control"
    for language in ("fr", "es"):
        detector = TowerControlMessageDetector(
            root / language / "control", language=language
        )
        assert set(detector.templates) == _TOWER_CUES
        assert Path(root / language / "control").is_dir()
