"""Regression tests for motion-clip helpers."""

from __future__ import annotations

import pytest

from tools.diagnostics.battlefront_player_markers_b1.motion_clip_investigation import (
    HOLDOUT_TIMES,
    sample_times,
)


def test_sample_times_two_seconds_at_ten_fps() -> None:
    """120.0–121.9 inclusive at 10 FPS yields 20 timestamps."""
    times = sample_times(120.0, 121.9, 10.0)
    assert len(times) == 20
    assert times[0] == 120.0
    assert times[-1] == 121.9
    assert 150.0 not in times
    assert 160.0 not in times


def test_sample_times_rejects_holdout_window() -> None:
    """Holdout timestamps must not be requested."""
    with pytest.raises(ValueError, match="holdout"):
        sample_times(next(iter(HOLDOUT_TIMES)), next(iter(HOLDOUT_TIMES)) + 1.9, 10.0)
