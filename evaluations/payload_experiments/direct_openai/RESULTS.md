# Direct OpenAI pilot — results summary

**Status:** Successful standalone M7 evaluation (recorded human review; not a formal M7 freeze).

**Preference:** Experiment-path ID-pool preference recorded in [`ID_POOL_PREFERENCE.md`](ID_POOL_PREFERENCE.md).

**Spend:** No additional API spend authorized (preference alone does not spend).

## Milestone

The first compact evidence payload — Experiment 1 **ID-pool** — produced a coaching report that passed:

1. **Machine validation** — M4D-1 schema and evidence-alias resolution.
2. **Human M7 review** — all four dimensions `pass`.

This is a meaningful research milestone: a compact-payload report that clears both gates. It is a **successful standalone M7 evaluation** for this pilot path. It does **not** by itself adopt ID-pool as the preferred representation.

## Call details

| Field | Value |
|---|---|
| Call ID | `en-playerview-rcwx-2026-11-05__id_pool__gpt-6-luna` |
| Provider | Direct OpenAI (`https://api.openai.com/v1/chat/completions`) |
| Model | `gpt-6-luna` |
| Payload | Rainmaker Experiment 1 ID-pool only |
| Structured output | OFF |
| Completion attempts | 1 |
| Persistent marker | `ATTEMPT_CLAIMED` held |
| Retries | None |

## Preserved artifacts

Do not rewrite these files. Paths are relative to this directory.

| Artifact | Path |
|---|---|
| Original API response | [`runs/en-playerview-rcwx-2026-11-05__id_pool__gpt-6-luna/api_response.json`](runs/en-playerview-rcwx-2026-11-05__id_pool__gpt-6-luna/api_response.json) |
| Coaching report | [`runs/en-playerview-rcwx-2026-11-05__id_pool__gpt-6-luna/report.json`](runs/en-playerview-rcwx-2026-11-05__id_pool__gpt-6-luna/report.json) |
| Call meta (usage + cost estimate) | [`runs/en-playerview-rcwx-2026-11-05__id_pool__gpt-6-luna/call_meta.json`](runs/en-playerview-rcwx-2026-11-05__id_pool__gpt-6-luna/call_meta.json) |
| Human M7 evaluation | [`runs/en-playerview-rcwx-2026-11-05__id_pool__gpt-6-luna/human_m7_evaluation.yaml`](runs/en-playerview-rcwx-2026-11-05__id_pool__gpt-6-luna/human_m7_evaluation.yaml) |

From `call_meta.json`:

- Provider usage: field `provider_usage` (`prompt_tokens` 463238, `completion_tokens` 2474).
- Cost: field `cost_usd`, kind `derived_estimate_not_invoice` (`usd_total_estimate` ≈ 0.0945; not a final invoice).

## Human M7 results

| Dimension | Result |
|---|---|
| evidence_fidelity | pass |
| coaching_usefulness | pass |
| qualification | pass |
| holistic_coherence | pass |

Reviewer note: **Prefer game clock; do not use video clock.**

## Evaluation qualification

- `human_m7_evaluation.yaml` is a **recorded human evaluation**.
- It is **not** an immutable M7 freeze artifact: there is no SHA-256 binding of context/report/execution.
- Machine artifacts under `runs/` remain write-once, protected by the persistent `ATTEMPT_CLAIMED` marker.
- Do **not** describe this pilot as a formal M7 freeze or immutable evaluation.

## Preference decision (experiment path)

Recorded in [`ID_POOL_PREFERENCE.md`](ID_POOL_PREFERENCE.md):

- The preference decision **has been made** for the experiment path.
- Experiment 1 **ID-pool** is preferred for future payload / direct-API coaching experiments.
- Production `MatchCoachingContext` serialization is **unchanged**.
- Coaching equivalence to the full original payload remains **unproven**.
- **No additional API spend is authorized** by this preference; further paid calls need separate explicit approval.
