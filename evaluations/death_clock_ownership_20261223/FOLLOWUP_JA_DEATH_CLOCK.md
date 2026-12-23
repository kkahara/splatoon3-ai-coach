# Follow-up: Japanese translated output and death-clock validation

Status: open, separate from the 2026-12-23 death-clock ownership milestone.

## Issue

Match coaching is generated and validated in English. Japanese player-facing
text is produced later by translation. The death-clock validator recognizes
English death words such as `death`, `died`, and `eliminated`. It does not
recognize Japanese death wording such as `デス`.

A Japanese sentence can therefore name a death at a HUD clock without the
English death-clock check running on that translated sentence.

## Why this is separate

The ownership remediation validates the English source report before
localization. Expanding the validator to Japanese would be a new contract
change: vocabulary, clock attachment, and fail-closed rules for translated
output.

## Current local evidence

On 2026-12-23, Japanese examples such as `残り4:18でデスしました` passed the
death-clock check even when 4:18 was cited only as alive evidence. English
`A death occurred at 4:18` with the same evidence was rejected.

## Production

Production remains on `5ad8810175a38719ef23ae99321ae1512ad2844a`. This
follow-up does not authorize a deploy or requeue.
