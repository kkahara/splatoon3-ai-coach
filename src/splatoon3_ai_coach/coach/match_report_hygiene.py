"""Player-facing hygiene for match coaching reports.

Evidence aliases stay on the internal ``MatchCoachingReport`` for audit.
Prose that embeds those aliases (``E20``, ``(E298, E310)``) is withheld from
players rather than rewritten. Known limitation codes map to localized copy.
Prefixed diagnostic forms (``code: note``) are reduced to the code only;
internal notes never reach the player path.
"""

from __future__ import annotations

import re
from typing import Literal

from splatoon3_ai_coach.coach.match_report import MatchCoachingReport, MatchReportItem

# Handle E1 / E20 / E298 with a word boundary so "Episode" is not matched.
PROSE_ALIAS_RE = re.compile(r"\bE\d+\b")

# Closed context limitation codes (MATCH_COACHING_CONTRACT §2.5).
LIMITATION_CODES: frozenset[str] = frozenset(
    {
        "match_result_unavailable",
        "phases_unavailable",
        "coaching_allowed_unset",
        "knowledge_pack_empty",
        "progress_not_supplied",
        "track_not_authorized",
        "map_ink_not_in_context",
        "mode_unresolved",
        "domain_end_unobserved",
    }
)

_SNAKE_CODE_RE = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$")
# Bare code, or ``code: note`` / ``code - note`` / fullwidth colon.
_CODE_PREFIX_RE = re.compile(
    r"^(?P<code>[a-z][a-z0-9]*(?:_[a-z0-9]+)+)\s*(?::|：|-|—|–)\s*\S"
)

DisplayLocale = Literal["en", "ja", "fr", "es"]

# Player-readable copy for known codes. English is canonical; other locales
# are presentation only (same pattern as unit_v1 chrome, not LLM generation).
_LIMITATION_COPY: dict[str, dict[str, str]] = {
    "match_result_unavailable": {
        "en": "The match result is not available from this recording.",
        "ja": "この録画からは試合結果を確認できません。",
        "fr": "Le résultat du match n’est pas disponible à partir de cet enregistrement.",
        "es": "El resultado del partido no está disponible a partir de esta grabación.",
    },
    "phases_unavailable": {
        "en": "Match phase breakdown is not available for this review.",
        "ja": "このレビューでは試合の流れの区切りを使えません。",
        "fr": "La répartition des phases du match n’est pas disponible pour cette revue.",
        "es": "El desglose de fases del partido no está disponible en esta reseña.",
    },
    "coaching_allowed_unset": {
        "en": "Some evidence kinds are not yet authorized for coaching.",
        "ja": "一部の情報は、まだコーチングでの利用が許可されていません。",
        "fr": "Certaines preuves ne sont pas encore autorisées pour le coaching.",
        "es": "Algunos tipos de evidencia aún no están autorizados para el coaching.",
    },
    "knowledge_pack_empty": {
        "en": "No accepted coaching knowledge entries applied to this match.",
        "ja": "この試合に適用できる承認済みのコーチング知識がありませんでした。",
        "fr": (
            "Aucune entrée de connaissances de coaching acceptée "
            "ne s’applique à ce match."
        ),
        "es": (
            "No se aplicó ninguna entrada de conocimiento de coaching "
            "aceptada a este partido."
        ),
    },
    "progress_not_supplied": {
        "en": "Objective progress observations were not available.",
        "ja": "オブジェクトの進行状況についての観察はありませんでした。",
        "fr": "Les observations de progression d’objectif n’étaient pas disponibles.",
        "es": "No había observaciones de progreso del objetivo.",
    },
    "track_not_authorized": {
        "en": (
            "Some game tracks were omitted because they are not authorized "
            "for coaching."
        ),
        "ja": (
            "コーチングでの利用が許可されていないため、"
            "一部の試合情報は省かれています。"
        ),
        "fr": (
            "Certaines pistes de jeu ont été omises car elles ne sont pas "
            "autorisées pour le coaching."
        ),
        "es": (
            "Se omitieron algunas pistas del juego porque no están "
            "autorizadas para el coaching."
        ),
    },
    "map_ink_not_in_context": {
        "en": "Map ink coverage is not included in this coaching context.",
        "ja": "このコーチングではマップの塗り状況は含まれていません。",
        "fr": (
            "La couverture d’encre de la carte n’est pas incluse dans ce "
            "contexte de coaching."
        ),
        "es": (
            "La cobertura de tinta del mapa no está incluida en este "
            "contexto de coaching."
        ),
    },
    "mode_unresolved": {
        "en": "The battle mode could not be determined from this recording.",
        "ja": "この録画からはバトルのルールを判別できませんでした。",
        "fr": (
            "Le mode de bataille n’a pas pu être déterminé à partir de cet "
            "enregistrement."
        ),
        "es": "No se pudo determinar el modo de batalla a partir de esta grabación.",
    },
    "domain_end_unobserved": {
        "en": "The end of the match window was not clearly observed.",
        "ja": "試合区間の終了をはっきり確認できませんでした。",
        "fr": "La fin de la fenêtre de match n’a pas été clairement observée.",
        "es": "No se observó con claridad el final de la ventana del partido.",
    },
    "generic": {
        "en": "Some evidence for this match was unavailable.",
        "ja": "この試合の一部の情報は利用できませんでした。",
        "fr": "Certaines preuves pour ce match n’étaient pas disponibles.",
        "es": "Parte de la evidencia de este partido no estaba disponible.",
    },
}


def prose_contains_evidence_alias(text: str) -> bool:
    """True when player-facing prose embeds an evidence alias such as ``E20``."""
    return bool(PROSE_ALIAS_RE.search(text or ""))


def extract_limitation_code(value: str) -> str | None:
    """Return a limitation code from bare or ``code: note`` / ``code - note`` forms.

    Diagnostic notes after the separator are discarded. Returns None when the
    line is not a known or snake_case code shape (freeform diagnostics).
    """
    text = (value or "").strip()
    if not text:
        return None
    if text in LIMITATION_CODES or text == "generic":
        return text
    match = _CODE_PREFIX_RE.match(text)
    if match is not None:
        return match.group("code")
    if _SNAKE_CODE_RE.fullmatch(text):
        return text
    return None


def find_prose_alias_hits(report: MatchCoachingReport) -> list[str]:
    """Return dotted sites whose player-facing text embeds an evidence alias.

    Structured ``evidence_aliases`` / ``supporting_evidence`` lists are not
    scanned. Hits are withheld from players; they are not rewritten in place.
    """
    hits: list[str] = []
    if prose_contains_evidence_alias(report.match_summary):
        hits.append("match_summary")
    for index, item in enumerate(report.key_moments):
        if prose_contains_evidence_alias(item.text):
            hits.append(f"key_moments[{index}].text")
    for index, item in enumerate(report.strengths):
        if prose_contains_evidence_alias(item.text):
            hits.append(f"strengths[{index}].text")
    opportunity = report.improvement_opportunity
    if opportunity is not None and prose_contains_evidence_alias(opportunity.text):
        hits.append("improvement_opportunity.text")
    for index, advice in enumerate(report.next_match_advice):
        if prose_contains_evidence_alias(advice):
            hits.append(f"next_match_advice[{index}]")
    for index, limitation in enumerate(report.limitations):
        if prose_contains_evidence_alias(limitation):
            hits.append(f"limitations[{index}]")
    return hits


def withhold_prose_alias_statements(
    report: MatchCoachingReport,
) -> MatchCoachingReport:
    """Return a copy with alias-bearing prose withheld (not rewritten).

    The internal report used for audit should keep the original model output.
    This copy is for player projection only. Structured alias lists are kept
    on withheld items' siblings that remain; removed items are dropped.
    """
    if prose_contains_evidence_alias(report.match_summary):
        summary = ""
    else:
        summary = report.match_summary
    key_moments = [
        item
        for item in report.key_moments
        if not prose_contains_evidence_alias(item.text)
    ]
    strengths = [
        item
        for item in report.strengths
        if not prose_contains_evidence_alias(item.text)
    ]
    opportunity: MatchReportItem | None = report.improvement_opportunity
    if opportunity is not None and prose_contains_evidence_alias(opportunity.text):
        opportunity = None
    advice = [
        line
        for line in report.next_match_advice
        if not prose_contains_evidence_alias(line)
    ]
    limitations = [
        line
        for line in report.limitations
        if not prose_contains_evidence_alias(line)
    ]
    return report.model_copy(
        update={
            "match_summary": summary,
            "key_moments": key_moments,
            "strengths": strengths,
            "improvement_opportunity": opportunity,
            "next_match_advice": advice,
            "limitations": limitations,
        }
    )


def is_limitation_code(value: str) -> bool:
    """True when ``value`` is a closed context limitation code (bare form)."""
    return value.strip() in LIMITATION_CODES


def looks_like_limitation_code(value: str) -> bool:
    """True for snake_case tokens that should not be shown raw to players."""
    text = value.strip()
    return text in LIMITATION_CODES or bool(_SNAKE_CODE_RE.fullmatch(text))


def player_limitation_text(value: str, locale: str) -> str | None:
    """Localized player copy for a limitation line, or None to omit.

    Recognizes bare codes and ``code: note`` / ``code - note`` forms. Known
    codes map to templates; other snake_case codes map to generic. Freeform
    diagnostic prose (no code shape) returns None so it is omitted from the
    player view — it is never sent through freeform translation.
    """
    code = extract_limitation_code(value)
    if code is None:
        return None
    lang: DisplayLocale = locale if locale in {"en", "ja", "fr", "es"} else "en"
    if code in _LIMITATION_COPY:
        return _LIMITATION_COPY[code][lang]
    if looks_like_limitation_code(code):
        return _LIMITATION_COPY["generic"][lang]
    return None


def localize_known_limitation_prose(english: str, locale: str) -> str | None:
    """Map English player limitation copy to another locale, or None if unknown.

    Used after the public EN projection so known limitation sentences stay
    deterministic templates and never go through the localization LLM.
    """
    text = english.strip()
    if not text or locale == "en":
        return None
    lang: DisplayLocale = locale if locale in {"en", "ja", "fr", "es"} else "en"
    for copies in _LIMITATION_COPY.values():
        if copies["en"] == text:
            return copies[lang]
    return None


def player_limitations(values: list[str], locale: str) -> list[str]:
    """Map report limitations to player-readable strings.

    Drops alias-bearing lines and unrecognized freeform diagnostics. Only
    closed templates (or the generic line) reach players.
    """
    out: list[str] = []
    seen: set[str] = set()
    for raw in values:
        if prose_contains_evidence_alias(raw):
            continue
        mapped = player_limitation_text(raw, locale)
        if mapped is None:
            continue
        if mapped in seen:
            continue
        seen.add(mapped)
        out.append(mapped)
    return out
