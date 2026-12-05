# Production soft-empty rates by `game_language`

**Date:** 2026-12-05  
**Scope:** Read-only telemetry slice. **No production behavior changes.**  
**Follow-up source:** [`RAINMAKER_VS_MATCH_END_FOLLOWUP.md`](RAINMAKER_VS_MATCH_END_FOLLOWUP.md) §4;  
[`FR_ES_PRODUCTION_READINESS_CLOSURE.md`](FR_ES_PRODUCTION_READINESS_CLOSURE.md) §6.

---

## Evidence source

| Item | Value |
|------|--------|
| Artifact | Production Postgres custom dump `coach.dump` |
| Path | `/Users/kenjikahara/backup/s3-coach/20261204T232231Z-predeploy-7438233/` |
| Taken | 2026-12-04T23:22:31Z (pre-deploy backup for candidate `7438233`) |
| Running SHA at backup | `709478a` (preflight); candidate target `7438233` |
| Query method | Restore dump into local throwaway DB `coach_prod_softempty_20261204`; SELECT-only aggregates; DB dropped after query |
| Live prod SSH | Unavailable from this operator Mac (`ssh Hetzner` / `62.238.8.101` publickey denied). Dump is the production snapshot used instead. |
| Row window in dump | `job_runs.created_at` **2026-10-09 → 2026-11-30** (182 rows). No later runs in this dump. |

**Population rule (completed soft-empty):** latest `status='completed'` attempt per `submission_id` (same idea as admin observatory `latest_completed_run_per_submission`). Soft-empty = `coaching_outcome ∈ {no_deaths, no_moments}`.

---

## Findings

### Completed outcomes by `game_language` (latest attempt per submission)

| `game_language` | completed submissions | `coached` | `no_deaths` | `no_moments` | soft-empty % | coached % |
|-----------------|----------------------:|----------:|------------:|-------------:|-------------:|----------:|
| `(null)` pre-language-required | 109 | 94 | 15 | 0 | **13.8%** | 86.2% |
| `en` | 15 | 15 | 0 | 0 | **0.0%** | 100% |
| `ja` | 26 | 26 | 0 | 0 | **0.0%** | 100% |
| `fr` | 0 | — | — | — | — | — |
| `es` | 0 | — | — | — | — | — |
| **All** | **150** | **135** | **15** | **0** | **10.0%** | **90.0%** |

Empty reason vocabulary in this dump is **`no_deaths` only**. Zero `no_moments` rows.

### Language era split

- Soft-empty (`no_deaths`) occurs **only** on rows with `game_language_required=false` and `game_language IS NULL` (legacy telemetry before detected language was required on completed runs). Last such soft-empty: **2026-11-01**.
- First completed run with language set / required: **2026-11-03**. From that point through dump end (**2026-11-30**): **41/41** EN+JA completed submissions are `coached` (0 soft-empty).

### Job completion (all attempts in dump)

| `status` | n |
|----------|--:|
| completed | 150 |
| failed | 20 |
| submitted (never finished) | 12 |

No `interrupted` / `running` / `queued` leftovers in the dump.

### Failures (empty-adjacent / language)

| `error_code` | `failed_stage` | n | Notes |
|--------------|----------------|--:|-------|
| `upload_unfinished` | — | 16 | Not analyze/coaching empty |
| `game_language_undetermined` | `analyze` | 3 | Fail-closed language; **no** invented `game_language` (all three on 2026-11-06…11-08) |
| `probe_rejected` | — | 1 | Intake |

### Retries / attempts

| Metric | Value |
|--------|-------|
| Max `attempt` observed | **1** |
| Submissions with `attempt > 1` | **0** |
| Multi-attempt reopen telemetry | Not present in this dump |

`fda7ed6` (new telemetry run per analysis retry) and `79ec16c` (`no_moments` vs `no_deaths`) landed **2026-12-02**, after every `job_runs` row in this dump and before the 2026-12-04 pre-deploy of `7438233`. This slice therefore **cannot** measure post-`7438233` soft-empty reason split or retry reopen rates.

### Published reports (dump)

| `outcome` | n |
|-----------|--:|
| `coached` | 9 |
| `(null)` | 1 |
| `no_deaths` / `no_moments` | 0 |

### Windows relative to dump max(`created_at`)=2026-11-30

| Window | Languages with completed | Soft-empty |
|--------|--------------------------|------------|
| Last 7 days | 1× `en` coached | 0% |
| Last 30 days | 26 `ja` + 15 `en` all coached; 8 legacy-null (3 `no_deaths`) | EN/JA 0%; legacy-null 37.5% on n=8 |

---

## Interpretation

1. **Production soft-empty is not currently a language-specific EN/JA bug in the language-required era.** After 2026-11-03, completed EN/JA jobs in this dump are all `coached`.
2. Historical soft-empty is entirely **`no_deaths`**, on pre-`game_language` telemetry. That is not evidence about FR/ES or about ranking-empty `no_moments`.
3. Audit smoke that “often saw `no_moments` on EN/JA” does **not** match this production completed-outcome table. Treat smoke / local worker runs as a separate population until a post-`7438233` live query repeats this slice.
4. **FR/ES:** no completed (or failed-with-language) production rows in this dump — soft-empty rates by FR/ES remain **unmeasured**.
5. **Retries:** none in dump; reopen behavior needs a live query after `7438233` deploy traffic accumulates.

---

## Completion decision

| | |
|--|--|
| **Task** | Investigate and report production soft-empty rates by `game_language` and empty reason; include completion/retry where available; do not modify production. |
| **Decision** | **Complete** for the available production snapshot (pre-`7438233` dump through 2026-11-30). |
| **Production behavior** | **Unchanged.** |
| **Still open (follow-up, not blocking this report)** | Live SELECT after `7438233` (and later) for `no_moments` rates, FR/ES rows, and `attempt > 1` retries — requires prod DB access (`ssh Hetzner` / admin with DB) that this session lacked. |

Suggested next query (operator, read-only on prod):

```sql
WITH latest AS (
  SELECT DISTINCT ON (submission_id) *
  FROM job_runs
  WHERE status = 'completed'
  ORDER BY submission_id, attempt DESC
)
SELECT COALESCE(game_language, '(null)') AS game_language,
       coaching_outcome,
       count(*)
FROM latest
WHERE created_at >= now() - interval '30 days'
GROUP BY 1, 2
ORDER BY 1, 2;
```
