# DeepSeek Proxy Console

> **Current development status:** New user registrations require an administrator's approval before login can issue a proxy key. The admin panel implementation is incomplete and must not be deployed as production-ready. See [ADMIN_PANEL_IMPLEMENTATION_REPORT.md](ADMIN_PANEL_IMPLEMENTATION_REPORT.md) for current setup, verification and limitations; instructions below that assume immediate login after registration are outdated until approval is granted.

> Request usage can now be captured when the provider supplies it; missing historical or streaming usage remains unavailable. Admins can enter future-effective pricing, review limited token/cost totals and set model access policies. Token and spending quotas are not implemented.

> Development-stage request, token and estimated spending reservations are available. Lease recovery has important limitations; see the implementation report before testing.

A locally runnable FastAPI + React application that gives registered users controlled DeepSeek API access without exposing the company's upstream credential. Users receive expiring opaque proxy keys, use them in the web console or external applications, and retain usage history through key rotation.

The backend forwards original DeepSeek response bodies/statuses and SSE events. It never stores prompts or answers. The frontend provides registration, login, a developer dashboard, dynamic curl/Python examples and a contextual chat playground with Stop Generation.

## Local quick start — Windows / PowerShell

Prerequisites: Python **3.11+**, Node **22.12+** (Node 24 tested), npm, and two terminals. Open this folder in VS Code. All commands below are local. No Docker, remote Git, deployment or server configuration is involved.

Terminal 1, from the project root:

```powershell
cd backend
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if (-not (Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
# Edit .env manually; never put the company key in frontend settings.
python -m alembic upgrade head
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload --no-access-log
```

Activation is optional: use `.\.venv\Scripts\python.exe` in place of `python` if PowerShell disallows activation. No execution-policy changes are necessary. Python 3.11 was used for verification; the machine's default `python` may select another version.

Terminal 2, from the project root:

```powershell
cd frontend
npm ci
if (-not (Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
npm run dev
```

Open **http://localhost:5173** and create an account. Registration, login, rotation, dashboard, health and documentation work without DeepSeek credentials. Chat returns a sanitized 503 until the backend is configured. There are no fake application responses.

| Service | URL |
|---|---|
| Frontend | http://localhost:5173 |
| Backend | http://localhost:8000 |
| Swagger | http://localhost:8000/docs |
| ReDoc | http://localhost:8000/redoc |
| Health | http://localhost:8000/health |

## Configuration

Copy the environment examples only when the destination does not exist. `.env` files, generated databases and dependency folders are ignored. No actual company key is included.

Set these in **backend/.env** to enable live chat:

```dotenv
DEEPSEEK_API_KEY=YOUR_COMPANY_KEY
DEEPSEEK_MODEL=deepseek-flash
```

The current official docs were checked on **2026-11-28**. The verified model allowlist is `deepseek-flash` and `deepseek-v4-pro`; old model aliases are deliberately not used. Upstream account availability may differ. References: [first API call](https://api-docs.deepseek.com/), [chat completion](https://api-docs.deepseek.com/api/create-chat-completion), [thinking mode](https://api-docs.deepseek.com/guides/thinking_mode/), [error codes](https://api-docs.deepseek.com/quick_start/error_codes/).

| Backend variable | Default / purpose |
|---|---|
| APP_NAME / APP_ENV | DeepSeek Proxy API / development |
| APP_HOST / APP_PORT | 127.0.0.1 / 8000; used by `python -m app` |
| DEBUG | false; public exception traces remain disabled |
| DATABASE_URL | sqlite+aiosqlite:///./data/proxy.db, relative to backend/ |
| DEEPSEEK_API_KEY | empty; SecretStr, server only |
| DEEPSEEK_BASE_URL | https://api.deepseek.com; official HTTPS URL or /v1 only |
| DEEPSEEK_MODEL | deepseek-flash |
| API_KEY_PREFIX / API_KEY_EXPIRY_DAYS | proxy_ / 30 |
| RATE_LIMIT_PER_MINUTE | 30 chat requests/user |
| AUTH_RATE_LIMIT_PER_MINUTE | 10 registration/login attempts/direct client IP |
| DEEPSEEK_CONNECT_TIMEOUT / READ_TIMEOUT | 10 / 120 seconds |
| DEEPSEEK_WRITE_TIMEOUT / POOL_TIMEOUT | 30 / 10 seconds |
| FRONTEND_ORIGINS | ["http://localhost:5173","http://127.0.0.1:5173"] |
| MAX_REQUEST_BODY_BYTES | 1048576, including chunked bodies |
| MAX_MESSAGES_PER_REQUEST | 100 |
| MAX_CONCURRENT_REQUESTS_PER_USER | 3 |
| LOG_LEVEL | INFO; metadata-only application logs |

Frontend `.env` contains only `VITE_API_BASE_URL=http://localhost:8000`. Restart Vite after changing it; rebuild for a production bundle. CSP automatically includes that API origin. Change the development port with `npm run dev -- --port 5174` and update FRONTEND_ORIGINS accordingly. Both `http://localhost:5173` and `http://127.0.0.1:5173` are allowed by default. For an older backend `.env`, set `FRONTEND_ORIGINS=["http://localhost:5173","http://127.0.0.1:5173"]` and restart the backend. Only explicitly configured browser origins are permitted.

Backend `.env` is anchored to the backend folder. OS variables override `.env`. Use `python -m app` to honor APP_HOST/APP_PORT, or pass host/port explicitly to Uvicorn. Use a **single worker** for process-local rate/concurrency limits. The backend uses one pooled HTTPX client per lifespan, verifies TLS, follows no redirects and never automatically retries billable requests.

## Architecture and stack

FastAPI, Pydantic v2/Settings, SQLAlchemy 2 async ORM, SQLite/aiosqlite, Alembic, HTTPX, Argon2id, AnyIO, Pytest/pytest-asyncio. React, React Router, Vite, React Markdown, Prism syntax highlighting, Lucide icons, Fetch/ReadableStream/TextDecoder/AbortController, Vitest and Testing Library. `package-lock.json` and `backend/requirements-lock.txt` record resolved test-environment dependencies; the Python lock includes development tools. Use `pip install -r requirements-lock.txt` for that exact Python environment.

```mermaid
flowchart LR
  Browser[React console] --> API[FastAPI]
  External[curl / Python / Postman] --> API
  API --> Auth[Key authentication]
  Auth --> Limits[Rate / concurrency limits]
  Limits --> Proxy[Async proxy]
  Proxy --> DeepSeek[Official DeepSeek API]
  API --> DB[(SQLite: users / keys / request logs)]
```

```text
backend/
  app/               core, database, repositories, services, routers
  alembic/           versioned initial migration
  tests/             isolated auth, chat, SSE, limits, security, database tests
  scripts/           non-billable local HTTP smoke check
  requirements*.txt  compatible constraints and resolved environment
frontend/
  src/               auth context, API/SSE services, components, four pages, CSS
  tests/             component, API and SSE tests
  integration/       UI-to-real-backend HTTP integration
postman/             collection and secret-free local environment
docs/                architecture, schema, API, security, demo and actual test report
```

## Authentication lifecycle and key management

```mermaid
sequenceDiagram
  participant U as User
  participant API as FastAPI
  participant DB as SQLite
  U->>API: Register username/email/password
  API->>API: Normalize; Argon2id in worker thread
  API->>DB: Insert account; unique indexes
  API-->>U: 201 public user
  U->>API: Log in with email/password
  API->>API: Verify Argon2id
  API->>DB: Lock user; reuse active key or create first key
  API-->>U: Same proxy key + original UTC expiry (no-store)
```

Keys contain 256 random bits. SHA-256 hashes authenticate requests; an encrypted copy lets password-authenticated logins retrieve the same active key. Login and logout preserve the key and its original expiry, so API integrations keep working after browser sign-out. First login, expiry/revocation, and explicit regeneration can issue a new key. Rotation checks the current key inside the same database transaction as revocation/insertion. Concurrent regeneration with one old key succeeds at most once. Failed insertion rolls back revocation. Already authenticated requests may finish after rotation.

Encryption uses a persistent Fernet secret, supplied as `API_KEY_ENCRYPTION_KEY` or generated once at `backend/data/proxy-key-encryption.key` (override with `API_KEY_ENCRYPTION_KEY_FILE`; relative paths resolve against `backend/`). Keep this secret private and back it up separately from the database; retain it across restarts. Losing/changing it prevents key retrieval and does not silently rotate active keys. Regeneration removes revoked keys' encrypted copies. Upgrade existing installations with `python -m alembic upgrade head`. Legacy hash-only keys are preserved if presented to a protected endpoint first, including logout; otherwise the first login replaces an unrecoverable legacy key once.

```mermaid
flowchart TD
  Request[Protected request] --> Bearer[Extract bearer key]
  Bearer --> Hash[SHA-256 lookup]
  Hash --> Valid{Present, unexpired, unrevoked, active user?}
  Valid -->|Yes| Context[Authenticated user/key context]
  Valid -->|No| Reject[401 + WWW-Authenticate: Bearer]
```

The browser stores the raw proxy key and conversation history in **memory only**. Client-side navigation preserves them; page refresh closes that session and requires login. No localStorage/sessionStorage persistence is used. Running malicious JavaScript could still read an in-memory key, so safe Markdown and CSP remain necessary. Company credentials are never included in the frontend bundle. Dynamic API examples intentionally contain the current **user's** key; keep them private.

## API and request flow

| Method | Endpoint | Authentication |
|---|---|---|
| POST | /api/v1/auth/register | Public; auth abuse limit |
| POST | /api/v1/auth/login | Public; auth abuse limit |
| POST | /api/v1/auth/regenerate-key | Bearer proxy key |
| POST | /api/v1/auth/logout | Bearer proxy key |
| GET | /api/v1/users/me | Bearer proxy key |
| POST | /api/v1/chat/completions | Bearer proxy key |
| GET | /health | Public; database only |

```mermaid
sequenceDiagram
  participant C as Client
  participant P as Proxy
  participant DB as SQLite
  participant D as DeepSeek
  C->>P: POST chat + proxy key
  P->>DB: Validate key; start usage metadata
  P->>P: Validate body; admit user rate/concurrency
  P->>D: POST with company key only
  D-->>P: Original HTTP status + JSON bytes
  P-->>C: Original status + body
  P->>DB: Finalize duration/status
```

Exactly one of `prompt` or `messages` is required. Text roles and generation parameters are validated; `model` overrides are allowlisted. Full conversation history is supplied by the client. Optional controls include temperature, top_p, max_tokens, stop, stream_options, thinking and reasoning_effort. See [API reference](docs/API_REFERENCE.md) and Swagger for limits. This is a text chat proxy with a supported request subset, not a claim of complete OpenAI API compatibility.

Proxy errors use `{error:{code,message,request_id}}` and `X-Response-Origin: proxy`. Upstream errors retain their own body/status and `X-Response-Origin: deepseek`. The frontend clears authentication only on a confirmed proxy `INVALID_API_KEY` 401; upstream 401, 429, network errors and ordinary upstream failures do not sign the user out. Rate rejections include Retry-After.

## Streaming architecture

```mermaid
sequenceDiagram
  participant W as React Fetch
  participant P as FastAPI
  participant D as DeepSeek SSE
  W->>P: POST messages, stream=true, bearer key
  P->>P: Authenticate and admit request
  P->>D: Open HTTPX upstream stream
  D-->>P: HTTP headers
  P->>P: Check status before downstream headers
  loop Original SSE bytes
    D-->>P: data event / comment
    P-->>W: Unchanged framing
    W->>W: Decode UTF-8; parse events; render deltas
  end
  D-->>W: data: [DONE] through proxy
  P->>P: Close upstream; release slot; finalize usage
  Note over W,P: Stop/clear/navigation aborts and closes generation
```

The frontend handles split UTF-8, split CRLF/event boundaries, multiline data, empty deltas and `[DONE]`. Reasoning appears separately from the answer and is omitted from text-only follow-up history. Interrupted/cancelled partial output stays visible; incomplete assistant answers are omitted from future context. There is no automatic retry.

If an upstream error occurs before headers, original error status/body pass through. A failure after streaming starts closes the stream with its already-sent status; the UI detects incompleteness. SSE is never buffered as a whole. A bounded credential guard blocks exceptional reflected credentials; this security exception can replace a nonstream response with 502 or terminate a stream. Swagger may buffer streaming output: use the playground, curl -N or Python for progressive display.

## Database and usage

```mermaid
erDiagram
  USERS ||--o{ API_KEYS : owns
  USERS ||--o{ REQUEST_LOGS : generates
  API_KEYS ||--o{ REQUEST_LOGS : authenticates
  USERS {
    int id PK
    string username UK
    string email UK
    string password_hash
    bool is_active
    datetime created_at
    datetime updated_at
  }
  API_KEYS {
    int id PK
    int user_id FK
    string key_hash UK
    string key_ciphertext "encrypted; nullable for legacy/history"
    string key_prefix
    int active_slot "1 or NULL"
    datetime created_at
    datetime expires_at
    datetime revoked_at
    datetime last_used_at
  }
  REQUEST_LOGS {
    int id PK
    string request_id UK
    int user_id FK
    int api_key_id FK
    string endpoint
    datetime requested_at
    int status_code
    int duration_ms
    bool is_streaming
    string completion_status
  }
```

SQLite enables foreign keys, WAL and busy timeout. UTC timestamps are consistent. A unique `(user_id, active_slot)` pair enforces one active slot; historical keys have NULL slots. Repositories use SQLAlchemy expressions with no SQLite-specific business queries. Changing databases still requires a suitable async driver and migration review; PostgreSQL/MySQL have not been tested.

Usage comes exclusively from indexed request logs, including authenticated invalid requests and rate rejections. Success means completed 2xx and, for streams, a completion marker. Failed includes validation errors, rejections, upstream failures, cancelled and interrupted streams. Pending is counted separately. `total = successful + failed + pending`. Usage survives key replacement. No prompts, answers or raw credentials are stored or logged. No database transaction stays open during generation.

```powershell
cd backend
python -m alembic upgrade head
python -m alembic current
python -m alembic check
```

## curl and Python examples

Get a proxy key from the frontend dashboard or Swagger login. In PowerShell use `curl.exe`, since `curl` can be an alias. The Bash examples below use line continuation with backslashes; the dashboard also generates current-key snippets. Store only **your proxy key** in `PROXY_KEY` for these examples.

```bash
curl -X POST "http://localhost:8000/api/v1/chat/completions" \
  -H "Authorization: Bearer $PROXY_KEY" \
  -H "Content-Type: application/json" \
  -d '{"prompt":"Explain FastAPI","stream":false}'

curl -N -X POST "http://localhost:8000/api/v1/chat/completions" \
  -H "Authorization: Bearer $PROXY_KEY" \
  -H "Content-Type: application/json" \
  -d '{"prompt":"Explain asynchronous Python","stream":true}'
```

Normal asynchronous Python:

```python
import asyncio
import os
import httpx

async def main():
    async with httpx.AsyncClient(timeout=120) as client:
        response = await client.post(
            "http://localhost:8000/api/v1/chat/completions",
            headers={"Authorization": f"Bearer {os.environ['PROXY_KEY']}"},
            json={"prompt": "Explain FastAPI", "stream": False},
        )
        response.raise_for_status()
        print(response.json())

asyncio.run(main())
```

Streaming Python:

```python
import os
import httpx

with httpx.stream(
    "POST", "http://localhost:8000/api/v1/chat/completions",
    headers={"Authorization": f"Bearer {os.environ['PROXY_KEY']}"},
    json={"prompt": "Explain asynchronous Python", "stream": True},
    timeout=120,
) as response:
    response.raise_for_status()
    for line in response.iter_lines():
        print(line, flush=True)
```

## Postman

Import [the collection](postman/DeepSeek-Proxy.postman_collection.json) and [Local environment](postman/Local.postman_environment.json). Select the environment; set a unique username/email and a strong password locally. No passwords or real keys are exported. Run Health → Register → Login → Profile. Login captures auth_key; regeneration preserves old_auth_key and captures its replacement. The rotated old key gets 401; the active key still gets 200 after logout.

Paid chat requests are skipped by default. Set `allow_paid_requests=true` only when deliberately testing a configured upstream account. Do not run bulk paid requests. The separate manual rate-limit folder requires an isolated backend with no DeepSeek credential and RATE_LIMIT_PER_MINUTE=1, a fresh login, and `isolated_rate_limit_test=true`. Run its two requests within 60 seconds: expected 503 then 429. Automated Pytest checks use mocked transports and do not require Postman or consume credits. Avoid sharing a Postman environment after it has captured personal keys.

## Automated tests and local integration

Backend, in an activated environment:

```powershell
cd backend
python -m pip install -r requirements-dev.txt
python -m pytest -v
```

Tests isolate SQLite databases and use HTTPX MockTransport only inside tests. Real loopback Uvicorn streaming tests prove progressive delivery, cancellation and resource cleanup; ASGI test clients alone can buffer streams. Migration tests upgrade/check/downgrade/upgrade a temporary database.

Frontend:

```powershell
cd frontend
npm test
npm run build
```

The UI component/SSE suite uses jsdom and mocked Fetch. For the real-HTTP DOM integration, first start a **separate, credential-free** backend in another terminal:

```powershell
cd backend
.\.venv\Scripts\python.exe -m tests.integration_server
```

Then:

```powershell
cd frontend
npm run test:integration
```

That test exercises registration → login → dashboard → genuine missing-key chat error → usage → rotation → old-key rejection → logout through real HTTP on port 8001 and temporary SQLite. It never contacts DeepSeek. It verifies DOM/application behavior, not browser layout/CORS. Stop the test server with Ctrl+C afterward.

With the ordinary backend running on port 8000, a non-billable smoke check is also available:

```powershell
cd backend
.\.venv\Scripts\python.exe scripts/local_smoke.py
```

It creates a throwaway local account and checks health/docs/account/key lifecycle without any chat calls. Actual results and verification boundaries are in [TEST_REPORT.md](docs/TEST_REPORT.md). Browser visual/mobile, clipboard permissions and live DeepSeek verification require the manual demo below.

## Security and limitations

Passwords use Argon2id; user keys are random, hashed for authentication and encrypted for retrieval at login. Authentication, request validation, body limits, rate/concurrency admission, restricted CORS and fixed upstream destination protect requests. Upstream headers are allowlisted. Application-defined failures are sanitized and marked separately from upstream responses. React Markdown skips raw HTML, unsafe protocols are rejected, remote images are hidden, and CSP disallows external scripts. See [SECURITY.md](docs/SECURITY.md).

Run one backend worker: limiter state is process-local and resets on restart. SQLite concurrency is suitable for local use; load and other database dialects need separate verification. Nonstream responses are buffered; read timeout is an idle timeout, not a total deadline. Abrupt process death can leave usage pending. There are no retention jobs, administrator controls, email verification, password reset, billing/spend caps, tool execution or media endpoints. Account access should be controlled before inviting untrusted users. Log in to retrieve your current proxy key; preserve the server encryption secret.

Live JSON/SSE behavior has been implemented and tested against isolated mocked upstream responses. No company credential was supplied, so **live DeepSeek account verification remains pending**. No fake responses exist in the running application. Responsive layouts are implemented, but actual browser/mobile visual verification must be done manually when browser automation is unavailable.

## Troubleshooting

| Symptom | Action |
|---|---|
| Chat returns DEEPSEEK_NOT_CONFIGURED | Set backend DEEPSEEK_API_KEY and restart the backend. |
| Upstream 401 / 402 | Check company key/account balance locally. Browser auth remains intact. |
| Frontend cannot connect | Check backend health, VITE_API_BASE_URL, exact browser FRONTEND_ORIGINS and port. |
| Login needed after refreshing | Memory-only browser sessions require login after refresh; login retrieves the same active, unexpired proxy key. |
| 429 | Wait Retry-After; stop other active generations. Rotation does not reset user rate windows. |
| Database table missing | Run Alembic from backend/ with the same DATABASE_URL. Health only checks connectivity. |
| Database locked | Keep one worker; check external SQLite tools are not holding transactions. |
| npm install resolver crash | Use a current npm. A stale Windows global npm wrapper can shadow Node's bundled version; `node "$env:ProgramFiles\nodejs\node_modules\npm\bin\npm-cli.js" ci` uses the bundled version. |
| Sandbox spawn EPERM | esbuild needs child-process permission to build/run Vite tests. |
| PowerShell activation blocked | Invoke .venv\Scripts\python.exe directly. |
| Streaming appears at once | Swagger can buffer SSE. Use frontend, curl -N or Python; check local proxies are not buffering. |
| Clipboard unavailable | Use localhost/a secure context and browser clipboard permission, or reveal/select the key manually. |
| Model rejected | Use a current verified model supported by your upstream account; review official docs before editing the allowlist. |

## Local demonstration and documentation

Follow [DEMO_GUIDE.md](docs/DEMO_GUIDE.md) for registration, normal/streaming chat, contextual follow-up, cancellation, key lifecycle and manual mobile/security checks. Keep paid prompts short. Use isolated tests for limits, expiry and failures.

Further documentation: [Architecture](docs/ARCHITECTURE.md), [Database schema](docs/DATABASE_SCHEMA.md), [API reference](docs/API_REFERENCE.md), [Security](docs/SECURITY.md), [Test report](docs/TEST_REPORT.md).

**Deployment status: Out of current scope — deployment will be performed manually by the developer later.** No deployment or remote Git operation was performed.
# Token and estimated spending controls

After backing up your database, upgrade it with `python -m alembic upgrade head` from `backend` before starting the updated application. Migration `0011` preserves existing records; an old reservation without known usage or an estimate can cause a new token or budget policy to fail closed for the relevant UTC period.

Administrators can configure per-user and global token limits and USD estimated spending limits from **Limits & quotas**. Global spending limits are also caps across all users combined. Configure effective USD input, output, cache-hit and cache-miss prices for each permitted model before enabling a spending limit; requests without complete usable pricing are rejected with `PRICING_UNAVAILABLE`. Limits use provider-reported usage when complete, otherwise an estimated reservation remains charged. The input estimate is four times the UTF-8 byte count of serialized messages plus 2,048 tokens; output reserves the request's enforced `max_tokens`, defaulting to 4,096 only when a token or spending limit is enabled. This is a heuristic, not a proven tokenizer upper bound. Neither these estimates nor the spending cap guarantee an exact provider invoice. Reset boundaries are UTC.

New reservations have a renewable database lease. A worker periodically recovers expired leases, frees their local concurrency slots and records a system audit event; uncertain token and cost reservations remain charged. Reservations created before migration `0013` have no owner/lease and remain fail-closed. An expired owner cannot renew or finalize. Leases are based on worker clocks, which must be synchronized. A paused or partitioned worker can be fenced even while its upstream request is still executing; a lease cannot prove DeepSeek stopped or guarantee provider-side concurrency or billing. Check the implementation report for verification limits.
## Administrator management

Apply migrations from `backend` with `python -m alembic upgrade head` before using these features. Create the initial administrator using `python -m app.admin_cli create`; the command prompts for credentials. The local administrator login is `/admin/login`, and account management is `/admin/administrators` on the frontend. Administrators can promote an already approved active user, or create a new administrator with a short-lived one-time setup token. The token is displayed once and must be delivered through a trusted channel; the recipient enters it at `/admin/setup` within 30 minutes to choose a password. Only a token hash is stored. These actions require the acting administrator's password and an audit reason.

Promotion revokes the user's proxy keys. Demotion revokes administrator sessions and returns the account to pending approval; old proxy keys are not restored. Deactivation and password reset revoke administrator sessions. Use the trusted local `python -m app.admin_cli reset-password` command for recovery when no other active administrator is available. Do not send setup tokens through application logs or public channels.
