# Payload experiments

Research outputs for the payload experiment sequence. Not imported by `src/`.
No coaching code, prompts, knowledge, QA, or production systems were changed.

| Experiment | Status |
|---|---|
| 1 Provenance deduplication | Pass (structurally lossless) |
| 2 Interval representation | Pass (observation preservations) |
| 3 RECR vs key moments | Complete (exploratory, n=3 reports) |
| 4 Coaching validation (Cursor) | **Pilot closed inconclusive** — 2 Rainmaker calls kept; remaining 8 cancelled; next: direct OpenAI API |
| Direct OpenAI API | Pilot complete — machine and human M7 pass. Experiment 1 ID-pool is the preferred compact representation for future experiments; not production-adopted. See [`direct_openai/RESULTS.md`](direct_openai/RESULTS.md) and [`direct_openai/ID_POOL_PREFERENCE.md`](direct_openai/ID_POOL_PREFERENCE.md). |

Starting tree (before these writes): branch `feat/coaching-architecture-redesign` at `7ff14c1`, already dirty (~82 paths). Those modifications were preserved. New files are only under this directory.
