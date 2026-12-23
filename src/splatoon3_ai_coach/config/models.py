"""Configuration schema for the whole application."""

from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from splatoon3_ai_coach.config.paths import PROJECT_ROOT
from splatoon3_ai_coach.media.video_source import VideoSource
from splatoon3_ai_coach.types import NormalizedBox


class VisionLanguage(StrEnum):
    """Game UI language for language-dependent vision assets.

    Resolved once per analysis by the pre-scan game-language probe
    (``vision/game_language.py``) before detectors are built, then written to
    ``VisionConfig.language``. Detectors never infer or mutate language from
    frames. Text templates load only from ``template_dir/<language>/``.
    """

    EN = "en"
    JA = "ja"
    FR = "fr"
    ES = "es"


class VideoConfig(BaseModel):
    """Limits applied to decoded frames before analysis.

    ``source`` is an optional *declared* acquisition type. Final
    ``VideoSource`` is resolved at analyze time (Review-icon auto-detect may
    upgrade ``screen_capture`` / unset to ``review``).
    """

    max_width: int = Field(gt=0)
    max_height: int = Field(gt=0)
    source: VideoSource | None = Field(
        default=None,
        description=(
            "Optional declared video acquisition source. "
            "None means default screen_capture unless Review icon is detected."
        ),
    )


class ReviewIconConfig(BaseModel):
    """Early pink TV / replay-icon detection for Review source determination."""

    template_dir: Path | None = None
    # Provisional full-frame search until Review chrome ROI is calibrated.
    roi: NormalizedBox = (0.0, 0.0, 1.0, 1.0)
    match_threshold: float = Field(default=0.72, ge=0.0, le=1.0)
    deadline_seconds: float = Field(default=30.0, ge=0.0)


class PathsConfig(BaseModel):
    """Default output locations, used when the CLI is not given explicit ones."""

    frame_output: Path
    manifest_output: Path


class HudRegions(BaseModel):
    """Normalized HUD regions, each as x1, y1, x2, y2 in [0, 1].

    ``special_gauge`` here is an **extraction** change-trigger ROI only.
    It is historically a top-center band and is **not** the vision Special
    dial ROI (see ``VisionConfig.special_gauge.roi``, top-right).
    """

    killfeed: NormalizedBox
    special_gauge: NormalizedBox
    objective_timer: NormalizedBox
    death_text: NormalizedBox

    @field_validator("*")
    @classmethod
    def _check_box(cls, box: NormalizedBox) -> NormalizedBox:
        x1, y1, x2, y2 = box
        if not all(0.0 <= value <= 1.0 for value in box):
            raise ValueError(f"region coordinates must be in [0, 1]: {box}")
        if x2 <= x1 or y2 <= y1:
            raise ValueError(f"region must have positive area: {box}")
        return box


class ExtractionConfig(BaseModel):
    """Settings controlling meaningful-frame extraction."""

    analysis_fps: float = Field(gt=0)
    scene_threshold: float = Field(gt=0)
    ssim_threshold: float = Field(gt=0, le=1)
    motion_threshold: float = Field(gt=0)
    hud_threshold: float = Field(gt=0)
    min_event_gap_seconds: float = Field(ge=0)
    context_before_seconds: float = Field(ge=0)
    context_after_seconds: float = Field(ge=0)
    max_frames_per_minute: int = Field(gt=0)
    save_jpeg_quality: int = Field(ge=1, le=100)
    hud: HudRegions

    @property
    def analysis_step_seconds(self) -> float:
        """Minimum spacing between frames handed to the change triggers."""
        return 1.0 / self.analysis_fps


class DeathDetectorConfig(BaseModel):
    """Settings for bottom-HUD death-screen detection."""

    ouch_roi: NormalizedBox = (20 / 1920, 880 / 1080, 200 / 1920, 940 / 1080)
    banner_roi: NormalizedBox = (660 / 1920, 980 / 1080, 1260 / 1920, 1050 / 1080)
    template_dir: Path | None = None
    # Real deaths sit ~0.95–0.98; white-heuristic FPs ~0.38–0.45.
    ouch_match_threshold: float = Field(default=0.70, ge=0, le=1)
    banner_match_threshold: float = Field(default=0.55, ge=0, le=1)
    # When True (default), white-pixel heuristic alone cannot assert Ouch.
    ouch_require_glyph: bool = True
    # Diagnostic / legacy support only when ouch_require_glyph is False.
    ouch_white_ratio: float = Field(default=0.12, ge=0, le=1)
    ouch_max_saturation: float = Field(default=0.30, ge=0, le=1)
    ouch_max_yellow_ratio: float = Field(default=0.15, ge=0, le=1)
    # Supporting cue only — not tuned as a solo death separator.
    banner_dark_threshold: float = Field(default=0.72, ge=0, le=1)
    debounce_seconds: float = Field(default=3.0, gt=0)
    min_usable_confidence: float = Field(default=0.50, ge=0, le=1)

    @field_validator("ouch_roi", "banner_roi")
    @classmethod
    def _check_box(cls, box: NormalizedBox) -> NormalizedBox:
        x1, y1, x2, y2 = box
        if not all(0.0 <= value <= 1.0 for value in box):
            raise ValueError(f"region coordinates must be in [0, 1]: {box}")
        if x2 <= x1 or y2 <= y1:
            raise ValueError(f"region must have positive area: {box}")
        return box


class SplatDetectorConfig(BaseModel):
    """Settings for bottom-center local-kill banner detection."""

    # 1080p: tall enough for a 3-stack local-kill banner, not the kill-feed.
    banner_roi: NormalizedBox = (0.35, 0.80, 0.65, 0.98)
    template_dir: Path | None = None
    # Real local-kill icons ~0.95; kill-feed skulls in the same ROI ~0.60–0.70.
    skull_match_threshold: float = Field(default=0.80, ge=0, le=1)
    # 「をたおした」/Splatted ~0.99 on real banners; kill-feed names ~0.30–0.50.
    text_match_threshold: float = Field(default=0.70, ge=0, le=1)
    white_value_threshold: int = Field(default=230, ge=0, le=255)
    # Diagnostic only — not required to trip detected (kill-feed is very colorful).
    adjacent_color_min_ratio: float = Field(default=0.20, ge=0, le=1)
    adjacent_min_saturation: int = Field(default=50, ge=0, le=255)
    # Last-resort anti-glitch only. Must not define splat incidents.
    debounce_seconds: float = Field(default=0.0, ge=0)
    min_usable_confidence: float = Field(default=0.50, ge=0, le=1)

    @field_validator("banner_roi")
    @classmethod
    def _check_box(cls, box: NormalizedBox) -> NormalizedBox:
        x1, y1, x2, y2 = box
        if not all(0.0 <= value <= 1.0 for value in box):
            raise ValueError(f"region coordinates must be in [0, 1]: {box}")
        if x2 <= x1 or y2 <= y1:
            raise ValueError(f"region must have positive area: {box}")
        return box


class RespawnDetectorConfig(BaseModel):
    """Settings for bottom-right respawn/waiting-UI detection."""

    # BR “Respawn in N” / 「復活まであと」 (1080p EN ~y=0.83; JA ~y=0.90).
    roi: NormalizedBox = (0.840, 0.825, 1.000, 0.950)
    template_dir: Path | None = None
    match_threshold: float = Field(default=0.60, ge=0, le=1)
    # Supporting: structure-ok + near-miss template when primary is missed.
    support_match_threshold: float = Field(default=0.55, ge=0, le=1)
    dark_frac_min: float = Field(default=0.25, ge=0, le=1)
    bright_frac_min: float = Field(default=0.08, ge=0, le=1)
    p95_min: float = Field(default=0.75, ge=0, le=1)
    # Color enrichment only; never solo-trips detected=True when templates exist.
    yellow_frac_digit_box_min: float = Field(default=0.12, ge=0, le=1)
    min_usable_confidence: float = Field(default=0.50, ge=0, le=1)
    # Prefer 0 so lifecycle can count consecutive observations.
    debounce_seconds: float = Field(default=0.0, ge=0)
    # Keep detected=True after the plate drops so landing frames still count.
    # Lifecycle treats evidence_type="hold" as countdown absent.
    hold_seconds: float = Field(default=2.0, ge=0)

    @field_validator("roi")
    @classmethod
    def _check_box(cls, box: NormalizedBox) -> NormalizedBox:
        x1, y1, x2, y2 = box
        if not all(0.0 <= value <= 1.0 for value in box):
            raise ValueError(f"region coordinates must be in [0, 1]: {box}")
        if x2 <= x1 or y2 <= y1:
            raise ValueError(f"region must have positive area: {box}")
        return box


class ActiveGameplayDetectorConfig(BaseModel):
    """HUD/weapon/center evidence thresholds. Not match-phase policy."""

    # Lower-center band where the third-person weapon / ink volume sits.
    weapon_roi: NormalizedBox = (0.32, 0.48, 0.68, 0.90)
    # Bottom-left D-pad / communication HUD chrome.
    hud_roi: NormalizedBox = (0.01, 0.78, 0.22, 0.98)
    # Center ink-tank / reticle strip (return_control latch, not detected).
    center_roi: NormalizedBox = (0.46, 0.40, 0.54, 0.62)
    weapon_edge_min: float = Field(default=0.035, ge=0, le=1)
    weapon_luma_std_min: float = Field(default=0.08, ge=0, le=1)
    hud_edge_min: float = Field(default=0.020, ge=0, le=1)
    center_edge_min: float = Field(default=0.045, ge=0, le=1)
    min_usable_confidence: float = Field(default=0.50, ge=0, le=1)
    debounce_seconds: float = Field(default=0.0, ge=0)

    @field_validator("weapon_roi", "hud_roi", "center_roi")
    @classmethod
    def _check_box(cls, box: NormalizedBox) -> NormalizedBox:
        x1, y1, x2, y2 = box
        if not all(0.0 <= value <= 1.0 for value in box):
            raise ValueError(f"region coordinates must be in [0, 1]: {box}")
        if x2 <= x1 or y2 <= y1:
            raise ValueError(f"region must have positive area: {box}")
        return box


class MapOverlayDetectorConfig(BaseModel):
    """Settings for map-viewing detection (independent coaching evidence)."""

    # Top-left close “X” in a circle (1080p ~[27:341, 19:182]).
    map_roi: NormalizedBox = (0.0138889, 0.0171875, 0.1777778, 0.16875)
    # Center crop: open map shows the player tank / dense UI (high edge density).
    tank_roi: NormalizedBox = (0.46, 0.40, 0.54, 0.62)
    periphery_roi: NormalizedBox = (0.02, 0.02, 0.98, 0.98)
    template_dir: Path | None = None
    # Strong close-X score (diagnostic / optional hard accept with layout).
    match_threshold: float = Field(default=0.70, ge=0, le=1)
    # Layout-gated present (calibrated on 2026-09-10 15-58-36 map GT):
    # open map → low edge density in close-X ROI, high edge density at center.
    map_edge_max: float = Field(default=0.04, ge=0, le=1)
    tank_edge_min: float = Field(default=0.10, ge=0, le=1)
    # Soft template floor once layout matches (close-X alone is inverted vs GT).
    support_template_min: float = Field(default=0.35, ge=0, le=1)
    periphery_blur_min: float = Field(default=0.55, ge=0, le=1)
    min_usable_confidence: float = Field(default=0.50, ge=0, le=1)
    debounce_seconds: float = Field(default=0.0, ge=0)

    @field_validator("map_roi", "tank_roi", "periphery_roi")
    @classmethod
    def _check_box(cls, box: NormalizedBox) -> NormalizedBox:
        x1, y1, x2, y2 = box
        if not all(0.0 <= value <= 1.0 for value in box):
            raise ValueError(f"region coordinates must be in [0, 1]: {box}")
        if x2 <= x1 or y2 <= y1:
            raise ValueError(f"region must have positive area: {box}")
        return box


class MatchIntroDetectorConfig(BaseModel):
    """Pre-match intro plates: battle mode (center) + stage (bottom-right)."""

    # Approximate intro layout; tune against real footage.
    battle_mode_roi: NormalizedBox = (0.22, 0.38, 0.78, 0.58)
    # Stage name plate sits in the extreme bottom-right; a higher/left box
    # dilutes template match below threshold.
    stage_roi: NormalizedBox = (0.68, 0.86, 0.995, 0.985)
    template_dir: Path | None = None
    match_threshold: float = Field(default=0.70, ge=0, le=1)
    min_usable_confidence: float = Field(default=0.50, ge=0, le=1)
    # Stop accepting intro evidence after this video time if still unresolved.
    intro_deadline_seconds: float = Field(default=90.0, ge=0)

    @field_validator("battle_mode_roi", "stage_roi")
    @classmethod
    def _check_box(cls, box: NormalizedBox) -> NormalizedBox:
        x1, y1, x2, y2 = box
        if not all(0.0 <= value <= 1.0 for value in box):
            raise ValueError(f"region coordinates must be in [0, 1]: {box}")
        if x2 <= x1 or y2 <= y1:
            raise ValueError(f"region must have positive area: {box}")
        return box


class GameLanguageConfig(BaseModel):
    """Bounded pre-scan probe that resolves the recording's game language.

    Gate 1 reuses ``match_intro`` (``battle_mode_roi``, ``template_dir``,
    ``intro_deadline_seconds``) with both language packs and its own
    ``intro_threshold``. Gate 2 matches the bottom-left D-pad signal label on
    in-match frames, with templates at ``template_dir/<language>/<cue>.png``.
    See ``vision/GAME_LANGUAGE.md`` for how each default was measured.
    """

    intro_threshold: float = Field(default=0.80, ge=0, le=1)
    intro_language_margin: float = Field(default=0.10, ge=0, le=1)
    template_dir: Path | None = None
    cues: list[str] = Field(default_factory=lambda: ["come_on"])
    roi: NormalizedBox = (0.0, 0.7963, 0.1198, 0.9074)
    threshold: float = Field(default=0.65, ge=0, le=1)
    language_margin: float = Field(default=0.20, ge=0, le=1)
    # Templates are cropped from this frame height; other heights scale them.
    reference_height: int = Field(default=1080, gt=0)
    max_fallback_observations: int = Field(default=120, gt=0)
    max_fallback_live_seconds: float = Field(default=180.0, gt=0)
    # Video time with no eligible live frame yet (e.g. Salmon Run, lobby).
    max_seconds_before_live: float = Field(default=300.0, gt=0)

    @field_validator("roi")
    @classmethod
    def _check_box(cls, box: NormalizedBox) -> NormalizedBox:
        x1, y1, x2, y2 = box
        if not all(0.0 <= value <= 1.0 for value in box):
            raise ValueError(f"region coordinates must be in [0, 1]: {box}")
        if x2 <= x1 or y2 <= y1:
            raise ValueError(f"region must have positive area: {box}")
        return box


class ReadyDetectorConfig(BaseModel):
    """Centered pre-match ``Ready?`` plate (templates under ``en/`` / ``ja/``).

    ``roi`` is required and must come from YAML (no code default).
    """

    roi: NormalizedBox
    template_dir: Path | None = None
    match_threshold: float = Field(default=0.70, ge=0, le=1)
    min_usable_confidence: float = Field(default=0.50, ge=0, le=1)

    @field_validator("roi")
    @classmethod
    def _check_box(cls, box: NormalizedBox) -> NormalizedBox:
        x1, y1, x2, y2 = box
        if not all(0.0 <= value <= 1.0 for value in box):
            raise ValueError(f"region coordinates must be in [0, 1]: {box}")
        if x2 <= x1 or y2 <= y1:
            raise ValueError(f"region must have positive area: {box}")
        return box


class LowInkDetectorConfig(BaseModel):
    """Floating low-ink plate (templates under ``en/`` / ``ja/``).

    ``roi`` is required and must come from YAML (no code default).
    """

    roi: NormalizedBox
    template_dir: Path | None = None
    match_threshold: float = Field(default=0.70, ge=0, le=1)
    min_usable_confidence: float = Field(default=0.50, ge=0, le=1)

    @field_validator("roi")
    @classmethod
    def _check_box(cls, box: NormalizedBox) -> NormalizedBox:
        x1, y1, x2, y2 = box
        if not all(0.0 <= value <= 1.0 for value in box):
            raise ValueError(f"region coordinates must be in [0, 1]: {box}")
        if x2 <= x1 or y2 <= y1:
            raise ValueError(f"region must have positive area: {box}")
        return box


class MapInkAnalyzerConfig(BaseModel):
    """2D map ink sampling while MAP_OVERLAY is present (not a detector).

    Coverage fields are classified-pixel fractions, not GameEvents.
    ``ally_hsv_ranges`` / ``opponent_hsv_ranges`` are YAML fallback only until
    match-level team-color calibration latches.
    """

    enabled: bool = False
    geometry_dir: Path | None = None
    # Minimum seconds between MapObservations while the map stays open.
    sample_interval_seconds: float = Field(default=1.0, ge=0)
    write_diagnostics: bool = False
    # Sticky HUD roster-slot hue binding (not a detector enable flag).
    team_color_calibration_enabled: bool = True
    calibration_window_seconds: float = Field(default=60.0, ge=0)
    min_accepted_frames: int = Field(default=3, ge=1)
    min_hue_separation: float = Field(default=30.0, ge=0)
    h_tolerance: float = Field(default=15.0, ge=0)
    s_min: int = Field(default=70, ge=0, le=255)
    v_min: int = Field(default=40, ge=0, le=255)
    # HSV ranges as [h1,s1,v1,h2,s2,v2]; OpenCV H in [0,180].
    # Fallback until TeamColorCalibrator latches for the match.
    ally_hsv_ranges: list[list[int]] = Field(
        default_factory=lambda: [[40, 70, 70, 95, 255, 255]]
    )
    opponent_hsv_ranges: list[list[int]] = Field(
        default_factory=lambda: [
            [0, 70, 70, 15, 255, 255],
            [120, 70, 70, 170, 255, 255],
            [165, 70, 70, 180, 255, 255],
        ]
    )


class PlayerCountDetectorConfig(BaseModel):
    """HUD roster-X marker detection for roster alive counts.

    Slot boxes are fractional ``(x1, y1, x2, y2)`` at 1920×1080 calibration.
    Detector evidence is X presence per slot via masked ``TM_SQDIFF_NORMED``
    (lower score = better). A slot is marked when
    ``sqdiff <= sqdiff_match_threshold``. Fused alive counts are
    ``4 - marked_count`` on ``GameStateSnapshot``. Not local-player DEATH.
    """

    # Pixel origins (xywh @ 1920×1080): ally [488,17,143,105] …
    ally_slots: list[NormalizedBox] = Field(
        default_factory=lambda: [
            (0.254167, 0.015741, 0.328646, 0.112963),
            (0.308333, 0.017593, 0.375521, 0.112037),
            (0.358854, 0.011111, 0.416146, 0.112963),
            (0.407292, 0.013889, 0.464583, 0.115741),
        ]
    )
    opponent_slots: list[NormalizedBox] = Field(
        default_factory=lambda: [
            (0.536458, 0.013889, 0.594271, 0.115741),
            (0.585417, 0.013889, 0.642188, 0.115741),
            (0.623437, 0.017593, 0.681771, 0.110185),
            (0.664583, 0.013889, 0.738021, 0.109259),
        ]
    )
    # Template search extends this many px (at 1920 wide) right of each slot
    # ROI; templates stay fitted to the ROI and the ROI itself (visibility
    # gate, team colour) is unchanged. Frozen held-out-validated values: do
    # not tune.
    ally_search_extend_right_px: list[int] = Field(default_factory=lambda: [16, 0, 0, 0])
    opponent_search_extend_right_px: list[int] = Field(
        default_factory=lambda: [0, 0, 8, 0]
    )
    template_dir: Path | None = None
    # Masked TM_SQDIFF_NORMED: score <= threshold ⇒ X detected (lower=better).
    # Library scores: X markers peak at 0.00–0.02, live icons start near 0.04.
    sqdiff_match_threshold: float = Field(default=0.03, ge=0, le=1)
    min_usable_confidence: float = Field(default=0.50, ge=0, le=1)
    # Mean |Sobel| of a slot crop resized to 96×96. Below this on any slot the
    # roster HUD is not drawn (map open, respawn map); 0 disables the check.
    min_slot_edge_energy: float = Field(default=20.0, ge=0)
    # Run this detector at most this often (Hz); None = every HUD cadence frame.
    # Frames it skips carry no roster counts (not held, not unreadable).
    sample_fps: float | None = Field(default=None, gt=0)
    # Fusion debounce, per side: a changed alive count is accepted only after
    # this many consecutive usable readings agree (1 = no debounce). The first
    # reading is accepted as is; an unusable frame restarts confirmation.
    confirm_readings: int = Field(default=2, ge=1)
    # While a change is unconfirmed, the accepted count stands in only if it
    # was last read within this many seconds; otherwise the side is unknown.
    hold_seconds: float = Field(default=1.0, ge=0)

    @model_validator(mode="after")
    def _hold_covers_sampling_interval(self) -> "PlayerCountDetectorConfig":
        if self.sample_fps is not None and self.hold_seconds <= 1.0 / self.sample_fps:
            raise ValueError(
                "player_count.hold_seconds must exceed the sampling interval "
                f"(1 / sample_fps = {1.0 / self.sample_fps:g}s)"
            )
        return self

    @field_validator("ally_slots", "opponent_slots")
    @classmethod
    def _check_slots(cls, slots: list[NormalizedBox]) -> list[NormalizedBox]:
        if len(slots) != 4:
            raise ValueError(f"expected exactly 4 slot ROIs, got {len(slots)}")
        for box in slots:
            x1, y1, x2, y2 = box
            if not all(0.0 <= value <= 1.0 for value in box):
                raise ValueError(f"region coordinates must be in [0, 1]: {box}")
            if x2 <= x1 or y2 <= y1:
                raise ValueError(f"region must have positive area: {box}")
        return slots

    @field_validator("ally_search_extend_right_px", "opponent_search_extend_right_px")
    @classmethod
    def _check_extensions(cls, values: list[int]) -> list[int]:
        if len(values) != 4:
            raise ValueError(f"expected exactly 4 slot extensions, got {len(values)}")
        if any(value < 0 for value in values):
            raise ValueError(f"slot extensions must be >= 0: {values}")
        return values


class SpecialGaugeDetectorConfig(BaseModel):
    """Top-right circular Special-gauge HUD observation (vision only).

    Distinct from ``extraction.hud.special_gauge``, which is a misaligned
    top-center change-trigger ROI and must not be reused here.
    """

    # Full-frame dial box from survey (top-right in-match HUD).
    roi: NormalizedBox = (0.86, 0.01, 0.995, 0.18)
    # Activation prompt strip to the right of the dial (押しこみ / R-stick).
    prompt_roi: NormalizedBox = (0.94, 0.02, 0.999, 0.16)
    sector_count: int = Field(default=24, ge=8, le=72)
    annulus_inner: float = Field(default=0.42, ge=0.05, le=0.95)
    annulus_outer: float = Field(default=0.92, ge=0.1, le=1.0)
    # Exclude ~10 o'clock yellow sub/status badge (degrees, atan2 CCW from +x).
    badge_exclude_start_deg: float = 100.0
    badge_exclude_end_deg: float = 155.0
    lit_h_min: int = Field(default=8, ge=0, le=180)
    lit_h_max: int = Field(default=40, ge=0, le=180)
    lit_s_min: int = Field(default=45, ge=0, le=255)
    lit_v_min: int = Field(default=100, ge=0, le=255)
    lit_sector_pixel_frac: float = Field(default=0.07, ge=0.01, le=1.0)
    min_dial_score: float = Field(default=0.35, ge=0, le=1)
    ready_fill_threshold: float = Field(default=0.88, ge=0, le=1)
    ready_continuity_threshold: float = Field(default=0.80, ge=0, le=1)
    ready_prompt_threshold: float = Field(default=0.50, ge=0, le=1)
    min_usable_confidence: float = Field(default=0.40, ge=0, le=1)

    @field_validator("roi", "prompt_roi")
    @classmethod
    def _check_box(cls, box: NormalizedBox) -> NormalizedBox:
        x1, y1, x2, y2 = box
        if not all(0.0 <= value <= 1.0 for value in box):
            raise ValueError(f"region coordinates must be in [0, 1]: {box}")
        if x2 <= x1 or y2 <= y1:
            raise ValueError(f"region must have positive area: {box}")
        return box


class LifecycleFusionConfig(BaseModel):
    """Player lifecycle + match-phase fusion (authoritative states)."""

    countdown_present_min_observations: int = Field(default=2, ge=1)
    countdown_absent_min_observations: int = Field(default=2, ge=1)
    # Positives needed to exit awaiting_control → alive (ACTIVE_AGAIN).
    active_again_min_observations: int = Field(default=3, ge=1)
    # Allowed consecutive control-absent frames without clearing the present
    # streak (0 = strict consecutive). One gap absorbs HUD flicker.
    active_again_max_gap_observations: int = Field(default=1, ge=0)
    # HUD+timer mid-tier cue is ignored until this many seconds after the
    # latch arms, so spawn-plate HUD chrome cannot ACTIVE_AGAIN at ~1s.
    # Strict weapon+center return_control ignores this delay.
    active_again_mid_tier_delay_seconds: float = Field(default=2.5, ge=0)
    # Water / wipeout deaths skip the Respawn-in-N plate. After this delay,
    # sustained control evidence may leave DEAD without countdown. Must stay
    # longer than a normal death-cam (plate usually appears by ~3s).
    dead_skip_countdown_min_seconds: float = Field(default=6.5, ge=0)
    dead_skip_countdown_min_observations: int = Field(default=3, ge=1)
    # Elapsed analysis time since confirmed DEATH → UNKNOWN only.
    max_respawn_observation_seconds: float = Field(default=30.0, gt=0)
    stale_to_unknown: bool = True
    # Ignore DeathReading unless match_phase is in_match.
    death_requires_match_context: bool = True
    # Hold in_match (and death eligibility) after the last accepted timer.
    match_context_hold_seconds: float = Field(default=20.0, gt=0)
    # Frozen spawn clock before GO (Turf 3:00 / Ranked 5:00).
    opening_clock_seconds: tuple[int, ...] = (180, 300)


class MatchEndConfig(BaseModel):
    """Offline MATCH_END decision from raw timer readings.

    ``clock_zero``: the first usable 0:00 reading, accepted only when the
    previous usable reading was at most ``zero_max_previous_seconds`` and no
    usable timer reading follows more than ``zero_tail_seconds`` later (a
    clock still showing means overtime or a misread). Otherwise, only when
    ``hud_loss_fallback`` is on, ``hud_loss``: the last usable timer reading
    followed by more than ``lifecycle.match_context_hold_seconds`` without one.

    ``hud_loss_fallback`` is off by default: in overtime the OVERTIME banner
    replaces the digits (1 → no reading, never 0:00) while gameplay continues
    for tens of seconds, so timer loss alone would cut real overtime play.
    """

    enabled: bool = True
    zero_max_previous_seconds: float = Field(default=5.0, ge=0)
    zero_tail_seconds: float = Field(default=2.0, ge=0)
    hud_loss_fallback: bool = False


class TimerDetectorConfig(BaseModel):
    """Settings for calibrated timer template matching."""

    roi: NormalizedBox
    template_dir: Path
    match_threshold: float = Field(default=0.55, ge=0, le=1)
    min_usable_confidence: float = Field(default=0.50, ge=0, le=1)


class ScoreDetectorConfig(BaseModel):
    """Fixed left/right Splat Zones remaining counters (observe-only).

    ROIs are full-frame screen geometry. Ally/opponent mapping is fusion-only
    (``left→ally``, ``right→opponent``) in ``vision.state`` — not in detect().
    Penalty ROIs are optional secondary observations.
    """

    left_roi: NormalizedBox = (0.414062, 0.138889, 0.479167, 0.187037)
    right_roi: NormalizedBox = (0.528646, 0.138889, 0.598958, 0.192593)
    left_penalty_roi: NormalizedBox | None = None
    right_penalty_roi: NormalizedBox | None = None
    # Largest ``+N`` accepted; larger reads are treated as not visible.
    penalty_max_value: int = Field(default=99, ge=1)
    template_dir: Path = Path("../calibration/templates")
    match_threshold: float = Field(default=0.55, ge=0, le=1)
    min_usable_confidence: float = Field(default=0.50, ge=0, le=1)
    # Provenance only — detect() does not gate on MatchIntro.
    battle_mode_id: str | None = "splat_zones"
    # Fusion visibility hold (provisional). Not a detector rule.
    # Stage 2 unchanged hold-candidate max was 3.5s; start conservative at 2.0.
    score_max_hold_seconds: float = Field(default=2.0, gt=0)
    # Stage 3.2 fusion plausibility (Splat Zones counters only go down).
    # A reading above the accepted value is rejected; a drop larger than
    # ``score_drop_slack + score_max_drop_per_second * gap`` needs
    # ``score_confirm_readings`` consecutive agreeing readings.
    score_plausibility_enabled: bool = True
    score_max_drop_per_second: float = Field(default=2.0, gt=0)
    score_drop_slack: int = Field(default=2, ge=0)
    score_confirm_readings: int = Field(default=3, ge=1)


class ClamBasketStateDetectorConfig(BaseModel):
    """Experimental central Clam Blitz visual-state observation."""

    roi: NormalizedBox = (0.475, 0.112963, 0.525521, 0.199074)
    sector_count: int = Field(default=36, ge=8, le=360)
    min_colored_sectors: int = Field(default=3, ge=1)
    template_dir: Path = PROJECT_ROOT / "calibration/templates/clam_basket_state"


class ClamBlitzConfig(BaseModel):
    """Experimental Clam Blitz settings; score uses the shared score crops."""

    basket_state: ClamBasketStateDetectorConfig = Field(
        default_factory=ClamBasketStateDetectorConfig
    )


class RainmakerScoreConfig(BaseModel):
    """Development remaining-count band and deterministic digit templates."""

    count_roi: NormalizedBox = (0.25, 0.202778, 0.75, 0.240741)
    template_dir: Path = PROJECT_ROOT / "calibration/templates"
    match_threshold: float = Field(default=0.6, ge=0, le=1)


class RainmakerPossessionConfig(BaseModel):
    """Language-specific direct Rainmaker message templates."""

    template_dir: Path = PROJECT_ROOT / "calibration/rainmaker"
    match_threshold: float = Field(default=0.93, ge=0, le=1)
    match_margin: float = Field(default=0.04, ge=0, le=1)


class RainmakerCheckpointConfig(BaseModel):
    """Direct Rainmaker checkpoint-breakthrough message templates."""

    template_dir: Path = PROJECT_ROOT / "calibration/rainmaker"
    match_threshold: float = Field(default=0.93, ge=0, le=1)
    match_margin: float = Field(default=0.04, ge=0, le=1)


class TowerCheckpointLocation(BaseModel):
    """Operator-calibrated checkpoint on one team's attacking HUD lane."""

    stage_id: str = Field(min_length=1)
    team: Literal["ally", "opponent"]
    checkpoint: int = Field(ge=1, le=3)
    lane_position: float = Field(ge=0, le=1)
    tolerance: float = Field(default=0.02, gt=0, le=0.1)


class TowerControlDetectorConfig(BaseModel):
    """Development geometry for direct Tower Control HUD observations."""

    lane_roi: NormalizedBox = (0.25, 0.101852, 0.75, 0.185185)
    score_search_roi: NormalizedBox = (0.234375, 0.171296, 0.765625, 0.268519)
    template_dir: Path = Path("../calibration/templates")
    checkpoint_cue_template_dir: Path | None = None
    checkpoint_locations: list[TowerCheckpointLocation] = Field(default_factory=list)
    digit_match_threshold: float = Field(default=0.55, ge=0, le=1)
    min_pod_confidence: float = Field(default=0.55, ge=0, le=1)
    marker_saturation_min: int = Field(default=75, ge=0, le=255)
    marker_value_min: int = Field(default=65, ge=0, le=255)
    marker_min_area: int = Field(default=120, ge=1)
    marker_min_fill: float = Field(default=0.22, ge=0, le=1)
    team_hue_tolerance: float = Field(default=18.0, ge=0, le=90)
    team_hue_margin: float = Field(default=8.0, ge=0, le=90)


class ZoneControlDetectorConfig(BaseModel):
    """Observe the highlighted Splat Zones scoreboard pod.

    Pod ROIs cover only the pod interior: they exclude the centre capture
    meter (x 0.477–0.523) and the penalty pills below the pods (y > 0.205).
    A *lit* pod has a solid team-colour background; a *dim* pod has a dark
    background with coloured digits.
    """

    left_pod_roi: NormalizedBox = (0.420, 0.128, 0.466, 0.195)
    right_pod_roi: NormalizedBox = (0.534, 0.128, 0.581, 0.195)
    lit_value_min: int = Field(default=140, ge=0, le=255)
    dark_value_max: int = Field(default=70, ge=0, le=255)
    lit_min_fraction: float = Field(default=0.80, ge=0, le=1)
    lit_max_dark_fraction: float = Field(default=0.10, ge=0, le=1)
    dim_min_dark_fraction: float = Field(default=0.48, ge=0, le=1)
    dim_max_lit_fraction: float = Field(default=0.45, ge=0, le=1)
    dim_min_lit_fraction: float = Field(default=0.12, ge=0, le=1)
    # Canny edge-pixel fraction a pod needs to count as a pod at all; real
    # pods (sharp digits) measured >= 0.059, blurred HUD-less frames ~0.
    min_edge_fraction: float = Field(default=0.03, ge=0, le=1)
    min_usable_confidence: float = Field(default=0.55, ge=0, le=1)
    # Requiring 2+ readings suppresses real one-cadence-frame neutral steps
    # and reports them as direct ally↔opponent flips.
    confirm_readings: int = Field(default=1, ge=1)
    hold_seconds: float = Field(default=2.0, gt=0)


class StateFusionConfig(BaseModel):
    """Settings for temporal state fusion."""

    smoothing_window: int = Field(default=5, ge=1)
    max_hold_duration: float = Field(default=2.0, gt=0)
    dedupe_tolerance_seconds: float = Field(default=0.05, ge=0)


class EventFusionConfig(BaseModel):
    """Settings for state-to-event transitions."""

    debounce_ms: int = Field(default=300, ge=0)
    # Close a splat episode after this many unmatched cadence frames.
    splat_absent_min_observations: int = Field(default=2, ge=1)
    # Hamming distance on the 64-bit banner fingerprint (same banner / animation).
    # Slot continuity still merges larger drift while a stack row stays occupied.
    splat_fingerprint_max_distance: int = Field(default=10, ge=0, le=64)
    # Normalized ROI-y distance treated as the same stack slot.
    splat_slot_nearby: float = Field(default=0.18, ge=0, le=1)


class ReviewTimelineConfig(BaseModel):
    """Configuration for local Review timeline screenshot ingestion."""

    regulation_seconds: int = Field(default=300, ge=0)
    # Largest plausible "+M:SS" overtime and "-M:SS" pre-GO labels; larger
    # magnitudes are reader errors and never become per-second evidence.
    max_overtime_seconds: int = Field(default=300, ge=0)
    max_countdown_seconds: int = Field(default=10, ge=0)
    # Experimental factor: also fit the match-history axis on "+M:SS" overtime
    # labels. Off is the frozen baseline.
    axis_include_overtime: bool = False
    graph_roi: NormalizedBox = (0.07, 0.28, 0.91, 0.62)
    event_lane_roi: NormalizedBox = (0.07, 0.70, 0.91, 0.88)
    scrub_bar_roi: NormalizedBox = (0.07, 0.89, 0.91, 0.93)
    cursor_confidence_floor: float = Field(default=0.55, ge=0, le=1)
    cursor_margin_floor: float = Field(default=0.05, ge=0, le=1)
    static_frame_count: int = Field(default=3, ge=1, le=3)
    template_dir: Path | None = None
    roster_top_band: tuple[float, float] = (0.222, 0.282)
    roster_bottom_band: tuple[float, float] = (0.62, 0.68)
    roster_row_width_fraction: float = Field(default=0.121, gt=0, le=1)
    # roster_refine_*: offset search that only gates roster visibility;
    # slots always stay on the cursor-centered grid.
    roster_refine_slot_radius: float = Field(default=1.0, ge=0, le=1)
    roster_refine_steps: int = Field(default=9, ge=3, le=21)
    roster_refine_min_edge_energy: float = Field(default=0.02, ge=0, le=1)
    roster_refine_min_margin: float = Field(default=0.001, ge=0, le=1)
    axis_min_points: int = Field(default=3, ge=2)
    axis_max_mean_error_seconds: float = Field(default=2.0, ge=0)
    axis_max_error_seconds: float = Field(default=5.0, ge=0)
    # Fraction of clocked samples that must survive misread trimming.
    axis_min_inlier_fraction: float = Field(default=0.6, ge=0, le=1)
    lane_subrow_count: int = Field(default=8, ge=8, le=8)
    special_template_dir: Path | None = Path("../calibration/templates/review/specials")
    # Icon-row centers, normalized within event_lane_roi height, ordered
    # top_1..top_4 then bottom_4..bottom_1.
    event_lane_row_centers: tuple[
        float, float, float, float, float, float, float, float
    ] = (0.144, 0.247, 0.351, 0.454, 0.552, 0.660, 0.758, 0.856)
    # Largest vertical offset of an icon center from its row center,
    # normalized within event_lane_roi height.
    event_lane_row_half_height: float = Field(default=0.025, ge=0, le=0.1)
    event_glyph_representation: Literal["whiteness", "grayscale", "hsv_value"] = (
        "grayscale"
    )
    # Multipliers on the 1080p template size (templates are 1080p captures).
    special_template_scales: tuple[float, ...] = (1.0,)
    special_discovery_floor: float = Field(default=0.45, ge=0, le=1)
    # Grayscale std a candidate window needs; flat lane scores are arbitrary.
    event_glyph_min_std: float = Field(default=0.04, ge=0, le=1)
    special_match_floor: float = Field(default=0.5, ge=0, le=1)
    special_match_margin: float = Field(default=0.15, ge=0, le=1)
    death_match_floor: float = Field(default=0.6, ge=0, le=1)
    death_match_margin: float = Field(default=0.05, ge=0, le=1)
    # Neighbour-row echo suppression never removes a candidate that passes the
    # death acceptance rule on its own (stacked same-x deaths are real glyphs).
    event_echo_keep_accepted_deaths: bool = True
    # Half width of the cursor exclusion band, normalized to frame width.
    cursor_exclusion_half_width: float = Field(default=0.004, ge=0, le=0.05)
    event_timestamp_anchor: Literal["center", "left", "right"] = "center"
    special_deduplication_tolerance: float = Field(default=0.006, ge=0, le=1)
    band_hue_tolerance: float = Field(default=18.0, ge=0, le=90)
    band_color_saturation_min: int = Field(default=70, ge=0, le=255)
    band_color_value_min: int = Field(default=40, ge=0, le=255)
    band_neutral_saturation_max: int = Field(default=45, ge=0, le=255)
    band_neutral_value_min: int = Field(default=20, ge=0, le=255)
    band_neutral_value_max: int = Field(default=125, ge=0, le=255)
    band_score_floor: float = Field(default=0.08, ge=0, le=1)
    band_score_margin: float = Field(default=0.03, ge=0, le=1)
    band_cursor_mask_fraction: float = Field(default=0.012, ge=0, le=0.1)
    band_unknown_bridge_columns: int = Field(default=3, ge=0)
    team_color_min_margin: float = Field(default=12.0, ge=0, le=90)
    video: "ReviewTimelineVideoConfig" = Field(
        default_factory=lambda: ReviewTimelineVideoConfig()
    )


class ReviewTimelineVideoConfig(BaseModel):
    """Settings for adapting a timeline-focused video into screenshots.

    ``sample_interval_seconds`` of 0 processes every decoded frame. Bucketing
    by game-clock second happens after the clock is read.
    """

    sample_interval_seconds: float = Field(default=0, ge=0)
    frames_per_second_bucket: int = Field(default=1, ge=1)
    layout_confidence_floor: float = Field(default=0.55, ge=0, le=1)
    structure_confidence_floor: float = Field(default=0.6, ge=0, le=1)
    clock_confidence_floor: float = Field(default=0.55, ge=0, le=1)
    retain_rejected_diagnostics: bool = True
    clock_roi_width_fraction: float = Field(default=0.10, gt=0, le=1)
    clock_roi_top_fraction: float = Field(default=0.95, ge=0, le=1)
    clock_roi_bottom_fraction: float = Field(default=0.995, gt=0, le=1)


class VisionOcrConfig(BaseModel):
    """OCR engine settings keyed by :class:`VisionLanguage`.

    Primary detection should remain language-neutral. OCR is for optional
    text enrichment (e.g. future splat victim names), not for kill/death gates.
    """

    engine: str = "tesseract"
    # VisionLanguage value → engine language pack (Tesseract codes by default).
    tesseract_languages: dict[str, str] = Field(
        default_factory=lambda: {
            VisionLanguage.EN.value: "eng",
            VisionLanguage.JA.value: "jpn",
            VisionLanguage.FR.value: "fra",
            VisionLanguage.ES.value: "spa",
        }
    )


class VisionConfig(BaseModel):
    """Settings for the semantic vision layer (Phase 3)."""

    # Detected game language only: unset until the pre-scan probe resolves it
    # (``with_detected_language``). Never read from YAML (the loader rejects it).
    language: VisionLanguage | None = None
    ocr: VisionOcrConfig = Field(default_factory=VisionOcrConfig)
    enabled_detectors: list[str] = Field(default_factory=lambda: ["timer"])
    timer: TimerDetectorConfig
    death: DeathDetectorConfig = Field(default_factory=DeathDetectorConfig)
    splat: SplatDetectorConfig = Field(default_factory=SplatDetectorConfig)
    respawn: RespawnDetectorConfig = Field(default_factory=RespawnDetectorConfig)
    active_gameplay: ActiveGameplayDetectorConfig = Field(
        default_factory=ActiveGameplayDetectorConfig
    )
    map_overlay: MapOverlayDetectorConfig = Field(
        default_factory=MapOverlayDetectorConfig
    )
    match_intro: MatchIntroDetectorConfig = Field(
        default_factory=MatchIntroDetectorConfig
    )
    game_language: GameLanguageConfig = Field(default_factory=GameLanguageConfig)
    # ROI/template_dir come from YAML when ``ready`` is enabled; optional otherwise.
    ready: ReadyDetectorConfig | None = None
    # ROI/template_dir required when ``low_ink`` is in enabled_detectors.
    low_ink: LowInkDetectorConfig | None = None
    review_icon: ReviewIconConfig = Field(default_factory=ReviewIconConfig)
    map_ink: MapInkAnalyzerConfig = Field(default_factory=MapInkAnalyzerConfig)
    player_count: PlayerCountDetectorConfig = Field(
        default_factory=PlayerCountDetectorConfig
    )
    special_gauge: SpecialGaugeDetectorConfig = Field(
        default_factory=SpecialGaugeDetectorConfig
    )
    score: ScoreDetectorConfig = Field(default_factory=ScoreDetectorConfig)
    rainmaker_score: RainmakerScoreConfig = Field(default_factory=RainmakerScoreConfig)
    rainmaker_possession: RainmakerPossessionConfig = Field(
        default_factory=RainmakerPossessionConfig
    )
    rainmaker_checkpoint: RainmakerCheckpointConfig = Field(
        default_factory=RainmakerCheckpointConfig
    )
    clam_blitz: ClamBlitzConfig = Field(default_factory=ClamBlitzConfig)
    tower_control: TowerControlDetectorConfig = Field(
        default_factory=TowerControlDetectorConfig
    )
    zone_control: ZoneControlDetectorConfig = Field(
        default_factory=ZoneControlDetectorConfig
    )
    hud_cadence_fps: float = Field(default=2.0, gt=0)
    state_fusion: StateFusionConfig = Field(default_factory=StateFusionConfig)
    lifecycle: LifecycleFusionConfig = Field(default_factory=LifecycleFusionConfig)
    events: EventFusionConfig = Field(default_factory=EventFusionConfig)
    match_end: MatchEndConfig = Field(default_factory=MatchEndConfig)

    def tesseract_lang(self) -> str:
        """Return the OCR language pack for the active vision language."""
        if self.language is None:
            raise ValueError(
                "vision.language is unset: the game language was not detected"
            )
        code = self.ocr.tesseract_languages.get(self.language.value)
        if not code:
            raise ValueError(
                f"vision.ocr.tesseract_languages has no pack for {self.language.value!r}"
            )
        return code


class MapCoverageConfig(BaseModel):
    """When a missing MAP_OVERLAY before a death may be read as a negative.

    Rule ``respawn_map_coverage``: the live respawn screen shows the map, so a
    working detector sees overlays during completed respawns. Match coverage
    plus per-episode observability must both hold.
    """

    min_completed_respawns: int = Field(default=1, ge=1)
    min_respawn_overlay_fraction: float = Field(default=0.5, ge=0, le=1)
    min_pre_death_frame_fraction: float = Field(
        default=0.8,
        ge=0,
        le=1,
        description=(
            "Share of cadence frames between the previous active-again (or the "
            "first frame) and the death carrying a usable map_overlay reading."
        ),
    )
    max_pre_death_gap_seconds: float = Field(
        default=2.0,
        gt=0,
        description="Largest allowed gap between usable pre-death map readings.",
    )
    require_own_respawn_overlay: bool = True


class RosterPlausibilityConfig(BaseModel):
    """Semantic validity of fused roster counts (independent of confidence)."""

    min_respawn_seconds: float = Field(
        default=3.0,
        gt=0,
        description=(
            "Video seconds a roster X must persist before an alive count may "
            "rise again. Conservative so it holds under fast playback."
        ),
    )
    window_seconds: float | None = Field(
        default=None,
        description=(
            "Half-width of the unreliable interval around an implausible rise; "
            "defaults to min_respawn_seconds."
        ),
    )


class ScenarioBuilderConfig(BaseModel):
    """Windows for grouping GameEvents into scenarios. Not detector debounce."""

    map_coverage: MapCoverageConfig = Field(default_factory=MapCoverageConfig)
    roster_plausibility: RosterPlausibilityConfig = Field(
        default_factory=RosterPlausibilityConfig
    )

    post_death_follow_seconds: float = Field(default=8.0, ge=0)
    post_death_max_seconds: float = Field(default=30.0, gt=0)
    engagement_gap_seconds: float = Field(default=3.0, ge=0)
    engagement_include_following_death_seconds: float = Field(default=2.0, ge=0)
    context_lookback_seconds: float = Field(
        default=8.0,
        ge=0,
        description="Seconds before scenario.start_time for sparse secondary evidence.",
    )
    context_lookforward_seconds: float = Field(
        default=2.0,
        ge=0,
        description="Seconds after scenario.end_time for sparse secondary evidence.",
    )
    context_max_gap_seconds: float = Field(
        default=1.0,
        ge=0,
        description=(
            "Max |Δt| for nearest-before-anchor / at_anchor / at_death lookups. "
            "Does not expand the evidence window."
        ),
    )
    score_pre_death_offset_seconds: float = Field(
        default=0.5,
        ge=0,
        description=(
            "ScenarioContext.score.pre_death samples at or before death_time "
            "minus this offset. Same default as "
            "death_factor_thresholds.roster_pre_death_offset_seconds."
        ),
    )
    score_lookback_seconds: float = Field(
        default=5.0,
        ge=0,
        description=(
            "ScenarioContext.score.lookback samples this many seconds before "
            "the pre_death target, so coaching can state which counter changed "
            "shortly before the death (a counter change, not zone control)."
        ),
    )


class DeathFactorThresholds(BaseModel):
    """Thresholds that decide when a death importance factor is active."""

    redeath_max_gap_seconds: float = Field(
        default=20.0,
        ge=0,
        description=(
            "Death-to-death gap for death_quick_redeath. The respawn cycle "
            "takes ~10s, so the ID's 10s could never be met."
        ),
    )
    final_window_seconds: int = Field(default=30, ge=0)
    first_window_seconds: int = Field(default=30, ge=0)
    roster_pre_death_offset_seconds: float = Field(
        default=0.5,
        ge=0,
        description=(
            "Roster factors read the last trajectory point at or before "
            "death_time minus this offset, so the player's own roster X "
            "marker is not counted."
        ),
    )
    roster_min_gap: int = Field(
        default=2,
        ge=1,
        le=4,
        description=(
            "Outnumbered / ahead-in-numbers need at least this many more "
            "players alive on one side than the other in the pre-death sample."
        ),
    )
    count_min_diff: int = Field(
        default=10,
        ge=1,
        le=100,
        description=(
            "Splat Zones behind / ahead in count need at least this many "
            "remaining counts between the teams in the pre-death sample."
        ),
    )
    own_splat_max_gap_seconds: float = Field(
        default=5.0,
        ge=0,
        description=(
            "death_own_splat_before: the player's own splat (local kill banner) "
            "at most this many video seconds before the death. Association only."
        ),
    )
    special_ready_min_readings: int = Field(
        default=2,
        ge=1,
        description=(
            "death_special_ready needs this many consecutive ready gauge "
            "readings ending at or before the death."
        ),
    )


class PlaybackClockConfig(BaseModel):
    """Video-time vs game-clock rate classification (coach layer only)."""

    tolerance: float = Field(
        default=0.10,
        ge=0,
        description="|game_seconds_per_video_second - 1| above this is a mismatch.",
    )
    min_observations: int = Field(default=10, ge=2)
    min_span_video_seconds: float = Field(default=15.0, gt=0)
    min_pair_span_seconds: float = Field(
        default=8.0,
        gt=0,
        description="Observation pairs closer than this are not used for slopes.",
    )
    frozen_run_seconds: float = Field(
        default=2.5,
        gt=0,
        description=(
            "A timer value held longer than this (opening 5:00, overtime 0:00, "
            "pauses) is a frozen run and excluded from rate estimation."
        ),
    )


# Renamed death-importance factor IDs (old -> current). Old configs, persisted
# coaching units and saved model outputs may still carry the old IDs.
LEGACY_DEATH_FACTOR_IDS: dict[str, str] = {
    "death_redeath_le_10s": "death_quick_redeath",
}


def canonical_factor_id(factor_id: str) -> str:
    """Current ID for a possibly renamed death-importance factor."""
    return LEGACY_DEATH_FACTOR_IDS.get(factor_id, factor_id)


class CoachConfig(BaseModel):
    """Settings for the LLM coaching layer (Phase 5).

    ``model`` / ``baseline_model`` are Ollama model names only.
    ``nvidia_model`` is used when ``provider`` is ``nvidia``; ``cursor_model``
    when ``provider`` is ``cursor`` (Cursor SDK, optional ``cursor`` extra).
    ``openai_model`` is used when ``provider`` is ``openai``. The key stays in
    ``S3_COACH_OPENAI_API_KEY``.
    API keys stay in environment variables (never YAML).

    ``max_llm_units`` caps type-agnostic top-N selection across coaching
    candidates. ``death_importance_weights`` are death-domain factor weights
    only (not global coaching concepts). Weights are attention, so they are
    never negative.
    """

    provider: str = "ollama"
    model: str = "gpt-oss:20b"
    baseline_model: str = "llama3.1:8b"
    ollama_base_url: str = "http://127.0.0.1:11434"
    openai_compatible_base_url: str = "https://integrate.api.nvidia.com/v1"
    nvidia_model: str = "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning"
    cursor_model: str = "gpt-5.6-luna"
    openai_model: str = "gpt-5.6-luna"
    openai_base_url: str = "https://api.openai.com/v1"
    openai_max_completion_tokens: int = Field(default=25_000, gt=0)
    # Preferred production user message. ``id_pool_v1`` and ``original_v1``
    # remain valid explicit rollbacks; ``timeline_v1`` is the opt-in
    # Significant Events + Continuity payload format (not the default).
    payload_format: Literal[
        "original_v1", "id_pool_v1", "r1_r5_v1", "timeline_v1"
    ] = "r1_r5_v1"
    max_llm_units: int = Field(default=3, ge=0)
    roster_evidence: bool = Field(
        default=True,
        description="Expose reliable roster observations and factual claims to coaching.",
    )
    roster_scoring: bool = Field(
        default=False,
        description="Allow roster importance factors to contribute to match ranking.",
    )
    # Only candidates scoring above zero may fill the top N; otherwise ties
    # among zero-score deaths are settled by video time alone.
    llm_units_require_positive_score: bool = True
    report_advice_family_cap: bool = Field(
        default=False,
        description=(
            "Experimental, off in production: after ranking, keep at most one "
            "LLM-selected unit per recommendation template and backfill only "
            "with positive-score units offering an unused template."
        ),
    )
    # Factors that add their weight only when another factor is active, so
    # they never make a death eligible on their own.
    death_modifier_factors: list[str] = Field(default_factory=lambda: ["death_first_30s"])
    death_ranking_excluded_factors: list[str] = Field(
        default_factory=lambda: [
            "death_special_ready",
            "death_while_behind_in_count",
            "death_while_ahead_in_count",
            "death_opponent_counter_ticked",
        ],
        description=(
            "Death importance factors that may still be active as facts but "
            "never add to importance_score or qualify clock modifiers."
        ),
    )
    death_importance_weights: dict[str, float] = Field(
        default_factory=lambda: {
            "death_quick_redeath": 3.0,
            "death_while_outnumbered": 2.5,
            "death_own_splat_before": 2.0,
            "death_special_ready": 2.0,
            "death_map_overlay_before_false": 1.5,
            "death_while_ahead_in_numbers": 1.5,
            "death_final_30s": 1.0,
            "death_first_30s": 0.5,
        }
    )
    death_factor_thresholds: DeathFactorThresholds = Field(
        default_factory=DeathFactorThresholds
    )
    game_clock_max_lookup_gap_seconds: float = Field(default=1.0, ge=0)
    death_timestamp_tolerance_seconds: int = Field(
        default=3,
        ge=0,
        description=(
            "Death-event HUD clocks may differ from the claimed clock by at "
            "most this many seconds. Other player-facing times stay exact."
        ),
    )
    playback_clock: PlaybackClockConfig = Field(default_factory=PlaybackClockConfig)
    llm_temperature: float | None = Field(
        default=0.0,
        ge=0,
        description="Requested sampling temperature; recorded with support status.",
    )
    llm_seed: int | None = Field(
        default=0,
        description="Requested seed; only sent to providers that accept one.",
    )
    player_count_max_lookup_gap_seconds: float = Field(default=1.0, ge=0)
    player_count_window_offsets_seconds: list[float] = Field(
        default_factory=lambda: [-5.0, -2.0, 0.0, 3.0, 6.0]
    )
    player_count_context_lookback_seconds: float = Field(
        default=8.0,
        ge=0,
        description=(
            "How far before the anchor to scan fused observations when deriving "
            "present_by / trajectory. Presentation window offsets may be shorter."
        ),
    )

    @field_validator("death_modifier_factors", "death_ranking_excluded_factors")
    @classmethod
    def _canonical_factor_list(cls, value: list[str]) -> list[str]:
        return [canonical_factor_id(item) for item in value]

    @field_validator("death_importance_weights")
    @classmethod
    def _weights_not_negative(cls, value: dict[str, float]) -> dict[str, float]:
        value = {canonical_factor_id(k): weight for k, weight in value.items()}
        negative = sorted(k for k, weight in value.items() if float(weight) < 0)
        if negative:
            raise ValueError(f"death_importance_weights must not be negative: {negative}")
        return value


class AlignmentConfig(BaseModel):
    """Review to gameplay clock alignment (``alignment/ALIGNMENT_CONTRACT.md``).

    Frozen from the tuning pairs; ``delta`` stays 0 unless the contract's
    replication rule is met. ``gate_*`` values apply to the roster-X pass
    reference only.
    """

    delta: float = 0.0
    min_edges: int = Field(default=20, ge=1)
    max_inconsistent_edge_share: float = Field(default=0.1, ge=0, le=1)
    max_edge_gap_seconds: float = Field(default=10.0, gt=0)
    min_coverage_fraction: float = Field(default=0.5, ge=0, le=1)
    clock_domain_tolerance_seconds: float = Field(default=2.0, ge=0)
    association_window_seconds: float = Field(default=5.0, ge=0)
    max_onset_bracket_seconds: float = Field(default=3.0, gt=0)
    nearest_clock_max_gap_seconds: float = Field(default=1.0, ge=0)
    min_usable_per_reference: int = Field(default=3, ge=1)
    gate_min_roster_x_used: int = Field(default=20, ge=1)
    gate_min_contains_zero_share: float = Field(default=0.75, ge=0, le=1)
    gate_max_median_abs_residual_seconds: float = Field(default=1.0, gt=0)


class AppConfig(BaseModel):
    """Top-level application configuration."""

    video: VideoConfig
    paths: PathsConfig
    extraction: ExtractionConfig
    vision: VisionConfig
    review: ReviewTimelineConfig = Field(default_factory=ReviewTimelineConfig)
    scenarios: ScenarioBuilderConfig = Field(default_factory=ScenarioBuilderConfig)
    coach: CoachConfig = Field(default_factory=CoachConfig)
    alignment: AlignmentConfig = Field(default_factory=AlignmentConfig)
