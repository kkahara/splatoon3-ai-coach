# Clean weapon template feasibility — human-guided implementation plan

**Status:** revised plan only; execution has not started. **Date:** 2026-11-06.

**Guiding principle:** Human judgment first when it is simpler, faster, and more reliable. Do not automate a task merely because it can be automated.

The technical direction is approved. This revision prepares the work for a later execution session with Luna; updating this document does not start the study. When instructed to execute, complete Step 1 and stop for the user's review. Steps 2–4 follow only after the user confirms the weapon references.

## Purpose

Test whether clean weapon graphics help find the small weapon graphics shown in the existing Scorch Gorge top-down recording. Compare them with raw HUD crops using a small visual experiment and human judgments.

Keep weapon recognition, graphic location, player position, team, and identity distinct. A weapon may be equipped by multiple players. A weapon match alone does not identify a player or establish the player's exact center. Template similarity is an algorithm score, not calibrated player confidence.

## Step 1 — Identify the eight HUD weapons

1. Use the existing Scorch Gorge recording referenced by `analysis/battlefront_player_markers_b1/manifest.json`. Verify its recorded source identity before using it. Choose a suitable early frame with eight readable HUD weapon graphics; visually check for roster X overlays, animation, clipping, and other interference. No X observed does not prove connectivity or actual survival.
2. Capture each slot separately. Record slot index, observed team color or unknown, source frame, image hash, crop coordinates, and video time. Preserve PTS/time base when available; leave missing metadata unavailable. Keep the original crop bytes.
3. Inspect repository assets first, then find suitable clean weapon images where needed. Record the source, asset hash, and usage/attribution terms for the actual graphics. A repository's code license does not automatically cover its images. Do not incorporate images with unresolved provenance or usage terms. Leave unavailable references explicit.
4. Propose a weapon or candidate set for each slot. Preserve duplicate weapons, visually indistinguishable variants, and uncertainty. Do not build an automatic HUD weapon classifier.
5. Extend the existing browser interface with eight cards showing the HUD crop beside proposed clean references. Let the user confirm, correct, or mark each slot unsure, and leave a short optional note. Corrections may select another available reference or leave a descriptive unresolved candidate; do not force a catalog selection.
6. Save user decisions separately from proposals as versioned JSON. Show an obvious save action, revision confirmation, and saved state after reload. Explain that the user is confirming the visible weapon graphic, not player identity.

**Stop here when the interface is ready.** Present its local URL, explain the eight confirmation decisions, and request the user's review. Do not begin map matching before the user confirms the references. Unsure slots remain unresolved and can be excluded from exact-weapon scoring or searched as an explicitly ambiguous candidate set.

## Step 2 — Test map matching after confirmation

1. Start with a small declared set of existing development frames, preferably the 120s, 130s, and 145s frames with saved nameplate rectangles and player-center annotations. Check their source hashes. Do not use the 150s or 160s temporal holdout frames or frozen battle-line baseline for parameter selection.
2. Preserve raw HUD crops as the baseline and use the confirmed clean graphics as the experimental templates. Search identical map regions in both arms, excluding HUD and control panels using declared bounds. Record any region where valid search coverage cannot be established.
3. Start with a few reasonable scales and image treatments, such as grayscale and alpha-masked color where supported. Inspect the actual graphic sizes to choose these initial settings. Record the settings before generating each run. The earlier single-pair scale of 0.40 is only a starting hypothesis, not a verified conversion.
4. Preserve raw proposals, template identity, crop/match bounds, scale, treatment, and raw similarity. Keep plausible alternatives and duplicate-weapon ambiguity. Any changed setting creates a separate run; preserve earlier results.
5. Show the two matching arms side by side in the browser. Provide independent toggles for proposals, saved player centers, existing CRAFT nameplates, and existing triangle candidates. CRAFT and triangle outputs are optional context; do not require a triangle for a weapon proposal.
6. Let the user label proposed matches correct, incorrect, or uncertain, and mark visible weapon graphics that both arms missed. Use a small frame count rather than asking for hundreds of individual judgments. Allow rectangle edits and grouping of obvious incorrect proposals where useful. Save review decisions as separate versioned JSON and retain raw proposals.

A player-center mark alone does not confirm a weapon graphic. Ask the reviewer to judge the visible graphic itself. Keep partially visible or ambiguous graphics explicit, and do not automatically expand the review workload.

## Step 3 — Evaluate the small experiment

Use the completed human review to report per-frame counts for both matching arms:

- Confirmed visible weapon graphics found.
- Confirmed visible weapon graphics missed.
- Incorrect proposals.
- Uncertain proposals and unresolved weapon candidates.
- Duplicate or competing proposals for the same graphic.

Record a simple overlap rule for assigning proposals to reviewed graphic rectangles before counting results. Count each confirmed graphic once; report duplicate proposals separately rather than inflating the number found. Exclude uncertain cases from definitive success/failure counts and show their number.

Compare the arms on the same frames, confirmed weapon set, and reviewed search area. Show proposal counts alongside the number found so that generating more candidates does not by itself establish improvement. If useful, show two or three candidate-count settings for each arm; do not build a large evaluation framework or select only the best-looking examples.

Summarize the visual causes of misses and incorrect proposals: scale, orientation, outline, background, occlusion, overlapping graphics, duplicate weapons, or clutter. Treat an explanation as a hypothesis unless the comparison directly supports it.

Conclude whether clean templates look **promising**, **not supported under the tested settings**, or **inconclusive**. Explain the counts and examples behind that conclusion. These are development feasibility measurements, not independent generalization results. No formal preregistered improvement margin or broad threshold sweep is required for this initial study.

## Step 4 — Minimal player-position evidence proposal

Propose a simple JSON representation in the report. Do not implement production integration or the combined detector.

| Field | Meaning |
|---|---|
| `schema_version`, `hypothesis_id` | Version and local record identity |
| `coordinate_system`, `source_dimensions` | Explicit units and image dimensions; map coordinates require a verified transform reference |
| `estimated_position`, `uncertainty_region` | Estimated player center and its supported spatial bound, or unavailable with a reason |
| `found_triangle`, `triangle_position` | Whether a triangle was detected; coordinates are absent when false |
| `weapon_evidence` | Template candidates, graphic bounds, raw scores, matching method, scale, and source references |
| `nameplate_evidence` | Existing CRAFT candidate references and bounds, including uncertainty |
| `associations` | Supporting or competing links between graphics, nameplates, and triangles; multiple alternatives are allowed |
| `team`, `identity` | Separate values allowing unknown, with supporting evidence and uncertainty |
| `source_references`, `limitations` | Recording/frame identity, contributing artifacts, and unavailable or ambiguous evidence |

A hypothesis may exist without a detected triangle. Weapon-graphic location and uncertainty remain separate from estimated player position and its uncertainty. If no defensible player center or uncertainty bound can be derived, preserve the graphic evidence and leave the player-position estimate unavailable. Do not invent an offset or convert template similarity into player confidence.

## Basic implementation safeguards

Use a new versioned study directory, provisionally `analysis/battlefront_clean_weapon_templates_v1/`. Keep original assets/crops, derived templates, settings, proposals, and human reviews distinguishable. Preserve earlier runs and every annotation revision. A compact source catalog and hashes are sufficient; do not build a general-purpose experiment platform.

Verify the actual browser workflow using a temporary study copy: confirm/correct/unsure controls, save clicks, JSON creation, revision preservation, reload persistence, and displayed completion status. Check crop bounds, image dimensions, source hashes, and basic counting behavior. Do not create test judgments in the user's real review history.

The 150s and 160s temporal holdout frames have already been evaluated; preserve them and exclude them from tuning. Preserve all 22 frozen battle-line frames, all independent annotation revisions, and separate post-reveal records. Preserve existing CRAFT and triangle-first outputs as baselines. Do not change production detection, fusion, coaching, ScenarioContext, or battle-line estimation.

## Deliverables and stopping points

**First execution checkpoint:** eight HUD crops, proposed clean references with provenance, and a working browser confirmation page. Stop and request the user's review before Step 2.

**After weapon confirmation and the small matching review:** provide the visual comparison, transparent found/missed/incorrect/uncertain counts, a short feasibility conclusion, and the minimal evidence-schema proposal. Stop before any larger detector redesign or integration.

Do not begin tracking, death-location inference, terrain modeling, further CRAFT tuning, or battle-line estimation. Do not commit, push, or deploy.
