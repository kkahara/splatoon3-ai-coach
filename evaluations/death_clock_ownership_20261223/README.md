# Death-clock ownership local validation milestone

Date: 2026-12-23

This closes the local death-clock ownership remediation. Production was not
changed. No job was requeued.

## Commit and production state

| Item | Value |
|------|--------|
| Branch | `feature/significant-events-continuity` |
| Production revision | `5ad8810175a38719ef23ae99321ae1512ad2844a` |
| Production image | `s3-coaching-app:death-tol-5ad8810175a3` |
| Remediation commit SHA | `b2ddd767cdd909675d7c316d75d792fdaefa4c42` |
| Working tree at validation | `src/splatoon3_ai_coach/coach/match_report_facts.py`, `tests/test_match_report_facts.py` |

Validated file hashes for the local remediation:

- `match_report_facts.py`: `1d4944ccd44066654e6db4972ace0e80315966759e999b206042049ab9f73a72`
- `test_match_report_facts.py`: `e551394e699ece62f6659cbaef326af6af07f1ffc3373d0190c2c272d3afddc8`

Unrelated uncommitted telemetry files were left untouched and are not part of
this milestone.

## Scope

Keep `coach.death_timestamp_tolerance_seconds` at 3. Bind each death reference
to the clock it owns:

1. Explicit event-clock attachment
2. Recognized interval endpoint ownership
3. Recognized non-death event ownership
4. Conservative nearest-clock fallback only when no competing owner exists

`dying` is recognized only in unambiguous positive constructions such as
`dying at 3:49`. Bare or negated `dying` does not create a death-clock claim.

## Test results

Captured in this directory:

- [`match_report_suite.txt`](match_report_suite.txt): 337 passed, 8 skipped
- [`localization_contract_suite.txt`](localization_contract_suite.txt): 184 passed, 1 skipped

The match-report suite is the previous 331-test set plus the six `dying`
regression tests added after the vocabulary QA.

## Historical replay

Captured in [`historical_replay.txt`](historical_replay.txt). Stored artifacts
remain outside the repo under `/tmp/s3-death-tol/`.

| Report | Result |
|--------|--------|
| Y2 | PASS |
| FAZ | PASS |
| D62 | REJECT `improvement_opportunity[0]` at `3:31` (`death_not_on_cited_evidence`) |

D62 claims a death at 3:31 while citing roster evidence only. The previous
validator rejected the same sentence.

## Regression fixtures

The fixtures live in `tests/test_match_report_facts.py`:

- survival interval: `alive from 4:18 until your 3:49 death`
- `survived from 4:18 until dying at 3:49`
- `remained alive until your death at 3:49`
- `without dying` interval clocks
- wipeout `with CLOCK` versus `eliminated with CLOCK`
- roster-count clocks beside `when you died`
- ambiguous unowned clocks
- five `dying` false-binding sentences:
  - `You stayed alive at 4:18 remaining to avoid dying.`
  - `You remained active at 4:18 remaining without dying.`
  - `You kept from dying until 4:18 remaining.`
  - `The dying sequence ended at 4:18 remaining.`
  - `There was a risk of dying at 4:18 remaining.`

## Out of scope

Japanese translated output is not independently checked by the English
death-clock validator. That is tracked separately in
[`FOLLOWUP_JA_DEATH_CLOCK.md`](FOLLOWUP_JA_DEATH_CLOCK.md).
