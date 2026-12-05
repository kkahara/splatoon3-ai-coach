# Top-down map ink + battlefront (Lane B)

| Doc | Purpose |
|-----|---------|
| [`CHARTER.md`](CHARTER.md) | Scope, lane walls, sequencing |
| [`INVENTORY.md`](INVENTORY.md) | Milestone 0 recording/artifact inventory |
| [`recording_inventory.json`](recording_inventory.json) | Machine-readable MOV listing |
| [`GROUND_TRUTH_AND_EVAL_PLAN.md`](GROUND_TRUTH_AND_EVAL_PLAN.md) | Proposed ink-first GT and metrics |
| [`RECORDING_TAGS.template.json`](RECORDING_TAGS.template.json) | Stage/mode/suitability tagging sheet (16 `review_topdown` IDs) |

**Next human step:** fill tags → lock pilot / validation / holdout (pilot `RJIG-…` must not enter val/holdout).

**Do not** implement detectors until tagging and split lock are done and ink GT exists.
