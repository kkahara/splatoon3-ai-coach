"""Presentation-time localization of a match_v2 player report.

English ``MatchCoachingReport`` / ``PublicMatchReport`` stay canonical. This
module translates player-facing prose only, reuses unit_v1 faithfulness checks,
and falls back to English per statement on failure — with an explicit
``prose_shows_english_original`` flag so the UI never presents English as if it
were Japanese. Limitation templates stay deterministic. Japanese cache keys
include guide/glossary/prompt rule versions.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import unicodedata
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from loguru import logger

from public_site.keyed_locks import KeyedLocks
from public_site.localize import (
    _TRANSLATED_LOCALES,
    _WRITE_LOCK,
    CACHE_DIRNAME,
    CACHE_KIND,
    Translator,
    _faithful,
    _resolve_provider,
    _review_lock,
    template_line,
)
from public_site.models import PublicMatchReport, PublicMatchReportItem
from splatoon3_ai_coach.coach.match_report_hygiene import localize_known_limitation_prose
from splatoon3_ai_coach.coach.translation import (
    BATCH_FORMAT_VERSION,
    BatchTranslationItem,
    BatchTranslationResult,
    translate_coaching_batch,
)

MATCH_CACHE_PREFIX = "match_coaching"

MatchBatchTranslator = Callable[
    [Sequence[BatchTranslationItem], str], BatchTranslationResult
]

_MEMORY_LOCKS = KeyedLocks()
_EN_COUNT_RE = re.compile(r"(?<!\d)(\d+)v(\d+)(?!\d)", re.IGNORECASE)
_JA_COUNT_RE = re.compile(r"(?<!\d)(\d+)\s*(?:対|vs|v)\s*(\d+)(?!\d)", re.IGNORECASE)


def build_match_batch_translator(
    config_path: Path, provider_override: str = ""
) -> MatchBatchTranslator:
    """Lazy batch translator sharing the configured localization provider."""
    state: dict[str, object] = {}
    lock = threading.Lock()

    def translate_batch(
        items: Sequence[BatchTranslationItem], locale: str
    ) -> BatchTranslationResult:
        with lock:
            if "provider" not in state:
                state["provider"] = _resolve_provider(config_path, provider_override)
        return translate_coaching_batch(
            items, locale, state["provider"]  # type: ignore[arg-type]
        )

    return translate_batch


@dataclass
class MatchTranslationDiagnostics:
    """Distinguishes provider failure from faithfulness rejection."""

    provider_failures: list[str] = field(default_factory=list)
    faithfulness_rejections: list[str] = field(default_factory=list)


_last_diagnostics = MatchTranslationDiagnostics()


def last_match_translation_diagnostics() -> MatchTranslationDiagnostics:
    """Diagnostics from the most recent ``localize_public_match_report`` call."""
    return _last_diagnostics


def match_cache_path(analysis_dir: Path, locale: str = "ja") -> Path:
    """Derived translation cache for one match report and locale."""
    return analysis_dir / CACHE_DIRNAME / f"{MATCH_CACHE_PREFIX}.{locale}.json"


def localize_public_match_report(
    report: PublicMatchReport,
    locale: str,
    analysis_dir: Path | None,
    translator: Translator | None,
    *,
    seed_cache: dict[str, dict[str, str]] | None = None,
    batch_translator: MatchBatchTranslator | None = None,
    lock_key: str | None = None,
) -> PublicMatchReport:
    """Return ``report`` for display in ``locale``. English input is never modified.

    ``analysis_dir`` may be None when serving from PostgreSQL after local cleanup;
    translations then use ``seed_cache`` (and optionally the translator) without
    writing a disk cache. When ``batch_translator`` is supplied for Japanese,
    uncached narrative fields are sent in a single ID-keyed request with no
    automatic per-item fallback on whole-request failure.
    """
    global _last_diagnostics
    _last_diagnostics = MatchTranslationDiagnostics()
    if locale == "en" or locale not in _TRANSLATED_LOCALES:
        return report
    translations, diagnostics = _translate_match_prose(
        report,
        analysis_dir,
        translator,
        locale=locale,
        seed_cache=seed_cache,
        batch_translator=batch_translator,
        lock_key=lock_key,
    )
    _last_diagnostics = diagnostics
    localized = _apply_translations(report, translations, locale)
    shows_english = _narrative_shows_english_original(report, localized)
    if shows_english:
        logger.info(
            "match localization left English original visible locale={} "
            "provider_failures={} faithfulness_rejections={}",
            locale,
            len(diagnostics.provider_failures),
            len(diagnostics.faithfulness_rejections),
        )
    return localized.model_copy(
        update={"prose_shows_english_original": shows_english}
    )


def extract_match_localized_cache(
    english: PublicMatchReport,
    localized: PublicMatchReport,
    locale: str = "ja",
) -> dict[str, object]:
    """Build a PostgreSQL ``localized_cache`` fragment from an EN/locale pair."""
    entries: dict[str, dict[str, str]] = {}
    for src, dst in _paired_prose(english, localized):
        if not src or not dst or src == dst:
            continue
        # Deterministic limitation templates are not LLM cache entries.
        if localize_known_limitation_prose(src, locale) == dst:
            continue
        entries[_entry_key(src, locale)] = {"en": src, locale: dst}
    fragment: dict[str, object] = {"entries": entries}
    if locale == "ja":
        fragment["rules"] = _ja_rules_identity()
    return fragment


def apply_match_localized_cache(
    report: PublicMatchReport,
    cache: dict[str, object],
    locale: str = "ja",
) -> PublicMatchReport:
    """Apply a previously stored locale cache without calling the translator."""
    if locale == "en" or locale not in _TRANSLATED_LOCALES:
        return report
    if locale == "ja":
        stored_rules = cache.get("rules")
        if stored_rules != _ja_rules_identity():
            logger.info(
                "ignoring stale match JA cache rules={} current={}",
                stored_rules,
                _ja_rules_identity(),
            )
            return report.model_copy(update={"prose_shows_english_original": True})
    raw_entries = cache.get("entries") if isinstance(cache.get("entries"), dict) else cache
    translations: dict[str, str] = {}
    if isinstance(raw_entries, dict):
        for value in raw_entries.values():
            if (
                isinstance(value, dict)
                and isinstance(value.get("en"), str)
                and isinstance(value.get(locale), str)
            ):
                translations[value["en"]] = value[locale]
    localized = _apply_translations(report, translations, locale)
    shows_english = _narrative_shows_english_original(report, localized)
    return localized.model_copy(
        update={"prose_shows_english_original": shows_english}
    )


def _ja_rules_identity() -> str:
    from splatoon3_ai_coach.coach.localization_ja import rules_identity

    return rules_identity()


def _entry_key(english: str, locale: str) -> str:
    """Cache entry identity; Japanese includes localization rule versions."""
    if locale == "ja":
        material = f"{_ja_rules_identity()}\n{english}"
    else:
        material = english
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _apply_translations(
    report: PublicMatchReport,
    translations: dict[str, str],
    locale: str,
) -> PublicMatchReport:
    return report.model_copy(
        update={
            "match_summary": _prose(report.match_summary, translations, locale),
            "key_moments": [
                _item(item, translations, locale) for item in report.key_moments
            ],
            "strengths": [
                _item(item, translations, locale) for item in report.strengths
            ],
            "improvement_opportunity": (
                None
                if report.improvement_opportunity is None
                else _item(report.improvement_opportunity, translations, locale)
            ),
            "next_match_advice": [
                _prose(line, translations, locale) for line in report.next_match_advice
            ],
            "limitations": _map_limitations(report.limitations, locale),
        }
    )


def _map_limitations(lines: list[str], locale: str) -> list[str]:
    """Deterministic limitation templates only; omit freeform diagnostics."""
    out: list[str] = []
    seen: set[str] = set()
    for raw in lines:
        text = (raw or "").strip()
        if not text:
            continue
        known = localize_known_limitation_prose(text, locale)
        if known is None:
            # Freeform / unrecognized — never LLM-translate diagnostics.
            continue
        if known in seen:
            continue
        seen.add(known)
        out.append(known)
    return out


def _item(
    item: PublicMatchReportItem,
    translations: dict[str, str],
    locale: str,
) -> PublicMatchReportItem:
    return item.model_copy(
        update={"text": _prose(item.text, translations, locale)}
    )


def _prose(english: str, translations: dict[str, str], locale: str) -> str:
    text = (english or "").strip()
    if not text:
        return ""
    fixed = template_line(text, locale)
    if fixed is not None:
        return fixed
    return translations.get(text, text)


def _narrative_shows_english_original(
    english: PublicMatchReport,
    localized: PublicMatchReport,
) -> bool:
    """True when any narrative field still equals the English source."""
    for src, dst in _paired_narrative(english, localized):
        if src and src == dst:
            return True
    return False


def _paired_narrative(
    english: PublicMatchReport,
    localized: PublicMatchReport,
) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = [
        (english.match_summary.strip(), localized.match_summary.strip()),
    ]
    for before, after in zip(english.key_moments, localized.key_moments, strict=False):
        pairs.append((before.text.strip(), after.text.strip()))
    for before, after in zip(english.strengths, localized.strengths, strict=False):
        pairs.append((before.text.strip(), after.text.strip()))
    if (
        english.improvement_opportunity is not None
        and localized.improvement_opportunity is not None
    ):
        pairs.append(
            (
                english.improvement_opportunity.text.strip(),
                localized.improvement_opportunity.text.strip(),
            )
        )
    pairs.extend(
        (
            before.strip(),
            after.strip(),
        )
        for before, after in zip(
            english.next_match_advice, localized.next_match_advice, strict=False
        )
    )
    return pairs


def _translate_match_prose(
    report: PublicMatchReport,
    analysis_dir: Path | None,
    translator: Translator | None,
    *,
    locale: str,
    seed_cache: dict[str, dict[str, str]] | None = None,
    batch_translator: MatchBatchTranslator | None = None,
    lock_key: str | None = None,
) -> tuple[dict[str, str], MatchTranslationDiagnostics]:
    if analysis_dir is None:
        key = lock_key or _report_lock_key(report, locale)
        with _MEMORY_LOCKS.hold(key):
            return _translate_locked(
                report,
                None,
                translator,
                locale=locale,
                seed_cache=seed_cache,
                batch_translator=batch_translator,
            )
    with _review_lock(analysis_dir):
        return _translate_locked(
            report,
            analysis_dir,
            translator,
            locale=locale,
            seed_cache=seed_cache,
            batch_translator=batch_translator,
        )


def _report_lock_key(report: PublicMatchReport, locale: str) -> str:
    digest = hashlib.sha256(
        "\0".join([locale, *(item.text for item in _collect_narrative_items(report))]).encode(
            "utf-8"
        )
    ).hexdigest()
    return f"report:{locale}:{digest}"


def _translate_locked(
    report: PublicMatchReport,
    analysis_dir: Path | None,
    translator: Translator | None,
    *,
    locale: str,
    seed_cache: dict[str, dict[str, str]] | None = None,
    batch_translator: MatchBatchTranslator | None = None,
) -> tuple[dict[str, str], MatchTranslationDiagnostics]:
    diagnostics = MatchTranslationDiagnostics()
    cache = dict(seed_cache or {})
    if analysis_dir is not None:
        cache.update(_read_cache(analysis_dir, locale))
    found, pending = _resolve_cached_and_pending(report, cache, locale, diagnostics)
    batch_format: str | None = None
    if pending and batch_translator is not None and locale == "ja":
        fresh = _run_batch(pending, locale, batch_translator, diagnostics)
        batch_format = BATCH_FORMAT_VERSION
    elif pending and translator is not None:
        fresh = _run_sequential(pending, locale, translator, diagnostics)
    else:
        fresh = {}
        diagnostics.provider_failures.extend(item.text for item in pending)
    found.update(fresh)
    if fresh and analysis_dir is not None:
        _write_cache(analysis_dir, fresh, locale, batch_format=batch_format)
    return found, diagnostics


def _resolve_cached_and_pending(
    report: PublicMatchReport,
    cache: dict[str, dict[str, str]],
    locale: str,
    diagnostics: MatchTranslationDiagnostics,
) -> tuple[dict[str, str], list[BatchTranslationItem]]:
    found: dict[str, str] = {}
    pending: list[BatchTranslationItem] = []
    pending_texts: set[str] = set()
    for item in _collect_narrative_items(report):
        english = item.text
        if english in found or english in pending_texts:
            continue
        fixed = template_line(english, locale)
        cached = cache.get(_entry_key(english, locale), {}).get(locale)
        if cached and not _faithful(english, cached):
            diagnostics.faithfulness_rejections.append(english)
        if fixed is not None:
            found[english] = fixed
        elif cached:
            found[english] = cached
        else:
            pending.append(item)
            pending_texts.add(english)
    return found, pending


def _has_reversed_roster_count(english: str, localized: str) -> bool:
    """True when ``localized`` flips an asymmetric ``XvY`` count (e.g. 0v2 → 2対0)."""
    en_counts = Counter(_EN_COUNT_RE.findall(english))
    if not en_counts:
        return False
    normalized = unicodedata.normalize("NFKC", localized)
    ja_counts = Counter(_JA_COUNT_RE.findall(normalized))
    return any(
        ally != opp and ja_counts[(opp, ally)] > en_counts[(opp, ally)]
        for ally, opp in en_counts
    )


def _record_faithfulness(
    english: str, localized: str, diagnostics: MatchTranslationDiagnostics
) -> None:
    if not _faithful(english, localized):
        logger.warning("match translation failed faithfulness; keeping Japanese")
        diagnostics.faithfulness_rejections.append(english)


def _run_batch(
    pending: Sequence[BatchTranslationItem],
    locale: str,
    batch_translator: MatchBatchTranslator,
    diagnostics: MatchTranslationDiagnostics,
) -> dict[str, str]:
    """Send all pending fields in one batch call. Never falls back to per-item."""
    try:
        result = batch_translator(pending, locale)
    except Exception as exc:  # noqa: BLE001 — whole-batch failure → English
        logger.warning(
            "match batch translation failed; keeping English for {} items: {}",
            len(pending),
            type(exc).__name__,
        )
        diagnostics.provider_failures.extend(item.text for item in pending)
        return {}
    if result.unexpected_ids:
        logger.warning(
            "match batch translation returned unexpected ids: {}",
            result.unexpected_ids,
        )
    fresh: dict[str, str] = {}
    for item in pending:
        localized = result.translations.get(item.id, "").strip()
        if not localized:
            diagnostics.provider_failures.append(item.text)
            continue
        if _has_reversed_roster_count(item.text, localized):
            logger.warning(
                "match batch translation reversed roster count; keeping English"
            )
            diagnostics.provider_failures.append(item.text)
            continue
        _record_faithfulness(item.text, localized, diagnostics)
        fresh[item.text] = localized
    return fresh


def _run_sequential(
    pending: Sequence[BatchTranslationItem],
    locale: str,
    translator: Translator,
    diagnostics: MatchTranslationDiagnostics,
) -> dict[str, str]:
    fresh: dict[str, str] = {}
    for item in pending:
        english = item.text
        try:
            localized = translator(english, locale).strip()
        except Exception as exc:  # noqa: BLE001 — provider failure → English
            logger.warning(
                "match translation provider failed; keeping English: {}",
                exc,
            )
            diagnostics.provider_failures.append(english)
            continue
        if not localized:
            logger.warning("match translation provider returned empty; keeping English")
            diagnostics.provider_failures.append(english)
            continue
        if _has_reversed_roster_count(english, localized):
            logger.warning("match translation reversed roster count; keeping English")
            diagnostics.provider_failures.append(english)
            continue
        _record_faithfulness(english, localized, diagnostics)
        fresh[english] = localized
    return fresh


def _collect_narrative_items(report: PublicMatchReport) -> list[BatchTranslationItem]:
    """Narrative prose only with stable semantic IDs and role metadata."""
    candidates: list[tuple[str, str | None, str | None]] = [
        ("match_summary", report.match_summary, "summary"),
    ]
    for index, item in enumerate(report.key_moments):
        candidates.append((f"key_moment_{index}", item.text, item.role))
    for index, item in enumerate(report.strengths):
        candidates.append((f"strength_{index}", item.text, item.role))
    if report.improvement_opportunity is not None:
        candidates.append(
            (
                "improvement_opportunity",
                report.improvement_opportunity.text,
                report.improvement_opportunity.role,
            )
        )
    for index, line in enumerate(report.next_match_advice):
        candidates.append((f"next_advice_{index}", line, "advice"))
    return [
        BatchTranslationItem(id=item_id, text=raw.strip(), role=role)
        for item_id, raw, role in candidates
        if isinstance(raw, str) and raw.strip()
    ]


def _paired_prose(
    english: PublicMatchReport,
    localized: PublicMatchReport,
) -> list[tuple[str, str]]:
    pairs = list(_paired_narrative(english, localized))
    pairs.extend(
        (src.strip(), dst.strip())
        for src, dst in zip(english.limitations, localized.limitations, strict=False)
        if src and dst
    )
    return pairs


def _read_cache(analysis_dir: Path, locale: str) -> dict[str, dict[str, str]]:
    path = match_cache_path(analysis_dir, locale)
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(payload, dict):
        return {}
    if locale == "ja":
        stored_rules = payload.get("rules")
        if stored_rules != _ja_rules_identity():
            logger.info(
                "discarding stale match JA disk cache rules={} current={}",
                stored_rules,
                _ja_rules_identity(),
            )
            return {}
    entries = payload.get("entries")
    return entries if isinstance(entries, dict) else {}


def _write_cache(
    analysis_dir: Path,
    fresh: dict[str, str],
    locale: str,
    *,
    batch_format: str | None = None,
) -> None:
    path = match_cache_path(analysis_dir, locale)
    with _WRITE_LOCK:
        entries = _read_cache(analysis_dir, locale)
        for english, localized in fresh.items():
            entries[_entry_key(english, locale)] = {"en": english, locale: localized}
        payload: dict[str, object] = {
            "kind": CACHE_KIND,
            "source": "canonical English match report",
            "locale": locale,
            "entries": entries,
        }
        if locale == "ja":
            payload["rules"] = _ja_rules_identity()
        if batch_format is not None:
            payload["batch_format"] = batch_format
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(tmp, path)
        logger.debug("wrote match translation cache {}", path)
