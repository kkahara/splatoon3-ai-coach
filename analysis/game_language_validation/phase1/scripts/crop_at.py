"""crop_at.py <video> <gate:intro|callout> <t> <out.png>"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
from loguru import logger

from splatoon3_ai_coach.config import default_config_path, load_config
from splatoon3_ai_coach.media.video import VideoLoader
from splatoon3_ai_coach.vision.game_language import GameLanguageProbe
from splatoon3_ai_coach.vision.roi import crop_roi

logger.remove()


def main() -> None:
    """Write one gate crop and print the language-probe observation."""
    cfg = load_config(default_config_path())
    probe = GameLanguageProbe(cfg.vision)
    video = Path(sys.argv[1])
    gate = sys.argv[2]
    timestamp = float(sys.argv[3])
    out = Path(sys.argv[4])
    if gate == "intro":
        roi = cfg.vision.match_intro.battle_mode_roi
        matcher = probe.intro_matcher
    else:
        roi = cfg.vision.game_language.roi
        matcher = probe.callout_matcher
    with VideoLoader(video, max_width=1920, max_height=1080) as loader:
        for frame in loader.frames():
            if frame.timestamp < timestamp:
                continue
            reading = matcher.observe(frame.image)
            print(
                video.name,
                frame.timestamp,
                frame.frame_index,
                reading.candidate_language,
                reading.cue_id,
                reading.score,
                reading.runner_up_score,
                reading.accepted,
            )
            cv2.imwrite(str(out), crop_roi(frame.image, roi))
            break


if __name__ == "__main__":
    main()
