"""Bundled coaching prompts."""

from importlib.resources import files


def _read(name: str) -> str:
    package = files("splatoon3_ai_coach.coach.prompts")
    return package.joinpath(name).read_text(encoding="utf-8")


def load_system_prompt(*, roster_evidence: bool = False) -> str:
    """Return the coaching system prompt.

    Roster guidance is appended only when the roster evidence capability
    (``coach.roster_evidence``) is on.
    """
    base = _read("coach_system.txt")
    if not roster_evidence:
        return base
    return f"{base.rstrip()}\n\n{_read('coach_roster.txt')}"


_TRANSLATION_PROMPTS = {
    "ja": "coach_translate_ja.txt",
    "fr": "coach_translate_fr.txt",
    "es": "coach_translate_es.txt",
}


def load_match_system_prompt() -> str:
    """Return the whole-match system prompt named by ``PROMPT_VERSION``."""
    return _read("coach_match_system.txt")


def load_match_timeline_system_prompt() -> str:
    """Return the whole-match system prompt for ``timeline_v1`` payloads."""
    return _read("coach_match_timeline_system.txt")


def load_translation_prompt(locale: str) -> str:
    """Return the localization system prompt for a supported display locale.

    Japanese uses the composed prompt (base + language guide excerpt + glossary).
    """
    if locale == "ja":
        from splatoon3_ai_coach.coach.localization_ja import (
            load_ja_translation_system_prompt,
        )

        return load_ja_translation_system_prompt()
    name = _TRANSLATION_PROMPTS.get(locale)
    if name is None:
        raise ValueError(f"No translation prompt for locale {locale!r}")
    return _read(name)
