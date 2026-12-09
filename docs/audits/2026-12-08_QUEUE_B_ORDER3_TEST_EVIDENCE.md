# Order 3 — Fresh ship-set test evidence (final pre-execution)

Date: 2026-12-08  
Base: working tree (Commit A paths including F1/F2 fixes); R2/tower **excluded**  
DB: local Compose `postgresql://coach:coach@127.0.0.1:5432/coach`  
Env: `PYTHONPATH=src:tools:. PUBLIC_LOAD_DOTENV=0`

**Does not authorize commit.**

---

## Result summary

| Suite | Result |
|-------|--------|
| Focused public ship-set pytest (18 files) | **229 passed, 0 failed**, 1 warning (~61s) |
| Prior F1/F2 spot check | 3/3 green after fixes |
| `web/public` `npm audit --omit=dev` | **0 vulnerabilities** (reconfirmed this session) |
| `web/vmv` `npm audit --omit=dev` | **0 vulnerabilities** (reconfirmed this session) |

Raw log: `/tmp/order3_shipset_pytest_final.txt`

```text
229 passed, 1 warning in 61.03s (0:01:01)
```

---

## F1 disposition (resolved)

| Field | Value |
|-------|-------|
| Finding | Webhook crash-test expected `RuntimeError` re-raise |
| Established contract | `record_paid_session` / `_queue_after_paid`: queue failures after paid are **logged**; payment **not** rolled back; webhook **does not** re-raise |
| Fix | **Test corrected** — assert HTTP 200 + `result=paid`, payment retained, maintain recovers |
| R1 | **Not reopened** — recovery path unchanged |
| File | `tests/test_public_recordings.py` |

---

## F2 disposition (resolved)

| Field | Value |
|-------|-------|
| Finding | Admin oversize local `/api/dev-upload` returned 413 via `settings.max_video_bytes` |
| Expected 413 | Body **over the grant’s** `size_bytes` (still finite S10 bound) |
| Fix | Local PUT reads bounded by `storage.upload_grant(...).size_bytes`; missing grant → 404 before read |
| Production R2 | Unaffected — `R2Storage.allows_dev_upload = False`; route not registered |
| Stripe/JSON ceilings | Unchanged |
| Files | `tools/public_site/app.py`, `storage.py`; proof test in `tests/test_public_ingress_hardening.py` |

---

## Suite list

```text
tests/test_public_upload_binding.py
tests/test_public_account_atomicity.py
tests/test_public_smtp_tls.py
tests/test_public_subprocess_bounds.py
tests/test_public_auth_throttle.py
tests/test_public_abuse_controls.py
tests/test_public_expiry_identity.py
tests/test_public_share_primary_hash_guard.py
tests/test_public_share_f5_f6.py
tests/test_public_legacy_share_migration.py
tests/test_public_ingress_hardening.py
tests/test_public_db_role_separation.py
tests/test_public_db_cutover_rehearsal.py
tests/test_public_payments.py
tests/test_public_recordings.py
tests/test_public_accounts.py
tests/test_public_storage.py
tests/test_public_abuse.py
```

---

## Gate impact

Ship-set test evidence is **green**. Ready for Order 3 authorization review
(A/B/C only). Still **no commit** until
[ORDER3_AUTHORIZATION.md](2026-12-08_QUEUE_B_ORDER3_AUTHORIZATION.md) is signed.
