# DeepSeek Proxy API — Project Audit Report

Audit date: **2026-11-29, Asia/Calcutta**. Scope: functional testing, security review and original-requirement verification. **No application source, existing documentation, configuration or environment file was modified.** Audit writes targeted isolated databases only; concurrent activity in the existing running database is documented in section 11. This is the only new project report. Temporary harnesses, databases, build output and test evidence were kept outside the project.

## 1. Executive summary

The local application works through registration, login, key display/copy/regeneration, authenticated profile/usage, normal chat, client-managed conversation, incremental streaming, cancellation and logout. Two small live DeepSeek calls succeeded. The actual Edge browser workflow passed all 16 finalized checks, including responsive layouts and clipboard operations.

The existing suites pass, but the audit found **four reproducible functional/observability defects**, represented by **seven failing additional tests**: duplicate streaming Content-Type headers, incorrect OpenAPI upstream-error schemas, SSE completion-accounting edge cases, and missing safe audit events for unauthorized requests. Two additional findings document differences from the original key-security requirements, and one records lint debt.

The owner subsequently requested a stable key across login/logout. That current behavior passes. The original specification separately required hash-only storage and revoking logout; current recoverable encrypted storage and non-revoking logout differ from those original criteria. These are recorded as specification variances, rather than treating requested key persistence as a regression.

**No Critical or High finding was reproduced in this scoped audit.** This is not a production security certification. Local demo: **READY WITH MINOR ISSUES**. Senior review/final acceptance: **NOT READY** until the protocol/documentation defects and security-contract differences are addressed or explicitly accepted. Production: **NOT READY**; deployment and HTTPS remain explicitly deferred.

## 2. Existing project architecture

| Layer | Implementation and responsibilities |
|---|---|
| Frontend | React 19.3.1, Vite 7.3.8, React Router, AuthContext, dashboard and chat pages, Fetch/ReadableStream/AbortController, safe Markdown and syntax highlighting |
| HTTP/API | FastAPI 0.165.0, Uvicorn 0.55.0, seven async endpoints, reusable HTTPBearer/Depends authentication |
| Middleware | Request IDs, bounded incoming bodies, early authenticated chat admission, rate accounting, sanitized errors and usage finalization |
| Services | Argon2id account authentication, opaque proxy keys, HTTPX upstream connection/response/SSE handling |
| Persistence | SQLAlchemy 2.0.58 async ORM, aiosqlite/SQLite, users/api_keys/request_logs, UTC types, Alembic revisions 0001 and 0002 |
| Limits | Single-process sliding 60-second windows, separate auth abuse limit, per-user concurrent generation slots |
| Key retrieval | SHA-256 authentication hashes plus Fernet-encrypted copies; persistent encryption secret supplied by configuration or a separate local key file |
| Provider | Shared HTTPX 0.29.0 AsyncClient; official fixed HTTPS destination; company credential remains backend-side |

The browser and external clients use the same proxy bearer key. Browser authentication/history stays in React memory. Conversation history is supplied by the client; server-side conversation persistence was not required. Request logs contain metadata, not prompt/answer text. SQLAlchemy repositories separate account/key transactions from network generation.

## 3. Original requirement compliance matrix

Original source located: **“PROJECT: Complete DeepSeek Proxy API with Secure Authentication, API Key Management and Web Frontend”**, the prior 2,546-line project attachment at:
C:/Users/Dell/.codex/attachments/63c887f1-74b8-4d38-a774-2e6d7fc326c7/Pasted text.txt.

The matrix was prepared **before execution** in this report. It tracks 70 original acceptance-checklist entries, 16 additional original obligations, and one explicitly deferred deployment row: **87 tracked rows**. Some obligations overlap at feature level; this percentage measures checklist verification, not independent product features. Original-source line numbers are retained for traceability. The latest owner's stable-key instruction is evaluated alongside the original contract.

PASS means successfully tested within the scope and limits stated here. PARTIAL includes incomplete behavior or coverage; unverified sub-scenarios are not silently treated as tested. “Implemented” includes source review; “Tested” identifies execution. The original-only FAIL rows do not instruct a rollback of the owner's newer request.

| ID | Original requirement | Source line | Implemented | Tested | Status | Evidence |
|---|---|---:|---|---|---|---|
| R01 | FastAPI application runs successfully. | 2244 | Yes | Yes | **PASS** | Uvicorn startup; seven async routes; SQLite FK/WAL/busy-timeout tests; Alembic roundtrip and seeded legacy upgrade. |
| R02 | All route handlers are asynchronous. | 2245 | Yes | Yes | **PASS** | Uvicorn startup; seven async routes; SQLite FK/WAL/busy-timeout tests; Alembic roundtrip and seeded legacy upgrade. |
| R03 | SQLAlchemy async database integration works. | 2246 | Yes | Yes | **PASS** | Uvicorn startup; seven async routes; SQLite FK/WAL/busy-timeout tests; Alembic roundtrip and seeded legacy upgrade. |
| R04 | SQLite database migrations work. | 2247 | Yes | Yes | **PASS** | Uvicorn startup; seven async routes; SQLite FK/WAL/busy-timeout tests; Alembic roundtrip and seeded legacy upgrade. |
| R05 | Registration works. | 2248 | Yes | Yes | **PASS** | 78-case backend suite: normalized registration, generic login failures, Argon2id, secrets.token_urlsafe(32); browser workflow. |
| R06 | Login works. | 2249 | Yes | Yes | **PASS** | 78-case backend suite: normalized registration, generic login failures, Argon2id, secrets.token_urlsafe(32); browser workflow. |
| R07 | Passwords are securely hashed. | 2250 | Yes | Yes | **PASS** | 78-case backend suite: normalized registration, generic login failures, Argon2id, secrets.token_urlsafe(32); browser workflow. |
| R08 | Secure random proxy keys are generated. | 2251 | Yes | Yes | **PASS** | 78-case backend suite: normalized registration, generic login failures, Argon2id, secrets.token_urlsafe(32); browser workflow. |
| R09 | Only API key hashes are stored. | 2252 | Different policy | Yes | **FAIL** | AUD-05: authentication hashes plus a recoverable encrypted key copy; violates original hash-only criterion. Supports later stable-key request. |
| R10 | Key expiration works. | 2253 | Yes | Yes | **PASS** | test_auth and test_persistent_keys: expiry/revocation rejection, unique active slot, regeneration, rollback, concurrent logins/rotations. |
| R11 | Missing keys are rejected. | 2254 | Yes | Yes | **PASS** | test_auth and test_persistent_keys: expiry/revocation rejection, unique active slot, regeneration, rollback, concurrent logins/rotations. |
| R12 | Invalid keys are rejected. | 2255 | Yes | Yes | **PASS** | test_auth and test_persistent_keys: expiry/revocation rejection, unique active slot, regeneration, rollback, concurrent logins/rotations. |
| R13 | Expired keys are rejected. | 2256 | Yes | Yes | **PASS** | test_auth and test_persistent_keys: expiry/revocation rejection, unique active slot, regeneration, rollback, concurrent logins/rotations. |
| R14 | Revoked keys are rejected. | 2257 | Yes | Yes | **PASS** | test_auth and test_persistent_keys: expiry/revocation rejection, unique active slot, regeneration, rollback, concurrent logins/rotations. |
| R15 | Key regeneration works. | 2258 | Yes | Yes | **PASS** | test_auth and test_persistent_keys: expiry/revocation rejection, unique active slot, regeneration, rollback, concurrent logins/rotations. |
| R16 | Old keys are rejected immediately after rotation. | 2259 | Yes | Yes | **PASS** | test_auth and test_persistent_keys: expiry/revocation rejection, unique active slot, regeneration, rollback, concurrent logins/rotations. |
| R17 | Logout revokes the key. | 2260 | Different policy | Yes | **FAIL** | AUD-06: logout returns 200 and that integration key still authenticates; deliberate current stable-key policy differs from original revocation criterion. |
| R18 | Profile retrieval works. | 2261 | Yes | Yes | **PASS** | Profile and request-log assertions; real health 200 and isolated database-failure health 503. |
| R19 | Usage statistics are accurate. | 2262 | Yes | Yes | **PARTIAL** | Normal usage arithmetic passes; AUD-03 reproduces valid CR-only SSE counted failed and incomplete SSE counted successful. |
| R20 | Health check works. | 2263 | Yes | Yes | **PASS** | Profile and request-log assertions; real health 200 and isolated database-failure health 503. |
| R21 | Simple prompts are supported. | 2267 | Yes | Yes | **PASS** | test_chat plus two real DeepSeek calls; original statuses/bodies/SSE bytes preserved. AUD-01/02 qualify headers/documentation. |
| R22 | Full conversation messages are supported. | 2268 | Yes | Yes | **PASS** | test_chat plus two real DeepSeek calls; original statuses/bodies/SSE bytes preserved. AUD-01/02 qualify headers/documentation. |
| R23 | Normal responses work. | 2269 | Yes | Yes | **PASS** | test_chat plus two real DeepSeek calls; original statuses/bodies/SSE bytes preserved. AUD-01/02 qualify headers/documentation. |
| R24 | Streaming responses work. | 2270 | Yes | Yes | **PARTIAL** | Real provider/body streaming and browser incremental output pass, but successful SSE responses have duplicate Content-Type headers (AUD-01). |
| R25 | Upstream HTTP status codes are preserved. | 2271 | Yes | Yes | **PASS** | test_chat plus two real DeepSeek calls; original statuses/bodies/SSE bytes preserved. AUD-01/02 qualify headers/documentation. |
| R26 | Upstream response bodies are preserved. | 2272 | Yes | Yes | **PASS** | test_chat plus two real DeepSeek calls; original statuses/bodies/SSE bytes preserved. AUD-01/02 qualify headers/documentation. |
| R27 | Upstream SSE events are preserved. | 2273 | Yes | Yes | **PASS** | test_chat plus two real DeepSeek calls; original statuses/bodies/SSE bytes preserved. AUD-01/02 qualify headers/documentation. |
| R28 | Upstream errors are handled correctly. | 2274 | Yes | Yes | **PASS** | test_chat plus two real DeepSeek calls; original statuses/bodies/SSE bytes preserved. AUD-01/02 qualify headers/documentation. |
| R29 | Connection failures are handled. | 2275 | Yes | Yes | **PASS** | Mocked ConnectError/ReadTimeout; real Uvicorn socket progression and disconnect tests, including disconnect before headers. |
| R30 | Timeouts are handled. | 2276 | Yes | Yes | **PASS** | Mocked ConnectError/ReadTimeout; real Uvicorn socket progression and disconnect tests, including disconnect before headers. |
| R31 | Cancellation closes upstream connections. | 2277 | Yes | Yes | **PASS** | Mocked ConnectError/ReadTimeout; real Uvicorn socket progression and disconnect tests, including disconnect before headers. |
| R32 | Company DeepSeek key is never exposed. | 2281 | Yes | Yes | **PASS** | test_security_and_limits; source/build/configured-key scan; metadata-only logs and no real credential in existing npm logs/databases. |
| R33 | Prompt text is never logged. | 2282 | Yes | Yes | **PASS** | test_security_and_limits; source/build/configured-key scan; metadata-only logs and no real credential in existing npm logs/databases. |
| R34 | Passwords are never logged. | 2283 | Yes | Yes | **PASS** | test_security_and_limits; source/build/configured-key scan; metadata-only logs and no real credential in existing npm logs/databases. |
| R35 | Raw authentication keys are never logged. | 2284 | Yes | Yes | **PASS** | test_security_and_limits; source/build/configured-key scan; metadata-only logs and no real credential in existing npm logs/databases. |
| R36 | User data remains isolated. | 2285 | Yes | Yes | **PASS** | Cross-user ownership test; concurrent rate tests; simulated 60-second reset; re-login/rotation bypass rejection; body-size and CORS tests. |
| R37 | Rate limiting works. | 2286 | Yes | Yes | **PASS** | Cross-user ownership test; concurrent rate tests; simulated 60-second reset; re-login/rotation bypass rejection; body-size and CORS tests. |
| R38 | Rate limiting cannot be bypassed by key regeneration. | 2287 | Yes | Yes | **PASS** | Cross-user ownership test; concurrent rate tests; simulated 60-second reset; re-login/rotation bypass rejection; body-size and CORS tests. |
| R39 | CORS is properly restricted. | 2288 | Yes | Yes | **PASS** | Cross-user ownership test; concurrent rate tests; simulated 60-second reset; re-login/rotation bypass rejection; body-size and CORS tests. |
| R40 | Request validation works. | 2289 | Yes | Yes | **PASS** | Cross-user ownership test; concurrent rate tests; simulated 60-second reset; re-login/rotation bypass rejection; body-size and CORS tests. |
| R41 | Resource limits work. | 2290 | Yes | Yes | **PASS** | Cross-user ownership test; concurrent rate tests; simulated 60-second reset; re-login/rotation bypass rejection; body-size and CORS tests. |
| R42 | Registration page works. | 2294 | Yes | Yes | **PASS** | 16 real Edge browser checks and 28 frontend tests; actual clipboard; ordered context; incremental stream; stop/clear; 1440/768/390 viewports. |
| R43 | Login page works. | 2295 | Yes | Yes | **PASS** | 16 real Edge browser checks and 28 frontend tests; actual clipboard; ordered context; incremental stream; stop/clear; 1440/768/390 viewports. |
| R44 | Dashboard works. | 2296 | Yes | Yes | **PASS** | 16 real Edge browser checks and 28 frontend tests; actual clipboard; ordered context; incremental stream; stop/clear; 1440/768/390 viewports. |
| R45 | API key display works. | 2297 | Yes | Yes | **PASS** | 16 real Edge browser checks and 28 frontend tests; actual clipboard; ordered context; incremental stream; stop/clear; 1440/768/390 viewports. |
| R46 | API key copy works. | 2298 | Yes | Yes | **PASS** | 16 real Edge browser checks and 28 frontend tests; actual clipboard; ordered context; incremental stream; stop/clear; 1440/768/390 viewports. |
| R47 | Key regeneration works. | 2299 | Yes | Yes | **PASS** | 16 real Edge browser checks and 28 frontend tests; actual clipboard; ordered context; incremental stream; stop/clear; 1440/768/390 viewports. |
| R48 | Expiry date is displayed. | 2300 | Yes | Yes | **PASS** | 16 real Edge browser checks and 28 frontend tests; actual clipboard; ordered context; incremental stream; stop/clear; 1440/768/390 viewports. |
| R49 | Usage statistics are displayed. | 2301 | Yes | Yes | **PASS** | 16 real Edge browser checks and 28 frontend tests; actual clipboard; ordered context; incremental stream; stop/clear; 1440/768/390 viewports. |
| R50 | Dynamic API usage examples work. | 2302 | Yes | Yes | **PASS** | 16 real Edge browser checks and 28 frontend tests; actual clipboard; ordered context; incremental stream; stop/clear; 1440/768/390 viewports. |
| R51 | Chat page works. | 2303 | Yes | Yes | **PASS** | 16 real Edge browser checks and 28 frontend tests; actual clipboard; ordered context; incremental stream; stop/clear; 1440/768/390 viewports. |
| R52 | Streaming text appears incrementally. | 2304 | Yes | Yes | **PASS** | 16 real Edge browser checks and 28 frontend tests; actual clipboard; ordered context; incremental stream; stop/clear; 1440/768/390 viewports. |
| R53 | Contextual conversation works. | 2305 | Yes | Yes | **PASS** | 16 real Edge browser checks and 28 frontend tests; actual clipboard; ordered context; incremental stream; stop/clear; 1440/768/390 viewports. |
| R54 | Stop Generation works. | 2306 | Yes | Yes | **PASS** | 16 real Edge browser checks and 28 frontend tests; actual clipboard; ordered context; incremental stream; stop/clear; 1440/768/390 viewports. |
| R55 | Clear Chat works. | 2307 | Yes | Yes | **PASS** | 16 real Edge browser checks and 28 frontend tests; actual clipboard; ordered context; incremental stream; stop/clear; 1440/768/390 viewports. |
| R56 | Markdown rendering works. | 2308 | Yes | Yes | **PASS** | 16 real Edge browser checks and 28 frontend tests; actual clipboard; ordered context; incremental stream; stop/clear; 1440/768/390 viewports. |
| R57 | Code highlighting works. | 2309 | Yes | Yes | **PASS** | 16 real Edge browser checks and 28 frontend tests; actual clipboard; ordered context; incremental stream; stop/clear; 1440/768/390 viewports. |
| R58 | Logout works. | 2310 | Yes | Yes | **PASS** | 16 real Edge browser checks and 28 frontend tests; actual clipboard; ordered context; incremental stream; stop/clear; 1440/768/390 viewports. |
| R59 | Expired key handling works. | 2311 | Yes | Yes | **PASS** | 16 real Edge browser checks and 28 frontend tests; actual clipboard; ordered context; incremental stream; stop/clear; 1440/768/390 viewports. |
| R60 | Mobile layout works. | 2312 | Yes | Yes | **PASS** | 16 real Edge browser checks and 28 frontend tests; actual clipboard; ordered context; incremental stream; stop/clear; 1440/768/390 viewports. |
| R61 | Swagger documentation is complete. | 2316 | Yes | Yes | **PARTIAL** | All seven endpoints/Authorize available; upstream 401/429/503 bodies fail their declared proxy-only response schema (AUD-02). |
| R62 | Swagger Authorize works. | 2317 | Yes | Yes | **PASS** | OpenAPI and docs HTTP 200; HTTPBearer security scheme; actual Swagger UI Authorize + Execute profile returned 200. |
| R63 | Postman collection is complete. | 2318 | Yes | Yes | **PASS** | All 16 Postman requests and their 24 assertions executed with an equivalent HTTP/script runner on isolated backends. |
| R64 | README is complete. | 2319 | Yes | Yes | **PASS** | README setup reviewed and local startup/build exercised; examples have blank secrets and frontend-only VITE configuration. |
| R65 | Environment examples are complete. | 2320 | Yes | Yes | **PASS** | README setup reviewed and local startup/build exercised; examples have blank secrets and frontend-only VITE configuration. |
| R66 | Backend automated tests pass. | 2321 | Yes | Yes | **PASS** | Existing backend suite: 78 passed, no failures/errors/skips; pytest.xml. |
| R67 | Frontend tests pass where applicable. | 2322 | Yes | Yes | **PASS** | Existing frontend suite: 28 passed across 3 files; vitest.xml. |
| R68 | Frontend production build succeeds. | 2323 | Yes | Yes | **PASS** | Vite 7.3.8 production build succeeded in temporary output directory, 5.86 seconds. |
| R69 | Local integration is verified. | 2324 | Yes | Yes | **PASS** | Real-HTTP DOM integration 1 passed; Edge browser workflow 16 passed; live JSON/contextual SSE 2 passed. |
| R70 | Actual test results are documented. | 2325 | Yes | Yes | **PASS** | This report contains current executed evidence and distinguishes static, mocked, real HTTP, browser and live-provider checks. |
| R71 | Unique accounts and race-safe normalized registration | 410 | Yes | Yes | **PASS** | Unique DB constraints, transactional user-row lock, one active slot, duplicate races, rollback, forged user-id rejection and cross-user isolation. |
| R72 | Configurable expiry, key uniqueness and one active key per user | 435 | Yes | Yes | **PASS** | Unique DB constraints, transactional user-row lock, one active slot, duplicate races, rollback, forged user-id rejection and cross-user isolation. |
| R73 | Transactional rotation rollback and concurrent logins | 701 | Yes | Yes | **PASS** | Unique DB constraints, transactional user-row lock, one active slot, duplicate races, rollback, forged user-id rejection and cross-user isolation. |
| R74 | Reusable HTTPBearer/Depends authorization and ownership | 718 | Yes | Yes | **PASS** | Unique DB constraints, transactional user-row lock, one active slot, duplicate races, rollback, forged user-id rejection and cross-user isolation. |
| R75 | Client-managed context ordering and validation | 955 | Yes | Yes | **PASS** | Ordered system/user/assistant/user payload verified; browser turn history and clearing verified; real provider recalled the fixture name. |
| R76 | Verified models and generation parameters against current official documentation | 533 | Yes | Yes | **PARTIAL** | Official documentation matches model allowlist/parameters. Flash tested live; Pro configured via mocked transport only. |
| R77 | HTTPX pooling, TLS, no redirects/retries, configurable timeouts | 1000 | Yes | Yes | **PASS** | Source: shared lifespan AsyncClient, TLS defaults, trust_env=False, no redirects/retries, four timeouts; live cleanup and test-stream closures. |
| R78 | Metadata-only usage including failures, rejections, cancellation and pending | 1178 | Yes | Yes | **PARTIAL** | Authenticated success/failure/rejection/cancellation metadata passes; SSE edge accounting and unauthenticated rejection events are incomplete (AUD-03/04). |
| R79 | Auth abuse protection; user rate and concurrency accounting | 1154 | Yes | Yes | **PASS** | Metadata/usage, rate rejection, cancellation and pending tested; AUD-03/04 qualify completeness. Window reset and re-login non-bypass verified. |
| R80 | Safe Markdown, CSP, browser credentials and auth-error distinction | 1274 | Yes | Yes | **PASS** | Actual Edge Markdown/XSS/remote-image checks, served CSP and unit error-origin tests; no localStorage/sessionStorage credentials. |
| R81 | Environment secret-safe types and missing-key behavior | 547 | Yes | Yes | **PASS** | Settings load succeeded with masked secret types; debug False; configured-key presence checked without printing it; missing-key 503 tested. |
| R82 | No secret exposure in artifacts, logs, examples or Git history | 1251 | Yes | Yes | **PARTIAL** | No configured company key in source/build/npm logs/databases. No .git directory or history available to audit. |
| R83 | Async database, UTC, constraints, indexes and restart persistence | 378 | Yes | Yes | **PASS** | SQLite constraints/UTC/WAL/FK/busy-timeout; model/migration parity; seeded 0001-to-0002 preservation and backend restart tests. |
| R84 | Frontend validation, disabled/loading/error states and duplicate prevention | 1420 | Yes | Yes | **PASS** | Forms, generic errors, pending controls, confirmation, cancellation and chat duplicate-send guard covered by browser/component tests. |
| R85 | Bounded resources; no transaction held through generation | 1766 | Yes | Yes | **PASS** | Six local load scenarios: no residual generation slots or checked-out DB connections; all 20 concurrent fixture streams closed. |
| R86 | Safe health/database failures and sanitized internal errors | 1301 | Yes | Yes | **PASS** | Isolated real SQLite connection failure: health 503, protected route 500, sanitized response without path/SQL exception details. |
| R87 | Staging deployment and HTTPS (explicitly deferred) | 30 | No; excluded | No | **DEFERRED** | Original scope explicitly excludes staging, HTTPS, deployment and remote Git operations. |

## 4. Application startup results

Host: Windows/PowerShell. Python **3.11.5**, Node **24.17.0**, active npm **10.2.0**. Installed application dependencies were used; pip check found no broken requirements and npm ls reported the expected installed frontend dependencies. A fresh dependency installation was not performed.

Effective backend settings loaded successfully. Debug was False; the company credential was present, but its value was never printed. Defaults checked: Flash model, 30 chat requests/minute, 10 auth attempts/minute, explicit localhost/127.0.0.1 origins, 1 MiB request-body limit. Only isolated runtime settings were changed, through process/test configuration, with temporary SQLite and encryption files.

| Check | Actual result |
|---|---|
| Credential-free backend startup | Uvicorn started on 127.0.0.1:8001 with temporary SQLite |
| Migrated mock upstream backend | Audit-only runtime on 8001 ran Alembic before serving; production code was imported unchanged |
| Rate-limit fixture | Separate temporary backend on 8003, no company credential, one request/minute |
| Default frontend startup | Port 5173 was occupied; the existing listener was left untouched |
| Audit frontend | Vite started on 127.0.0.1:5174, pointing only at the isolated backend |
| Database connectivity | Health 200; migrations/model parity and FK/WAL settings passed in isolated databases |
| API docs | /docs, /redoc and /openapi.json all returned 200 |
| Routes | All seven required endpoint/method combinations registered |
| Build | Temporary production output succeeded in 5.86 s; JS 457.17 kB, gzip 146.58 kB |
| Lifecycle | Lifespan and server execution completed in tests; stream closures and pool/slot cleanup were asserted |

Warnings/errors recorded: the occupied 5173 port; Vite's expected warning that the temporary output directory is outside the project and will not be emptied; pytest-asyncio's unset default fixture-loop-scope warning when running the external audit file outside the repository's pytest configuration. None was hidden or treated as an application functional failure. The application's own pytest configuration already sets the loop scope.

## 5. API testing results

| Endpoint | Execution and observed behavior |
|---|---|
| POST /api/v1/auth/register | 201 valid account; 409 duplicates; 422 invalid/missing fields; normalized identities; safe response |
| POST /api/v1/auth/login | 200 valid credentials; generic 401 wrong/unknown/inactive user; 422 missing fields; 429 abuse protection; same current key returned |
| POST /api/v1/auth/regenerate-key | New key returned, no-store, old key subsequently 401; atomic races/rollback verified |
| POST /api/v1/auth/logout | 200, browser state clears; integration key stays valid under current behavior; original-contract variance AUD-06 |
| GET /api/v1/users/me | Correct authenticated user/profile/usage; missing/invalid/expired/revoked credentials 401; forged query user ID cannot change ownership |
| POST /api/v1/chat/completions | Prompt and full messages accepted; malformed/boundary requests rejected; live JSON and SSE 200; rate/body/concurrency controls exercised |
| GET /health | 200 with connected SQLite; actual isolated SQLite connection failure returns safe 503 |

Controlled upstream 400, 401, 402, 429, 500, 502, 503 and 504 responses retained their status/body, using fixtures rather than external fault injection. JSON validation gives sanitized 422, incoming size rejection 413, transport ConnectError 502 and ReadTimeout 504. Invalid upstream streaming media type returns sanitized 502 and releases admission slots.

## 6. Authentication testing results

Executed positive/negative registration and login paths, case/whitespace normalization, concurrent duplicate registration, password bounds, missing fields, inactive accounts, wrong passwords and unknown users. Stored password hashes were Argon2id and differed from plaintext. Password/key hashes were absent from public responses. Argon2 work is offloaded through AnyIO worker threads; a dummy hash is verified for unknown accounts.

All protected endpoints derive ownership from the validated authentication context. Tests rejected missing, malformed, invalid, expired and revoked keys. Cross-user query/body manipulation did not grant access. An SQL-injection-shaped login value was rejected by validation; repositories use bound SQLAlchemy expressions. Browser navigation to a protected page without session state redirected to login.

## 7. Proxy API key lifecycle results

Keys have 256 random bits from secrets.token_urlsafe(32), plus the configured prefix. Different users received different keys. SHA-256 hashes authenticate them; active slot uniqueness and transactional user-row locking prevent multiple active keys under concurrent first logins/regeneration. Failed replacement insertion preserves the old key. Regeneration invalidates the previous key and changes browser examples/future headers. Expiry remains enforced and login does not extend an unexpired key's expiry.

Repeated login/logout and backend restart returned the same active key. The current key stays usable by API integrations after browser sign-out. Legacy hash-only keys are preserved if presented for authentication first; otherwise an unrecoverable legacy key is replaced once. Wrong encryption secrets, tampered ciphertext and empty ciphertext cause safe login failure without silently replacing a still-valid key.

**Original-contract differences:** original sections 8.2/12/14 required hash-only storage and return-once keys; section 15 required server-side logout revocation. Current encrypted retrieval and non-revoking logout support the later persistence request but differ from those security criteria. See AUD-05/06. No plaintext key was found stored by the application; encryption is recoverable storage, not hash-only storage.

## 8. DeepSeek integration results

Official documentation was rechecked during this audit. The configured official HTTPS endpoint, bearer authorization, Flash/Pro model allowlist, generation controls and data-only SSE completion protocol match the documented text-chat subset. The application deliberately does not claim support for the provider's full media/tools API surface. [DeepSeek first-call documentation](https://api-docs.deepseek.com/), [chat-completion reference](https://api-docs.deepseek.com/api/create-chat-completion/).

Exactly **two** live upstream requests were made with the configured backend credential. Each capped output at **32 tokens**, with thinking disabled; no automatic retry or paid load test was performed.

| Live check | Actual result |
|---|---|
| Normal chat | HTTP 200 from DeepSeek, Flash model; 625 ms; fixture name acknowledged |
| Normal usage metadata | 23 prompt tokens, 9 completion tokens, 32 total tokens; preserved |
| Contextual streaming follow-up | HTTP 200; 438 ms; fixture name recalled from supplied prior turns; completion marker received |
| Transparency and cleanup | Captured upstream body hash matched returned bytes for both responses; upstream streams closed |
| Streaming header | Duplicate Content-Type values observed in the real response; AUD-01 |

Thinking/parameter behavior was compared with the official guide. Pro was verified through configured/mock request forwarding, not through a live Pro call. Tools, media, all combinations of provider parameters, and all live provider error conditions were not tested. [Thinking and multi-turn guidance](https://api-docs.deepseek.com/guides/thinking_mode/), [provider error definitions](https://api-docs.deepseek.com/quick_start/error_codes/).

The live calls used an in-process ASGI downstream client, which buffers the response; their one received downstream chunk is **not** used as evidence of incremental socket delivery. Incremental delivery is established separately by real Uvicorn socket tests and the browser fixture stream.

## 9. Conversation and streaming results

Client-managed history satisfies original section 17.2. Tests verified system/user/assistant/user ordering, forwarding all turns, separate users, empty/invalid histories, message-count bounds and reset after Clear Chat. The live follow-up correctly recalled the fixture name.

Existing real-socket tests verified that initial bytes arrived before delayed later chunks, cancellation closed upstream work, and disconnect before upstream headers stopped the pending request. Browser testing observed partial text while the conversation was still busy, followed by later text. Stop Generation retained partial text and marked the answer cancelled.

Original SSE bytes and completion markers passed through unchanged. All 20 streams in the concurrent fixture scenario closed, with no residual generation slots. Two completion-observer edge cases failed: valid CR-only event boundaries were marked interrupted, while a DONE line lacking a terminating blank event line was marked completed. Body pass-through still worked. The observer disagrees with SSE event framing; see AUD-03 and the [WHATWG SSE parsing specification](https://html.spec.whatwg.org/multipage/server-sent-events.html#parsing-an-event-stream).

## 10. Frontend testing results

The existing Vitest suite passed **28 tests**. The real-HTTP DOM integration passed **1 test**. Actual headless **Edge 158.0.4370.45** passed all **16 finalized browser scenarios**:

1. Protected-route redirect and required-field validation.
2. Registration, incorrect-password feedback, login and backend-derived dashboard.
3. Key reveal, expiry and actual clipboard copy.
4. Normal chat and ordered multi-turn context.
5. Partial streaming text before completion; pending composer controls.
6. Stop Generation and retained partial text.
7. Clear Chat and subsequent one-message history.
8. Markdown bold, highlighted code, blocked raw script/unsafe URL and hidden remote image.
9. Desktop/tablet/mobile widths of 1440, 768 and 390 pixels without horizontal page overflow.
10. Regeneration, old-key rejection, sign-out, same-key re-login and memory-only state after refresh.
11. No application runtime exceptions during the finalized workflow.

The browser scenarios are grouped in the human-readable list above; the evidence file records all 16 individual cases. Actual screenshots at desktop/mobile widths were inspected. These are emulated viewports, not physical iOS/Android or cross-browser certification. Clipboard permission was granted to the temporary audit origin.

The browser used an isolated mocked provider; its AI text is a deterministic test fixture, not claimed to be live model output. Live provider behavior was checked separately. Component tests cover error-origin distinction and network/429 behavior. Browser storage contained no localStorage/sessionStorage credential state. The configured company key was absent from authored frontend files and the temporary built bundle.

## 11. Database verification results

All migration, destructive, expiry, revocation, restart and fault tests used temporary databases. No audit migration, test-user registration or chat request targeted the developer's existing database. All 81 pre-existing non-SQLite files in the baseline (including source, documentation, configuration and key file) remained byte-identical. The three existing SQLite database/WAL/SHM files changed after an earlier successful baseline comparison. A copy-only inspection found three request-log records since audit start and one previously existing key used, but no audit-prefixed fixture users or newly created users/keys. This is consistent with concurrent activity in the already-running application; the writer was not independently attributed. Bit-for-bit preservation of the active database cannot be claimed. No rollback/restoration was attempted; the diagnostic copy was deleted after inspection.

Verified: unique username/email/key hashes, foreign-key enforcement, WAL, 10-second busy timeout, UTC-aware model values, one active key slot, user/key/log ownership, indexed usage aggregation and transaction rollback. Metadata models contain no prompt/answer/authorization/password fields in request_logs.

Existing Alembic tests upgraded, checked model parity, downgraded and upgraded again. A separate audit test seeded legacy user/key records at revision 0001, upgraded to 0002, checked model parity, and verified existing key fields were preserved with a nullable encrypted-copy field. Restart tests recovered the same active key and original expiry from persisted database/encryption state.

Usage records are authoritative; total equals successful + failed + pending. Original requirements do not require model names/token counts in the database log schema, so their absence is not classified as a missing feature. Upstream token usage is preserved in API responses. Other database engines were not executed.

## 12. Security findings

| Area | Evidence-based result |
|---|---|
| Company credential | Backend-only configuration; not printed; no configured key found in source, temporary bundle, existing npm logs or database files |
| Passwords | Argon2id, off-thread verification, generic failures; no plaintext storage or response/hash exposure observed |
| API keys | Secure random, hash-validated, expiry/revocation/ownership checks; recoverable encrypted storage is an original-policy variance |
| Access control | Cross-user and forged-ID tests passed; no authentication bypass reproduced |
| SQL injection/SSRF | Bound ORM queries; tested invalid identity input; fixed official destination; client URL/header overrides rejected |
| Browser/XSS/CSRF | Safe Markdown/CSP tests and actual browser injection checks; bearer headers with no cookie credentials reduce classic cookie-based CSRF exposure |
| CORS/body/timeouts | Explicit allowed origins, disallowed-origin rejection, incoming size bounds and configured transport timeouts |
| Errors/logging | Sensitive input/exception details sanitized; unauthorized-attempt observability gap remains (AUD-04) |
| Frontend file serving | Backend .env filesystem request denied with 403; /.env returned the SPA fallback without the company key |
| Dependencies | npm audit reported 0 advisories; OSV checked all 42 locked Python package versions and returned none |
| Git history | No .git directory available; historical commits/remote repositories could not be inspected |

The Python dependency check queried the public [OSV vulnerability database](https://osv.dev/) by package/version without sending secrets; npm used its public audit endpoint. No advisories at this snapshot is not proof that dependencies or the application have no vulnerabilities.

Confirmed severity totals for the seven findings: **Critical 0, High 0, Medium 4, Low 3**. The two policy-variance findings are not claims of a newly exploited access-control vulnerability. No destructive tests were performed against external systems.

## 13. Performance and concurrency results

Controlled local tests used mocked upstream responses and temporary SQLite, with synthetic 25 ms normal delays. Timings include application validation/authentication/SQLite work but use **ASGI in-process transport**, not an external network benchmark. For capacity scenarios, limits were raised only in test settings. A separate scenario retained a three-generation cap.

| Scenario | Requests | 2xx | 429 | Avg ms | P95 ms | Requests/s | CPU seconds | RSS before/after MiB | Open DB checkouts after |
|---|---:|---:|---:|---:|---:|---:|---:|---|---:|
| normal-1 | 1 | 1 | 0 | 65.56 | 65.56 | 15.23 | 0.0000 | 77.65 / 77.98 | 0 |
| normal-5 | 5 | 5 | 0 | 120.44 | 156.83 | 31.53 | 0.0469 | 78.36 / 79.49 | 0 |
| normal-10 | 10 | 10 | 0 | 210.35 | 372.83 | 26.47 | 0.1094 | 79.51 / 81.18 | 0 |
| normal-20 | 20 | 20 | 0 | 415.22 | 720.63 | 24.27 | 0.2656 | 79.76 / 82.83 | 0 |
| admission-20 | 20 | 8 | 12 | 402.59 | 921.86 | 20.97 | 0.2188 | 80.97 / 83.43 | 0 |
| stream-20 | 20 | 20 | 0 | 464.74 | 859.37 | 19.34 | 0.2812 | 81.74 / 84.12 | 0 |

All six scenarios passed their assertions. No unexpected HTTP failures were observed. Admission capped the observed upstream concurrency at three and rejected 12 of 20 attempted requests with 429; some admitted requests finished while later requests were still arriving, so eight succeeded over the whole batch. All 20 streaming responses closed. Generation-slot state was empty and database checkouts were zero after every scenario; usage had no pending entries.

CPU is process CPU time, not machine utilization. RSS is the Windows process working set. Small increases can reflect connection/cache allocation; this short run does not establish absence of long-term memory leaks. Reported zero CPU at the smallest scenario reflects measurement resolution. These results do not support production-scale throughput claims. Rate reset was verified with a simulated monotonic clock at the 60-second boundary; per-user isolation, concurrent admission, malformed-input accounting and login/regeneration non-bypass were also executed.

## 14. Documentation and Postman verification

All seven endpoints, bearer security scheme, request examples, JSON/SSE success content and documented proxy statuses were present. Swagger UI's actual Authorize control was used, and Execute on the profile endpoint returned HTTP 200 with its bearer header attached. JSON-schema accuracy for transparent upstream errors is incomplete (AUD-02).

The importable Postman collection and local environment parsed successfully. Newman was unavailable, so an equivalent HTTP client executed the collection's own prerequisite/test JavaScript using a minimal pm API and installed Chai. **All 16 requests and 24 assertions passed.** Normal/conversation/streaming samples ran only against the isolated mock-transport backend. Manual rate requests used a separate credential-free fixture with RATE_LIMIT_PER_MINUTE=1 and returned 503 followed by 429 with Retry-After. Collection variables/keys were kept in process memory, not exported.

README architecture, setup, migration, normal/streaming examples, environment configuration and local limitations were reviewed against execution. Current .env.example files contained no actual secrets; frontend examples contained only VITE configuration. Existing documentation was left unchanged, including earlier dated test snapshots. This report is the current audit result, not a claim that older “live testing pending” snapshots were wrong when written.

## 15. Missing or incomplete functionality

No required endpoint or primary frontend page is missing. Staging/HTTPS/deployment are **DEFERRED**, not missing local implementation.

Incomplete acceptance areas are the four reproduced defects, two original key-security policy differences, live Pro/model-parameter coverage, and unavailable Git history. Administrative tools, billing/spend caps, email verification/recovery, Redis/distributed limiting, media/tools endpoints and a server-side conversation store were not mandatory core deliverables and are not incorrectly counted as missing features.

Single-worker limiting and reset on application restart are documented and allowed for the local scope. Moving to a public production deployment would require separate operational/security decisions and verification.

## 16. Detailed issue report

### AUD-01 — Duplicate Content-Type on successful SSE responses

- **Severity:** Medium. **Endpoint:** POST /api/v1/chat/completions with stream=true.
- **Affected source:** backend/app/routers/chat.py:102 and backend/app/services/deepseek_service.py:122.
- **Original requirement:** section 20 requires a correct text/event-stream media type and safe response headers.
- **Expected:** exactly one Content-Type field containing a valid SSE media type.
- **Actual:** one lowercase copied header and another uppercase dictionary key become duplicate HTTP header fields. The live combined value was “text/event-stream; charset=utf-8, text/event-stream”.
- **Reproduce:** make a successful streaming request; inspect the list of Content-Type header values. The temporary audit test asserts one value and gets two.
- **Evidence:** test_stream_has_one_valid_content_type_header failed; the same combined value was observed on the real DeepSeek stream. Existing browser parsing tolerates the value, so normal UI streaming still worked.
- **Root cause:** a case-sensitive Python dictionary holds copied “content-type” and newly assigned “Content-Type” as different keys before response header serialization.
- **Recommended fix:** normalize copied header names or use case-insensitive header handling before setting the final media type.
- **Acceptance:** one valid Content-Type on mocked and live SSE; original data bytes preserved; regression assertion checks header multiplicity.
- **Delivery:** blocks strict API/protocol acceptance; local browser demo still works. **Not fixed.**

### AUD-02 — OpenAPI declares proxy-only schemas for raw upstream errors

- **Severity:** Medium. **Endpoint:** chat completions; upstream 401/429/503 examples reproduced.
- **Affected source:** backend/app/routers/chat.py:48; backend/app/schemas.py:160.
- **Original requirement:** sections 10/26 require accurate response documentation while preserving upstream error bodies.
- **Expected:** documentation accepts both proxy error envelopes and the unchanged upstream response structures/content types.
- **Actual:** the error response is declared as ErrorResponse with a required error.request_id, but unchanged upstream fixtures omit that proxy-specific field.
- **Reproduce:** upstream returns one of the listed errors; retrieve /openapi.json and validate the actual response against its declared ErrorResponse model.
- **Evidence:** all three parameterized test_openapi_error_schema_accepts_transparent_upstream_error cases failed validation on missing error.request_id.
- **Root cause:** one status-to-proxy-model mapping is reused for statuses that can also originate from DeepSeek.
- **Recommended fix:** document both origins accurately, using suitable alternative/free-form upstream schemas and content types, without rewriting the provider body.
- **Acceptance:** documented error variants accept observed proxy and upstream responses, including raw non-JSON upstream bodies where relevant.
- **Delivery:** blocks “Swagger documentation complete” acceptance. Runtime upstream status/body preservation itself passed. **Not fixed.**

### AUD-03 — SSE completion observer disagrees with event framing

- **Severity:** Low. **Component:** CompletionMarker and final usage accounting.
- **Affected source:** backend/app/services/deepseek_service.py:136 and backend/app/routers/chat.py:112.
- **Original requirement:** sections 20/22 require correct completion-marker handling and final stream usage status.
- **Expected:** valid CR-only SSE events dispatch; an unclosed event at EOF does not count as a completed DONE event.
- **Actual:** data: [DONE] followed by two CR characters is marked interrupted; the same line with one LF and no blank event boundary is marked completed.
- **Reproduce:** return each controlled byte sequence through an authenticated streaming request; inspect its RequestLog completion_status.
- **Evidence:** two test_backend_completion_marker_respects_sse_event_framing cases failed with inverse statuses. Bytes still passed through unchanged.
- **Root cause:** the observer looks for newline-terminated text lines, not fully dispatched SSE events; it neither handles CR-only delimiters nor requires a blank event boundary.
- **Recommended fix:** use a bounded SSE completion observer consistent with CR/LF/CRLF and event-boundary semantics; retain transparent forwarding.
- **Acceptance:** both reproduced cases and ordinary LF/CRLF streams have correct final counts/status; interrupted streams are not successful.
- **Delivery:** low likelihood for the observed normal provider format, but blocks exhaustive usage-correctness acceptance. **Not fixed.**

### AUD-04 — Unauthorized requests produce no safe application audit event

- **Severity:** Low. **Component:** request middleware/logging.
- **Affected source:** backend/app/middleware.py:69 and backend/app/middleware.py:140.
- **Original requirement:** section 22 calls for safe metadata for unauthorized requests where identity cannot be established.
- **Expected:** safe rejection telemetry with request ID, path, status and duration, omitting submitted keys/prompts/headers and unvalidated user IDs.
- **Actual:** an unauthenticated chat request returns a correct 401 but produces no proxy logger event. With the documented no-access-log startup, it is not observable through application access logging either.
- **Reproduce:** attach a capture handler to the proxy logger, then POST chat without Authorization; response is 401 and capture remains empty.
- **Evidence:** test_unauthorized_requests_have_safe_audit_metadata failed. Authenticated requests still generate metadata and usage records.
- **Root cause:** final logging is conditional on a successfully authenticated chat usage record.
- **Recommended fix:** add a distinct safe rejected-request event when identity is unavailable; do not force unauthenticated attempts into a user-owned DB log schema.
- **Acceptance:** unauthorized attempts emit sanitized metadata exactly once; no sensitive input is logged.
- **Delivery:** does not block local functional demo; address for required rejection observability before final acceptance/public exposure. **Not fixed.**

### AUD-05 — Recoverable key copies differ from the original hash-only contract

- **Severity:** Medium, specification/security-policy variance. **Component:** API key persistence.
- **Affected source:** backend/app/models.py:62; backend/app/core/key_store.py:39; backend/app/services/auth_service.py:65.
- **Original requirement:** sections 8.2/12/14 and checklist R09 require only hashes/metadata in the database and return-once raw keys.
- **Expected under original:** no recoverable copy of the random credential stored by the application.
- **Actual:** the database contains a Fernet-encrypted retrieval copy in addition to its authentication hash. Password-authenticated login decrypts it to return the same key.
- **Reproduce/evidence:** generate a test key, read its APIKey row and decrypt with the isolated server encryption secret; test_login_and_secure_key_storage successfully confirms this behavior. Wrong-secret/tampering tests also passed.
- **Root cause/context:** the later owner instruction requires key stability across login/logout; recoverable storage was selected to support retrieving the same random key on login. This is encrypted storage, not plaintext storage.
- **Recommended action:** align the senior's written security acceptance with the stable-key feature, including secret-file protection/backup. If hash-only and one-time disclosure remain mandatory, agree a compatible key-display/browser-session design before implementation. Do not silently undo the newer persistence requirement.
- **Acceptance:** a documented, approved policy clearly distinguishes one-way hashes from encrypted recovery; implementation/tests match that policy.
- **Delivery:** blocks claiming literal compliance with original R09 until the requirement is amended or the design reconciled. **No change made.**

### AUD-06 — Logout preserves the integration key rather than revoking it

- **Severity:** Medium, specification/security-policy variance. **Endpoint:** POST /api/v1/auth/logout.
- **Affected source:** backend/app/routers/auth.py:65; frontend/src/context/AuthContext.jsx:43.
- **Original requirement:** section 15/checklist R17 requires database revocation and rejection of subsequent use.
- **Expected under original:** the same bearer key fails after successful logout.
- **Actual:** logout clears browser state, while a copied bearer key continues to access the profile and remains the same on re-login.
- **Reproduce/evidence:** login, POST logout, then GET profile with the saved key returns 200. Existing persistence tests, actual browser re-login and the Postman “key still works after logout” request confirmed this current behavior.
- **Root cause/context:** browser and integration authentication use the same credential, and the newer owner request requires persistence. The route intentionally performs no revocation.
- **Recommended action:** explicitly revise logout semantics with the senior. If independent server-side browser-session invalidation is required while preserving the API integration key, evaluate separate opaque browser-session credentials. Do not treat requested stable API keys themselves as a bug.
- **Acceptance:** the agreed browser/integration logout policy is documented and tested; user-facing expectations match it.
- **Delivery:** blocks literal original R17 compliance until the amended policy is accepted. Current stable-key behavior passes. **No change made.**

### AUD-07 — Configured lint baseline is not clean

- **Severity:** Low, maintainability. **Affected components:** existing backend application/tests.
- **Original requirement:** compatible, maintainable, reviewable implementation; no explicit zero-lint gate was supplied.
- **Expected:** configured static checks pass, or intentional exceptions are reviewed/documented.
- **Actual/evidence:** full configured Ruff reports 15 findings; the isolated correctness subset E9/F63/F7/F82 passes.
- **Reproduce:** run the recorded Ruff commands below.
- **Root cause:** existing formatting/import/style debt and broad exception handling. Several broad catches intentionally sanitize sensitive errors, so they should not be removed indiscriminately.
- **Recommended action:** review each rule in context, fix routine style debt in a later authorized change and document deliberate safety catches.
- **Acceptance:** agreed lint gate is clean or approved suppressions explain the remaining findings; functional/error-sanitization tests still pass.
- **Delivery:** does not independently block the local demo. **Not fixed.**

| Sub-ID | Rule | Existing file and line |
|---|---|---|
| AUD-07-01 | BLE001 | backend/app/middleware.py:129 |
| AUD-07-02 | C408 | backend/app/middleware.py:148 |
| AUD-07-03 | BLE001 | backend/app/middleware.py:159 |
| AUD-07-04 | UP017 | backend/app/models.py:18 |
| AUD-07-05 | UP017 | backend/app/models.py:28 |
| AUD-07-06 | UP017 | backend/app/models.py:31 |
| AUD-07-07 | C408 | backend/app/repositories/usage.py:37 |
| AUD-07-08 | BLE001 | backend/app/routers/health.py:22 |
| AUD-07-09 | I001 | backend/tests/integration_server.py:6 |
| AUD-07-10 | I001 | backend/tests/test_auth.py:231 |
| AUD-07-11 | I001 | backend/tests/test_database.py:10 |
| AUD-07-12 | SIM117 | backend/tests/test_database.py:14 |
| AUD-07-13 | PLW1510 | backend/tests/test_database.py:48 |
| AUD-07-14 | RUF059 | backend/tests/test_security_and_limits.py:151 |
| AUD-07-15 | RUF059 | backend/tests/test_streaming.py:199 |

## 17. Executed commands and sanitized evidence

Temporary evidence directory:
C:/Users/Dell/AppData/Local/Temp/deepseek-audit-1kb3hl7u

The directory contains controlled test users/databases and browser state; do not publish the whole directory. Sanitized result files include pytest.xml, vitest.xml, integration.xml, extra.xml, extra-more.xml, browser.json, swagger-browser.json, live.json, postman.json, performance.json, npm-audit.json, osv.json, hygiene.json and ruff.json. Only these result summaries were used for reporting; real credentials are not embedded in this report. Temporary test code is in audit_extra.py, audit_server.py, audit_browser.cjs, audit_swagger.cjs, audit_postman.cjs, audit_live.py and audit_load.py.

Representative executed commands (the absolute temporary path is abbreviated as $AuditTemp; no secrets are needed in command arguments):

~~~powershell
# backend/
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --junitxml="$AuditTemp/pytest.xml"
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m ruff check --no-cache --output-format json app tests
.\.venv\Scripts\python.exe -m ruff check --no-cache --isolated --select E9,F63,F7,F82 app tests scripts alembic
.\.venv\Scripts\python.exe -B -m tests.integration_server
.\.venv\Scripts\python.exe -B "$AuditTemp/audit_server.py"
.\.venv\Scripts\python.exe -B "$AuditTemp/audit_server.py" --rate
.\.venv\Scripts\python.exe -B -m pytest "$AuditTemp/audit_extra.py" --asyncio-mode=auto -q -p no:cacheprovider --junitxml="$AuditTemp/extra.xml"
.\.venv\Scripts\python.exe -B "$AuditTemp/audit_load.py"
.\.venv\Scripts\python.exe -B "$AuditTemp/audit_live.py"

# frontend/
npm test -- --reporter=default --reporter=junit --outputFile="$AuditTemp/vitest.xml"
npm run test:integration -- --reporter=default --reporter=junit --outputFile="$AuditTemp/integration.xml"
npm run dev -- --port 5174
npm run build -- --outDir "$AuditTemp/build"
npm ls --depth=0 --json
npm audit --json --ignore-scripts --registry=https://registry.npmjs.org
~~~

Additional selected audit tests were executed separately into extra-more.xml after the 18-case audit suite; its eight selected tests passed and 18 existing cases were deselected, not skipped. Temporary servers received test-only process environment settings for frontend URL/origins and databases. All audit listeners (8001, 8003, 5174 and the temporary browser debugging port) were stopped after verification; the pre-existing 5173 listener was not intentionally stopped. The Node browser/Postman scripts and the Python OSV checker were also executed. Migration subprocesses used only temporary DATABASE_URL values.

Earlier browser harness attempts were corrected for React route-commit timing, aria-label control lookup, and Swagger's operation-button/DOM-result handling. One initial performance harness attempt failed before load because of its Windows API handle declaration; the corrected run measured all six scenarios. These tooling failures are disclosed, not attributed to the application and not counted as finalized verification cases. The earlier 17-case extra run was superseded by the finalized 18-case plus eight selected cases. No application code was changed to make tests pass.

## 18. Environment limitations and unverified functionality

- Verification is a local, single-worker Windows snapshot. It is not a penetration-test certification, sustained soak, multi-worker/distributed load test or production capacity estimate.
- Actual browser testing used Edge only with desktop/tablet/mobile emulation. Physical mobile devices and other browsers were not verified.
- Two live Flash calls were bounded; live Pro, thinking-enabled responses, all provider parameter combinations and provider-side fault conditions were not exercised. Fault handling was tested with controlled transport fixtures.
- Live SSE byte preservation/completion was verified, but live downstream timing used ASGI buffering. Progressive delivery was independently verified on real local sockets and the browser fixture.
- Existing .env/source/configuration files remained unchanged. The active SQLite files drifted during concurrent existing-app activity; see section 11. Audit test users were absent from that database. No fresh package installation or clean-machine setup was attempted; installed dependencies/startup/build were checked.
- No .git directory was present, so historical commits and remote secret exposure could not be audited. Current files, build output, existing npm logs and database files were scanned safely.
- The credential guard covers its implemented literal/common encoded representations; no universal claim about every possible upstream encoding is made.
- Process-local limiter reset on restart and one-worker operation are documented. Deployment/HTTPS remain explicitly deferred.

## 19. Prioritized recommendations

1. Before claiming strict final acceptance, reconcile the original hash-only/logout-revocation contract with the later stable-key requirement (AUD-05/06). Record the agreed semantics rather than automatically reverting current behavior.
2. Correct duplicate SSE Content-Type handling (AUD-01), and keep response-byte transparency tests.
3. Correct OpenAPI error-origin/body documentation (AUD-02); preserve legitimate upstream responses.
4. Bring the completion observer into agreement with SSE event framing and usage accounting (AUD-03).
5. Add sanitized unauthorized-attempt telemetry (AUD-04) and retain no-prompt/no-secret logging.
6. Review lint findings and promote the temporary defect reproducers into normal regression coverage in a future authorized implementation task.
7. Before any public production release, perform the separately deferred deployment/HTTPS and operational review, revisit shared limits and key-secret backup/access controls, and run longer representative load/browser tests.

**No recommended fix was implemented during this audit.**

## 20. Final metrics and readiness assessment

Finalized logical test cases are counted once per existing test, added audit test, browser scenario, live check, Postman request scenario or load scenario. The collection's 24 assertions are not added again as 24 extra cases. Supporting commands/scans/builds and invalid harness retries are recorded separately, not used to inflate the pass count.

| Test group | Executed cases | Passed | Failed | Skipped |
|---|---:|---:|---:|---:|
| Existing backend tests | 78 | 78 | 0 | 0 |
| Existing frontend tests | 28 | 28 | 0 | 0 |
| Real-HTTP DOM integration | 1 | 1 | 0 | 0 |
| Additional isolated audit tests | 26 | 19 | 7 | 0 |
| Actual Edge frontend workflow | 16 | 16 | 0 | 0 |
| Live DeepSeek checks | 2 | 2 | 0 | 0 |
| Postman request scenarios | 16 | 16 | 0 | 0 |
| Controlled local load scenarios | 6 | 6 | 0 | 0 |
| Swagger browser authorization | 1 | 1 | 0 | 0 |
| **Total** | **174** | **167** | **7** | **0** |
| Requirement metric | Count |
|---|---:|
| Total tracked original requirements/checklist rows | 87 |
| Fully verified (PASS) | 78 |
| Partially verified (PARTIAL) | 6 |
| Failed original criteria (FAIL) | 2 |
| Missing (MISSING) | 0 |
| Entirely unverified rows (NOT VERIFIED) | 0 |
| Deferred rows (DEFERRED) | 1 |
| Critical findings | 0 |
| High findings | 0 |
| Medium findings | 4 |
| Low findings | 3 |

**Requirement completion: 90.70%** = 78 fully verified rows / 86 applicable rows × 100. The explicitly deferred deployment row is excluded; PARTIAL/FAIL/NOT VERIFIED rows earn no pass credit. Including the deferred row in the denominator gives 89.66%.

**Executed test pass percentage: 95.98%** = 167 passed / (167 passed + 7 failed) × 100. Skipped cases are 0; no unverified functionality was counted as passed. The seven failed tests identify four consolidated defects. The two original-policy FAIL rows are independently recorded specification variances, not additional failed test executions.

| Delivery context | Decision | Reason |
|---|---|---|
| Local demonstration | **READY WITH MINOR ISSUES** | Actual UI, live JSON/contextual SSE, stable keys, rotation, limits and usage work; disclose protocol/edge-accounting defects |
| Senior review / final acceptance | **NOT READY** | Resolve or accept documented protocol/OpenAPI/observability defects and obtain alignment on original vs current key-security semantics |
| Production deployment | **NOT READY** | Deployment/HTTPS explicitly deferred; current verification is local and lacks production operational/load/security sign-off |

The application is demonstrably functional locally. It should be submitted with this issue list and requirement-policy differences, rather than described as fully complete, fully secure or fully compliant with the unchanged original specification.
