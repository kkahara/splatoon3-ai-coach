/**
 * Match-v2 review gates and display shaping.
 *
 * Kept free of React so tests can cover presentation rules without mounting
 * Review.jsx. Does not invent v1 moments, evidence lines, or media URLs.
 */

/** Soft-empty v1 outcomes that suppress the moment Result. */
export function emptyOutcome(view) {
  return (
    view?.status === "complete" &&
    (view.outcome === "no_deaths" || view.outcome === "no_moments")
  );
}

/** True only for an explicit match_v2 pin. Null/missing is unit_v1. */
export function isMatchV2(view) {
  return view?.coaching_pipeline === "match_v2";
}

/** Completed unit_v1 review that should use the existing Result path. */
export function showUnitResult(view) {
  return Boolean(
    view?.status === "complete" && !emptyOutcome(view) && !isMatchV2(view),
  );
}

/** Completed match_v2 review with a durable m4d-1 report. */
export function showMatchReport(view) {
  return Boolean(
    view?.status === "complete" && isMatchV2(view) && view.match_report != null,
  );
}

/** Completed match_v2 job whose report could not be projected. */
export function showMatchReportUnavailable(view) {
  return Boolean(
    view?.status === "complete" && isMatchV2(view) && view.match_report == null,
  );
}

/** Evidence aliases such as E20 must never appear in player-facing prose. */
const PROSE_ALIAS_RE = /\bE\d+\b/;

/**
 * Public-facing slices of one m4d-1 report.
 *
 * Omits supporting_evidence, evidence_aliases, and coaching metadata.
 * Withholds prose that embeds E# aliases. Maps known limitation codes when
 * ``t`` is provided. Empty lists stay empty so the UI can omit those sections.
 */
export function matchReportDisplay(report, t) {
  if (!report || typeof report !== "object") {
    return null;
  }
  const summaryRaw =
    typeof report.match_summary === "string" ? report.match_summary.trim() : "";
  const summary = proseContainsAlias(summaryRaw) ? "" : summaryRaw;
  return {
    summary,
    keyMoments: displayItems(report.key_moments),
    strengths: displayItems(report.strengths),
    improvement: displayItem(report.improvement_opportunity),
    advice: stringList(report.next_match_advice).filter((line) => !proseContainsAlias(line)),
    limitations: playerLimitations(report.limitations, t),
    proseShowsEnglishOriginal: Boolean(report.prose_shows_english_original),
  };
}

export function proseContainsAlias(text) {
  return PROSE_ALIAS_RE.test(text || "");
}

/** Share-dialog blurb for match_v2: summary when present, else match-coaching copy. */
export function matchSharePreview(summary, t) {
  const text = typeof summary === "string" ? summary.trim() : "";
  if (!text || proseContainsAlias(text)) {
    return t("share.match_coaching");
  }
  return text;
}

function displayItems(items) {
  if (!Array.isArray(items)) {
    return [];
  }
  return items.map(displayItem).filter(Boolean);
}

function displayItem(item) {
  if (!item || typeof item !== "object") {
    return null;
  }
  const text = typeof item.text === "string" ? item.text.trim() : "";
  if (!text || proseContainsAlias(text)) {
    return null;
  }
  const role = item.role === "observation" || item.role === "interpretation" ? item.role : null;
  return {
    text,
    role,
    frame: Boolean(item.frame),
    clip: Boolean(item.clip),
    video_time: typeof item.video_time === "number" ? item.video_time : null,
  };
}

function stringList(values) {
  if (!Array.isArray(values)) {
    return [];
  }
  return values
    .filter((value) => typeof value === "string")
    .map((value) => value.trim())
    .filter(Boolean);
}

const LIMITATION_CODES = new Set([
  "match_result_unavailable",
  "phases_unavailable",
  "coaching_allowed_unset",
  "knowledge_pack_empty",
  "progress_not_supplied",
  "track_not_authorized",
  "map_ink_not_in_context",
  "mode_unresolved",
  "domain_end_unobserved",
]);

const SNAKE_CODE_RE = /^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$/;
const CODE_PREFIX_RE = /^([a-z][a-z0-9]*(?:_[a-z0-9]+)+)\s*(?::|：|-|—|–)\s*\S/;

/** English template text → i18n key suffix (defense if API still sent EN copy). */
const EN_LIMITATION_TEXT_TO_CODE = {
  "The match result is not available from this recording.": "match_result_unavailable",
  "Match phase breakdown is not available for this review.": "phases_unavailable",
  "Some evidence kinds are not yet authorized for coaching.": "coaching_allowed_unset",
  "No accepted coaching knowledge entries applied to this match.": "knowledge_pack_empty",
  "Objective progress observations were not available.": "progress_not_supplied",
  "Some game tracks were omitted because they are not authorized for coaching.":
    "track_not_authorized",
  "Map ink coverage is not included in this coaching context.": "map_ink_not_in_context",
  "The battle mode could not be determined from this recording.": "mode_unresolved",
  "The end of the match window was not clearly observed.": "domain_end_unobserved",
  "Some evidence for this match was unavailable.": "generic",
};

/** Extract a closed or snake_case limitation code; discard ``code: note`` diagnostics. */
export function extractLimitationCode(value) {
  const text = typeof value === "string" ? value.trim() : "";
  if (!text) {
    return null;
  }
  if (LIMITATION_CODES.has(text) || text === "generic") {
    return text;
  }
  const prefixed = CODE_PREFIX_RE.exec(text);
  if (prefixed) {
    return prefixed[1];
  }
  if (SNAKE_CODE_RE.test(text)) {
    return text;
  }
  return null;
}

function playerLimitations(values, t) {
  const lines = [];
  const seen = new Set();
  for (const raw of stringList(values)) {
    if (proseContainsAlias(raw)) {
      continue;
    }
    let line = null;
    const code = extractLimitationCode(raw);
    if (typeof t === "function") {
      if (code && LIMITATION_CODES.has(code)) {
        line = t(`review.limit.${code}`);
      } else if (code && SNAKE_CODE_RE.test(code)) {
        line = t("review.limit.generic");
      } else if (EN_LIMITATION_TEXT_TO_CODE[raw]) {
        line = t(`review.limit.${EN_LIMITATION_TEXT_TO_CODE[raw]}`);
      }
      // Freeform diagnostics and unrecognized prose are omitted.
    } else if (EN_LIMITATION_TEXT_TO_CODE[raw]) {
      // Without t, still drop codes; keep only if already localized elsewhere.
      continue;
    } else if (code) {
      continue;
    }
    // Freeform without t: omit (never show diagnostic notes).
    if (!line || seen.has(line)) {
      continue;
    }
    seen.add(line);
    lines.push(line);
  }
  return lines;
}
