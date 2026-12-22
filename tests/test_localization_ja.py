"""Japanese guide/glossary loader and composed translation prompt."""

from __future__ import annotations

from importlib.resources import files

from splatoon3_ai_coach.coach.localization_ja import (
    JA_PROMPT_VERSION,
    ja_glossary_version,
    ja_guide_version,
    ja_prompt_version,
    load_ja_glossary,
    load_ja_guide,
    load_ja_translation_system_prompt,
    rules_identity,
)
from splatoon3_ai_coach.coach.prompts import load_translation_prompt


def test_versions_are_declared() -> None:
    assert ja_guide_version() == "ja-guide-4"
    assert ja_glossary_version() == "ja-glossary-5"
    assert ja_prompt_version() == JA_PROMPT_VERSION == "ja-prompt-4"
    identity = rules_identity()
    assert "ja-guide-4" in identity
    assert "ja-glossary-5" in identity
    assert "ja-prompt-4" in identity
    header = (
        files("splatoon3_ai_coach.coach.prompts")
        .joinpath("coach_translate_ja.txt")
        .read_text(encoding="utf-8")
        .splitlines()[0]
    )
    assert header == f"prompt_version: {JA_PROMPT_VERSION}"


def test_glossary_distinguishes_stable_and_contextual() -> None:
    glossary = load_ja_glossary()
    stable = glossary["stable"]
    contextual = glossary["contextual"]
    assert stable["death"] == "デス"
    assert stable["splat"] == "キル"
    assert stable["respawn"] == "リスポーン"
    assert stable["aim"] == "エイム"
    assert stable["duel"] == "対面"
    assert stable["numbers_advantage"] == "人数有利"
    assert stable["numbers_disadvantage"] == "人数不利"
    assert stable["rainmaker"] == "ガチホコ"
    assert stable["clam_blitz"] == "ガチアサリ"
    assert stable["tower_control"] == "ガチヤグラ"
    assert stable["special"] == "スペシャル"
    assert stable["opponent_control"] == "相手の確保"
    assert stable["ally_control"] == "味方の確保"
    assert stable["area_control"] == "エリアの確保"
    assert stable["recovery"] == "復帰"
    assert stable["your_player"] == "あなた"
    assert stable["your_team"] == "味方"
    assert stable["roster"] == "人数状況"
    assert stable["objective"] == "ルール"
    assert stable["evidence"] == "記録"
    assert contextual["take_one"]["ja"] == "1枚取る"
    assert contextual["eliminate"]["ja"] == "抜く"
    assert contextual["cover_ally"]["ja"] == "味方のカバー"
    assert contextual["kill_speed"]["ja"] == "キル速"
    assert contextual["two_shot_confirm"]["ja"] == "2確"
    assert contextual["seriously"]["ja"] == "ガチで"
    assert contextual["one_chance"]["ja"] == "ワンチャンある"


def test_composed_prompt_includes_guide_and_glossary() -> None:
    guide = load_ja_guide().lower()
    assert "knowledgeable" in guide or "conversational" in guide
    prompt = load_ja_translation_system_prompt()
    assert "デス" in prompt
    assert "キル" in prompt
    assert "1枚取る" in prompt
    assert "ワンチャンある" in prompt
    assert "YouTuber" in prompt or "youtuber" in prompt.lower()
    assert "evidence" in prompt.lower() or "evidence-conscious" in prompt
    assert "デスし" in prompt
    assert "キルされ" in prompt
    assert "復帰までの時間" in prompt
    assert "復帰までの一連の時間" in prompt
    assert "エリアの確保" in prompt
    assert "味方の確保が確認されています" in prompt
    assert "確認されています" in prompt
    assert "貢献しています" in prompt
    assert "最後の交換" in prompt
    assert "危険" in prompt
    assert "相手にエリアを確保されていました" in prompt
    assert "直接記録されています" in prompt
    assert "不利になる" in prompt
    assert "判断できません" in prompt
    # Public loader wires the composed JA prompt.
    assert load_translation_prompt("ja") == prompt
