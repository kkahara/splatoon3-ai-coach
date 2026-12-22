"""Japanese localization rules: guide, glossary, and composed translation prompt.

Presentation-only. Versions participate in match translation cache identity so
stale translations are not reused after rule changes.
"""

from __future__ import annotations

from functools import lru_cache
from importlib.resources import files
from typing import Any

import yaml

# Keep in sync with coach_translate_ja.txt header ``prompt_version``.
JA_PROMPT_VERSION = "ja-prompt-4"

_GUIDE_NAME = "COACHING_LANGUAGE_GUIDE_JA.md"
_GLOSSARY_NAME = "glossaries/splatoon3_ja.yaml"
_PROMPT_NAME = "prompts/coach_translate_ja.txt"


def _package() -> Any:
    return files("splatoon3_ai_coach.coach")


def _read_text(relative: str) -> str:
    return _package().joinpath(*relative.split("/")).read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def load_ja_guide() -> str:
    """Return the Japanese coaching language guide markdown."""
    return _read_text(_GUIDE_NAME)


@lru_cache(maxsize=1)
def load_ja_glossary() -> dict[str, Any]:
    """Return the parsed Japanese glossary mapping."""
    payload = yaml.safe_load(_read_text(_GLOSSARY_NAME))
    if not isinstance(payload, dict):
        raise ValueError("Japanese glossary must be a mapping")
    return payload


def ja_guide_version() -> str:
    """Guide version declared in the guide header."""
    for line in load_ja_guide().splitlines():
        stripped = line.strip()
        if stripped.startswith("guide_version:"):
            return stripped.split(":", 1)[1].strip()
    raise ValueError("guide_version missing from COACHING_LANGUAGE_GUIDE_JA.md")


def ja_glossary_version() -> str:
    """Glossary version from YAML."""
    version = load_ja_glossary().get("glossary_version")
    if not isinstance(version, str) or not version.strip():
        raise ValueError("glossary_version missing from splatoon3_ja.yaml")
    return version.strip()


def ja_prompt_version() -> str:
    """Translation prompt version constant (matches coach_translate_ja.txt)."""
    return JA_PROMPT_VERSION


def rules_identity() -> str:
    """Stable fingerprint of JA localization rules for cache keys."""
    return (
        f"guide={ja_guide_version()}|"
        f"glossary={ja_glossary_version()}|"
        f"prompt={ja_prompt_version()}"
    )


def _format_glossary_block(glossary: dict[str, Any]) -> str:
    lines = ["Glossary (stable game terminology):"]
    stable = glossary.get("stable") or {}
    if isinstance(stable, dict):
        for english, japanese in stable.items():
            lines.append(f"- {english} → {japanese}")
    lines.append("")
    lines.append(
        "Contextual player expressions (use only when English meaning supports them; "
        "do not force slang; do not imitate a specific YouTuber):"
    )
    contextual = glossary.get("contextual") or {}
    if isinstance(contextual, dict):
        for key, entry in contextual.items():
            if not isinstance(entry, dict):
                continue
            ja = entry.get("ja", "")
            when = entry.get("when", "")
            lines.append(f"- {key}: {ja} — {when}")
    rules = glossary.get("rules") or []
    if isinstance(rules, list) and rules:
        lines.append("")
        lines.append("Glossary rules:")
        for rule in rules:
            lines.append(f"- {rule}")
    return "\n".join(lines)


def _guide_excerpt(guide: str) -> str:
    """Compact voice excerpt for the system prompt (not the full document)."""
    keep: list[str] = []
    for line in guide.splitlines():
        stripped = line.strip()
        if stripped.startswith("guide_version:"):
            continue
        if stripped.startswith("#"):
            keep.append(stripped)
            continue
        if stripped:
            keep.append(stripped)
        if len(keep) >= 80:
            break
    return "\n".join(keep)


@lru_cache(maxsize=1)
def load_ja_translation_system_prompt() -> str:
    """Compose base JA translate prompt with guide excerpt and glossary."""
    base = _read_text(_PROMPT_NAME).rstrip()
    guide = _guide_excerpt(load_ja_guide())
    glossary = _format_glossary_block(load_ja_glossary())
    return (
        f"{base}\n\n"
        f"--- Japanese language guide (excerpt) ---\n{guide}\n\n"
        f"--- Glossary ---\n{glossary}\n"
    )
