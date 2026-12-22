# Direct OpenAI API payload investigation

**Status:** Pilot complete. See **[RESULTS.md](RESULTS.md)** for the successful standalone M7 evaluation summary.

**Preference:** Experiment 1 ID-pool is the preferred compact representation for future experiments — see [`ID_POOL_PREFERENCE.md`](ID_POOL_PREFERENCE.md). Not production-adopted. Further paid calls require separate authorization.

## Quick facts (from completed pilot)

| Field | Value |
|---|---|
| Call ID | `en-playerview-rcwx-2026-11-05__id_pool__gpt-6-luna` |
| Provider `prompt_tokens` | 463,238 |
| Local o200k estimate | 463,239 (Δ −1) |
| `completion_tokens` | 2,474 |
| Cost estimate (not invoice) | ~$0.0945 (long-context rates) |
| Schema / aliases | pass |
| Human M7 (recorded, not frozen) | all four **pass** |
| Reviewer note | Prefer **game clock** over video clock |

Artifacts: `runs/en-playerview-rcwx-2026-11-05__id_pool__gpt-6-luna/`

## Documents

- Results summary: [RESULTS.md](RESULTS.md)
- ID-pool preference: [ID_POOL_PREFERENCE.md](ID_POOL_PREFERENCE.md)
- Design freeze: [DESIGN.md](DESIGN.md)
- Pre-implement review: [REVIEW.md](REVIEW.md)
- Harness review: [HARNESS_REVIEW.md](HARNESS_REVIEW.md)
- Runner: `scripts/run_direct_openai_pilot.py`
- Tests: `tests/test_direct_openai_pilot.py` (12 passed, mocked only)

## Frozen first experiment (historical)

| Item | Value |
|---|---|
| Payload | Rainmaker ID-pool only |
| Endpoint | `https://api.openai.com/v1/chat/completions` |
| Model | `gpt-6-luna` |
| Structured output | OFF |
| Pre-call tokens | Local `o200k_base` estimate (assumed chat overhead); compare to API `prompt_tokens` |
| Cost | Derived estimate from usage + list rates; not an invoice |
| Validation | Offline m4d-1 + aliases vs original context |
| Attempts | One; atomic `ATTEMPT_CLAIMED` before POST; no overwrite / no retries |

## Commands (offline; no spend)

```bash
.venv/bin/python evaluations/payload_experiments/direct_openai/scripts/run_direct_openai_pilot.py status
.venv/bin/python evaluations/payload_experiments/direct_openai/scripts/run_direct_openai_pilot.py dry-run
.venv/bin/python -m pytest evaluations/payload_experiments/direct_openai/tests/test_direct_openai_pilot.py -q
```

## Live completion (already used once; marker held)

Re-run is refused by `ATTEMPT_CLAIMED`. A new call_id would require a new written decision and authorization. Further paid calls require separate authorization (preference alone does not spend).

```bash
export DIRECT_OPENAI_PAID_CALLS=I_AUTHORIZE_DIRECT_OPENAI_PILOT
.venv/bin/python evaluations/payload_experiments/direct_openai/scripts/run_direct_openai_pilot.py run \
  --authorize-paid-calls \
  --i-authorize-direct-openai-pilot
```

## Credential

`S3_COACH_OPENAI_API_KEY` in gitignored `.env` only. Never commit or print.
