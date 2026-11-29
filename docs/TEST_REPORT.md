# Actual test report

Verification date: **2026-11-28**, Asia/Calcutta. Local Windows environment; Python **3.11.5**, Node **24.17.0**. The host's default Python is 3.14.6, so all backend checks used the project's Python 3.11 virtual environment. Node's bundled npm **11.13.0** installed the frontend after an older npm wrapper **10.2.0** failed dependency resolution.

## Recorded results

### Persistent proxy keys — 2026-11-29

Login now retrieves the existing active, unexpired proxy key and preserves its expiry. Logout clears browser state while leaving API integrations valid. Explicit regeneration still rejects the previous key. Keys have a SHA-256 authentication hash plus a Fernet-encrypted copy backed by a separate persistent server secret. Migration `0002` adds the nullable encrypted field without rewriting existing records.

Verification: **78 backend tests passed** (42.98 seconds), **28 frontend tests passed**, **1 real HTTP UI integration passed**, and the production frontend build passed. Coverage includes repeated login/logout, simultaneous first logins, manual regeneration, expiry/revocation, backend restart, legacy-key preservation/replacement, encrypted storage, wrong-secret/tampered/empty-ciphertext failures, and migration roundtrips. The real HTTP smoke check also passed against the isolated credential-free backend; no DeepSeek requests were made. Static correctness checks (`ruff --isolated --select E9,F63,F7,F82`), `pip check`, and credential hygiene passed. The broader lint check reports 15 pre-existing findings outside this change.

Applied migration `0002` to the local SQLite database after creating a backup in `backend/data/`. Account, key and usage row counts remained unchanged at 2, 7 and 2. `alembic check` reports no pending model changes. An existing hash-only key can be preserved by presenting it to a protected endpoint first; otherwise the first login replaces it once because its original value was never stored. Key expiry remains enforced.

### Registration CORS fix — 2026-11-29

The browser used `http://127.0.0.1:5173` while the backend allowed only `http://localhost:5173`. Reproduced on the running backend: localhost preflight returned 200, while 127.0.0.1 preflight returned 400 without an allow-origin header, causing the browser's `Failed to fetch` error.

Added both explicit local origins to settings, the environment example and the existing local `.env`, preserving the other configuration. The reloaded backend now returns 200 for both preflights and still rejects an unrelated origin with 400. A real registration validation request returns 422 with the correct allow-origin header; no test account was created in the developer's database. Network errors now show an actionable connection message, while AbortError remains unchanged.

Regression checks: targeted backend CORS/body/validation test **1 passed**; frontend suite **28 passed** (24.83 seconds); production build **passed** (10.88 seconds). The full backend suite was not rerun for this focused fix. Existing user-started servers were left running.

| Check | Actual command / working directory | Result |
|---|---|---|
| Backend automated suite | `backend: .\.venv\Scripts\python.exe -m pytest -q` | **67 passed, 0 failed, 0 skipped**, 31.08 seconds |
| Frontend component/API/SSE/CSP suite | `frontend: npm test` | **27 passed, 0 failed, 0 skipped**, 3 test files, 18.52 seconds |
| Real HTTP DOM integration | `frontend: npm run test:integration` with credential-free `python -m tests.integration_server` | **1 passed**, 10.09 seconds against the final backend |
| Frontend production build | `frontend: npm run build` | Passed; Vite 7.3.8; HTML 0.95 kB, CSS 22.46 kB, JS 456.98 kB (gzip JS 146.49 kB), 7.33 seconds |
| Migrations | `backend: python -m alembic upgrade head` | Passed against local SQLite |
| Migration/model parity | `backend: python -m alembic check` | No new upgrade operations detected |
| Migration roundtrip | `test_alembic_roundtrip_and_model_parity` | Upgrade → check → downgrade → upgrade passed on temporary SQLite |
| Real HTTP smoke | `backend: python scripts/local_smoke.py` against Uvicorn on 8000 | Passed health/docs/registration/login/profile/rotation/rejection/logout; no DeepSeek calls |
| Development frontend | `frontend: npm run dev` and HTTP GET localhost:5173 | HTTP 200; expected document title present |
| Served development CSP | HTTP HTML inspection + exact SHA-256 comparison | Policy precedes scripts; trusted React preamble hash is allowlisted; script unsafe-inline remains disabled |
| Postman artifacts | JSON parsing + JavaScript syntax compilation | 16 requests; scripts parse; exported password/key fields empty |
| Backend availability | Uvicorn startup and GET localhost:8000/health | Application startup complete; healthy database |
| Python static correctness subset | `python -m ruff check --isolated --select E9,F63,F7,F82 app tests` | Passed; not a full lint claim |
| Credential hygiene | `backend: python -m scripts.check_source_hygiene` | No configured company credential/API-key pattern in scanned source/build files; no company key configured |

All Python tests use isolated databases; upstream tests use HTTPX MockTransport. Real-socket streaming tests run Uvicorn on ephemeral loopback ports and a test-only mocked upstream stream, proving progressive delivery and cancellation without external traffic. The DOM integration sends real HTTP requests to FastAPI/temporary SQLite; it uses no Fetch mocks and no DeepSeek credential. It is not a full-browser layout or browser-policy test.

## Backend coverage

| Area | Implemented and verified evidence |
|---|---|
| Registration | Success, lowercase/trim normalization, duplicate username/email, invalid username/email/password/extra fields, concurrent duplicate insert, Argon2id storage, no password/hash response |
| Login | Correct and incorrect credentials, unknown/inactive accounts, generic failures, random key, hashed authentication plus encrypted storage, original 30-day expiry, same key across repeated/concurrent logins and restart, no-store headers |
| Authentication | Missing/invalid/malformed/expired/revoked keys, inactive user, valid profile, bearer challenge, proxy/upstream source distinction |
| Rotation/logout | Rotation rejects old key and accepts new key; concurrent rotations/logins preserve one active slot; insertion-failure rollback preserves old key; logout preserves the integration key; re-login returns that same key |
| Profile/usage | Per-user isolation, correct total/success/failure aggregates, preserved historical usage after rotation, no hash disclosure |
| Normal chat | Prompt conversion, full text history, configured model, sampling/thinking controls, original response bytes/statuses, upstream errors 401/402/429/503, company auth upstream, user key not forwarded |
| Validation/configuration | Exactly one prompt/messages, nonempty content, roles, model allowlist, unknown URL/header injection rejected, bounds, missing credentials returns genuine 503 |
| Upstream networking | Connect errors 502, read timeouts 504, no exception details, shared client and cleanup |
| Streaming | Original SSE/comment/framing/[DONE] preservation, pre-stream errors, read failure/timeout, missing marker, credential split across chunks, finalized usage, response/slot cleanup |
| Progressive delivery | Real loopback socket receives initial bytes before later delayed chunks |
| Client cancellation | Real socket disconnect after initial chunk closes upstream/releases slot/logs cancelled; disconnect before upstream headers cancels pending HTTP work and records 499/cancelled |
| Limits | Concurrent atomic request accounting, per-user isolation, rate rejection before upstream, Retry-After, limits survive rotation, bounded limiter capacity, generation slots, auth abuse limit, malformed JSON cannot bypass chat limits |
| Security | Credential reflections blocked, prompts/passwords/raw keys absent from metadata logs, sanitized validation/errors, explicit CORS, fixed official upstream, ordinary and chunked oversized bodies rejected |
| Database/health | Foreign keys enforced, WAL/busy timeout, migrations match models, healthy/unhealthy database, no billable health call, no infrastructure secrets |
| OpenAPI | HTTPBearer security scheme, documented JSON/SSE response types, Swagger/ReDoc accessible |

## Frontend coverage

| Area | Verified in automated DOM/service tests |
|---|---|
| Accounts | Protected-route redirection, registration input constraints, confirmation mismatch, successful registration/login transition, duplicate errors, generic invalid credentials, password visibility |
| Dashboard | Backend-derived profile/usage values, hidden/revealed key, clipboard API invocation, key rotation confirmation, replacement key in future auth headers and examples, server logout request |
| Chat | Normal response, contextual conversation payload, incremental SSE rendering before completion, Stop Generation, Clear Chat and unmount cancellation, retained partial output |
| SSE service | Events split across chunks, multiple events/chunk, CRLF splits, CR-only framing, multiline data, UTF-8 byte splits, empty deltas, reasoning separated from final content, completion marker, missing marker, truncated finish reason |
| Rendering | Markdown bold, highlighted code tokens, code-copy control, raw script removal and unsafe URL rejection |
| CSP configuration | Exact trusted preamble script hash, policy before scripts, configured HMR port, no production inline-script/HMR allowances |
| Auth errors | Expired/revoked proxy key clears state; upstream 401, 429, network and upstream failures do not; no automatic duplicate retries |
| Real HTTP integration | Registration, login, real profile, missing-config chat error, real usage totals, rotation, old-key rejection and logout to SQLite through FastAPI |

## Failures found and resolved

- Username lowercasing originally occurred after pattern matching; a before-validator now normalizes first.
- A host-level `DEBUG=release` variable prevented configuration loading; the recognized release value now means false, and public traces remain disabled.
- pytest-asyncio required an explicit function fixture-loop scope with warnings treated as errors.
- Older Windows npm failed peer resolution; the Node-bundled npm completed installation and produced the lockfile (audit reported zero vulnerabilities at that time).
- esbuild child-process creation was blocked by the execution sandbox; approved local test/build runs completed successfully.
- Username help text polluted the registration field's accessible name; explicit labeling/description fixed it.
- Real HTTP UI integration found registration/login sharing uncontrolled form state; separate keyed route elements now reset forms correctly.
- Final-CR SSE framing received an explicit parser fix and regression test.
- The final CSP review added exact trusted development-preamble hashes and moved the policy before injected scripts; Node-specific configuration tests run in a Node test environment rather than jsdom.

## Acceptance boundaries

**Implemented and tested locally:** all seven backend endpoints; account/key lifecycle; async SQLite schema/migrations; proxy validation/security/limits; transparent JSON and streaming behavior against test upstreams; usage accounting; four React pages; tested DOM interactions; compiled frontend; non-billable integration; documentation and importable Postman artifacts.

**Implemented, live verification pending:** actual DeepSeek account/model availability, real upstream JSON/SSE, billing/account errors and long-running upstream behavior. No company credential was supplied or used; no paid requests were made.

**Implemented, manual browser checks pending:** responsive visual layout, actual system clipboard permission behavior, keyboard/focus ergonomics, browser-enforced CORS/CSP, Swagger's interactive Authorize flow, and visual progressive rendering. Tools in this environment provide no browser automation/preview-control interface. DOM and HTTP checks are not claimed as real-browser visual checks.

**Artifacts validated without running their GUI:** Postman collection/environment JSON and scripts are provided; collection execution in the Postman GUI was not performed. Swagger's generated security schema and HTTP pages were tested; manual progressive SSE display is not assumed.

**Not implemented because outside requested core scope:** administrative tools, password recovery/email verification, billing/spend controls, retention/reconciliation jobs, media/tool execution, other database-driver validation and distributed rate limiting. Single-worker usage and crash-left pending records are documented.

**Deployment status: Out of current scope — deployment will be performed manually by the developer later.** No Docker, Nginx, HTTPS/SSL, systemd, cloud, SSH, CI/CD, remote repository push or server deployment was performed.
