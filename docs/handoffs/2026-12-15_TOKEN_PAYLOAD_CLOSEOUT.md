# Handoff: close token/payload research; resume coaching redesign

**Date:** 2026-12-15 (evening, America/Chicago)  
**Purpose:** Close the LLM token-saving / payload-compression research track. Hand off this worktree so coaching-architecture redesign can continue in VS Code + Codex (or any other agent).  
**Audience:** Next session on this machine/worktree.

---

## 1. Where you are

| Item | Value |
|---|---|
| Worktree | `/Users/kenjikahara/programming/splatoon3-ai-coach-coaching-redesign` |
| Branch | `feat/coaching-architecture-redesign` |
| HEAD (committed tip) | `a160e84` — *Document ID-pool as preferred compact payload for experiments.* |
| Sibling (do not confuse) | `/Users/kenjikahara/programming/splatoon3-ai-coach` on `main` |

The working tree is **dirty** (~90 paths): localization, match media, public site, prompts, and other coaching redesign work sit **uncommitted**. The token-research **docs commit** did not include those files. Do not commit the dirty tree unless the operator asks.

---

## 2. Token-saving research — closed

### Outcome

Experiment 1 **ID-pool** is the **preferred compact evidence representation for future payload and direct-API coaching experiments**.

Recorded in:

- [`evaluations/payload_experiments/direct_openai/ID_POOL_PREFERENCE.md`](../../evaluations/payload_experiments/direct_openai/ID_POOL_PREFERENCE.md)
- [`evaluations/payload_experiments/direct_openai/RESULTS.md`](../../evaluations/payload_experiments/direct_openai/RESULTS.md)
- [`evaluations/payload_experiments/README.md`](../../evaluations/payload_experiments/README.md)

### What that means

- **Yes (experiment path):** Prefer ID-pool payloads for further payload / direct-API coaching experiments.
- **No:** Production `MatchCoachingContext` serialization is **unchanged**.
- **No:** Coaching equivalence to the full original payload is **unproven** (no fair A/B).
- **No:** Experiment 2 intervals are **not** adopted.
- **No:** Preference alone does **not** authorize API spend.

### Sequence completed (local artifacts)

| Stage | Status | Notes |
|---|---|---|
| Exp 1 Provenance ID-pool | Pass | Structurally lossless; ~0.34–0.50 size ratio |
| Exp 2 Intervals | Pass (observation rules) | Often **larger** in JSON; out of first coaching comparison |
| Exp 3 RECR | Exploratory complete | Not a coaching gate |
| Exp 4 Cursor original vs ID-pool | Closed **inconclusive** | Original ingestion unverified (`input_tokens≈4k` vs ~568k est.); 8 remaining Cursor calls **cancelled** |
| Direct OpenAI Rainmaker ID-pool pilot | **Success** | `gpt-6-luna`; m4d-1 + aliases; human M7 all **pass** (recorded, not SHA-frozen) |

Pilot call: `en-playerview-rcwx-2026-11-05__id_pool__gpt-6-luna`  
Provider usage: `prompt_tokens=463238`, `completion_tokens=2474`; cost estimate ~$0.095 (`derived_estimate_not_invoice`).  
Human note: **prefer game clock; do not use video clock.**

### Committed vs still untracked

**In git (`a160e84`):**

- `evaluations/payload_experiments/README.md`
- `evaluations/payload_experiments/direct_openai/{ID_POOL_PREFERENCE,RESULTS,NOTES}.md`

**Still untracked (keep if you need the research trail; do not assume they are committed):**

- `evaluations/payload_experiments/experiment_{1,2,3,4}/`
- `evaluations/payload_experiments/direct_openai/{DESIGN,HARNESS_REVIEW,REVIEW}.md`
- `evaluations/payload_experiments/direct_openai/{scripts,tests,runs}/`  
  - Includes live pilot artifacts under `runs/…__gpt-6-luna/` (`api_response.json`, `report.json`, `call_meta.json`, `human_m7_evaluation.yaml`, `ATTEMPT_CLAIMED`)

Index: [`evaluations/payload_experiments/README.md`](../../evaluations/payload_experiments/README.md).

---

## 3. Do not reopen without a new decision

- Do **not** spend more on Cursor Exp4 (remaining eight cancelled; pilot inconclusive).
- Do **not** re-run the same direct-OpenAI `call_id` (`ATTEMPT_CLAIMED` refuses overwrite).
- Do **not** silently map `gpt-5.6-luna` ↔ `gpt-6-luna`.
- Do **not** flip production context builders to ID-pool without an explicit production authorization.
- Do **not** treat the human M7 YAML as a formal SHA-frozen M7 record.
- Secrets: `S3_COACH_OPENAI_API_KEY` / Cursor keys live in gitignored `.env` only. Never print or commit them. The one-time drop file `openai_key_delete_after_read.txt` was deleted after load.

---

## 4. Resume coaching redesign here

Primary guide: [`AGENTS.md`](../../AGENTS.md) and coaching contracts under `src/splatoon3_ai_coach/coach/`.

Pipeline direction remains:

`media` → `vision` → `analysis` → `coach`

Game Flow is deterministic inside `analysis/`; coaching consumes evidence-constrained inputs. Scenario ownership layer stays frozen; `ScenarioContext` only gains sparse factual secondary evidence as already documented.

### Likely near-term threads (dirty / incomplete on this branch)

Uncommitted work may include (inspect `git status` before touching):

- Match coaching shadow / report / audit / knowledge paths under `src/splatoon3_ai_coach/coach/`
- Prompt and localization (JA) files under `coach/prompts/` and related docs
- Public-site match media / report fencing under `tools/public_site/`
- M7 contract and evaluation materials under `evaluations/m7/` (operator-local)

Earlier handoffs still useful for context (tips may be stale relative to HEAD):

- [`docs/handoffs/2026-12-15_EVENTFULNESS_RESEARCH.md`](2026-12-15_EVENTFULNESS_RESEARCH.md)
- [`docs/handoffs/2026-12-14_MATCH_V2_UAT_RYZEN.md`](2026-12-14_MATCH_V2_UAT_RYZEN.md)

### Prompt follow-up from the pilot (when prompts are next edited)

Human review asked for **game clock**, not **video clock**, in coaching wording. That is a prompt/guidance fix when a prompt change is explicitly authorized—not part of the closed token research.

---

## 5. Suggested first actions in VS Code + Codex

1. Open this worktree path; confirm branch `feat/coaching-architecture-redesign` @ `a160e84`.
2. Read `ID_POOL_PREFERENCE.md` and `RESULTS.md` once; treat token research as **closed**.
3. Run `git status` and decide whether the next coaching task uses the dirty localization/media work or a clean slice.
4. Do not commit secrets, `runs/` with API payloads, or `.env`.
5. If continuing payload work later: new `call_id`, new written authorization, ID-pool preferred; still no production switch.

---

## 6. One-line closeout

Token/payload research is closed: **ID-pool preferred for experiments; production unchanged; equivalence unproven; no further spend from this track.** Resume coaching-architecture redesign on this dirty `feat/coaching-architecture-redesign` worktree.
