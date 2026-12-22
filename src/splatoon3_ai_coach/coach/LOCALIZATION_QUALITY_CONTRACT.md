# Localization Quality Contract

Presentation-time localization of finalized English coaching. It is not a second
analyst and does not change the durable English `MatchCoachingReport`.

## Rules

1. **English is canonical.** Analysis, evidence interpretation, and the durable
   match report stay English. Localized views are derived for display only.
2. **No new claims.** Translation must not invent kills, engagements, tactics,
   mechanical claims, intent, or causality absent from the English source.
3. **Preserve statement kinds.** Observation, interpretation, and advice stay
   distinct. Do not turn facts into praise or criticism, or advice into fact.
4. **Preserve evidence strength.** Uncertainty, hedges, and tone polarity match
   the English. Do not strengthen "may" into certainty or add "should have".
5. **Closed player limitations.** Known limitation codes (bare or `code: note`)
   map to locale templates. Unknown `snake_case` codes map to one generic line.
   Freeform diagnostic notes are omitted from player output and never pass
   through freeform translation. Internal context notes stay internal.
6. **Fail visibly only when there is no Japanese.** When the provider fails
   or returns nothing, keep the English prose and surface an explicit
   original-English indication (Japanese UI: `原文（英語）`). A Japanese
   translation is shown even when it uses a claim word the English patterns
   did not match. That mismatch is logged, and the Japanese is not replaced
   with English. Do not use browser translation as a fallback.
7. **Deterministic chrome.** Limitation templates, section headings, and similar
   chrome use closed copy or i18n — not the localization LLM.
8. **Versioned rules.** Guide, glossary, and translation-prompt versions
   participate in cache identity. Changing any of them invalidates stale
   translations.
9. **Human acceptance gate.** Automated tests check mechanics and regressions.
   Natural Japanese coaching voice for Splatoon 3 players is accepted only after
   review by Japanese-speaking players. Tests alone do not claim UX acceptance.
