"""Presentation-time localization of a finished review. English stays canonical.

Two paths, kept separate on purpose:

* Evidence lines (statements, context, recovery) render from their structured
  key and values (``public_site.evidence_text``). A Japanese view omits a line
  with no Japanese rendering and logs its key; it never shows English evidence.
  French and Spanish use locale evidence strings; unknown keys fall back to
  English. Headings and mark labels use deterministic templates and stay
  English when unknown.
* The coaching paragraph (``assessment``) and its recommendations are prose.
  They are translated by the localization LLM (``coach.translation``), which
  sees only that English text. A blocked assessment has no prose to translate.

``localized/coaching.<locale>.json`` is a **derived translation cache**, never an
analytical source of truth. Nothing in the analysis or coaching pipeline reads
it; deleting it only costs a re-translation. It never replaces English output.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from loguru import logger

from public_site.evidence_text import infer_moment_evidence, render_evidence
from public_site.models import CoachingMoment, EvidenceLine, PublicSubmissionResult
from splatoon3_ai_coach.coach.claim_catalog import NO_RECOMMENDATION_MESSAGE
from splatoon3_ai_coach.coach.claim_rules import translation_introduced_hits

Translator = Callable[[str, str], str]  # (english_text, locale)

CACHE_DIRNAME = "localized"
CACHE_KIND = "derived_translation_cache"
_TRANSLATED_LOCALES = frozenset({"ja", "fr", "es"})
_MAX_PARALLEL_TRANSLATIONS = 3
_WRITE_LOCK = threading.Lock()
_REVIEW_LOCKS: dict[str, threading.Lock] = {}

# Exact English → locale maps for mark titles, factor statements and recovery.
_EXACT: dict[str, dict[str, str]] = {
    "Death": {"ja": "デス", "fr": "Mort", "es": "Muerte"},
    "Splat": {"ja": "キル", "fr": "Élimination", "es": "Baja"},
    "Map check": {
        "ja": "マップ確認",
        "fr": "Consultation de la carte",
        "es": "Revisión del mapa",
    },
    "The player checked the map during recovery.": {
        "ja": "復帰待ちの間にマップを確認しています。",
        "fr": "Le joueur a consulté la carte pendant la récupération.",
        "es": "El jugador revisó el mapa durante la recuperación.",
    },
    "Special was ready.": {
        "ja": "スペシャルが溜まっていました。",
        "fr": "La spéciale était prête.",
        "es": "La especial estaba lista.",
    },
    "Special was not ready just before the death.": {
        "ja": "デスの直前、スペシャルは溜まっていませんでした。",
        "fr": "La spéciale n'était pas prête juste avant la mort.",
        "es": "La especial no estaba lista justo antes de la muerte.",
    },
    "Special readiness just before the death was not confirmed.": {
        "ja": "デスの直前にスペシャルが溜まっていたかは確認できませんでした。",
        "fr": "Impossible de confirmer si la spéciale était prête juste avant la mort.",
        "es": "No se pudo confirmar si la especial estaba lista justo antes de la muerte.",
    },
    "You got a splat shortly before you were splatted.": {
        "ja": "デスの少し前にキルを取っていました。",
        "fr": "Vous avez obtenu une élimination peu avant d'être liquidé.",
        "es": "Conseguiste una baja poco antes de que te liquidaran.",
    },
    "The special gauge was not visible just before the death.": {
        "ja": "デスの直前はスペシャルゲージが見えていませんでした。",
        "fr": "La jauge spéciale n'était pas visible juste avant la mort.",
        "es": "El medidor de especial no era visible justo antes de la muerte.",
    },
    "No map check observed before death": {
        "ja": "デス前のマップ確認は見られませんでした。",
        "fr": "Aucune consultation de la carte observée avant la mort",
        "es": "No se observó ninguna revisión del mapa antes de la muerte",
    },
    "Map-check evidence was unavailable around this death.": {
        "ja": "このデス前後のマップ確認は判定できませんでした。",
        "fr": "Les preuves de consultation de la carte n'étaient pas disponibles autour de cette mort.",
        "es": "La evidencia de revisión del mapa no estaba disponible en torno a esta muerte.",
    },
    "A map check was observed before this death.": {
        "ja": "このデスの前にマップ確認が見られました。",
        "fr": "Une consultation de la carte a été observée avant cette mort.",
        "es": "Se observó una revisión del mapa antes de esta muerte.",
    },
    "Map-check evidence was unavailable for this video.": {
        "ja": "この動画ではマップ確認の有無を判定できませんでした。",
        "fr": "Les preuves de consultation de la carte n'étaient pas disponibles pour cette vidéo.",
        "es": "La evidencia de revisión del mapa no estaba disponible para este vídeo.",
    },
    "No roster information was available.": {
        "ja": "人数の情報はありませんでした。",
        "fr": "Aucune information d'effectif n'était disponible.",
        "es": "No había información de plantilla disponible.",
    },
    "Roster information around this death was unreliable.": {
        "ja": "このデス前後の人数情報は信頼できませんでした。",
        "fr": "Les informations d'effectif autour de cette mort n'étaient pas fiables.",
        "es": "La información de plantilla en torno a esta muerte no era fiable.",
    },
    NO_RECOMMENDATION_MESSAGE: {
        "ja": "今回の情報から言えるアドバイスはありません。",
        "fr": "Aucune recommandation ne peut être faite à partir de ces informations.",
        "es": "No se puede dar ninguna recomendación a partir de esta información.",
    },
    "Your team had fewer players alive than the opponents just before you were splatted.": {
        "ja": "デスの直前、味方の生存人数が相手より少ない状態でした。",
        "fr": "Juste avant d'être liquidé, votre équipe avait moins de joueurs en vie que les adversaires.",
        "es": "Justo antes de que te liquidaran, tu equipo tenía menos jugadores vivos que los rivales.",
    },
    "Your team had more players alive than the opponents just before you were splatted.": {
        "ja": "デスの直前、味方の生存人数が相手より多い状態でした。",
        "fr": "Juste avant d'être liquidé, votre équipe avait plus de joueurs en vie que les adversaires.",
        "es": "Justo antes de que te liquidaran, tu equipo tenía más jugadores vivos que los rivales.",
    },
    "Your special gauge was ready immediately before death.": {
        "ja": "デスの直前、スペシャルゲージが溜まっていました。",
        "fr": "Votre jauge spéciale était prête juste avant la mort.",
        "es": "Tu medidor de especial estaba listo justo antes de la muerte.",
    },
    "No map overlay was observed before death.": {
        "ja": "デス前にマップを開いた様子は見られませんでした。",
        "fr": "Aucune ouverture de la carte n'a été observée avant la mort.",
        "es": "No se observó ninguna apertura del mapa antes de la muerte.",
    },
    "Just before you were splatted, your team needed more counts than the opponents.": {
        "ja": "デスの直前、味方の残りカウントは相手より多い状態でした。",
        "fr": "Juste avant d'être liquidé, votre équipe avait besoin de plus de comptes que les adversaires.",
        "es": "Justo antes de que te liquidaran, tu equipo necesitaba más conteos que los rivales.",
    },
    "Just before you were splatted, your team needed fewer counts than the opponents.": {
        "ja": "デスの直前、味方の残りカウントは相手より少ない状態でした。",
        "fr": "Juste avant d'être liquidé, votre équipe avait besoin de moins de comptes que les adversaires.",
        "es": "Justo antes de que te liquidaran, tu equipo necesitaba menos conteos que los rivales.",
    },
    "The opponent counter went down in the few seconds before you were splatted.": {
        "ja": "デスの直前の数秒間に、相手のカウントが減っていました。",
        "fr": "Le compteur adverse a baissé dans les quelques secondes avant que vous soyez liquidé.",
        "es": "El contador rival bajó en los pocos segundos antes de que te liquidaran.",
    },
}

# Shared regex → per-locale format string. Group order matches ``.format(*groups)``.
_PATTERNS: list[tuple[re.Pattern[str], dict[str, str]]] = [
    (
        re.compile(r"You got a splat (\d+)s \(game clock\) before you were splatted\."),
        {
            "ja": "デスの{0}秒前（試合時間）にキルを取っていました。",
            "fr": "Vous avez obtenu une élimination {0}s (temps de match) avant d'être liquidé.",
            "es": "Conseguiste una baja {0}s (reloj de partida) antes de que te liquidaran.",
        },
    ),
    (
        re.compile(
            r"You got a splat (\d+(?:\.\d+)?)s of video \(playback speed unverified\) "
            r"before you were splatted\."
        ),
        {
            "ja": "動画上でデスの{0}秒前にキルを取っていました（再生速度は未確認）。",
            "fr": "Sur la vidéo, vous avez obtenu une élimination {0}s avant d'être liquidé (vitesse de lecture non vérifiée).",
            "es": "En el vídeo, conseguiste una baja {0}s antes de que te liquidaran (velocidad de reproducción no verificada).",
        },
    ),
    (
        re.compile(r"You got a splat (\d+(?:\.\d+)?)s before you were splatted\."),
        {
            "ja": "デスの{0}秒前にキルを取っていました。",
            "fr": "Vous avez obtenu une élimination {0}s avant d'être liquidé.",
            "es": "Conseguiste una baja {0}s antes de que te liquidaran.",
        },
    ),
    (
        re.compile(r"Death — (\d+:\d{2}) remaining"),
        {
            "ja": "デス — 残り {0}",
            "fr": "Mort — {0} restantes",
            "es": "Muerte — {0} restantes",
        },
    ),
    (
        re.compile(r"(\d+(?:\.\d+)?)s out of play \(game clock\)"),
        {
            "ja": "{0}秒間 戦線離脱（試合時間）",
            "fr": "{0}s hors jeu (temps de match)",
            "es": "{0}s fuera de juego (reloj de partida)",
        },
    ),
    (
        re.compile(r"(\d+(?:\.\d+)?)s until respawn \(game clock\)"),
        {
            "ja": "復帰まで{0}秒（試合時間）",
            "fr": "{0}s jusqu'au retour (temps de match)",
            "es": "{0}s hasta el reaparecer (reloj de partida)",
        },
    ),
    (
        re.compile(r"(\d+(?:\.\d+)?)s out of play"),
        {
            "ja": "{0}秒間 戦線離脱",
            "fr": "{0}s hors jeu",
            "es": "{0}s fuera de juego",
        },
    ),
    (
        re.compile(r"(\d+(?:\.\d+)?)s until respawn"),
        {
            "ja": "復帰まで{0}秒",
            "fr": "{0}s jusqu'au retour",
            "es": "{0}s hasta el reaparecer",
        },
    ),
    (
        re.compile(r"Special was ready (\d+(?:\.\d+)?)s before the death\."),
        {
            "ja": "デスの{0}秒前にはスペシャルが溜まっていました。",
            "fr": "La spéciale était prête {0}s avant la mort.",
            "es": "La especial estaba lista {0}s antes de la muerte.",
        },
    ),
    (
        re.compile(r"(\d+(?:\.\d+)?)s before \(game clock\)"),
        {
            "ja": "{0}秒前（試合時間）",
            "fr": "{0}s avant (temps de match)",
            "es": "{0}s antes (reloj de partida)",
        },
    ),
    (
        re.compile(r"(\d+(?:\.\d+)?)s after \(game clock\)"),
        {
            "ja": "{0}秒後（試合時間）",
            "fr": "{0}s après (temps de match)",
            "es": "{0}s después (reloj de partida)",
        },
    ),
    (
        re.compile(r"(\d+(?:\.\d+)?)s of video before"),
        {
            "ja": "動画上{0}秒前",
            "fr": "{0}s de vidéo avant",
            "es": "{0}s de vídeo antes",
        },
    ),
    (
        re.compile(r"(\d+(?:\.\d+)?)s of video after"),
        {
            "ja": "動画上{0}秒後",
            "fr": "{0}s de vidéo après",
            "es": "{0}s de vídeo después",
        },
    ),
    (
        re.compile(r"(\d+(?:\.\d+)?)s before"),
        {"ja": "{0}秒前", "fr": "{0}s avant", "es": "{0}s antes"},
    ),
    (
        re.compile(r"(\d+(?:\.\d+)?)s after"),
        {"ja": "{0}秒後", "fr": "{0}s après", "es": "{0}s después"},
    ),
    (
        re.compile(r"Last observed map check: (\d+(?:\.\d+)?)s before death"),
        {
            "ja": "最後のマップ確認: デスの{0}秒前",
            "fr": "Dernière consultation de la carte observée : {0}s avant la mort",
            "es": "Última revisión del mapa observada: {0}s antes de la muerte",
        },
    ),
    (
        re.compile(r"Roster at death: (\d+)v(\d+)\."),
        {
            "ja": "デス時の人数: 味方{0} 対 相手{1}。",
            "fr": "Effectif à la mort : {0}v{1}.",
            "es": "Plantilla en la muerte: {0}v{1}.",
        },
    ),
    (
        re.compile(r"Death occurred during the final (\d+) seconds of the match\."),
        {
            "ja": "試合の残り{0}秒以内でのデスでした。",
            "fr": "La mort s'est produite pendant les {0} dernières secondes du match.",
            "es": "La muerte ocurrió durante los últimos {0} segundos del partido.",
        },
    ),
    (
        re.compile(r"Death occurred during the first (\d+) seconds of the match\."),
        {
            "ja": "試合開始から{0}秒以内のデスでした。",
            "fr": "La mort s'est produite pendant les {0} premières secondes du match.",
            "es": "La muerte ocurrió durante los primeros {0} segundos del partido.",
        },
    ),
    (
        re.compile(
            r"Just before you were splatted, your team needed (\d+) more counts "
            r"and the opponents needed (\d+)\."
        ),
        {
            "ja": "デスの直前の残りカウントは、味方{0}、相手{1}でした。",
            "fr": "Juste avant d'être liquidé, votre équipe avait besoin de {0} comptes de plus et les adversaires de {1}.",
            "es": "Justo antes de que te liquidaran, tu equipo necesitaba {0} conteos más y los rivales {1}.",
        },
    ),
    (
        re.compile(
            r"Just before you were splatted, your team had (\d+) players? alive "
            r"and the opponents had (\d+)\."
        ),
        {
            "ja": "デスの直前の生存人数は、味方{0}人、相手{1}人でした。",
            "fr": "Juste avant d'être liquidé, votre équipe avait {0} joueur(s) en vie et les adversaires en avaient {1}.",
            "es": "Justo antes de que te liquidaran, tu equipo tenía {0} jugador(es) vivo(s) y los rivales {1}.",
        },
    ),
    (
        re.compile(r"Two consecutive deaths occurred within (\d+(?:\.\d+)?) seconds\."),
        {
            "ja": "{0}秒以内に連続でデスしています。",
            "fr": "Deux morts consécutives se sont produites en l'espace de {0} secondes.",
            "es": "Dos muertes consecutivas ocurrieron en un lapso de {0} segundos.",
        },
    ),
    (
        re.compile(r"Two consecutive deaths occurred (\d+(?:\.\d+)?) seconds apart\."),
        {
            "ja": "{0}秒の間隔で連続デスしています。",
            "fr": "Deux morts consécutives se sont produites à {0} secondes d'intervalle.",
            "es": "Dos muertes consecutivas ocurrieron con {0} segundos de diferencia.",
        },
    ),
    (
        re.compile(
            r"Two consecutive deaths occurred (\d+(?:\.\d+)?) game-clock seconds apart\."
        ),
        {
            "ja": "{0}秒（試合時間）の間隔で連続デスしています。",
            "fr": "Deux morts consécutives se sont produites à {0} secondes (temps de match) d'intervalle.",
            "es": "Dos muertes consecutivas ocurrieron con {0} segundos (reloj de partida) de diferencia.",
        },
    ),
    (
        re.compile(
            r"(\d+(?:\.\d+)?) seconds? before the death, "
            r"(\d+) teammates? and (\d+) opponents? were alive\."
        ),
        {
            "ja": "デスの{0}秒前、味方{1}人、相手{2}人が生存していました。",
            "fr": "{0} secondes avant la mort, {1} coéquipiers et {2} adversaires étaient en vie.",
            "es": "{0} segundos antes de la muerte, {1} compañeros y {2} rivales estaban vivos.",
        },
    ),
    (
        re.compile(
            r"Just before the death, (\d+) teammates? and (\d+) opponents? were alive\."
        ),
        {
            "ja": "デス直前の生存人数は、味方{0}人、相手{1}人でした。",
            "fr": "Juste avant la mort, {0} coéquipiers et {1} adversaires étaient en vie.",
            "es": "Justo antes de la muerte, {0} compañeros y {1} rivales estaban vivos.",
        },
    ),
    (
        re.compile(r"At the death, (\d+) teammates? and (\d+) opponents? were alive\."),
        {
            "ja": "デス時の生存人数は、味方{0}人、相手{1}人でした。",
            "fr": "Au moment de la mort, {0} coéquipiers et {1} adversaires étaient en vie.",
            "es": "En el momento de la muerte, {0} compañeros y {1} rivales estaban vivos.",
        },
    ),
    (
        re.compile(
            r"Shortly after the death, (\d+) teammates? and (\d+) opponents? were alive\."
        ),
        {
            "ja": "デス直後の生存人数は、味方{0}人、相手{1}人でした。",
            "fr": "Peu après la mort, {0} coéquipiers et {1} adversaires étaient en vie.",
            "es": "Poco después de la muerte, {0} compañeros y {1} rivales estaban vivos.",
        },
    ),
]

# Back-compat aliases for tests that import the Japanese-only names.
_EXACT_JA: dict[str, str] = {text: locales["ja"] for text, locales in _EXACT.items()}
_PATTERNS_JA: list[tuple[re.Pattern[str], str]] = [
    (pattern, locales["ja"]) for pattern, locales in _PATTERNS
]


def build_translator(config_path: Path, provider_override: str = "") -> Translator:
    """Display-locale translator on the same provider coach-prototype resolves.

    The provider is built on first use, so a missing API key only affects
    localized coaching paragraphs (they fall back to English), not startup.
    """
    state: dict[str, object] = {}
    lock = threading.Lock()

    def translate(text: str, locale: str) -> str:
        from splatoon3_ai_coach.coach.translation import translate_coaching

        with lock:
            if "provider" not in state:
                state["provider"] = _resolve_provider(config_path, provider_override)
        return translate_coaching(text, locale, state["provider"])  # type: ignore[arg-type]

    return translate


def _resolve_provider(config_path: Path, provider_override: str):
    from splatoon3_ai_coach.coach.llm_client import normalize_coach_provider
    from splatoon3_ai_coach.coach.llm_runs import build_llm_runs
    from splatoon3_ai_coach.config import load_config
    from splatoon3_ai_coach.config.settings import CoachSettings

    app_config = load_config(config_path)
    coach_settings = CoachSettings()
    name = normalize_coach_provider(
        provider_override or coach_settings.llm_provider or app_config.coach.provider
    )
    runs = build_llm_runs(
        provider_name=name,
        coach_cfg=app_config.coach,
        settings=coach_settings,
        ollama_model=None,
        nvidia_model_override=None,
        also_baseline=False,
        baseline_model_override=None,
    )
    return runs[0].provider


def template_line(text: str, locale: str) -> str | None:
    """Deterministic locale text for a known evidence line, or ``None`` when unknown."""
    if locale not in _TRANSLATED_LOCALES:
        return None
    exact = _EXACT.get(text, {}).get(locale)
    if exact is not None:
        return exact
    for pattern, locales in _PATTERNS:
        template = locales.get(locale)
        if template is None:
            continue
        match = pattern.fullmatch(text)
        if match:
            return template.format(*match.groups())
    return None


def localize_line(text: str, locale: str) -> str:
    """Template translation with a deterministic English fallback."""
    return template_line(text, locale) or text


def localize_result(
    result: PublicSubmissionResult,
    locale: str,
    analysis_dir: Path | None,
    translator: Translator | None,
    *,
    seed_cache: dict[str, dict[str, str]] | None = None,
) -> PublicSubmissionResult:
    """Return ``result`` for display in ``locale``. English input is never modified.

    ``analysis_dir`` may be None when serving from PostgreSQL after local cleanup;
    translations then use ``seed_cache`` (and optionally the translator) without
    writing a disk cache.
    """
    if locale == "en" or locale not in _TRANSLATED_LOCALES:
        return result
    translations = _translate_assessments(
        result.moments,
        analysis_dir,
        translator,
        locale=locale,
        seed_cache=seed_cache,
    )
    moments = [
        _localize_moment(moment, translations, locale) for moment in result.moments
    ]
    return result.model_copy(update={"moments": moments})


def extract_localized_cache(
    english: PublicSubmissionResult,
    localized: PublicSubmissionResult,
    locale: str = "ja",
) -> dict[str, dict[str, str]]:
    """Build a PostgreSQL ``localized_cache`` fragment from an EN/locale pair."""
    entries: dict[str, dict[str, str]] = {}
    for before, after in zip(english.moments, localized.moments, strict=False):
        if (
            before.assessment
            and after.assessment
            and after.assessment_locale == locale
        ):
            entries[_key(before.assessment)] = {
                "en": before.assessment,
                locale: after.assessment,
            }
        for src, dst in zip(
            before.recommendations, after.recommendations, strict=False
        ):
            if src and dst and after.recommendations_locale == locale:
                entries[_key(src)] = {"en": src, locale: dst}
    return entries


def apply_localized_cache(
    result: PublicSubmissionResult,
    cache: dict[str, object],
    locale: str = "ja",
) -> PublicSubmissionResult:
    """Apply a previously stored locale cache without calling the translator."""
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
    moments = [
        _localize_moment(moment, translations, locale) for moment in result.moments
    ]
    return result.model_copy(update={"moments": moments})


def _localize_moment(
    moment: CoachingMoment, translations: dict[str, str], locale: str
) -> CoachingMoment:
    if moment.evidence is None:
        inferred = infer_moment_evidence(moment)
        if inferred is not None:
            moment = moment.model_copy(update={"evidence": inferred})
    marks = [
        mark.model_copy(
            update={
                "title": localize_line(mark.title, locale),
                "offset_label": _maybe(mark.offset_label, locale),
            }
        )
        for mark in moment.marks
    ]
    assessment_loc = translations.get(moment.assessment or "")
    translated = assessment_loc is not None
    recs_loc = [translations.get(item) for item in moment.recommendations]
    recs_translated = bool(recs_loc) and all(item is not None for item in recs_loc)
    return moment.model_copy(
        update={
            **_evidence_for_locale(moment, locale),
            "heading": _maybe(moment.heading, locale),
            "marks": marks,
            "gaps": [_maybe(gap, locale) for gap in moment.gaps],
            "assessment": assessment_loc if translated else moment.assessment,
            "assessment_locale": (
                locale if translated or not moment.assessment else "en"
            ),
            "recommendations": (
                [str(item) for item in recs_loc]
                if recs_translated
                else moment.recommendations
            ),
            "recommendations_locale": (
                locale if recs_translated or not moment.recommendations else "en"
            ),
        }
    )


def _maybe(text: str | None, locale: str) -> str | None:
    return None if text is None else localize_line(text, locale)


def _evidence_for_locale(moment: CoachingMoment, locale: str) -> dict[str, object]:
    """Locale evidence lines; Japanese omits unknowns, fr/es use locale templates."""
    evidence = moment.evidence
    if evidence is None:
        return {
            "statements": _legacy_lines(moment.statements, locale),
            "context": _legacy_lines(moment.context, locale),
            "until_active_again": _legacy_line(moment.until_active_again, locale),
            "recovery_context": _legacy_line(moment.recovery_context, locale),
        }
    return {
        "statements": _keyed_lines(evidence.statements, locale),
        "context": _keyed_lines(evidence.context, locale),
        "until_active_again": _keyed_line(evidence.until_active_again, locale),
        "recovery_context": _keyed_line(evidence.recovery_context, locale),
    }


def _keyed_lines(lines: list[EvidenceLine], locale: str) -> list[str]:
    rendered = (_keyed_line(line, locale) for line in lines)
    return [text for text in rendered if text is not None]


def _keyed_line(line: EvidenceLine | None, locale: str) -> str | None:
    if line is None:
        return None
    text = render_evidence(line, locale)  # type: ignore[arg-type]
    if text is None and locale == "ja":
        logger.warning("no Japanese rendering for evidence key {}; line omitted", line.key)
    return text


def _legacy_lines(lines: list[str], locale: str) -> list[str]:
    rendered = (_legacy_line(line, locale) for line in lines)
    return [text for text in rendered if text is not None]


def _legacy_line(text: str | None, locale: str) -> str | None:
    """Unkeyed English evidence (a moment built without structure)."""
    if text is None:
        return None
    localized = template_line(text, locale)
    if localized is not None:
        return localized
    if locale in {"fr", "es"}:
        return text
    if locale == "ja":
        logger.warning("no Japanese rendering for evidence key unkeyed; line omitted")
    return None


def _translate_assessments(
    moments: list[CoachingMoment],
    analysis_dir: Path | None,
    translator: Translator | None,
    *,
    locale: str,
    seed_cache: dict[str, dict[str, str]] | None = None,
) -> dict[str, str]:
    """English paragraph -> locale. Failed paragraphs are simply absent.

    Serialized per review so overlapping requests reuse one translation when a
    local analysis directory still exists.
    """
    if analysis_dir is None:
        return _translate_locked(
            moments, None, translator, locale=locale, seed_cache=seed_cache
        )
    with _review_lock(analysis_dir):
        return _translate_locked(
            moments, analysis_dir, translator, locale=locale, seed_cache=seed_cache
        )


def _review_lock(analysis_dir: Path) -> threading.Lock:
    key = str(analysis_dir.resolve())
    with _WRITE_LOCK:
        return _REVIEW_LOCKS.setdefault(key, threading.Lock())


def _translate_locked(
    moments: list[CoachingMoment],
    analysis_dir: Path | None,
    translator: Translator | None,
    *,
    locale: str,
    seed_cache: dict[str, dict[str, str]] | None = None,
) -> dict[str, str]:
    found: dict[str, str] = {}
    pending: list[str] = []
    cache = dict(seed_cache or {})
    if analysis_dir is not None:
        cache.update(_read_cache(analysis_dir, locale))
    texts = [
        text
        for moment in moments
        for text in [moment.assessment, *moment.recommendations]
    ]
    for english in texts:
        if not english or english in found or english in pending:
            continue
        fixed = template_line(english, locale)
        cached = cache.get(_key(english), {}).get(locale)
        if cached and not _faithful(english, cached):
            cached = None
        if fixed is not None or cached:
            found[english] = fixed or cached
        else:
            pending.append(english)
    if pending and translator is not None:
        bound = (lambda text, loc=locale: translator(text, loc)) if translator else None
        fresh = {
            english: localized
            for english, localized in _run_translations(pending, bound).items()
            if _faithful(english, localized)
        }
        found.update(fresh)
        if fresh and analysis_dir is not None:
            _write_cache(analysis_dir, fresh, locale)
    return found


def _faithful(english: str, japanese: str) -> bool:
    """False when the translation adds a claim family the English never made."""
    introduced = translation_introduced_hits(english, japanese)
    if introduced:
        logger.warning(
            "translation adds unsupported claims {}; showing English",
            [hit["match"] for hit in introduced],
        )
    return not introduced


def _run_translations(
    texts: list[str], translator: Callable[[str], str]
) -> dict[str, str]:
    workers = min(_MAX_PARALLEL_TRANSLATIONS, len(texts))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda text: _safe_translate(translator, text), texts))
    return {text: ja for text, ja in zip(texts, results, strict=True) if ja}


def _safe_translate(translator: Callable[[str], str], text: str) -> str | None:
    try:
        translated = translator(text).strip()
    except Exception as exc:  # noqa: BLE001 — any provider failure falls back to English
        logger.warning("coaching translation failed; showing English: {}", exc)
        return None
    return translated or None


def _key(english: str) -> str:
    return hashlib.sha256(english.encode("utf-8")).hexdigest()


def cache_path(analysis_dir: Path, locale: str = "ja") -> Path:
    """Location of the derived translation cache for one review and locale."""
    return analysis_dir / CACHE_DIRNAME / f"coaching.{locale}.json"


def _read_cache(analysis_dir: Path, locale: str) -> dict[str, dict[str, str]]:
    path = cache_path(analysis_dir, locale)
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    entries = payload.get("entries") if isinstance(payload, dict) else None
    return entries if isinstance(entries, dict) else {}


def _write_cache(analysis_dir: Path, fresh: dict[str, str], locale: str) -> None:
    path = cache_path(analysis_dir, locale)
    with _WRITE_LOCK:
        entries = _read_cache(analysis_dir, locale)
        for english, localized in fresh.items():
            entries[_key(english)] = {"en": english, locale: localized}
        payload = {
            "kind": CACHE_KIND,
            "source": "canonical English assessment",
            "locale": locale,
            "entries": entries,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
