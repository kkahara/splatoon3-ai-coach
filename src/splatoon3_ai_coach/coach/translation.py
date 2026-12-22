"""Localize finalized English coaching prose. Not a second coaching analyst.

The translator receives already-finalized English coaching prose as its only
user content. It never sees ``CoachInput``, ScenarioContext, evidence objects,
or scenario data, so it cannot make a new coaching decision. English stays the
canonical coaching; the output is presentation only.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from splatoon3_ai_coach.coach.llm_client import LLMProvider
from splatoon3_ai_coach.coach.prompts import load_translation_prompt

TranslationLocale = Literal["ja", "fr", "es"]

# Separate packaging provenance so batch wrapper changes do not silently rewrite
# or unnecessarily invalidate per-string ``rules_identity()`` cache entries.
BATCH_FORMAT_VERSION = "batch-2"

_DUPLICATE_KEY = object()
_CODE_FENCE_RE = re.compile(
    r"^\s*```(?:[a-zA-Z0-9_-]+)?\s*\n(.*?)\n?\s*```\s*$",
    re.DOTALL,
)

_BATCH_INSTRUCTIONS = (
    "\n\n--- Batch output format ---\n"
    "The user message is a JSON object with an \"items\" list. Each entry has "
    "\"id\", \"text\" (finalized English coaching prose), and an optional "
    "\"role\" (e.g. summary, observation, interpretation, advice).\n"
    "1. Translate every item's \"text\" independently into natural, "
    "conversational target-language coaching prose.\n"
    "2. Keep terminology and writing style consistent across all items in the "
    "report, following the guide and glossary above.\n"
    "3. Use \"role\" only to preserve the distinction between summary, "
    "observation, interpretation, and advice. Do not translate role labels.\n"
    "4. Return a single JSON object of the form "
    "{\"translations\": {\"<id>\": \"<translation>\"}}.\n"
    "5. Include every requested \"id\" exactly once. Never merge separate "
    "items, drop an item, or invent extra IDs.\n"
    "6. Preserve original meaning, certainty, and semantic boundaries. Never "
    "add explanations, commentary, notes, or new recommendations.\n"
    "7. Return valid raw JSON only, with no Markdown code fences or extra text.\n"
    "8. Keep ally-vs-opponent counts (e.g. 0v2, 3v4) in exact left-to-right "
    "order; never reverse them (0v2 must stay 0対2, never 2対0)."
)


@dataclass(frozen=True)
class BatchTranslationItem:
    """One independently identified English coaching field for batch translation."""

    id: str
    text: str
    role: str | None = None


@dataclass(frozen=True)
class BatchTranslationResult:
    """Validated per-ID outcome of one batch translation call."""

    translations: dict[str, str] = field(default_factory=dict)
    missing_ids: list[str] = field(default_factory=list)
    invalid_ids: list[str] = field(default_factory=list)
    unexpected_ids: list[str] = field(default_factory=list)


def translate_coaching(
    text: str, locale: TranslationLocale, provider: LLMProvider
) -> str:
    """Return ``text`` (English coaching prose) translated into ``locale``.

    Raises ``TypeError`` for non-string input, ``ValueError`` for empty input,
    and ``RuntimeError`` when the provider returns no usable text.
    """
    if not isinstance(text, str):
        raise TypeError("translate_coaching accepts only finalized English coaching text")
    english = text.strip()
    if not english:
        raise ValueError("Nothing to translate")
    reply = provider.complete(load_translation_prompt(locale), english)
    translated = _unwrap(reply).strip()
    if not translated:
        raise RuntimeError("Translation returned empty text")
    return translated


def translate_coaching_batch(
    items: Sequence[BatchTranslationItem],
    locale: TranslationLocale,
    provider: LLMProvider,
) -> BatchTranslationResult:
    """Translate multiple identified English coaching fields in one LLM call.

    Raises ``TypeError`` / ``ValueError`` for malformed inputs and
    ``RuntimeError`` when the provider fails or returns unusable top-level JSON.
    Partial item defects (missing, empty, non-string, or duplicate IDs) are
    reported on the returned :class:`BatchTranslationResult` instead of raising.
    """
    normalized = _validate_batch_items(items)
    if not normalized:
        return BatchTranslationResult()
    system_prompt = load_translation_prompt(locale).rstrip() + _BATCH_INSTRUCTIONS
    user_payload = {"items": [_serialize_item(item) for item in normalized]}
    user_prompt = json.dumps(user_payload, ensure_ascii=False)
    reply = provider.complete(system_prompt, user_prompt)
    return _parse_batch_reply(reply, [item.id for item in normalized])


def _validate_batch_items(
    items: Sequence[BatchTranslationItem],
) -> list[BatchTranslationItem]:
    normalized: list[BatchTranslationItem] = []
    seen_ids: set[str] = set()
    for item in items:
        if not isinstance(item, BatchTranslationItem):
            raise TypeError("batch items must be BatchTranslationItem instances")
        if not isinstance(item.id, str) or not item.id.strip():
            raise ValueError("batch item id must be a non-empty string")
        if not isinstance(item.text, str):
            raise TypeError(
                "translate_coaching_batch accepts only finalized English coaching text"
            )
        english = item.text.strip()
        if not english:
            raise ValueError(f"batch item {item.id!r} text must not be empty")
        item_id = item.id.strip()
        if item_id in seen_ids:
            raise ValueError(f"duplicate batch item id {item_id!r}")
        seen_ids.add(item_id)
        role = (
            item.role.strip()
            if isinstance(item.role, str) and item.role.strip()
            else None
        )
        normalized.append(BatchTranslationItem(id=item_id, text=english, role=role))
    return normalized


def _serialize_item(item: BatchTranslationItem) -> dict[str, str]:
    entry: dict[str, str] = {"id": item.id, "text": item.text}
    if item.role is not None:
        entry["role"] = item.role
    return entry


def _strip_code_fences(reply: str) -> str:
    stripped = reply.strip()
    match = _CODE_FENCE_RE.match(stripped)
    return match.group(1).strip() if match else stripped


def _loads_marking_duplicates(raw: str) -> Any:
    def _hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        obj: dict[str, Any] = {}
        for key, value in pairs:
            obj[key] = _DUPLICATE_KEY if key in obj else value
        return obj

    return json.loads(raw, object_pairs_hook=_hook)


def _parse_batch_reply(
    reply: str, requested_ids: Sequence[str]
) -> BatchTranslationResult:
    if not isinstance(reply, str) or not reply.strip():
        raise RuntimeError("Batch translation returned empty text")
    cleaned = _strip_code_fences(reply)
    try:
        payload = _loads_marking_duplicates(cleaned)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Batch translation returned invalid JSON: {exc.msg}") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("Batch translation response must be a JSON object")
    raw_map = payload.get("translations")
    if raw_map is _DUPLICATE_KEY or not isinstance(raw_map, dict):
        raise RuntimeError(
            "Batch translation response must contain a single 'translations' object"
        )
    requested_set = set(requested_ids)
    translations: dict[str, str] = {}
    missing_ids: list[str] = []
    invalid_ids: list[str] = []
    for item_id in requested_ids:
        if item_id not in raw_map:
            missing_ids.append(item_id)
            continue
        value = raw_map[item_id]
        if value is _DUPLICATE_KEY or not isinstance(value, str) or not value.strip():
            invalid_ids.append(item_id)
            continue
        translations[item_id] = value.strip()
    unexpected_ids = [key for key in raw_map if key not in requested_set]
    return BatchTranslationResult(
        translations=translations,
        missing_ids=missing_ids,
        invalid_ids=invalid_ids,
        unexpected_ids=unexpected_ids,
    )


def _unwrap(reply: str) -> str:
    """Accept plain text, or a one-string JSON object from JSON-only providers."""
    stripped = reply.strip()
    if not stripped.startswith("{"):
        return stripped
    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError:
        return stripped
    if isinstance(payload, dict):
        values = [value for value in payload.values() if isinstance(value, str)]
        if len(values) == 1:
            return values[0]
    return stripped
