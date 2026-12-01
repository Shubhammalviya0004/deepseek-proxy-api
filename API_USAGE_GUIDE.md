# DeepSeek Proxy API usage guide

> **Approval workflow update:** New registrations are pending and inactive until an administrator approves them. Login returns a 403 approval message until then; it does not issue a proxy key. The administrator must bootstrap an account using `python -m app.admin_cli` from `backend/`, sign in at `/admin/login`, and approve the account. Earlier examples below showing immediate registration followed by login must be performed only after approval. The admin implementation is incomplete; see `ADMIN_PANEL_IMPLEMENTATION_REPORT.md` before using it.

> **Usage and pricing:** When DeepSeek reports usage, the proxy records token metadata without storing prompts or answers. If usage is absent, counts remain unavailable; no zero values are inferred. Streaming clients can request `stream_options: {"include_usage": true}` where supported by the provider. The proxy does not force that option, so streaming usage may be unavailable. Interrupted streams can produce partial usage. Administrators may add future-effective pricing versions at `/admin/costs`; estimates are saved only when the actual upstream model, complete usage and applicable configured pricing are available. Estimates are not provider invoices. Token and spending quotas are not implemented.

> **Quota development update:** Request, token and estimated spending reservations use UTC windows. New reservations use renewable leases; expired ownership can be recovered locally while uncertain token and spending reservations remain charged. Pre-lease reservations still fail closed. Provider execution and billing cannot be proven from a local lease. See the implementation report for limitations.

This guide describes the implementation in this repository. Examples use `http://localhost:8000` and placeholder credentials. Replace example account details and keep all actual passwords and keys private. Chat requests contact DeepSeek and may incur charges.

## Overview

The FastAPI backend provides user registration, proxy-key authentication, usage accounting and a text-chat interface to DeepSeek. A browser, script or application sends its **user proxy key** to this backend. The backend authenticates the key, applies limits, validates the request and sends a separate request to DeepSeek using the company's server-side `DEEPSEEK_API_KEY`. Responses and streaming events normally pass through from DeepSeek. The company key is not sent to the frontend; the proxy also guards against reflected credentials in upstream responses.

User passwords are stored as Argon2 hashes. Proxy keys are stored as hashes for authentication and encrypted for retrieval at subsequent login. Preserve the separate encryption secret across restarts. Keep both the company credential and personal proxy keys private.

## Setup

Prerequisites: Python 3.11+, Node.js 22.12+ and npm. Run the following from the project root in Windows PowerShell. Use two terminals.

**Backend:**

```powershell
cd backend
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
# Edit backend/.env privately; set DEEPSEEK_API_KEY for live chat.
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Migrations create/update tables; startup and `/health` do not check that they exist. Run migrations using the same `DATABASE_URL` as the server. Existing environment variables override `.env`. The backend resolves its `.env` and relative SQLite path from `backend/`.

**Frontend**, from the project root in another terminal:

```powershell
cd frontend
npm ci
if (-not (Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
npm run dev
```

Open `http://localhost:5173`. The API is at `http://localhost:8000`; interactive Swagger is at `http://localhost:8000/docs`, and ReDoc at `/redoc`. In Swagger, register, log in, copy `auth_key`, click **Authorize**, enter that key and try protected endpoints. Swagger may buffer streams.

### Configuration

Copy the example files only if the destination does not exist. Edit `backend/.env` locally, never commit real credentials. Restart the backend after changes. Frontend `VITE_API_BASE_URL` defaults to `http://localhost:8000`; restart Vite when it changes.

| Backend variable | Default and purpose |
|---|---|
| `APP_NAME`, `APP_ENV` | `DeepSeek Proxy API`, `development`; environment also accepts `test` and `production`. |
| `APP_HOST`, `APP_PORT` | `127.0.0.1`, `8000`; used by `python -m app`; explicit Uvicorn CLI options control the command above. |
| `DEBUG` | `false`; public exceptions remain sanitized. |
| `DATABASE_URL` | `sqlite+aiosqlite:///./data/proxy.db`; paths relative to `backend/`. |
| `DEEPSEEK_API_KEY` | Empty by default; company key, server only. Required for chat, not registration/login. |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com`; only that official HTTPS base or its `/v1` form is accepted. |
| `DEEPSEEK_MODEL` | `deepseek-flash`; alternatively `deepseek-v4-pro`. Account support is determined upstream. |
| `API_KEY_PREFIX`, `API_KEY_EXPIRY_DAYS` | `proxy_`, `30`; expiry range 1–365 days. |
| `API_KEY_ENCRYPTION_KEY`, `API_KEY_ENCRYPTION_KEY_FILE` | Optional Fernet secret; otherwise a persistent local key is generated at `backend/data/proxy-key-encryption.key`. Back it up separately and retain it; losing it prevents retrieval of existing encrypted keys. |
| `RATE_LIMIT_PER_MINUTE`, `AUTH_RATE_LIMIT_PER_MINUTE` | `30` chat requests per user and `10` registration/login requests per direct client IP, per 60-second sliding window. |
| `MAX_CONCURRENT_REQUESTS_PER_USER` | `3` active generations. |
| `DEEPSEEK_CONNECT_TIMEOUT`, `DEEPSEEK_READ_TIMEOUT`, `DEEPSEEK_WRITE_TIMEOUT`, `DEEPSEEK_POOL_TIMEOUT` | `10`, `120`, `30`, `10` seconds. Read timeout is an idle timeout. |
| `FRONTEND_ORIGINS` | JSON array `["http://localhost:5173","http://127.0.0.1:5173"]`; explicit origins only. |
| `MAX_REQUEST_BODY_BYTES`, `MAX_MESSAGES_PER_REQUEST` | `1048576` bytes, `100` messages by default. |
| `LOG_LEVEL` | `INFO`; application logs contain selected metadata, not request content. |

Rate and concurrency limits are process-local; use a single backend worker if relying on those limits. Database dialects besides SQLite require appropriate async drivers and migration review.

## Authentication and endpoints

Base URL for all paths below: `http://localhost:8000`. JSON requests require `Content-Type: application/json`; protected endpoints require `Authorization: Bearer <YOUR_PROXY_KEY>`. GET requests and bodyless POSTs do not require JSON bodies. All endpoints can also encounter `413 REQUEST_TOO_LARGE` or `500 INTERNAL_ERROR`; malformed JSON or invalid fields produce `422 INVALID_REQUEST`. The error table below gives exact messages. Unknown paths/methods may receive FastAPI's standard 404/405 response shape.

| Method and path | Authentication | Purpose | Other important errors |
|---|---|---|---|
| `POST /api/v1/auth/register` | Public | Create account | 409, 422, 429 |
| `POST /api/v1/auth/login` | Public | Verify credentials and retrieve key | 401, 422, 429 |
| `POST /api/v1/auth/regenerate-key` | Bearer | Rotate active key | 401 |
| `POST /api/v1/auth/logout` | Bearer | Browser sign-out acknowledgement | 401 |
| `GET /api/v1/users/me` | Bearer | Profile and usage | 401 |
| `POST /api/v1/chat/completions` | Bearer + JSON | Forward chat to DeepSeek | 401, 413, 422, 429, 502, 503, 504; upstream statuses also pass through |
| `GET /health` | Public | Database connectivity check | 503 |

### Register

`POST /api/v1/auth/register` accepts:

```json
{"username":"developer1","email":"developer@example.com","password":"ExamplePassword42!"}
```

Username and email are trimmed and lowercased. Username must match `[a-z0-9_]{3,32}`, email must be valid, and password must be 8–128 characters. Extra fields are rejected. The example password is a placeholder; use a unique password. Success: **201**:

```json
{"message":"Registration successful","user":{"id":1,"username":"developer1","email":"developer@example.com"}}
```

Registration does not issue a key. An already registered username or email returns `409 ACCOUNT_EXISTS`.

### Login and key lifecycle

`POST /api/v1/auth/login`:

```json
{"email":"developer@example.com","password":"ExamplePassword42!"}
```

Password must contain 1–128 characters. Success: **200**, illustrative values:

```json
{"auth_key":"YOUR_PROXY_KEY","token_type":"bearer","expires_at":"2027-01-01T12:00:00Z","user":{"id":1,"username":"developer1","email":"developer@example.com"},"message":"API key issued successfully"}
```

The first login creates a key; subsequent logins reuse the active, unexpired recoverable key and its original expiry. After expiry or revocation, login issues a new one. An inactive account or wrong credentials returns `401 INVALID_CREDENTIALS`. Protected requests use the returned key:

```http
Authorization: Bearer YOUR_PROXY_KEY
```

`POST /api/v1/auth/regenerate-key` requires the current bearer key and no body. On **200** it returns the same shape as login, with `message` equal to `API key regenerated successfully` and a new `auth_key` and expiry. The old key is revoked; update integrations. Already authenticated requests may finish. Expired keys cannot regenerate: log in first. Login and regeneration responses have `Cache-Control: no-store`.

`POST /api/v1/auth/logout` requires the bearer key and no body. **200**:

```json
{"message":"Logout successful"}
```

Logout does **not** revoke the key. The browser clears its in-memory session; external integrations continue working. Regenerate to revoke the current key.

### Profile and usage

`GET /api/v1/users/me` requires the bearer key, no body. **200**, illustrative:

```json
{"id":1,"username":"developer1","email":"developer@example.com","key_prefix":"proxy_abcd","key_expires_at":"2027-01-01T12:00:00Z","total_requests":5,"successful_requests":3,"failed_requests":1,"pending_requests":1,"created_at":"2026-12-01T12:00:00Z"}
```

Usage covers chat requests across historical keys. Authenticated invalid requests and rate rejections can count as failed; in-progress requests are pending. `total_requests` equals successful + failed + pending. The profile does not return the full key.

### Health

`GET /health` requires no headers or body. **200**: `{"status":"healthy","database":"connected"}`. Database connection failure returns **503**: `{"status":"unhealthy","database":"unavailable"}`. This runs `SELECT 1`, not a migration check or DeepSeek check.

## Chat completions

`POST /api/v1/chat/completions` requires the proxy bearer key and a JSON body. Exactly one of `prompt` or `messages` must be non-null; extra fields are forbidden. A simple request:

```json
{"prompt":"Explain FastAPI","stream":false}
```

The proxy converts `prompt` into one user message before forwarding. For conversation context, supply the full history yourself:

```json
{"messages":[{"role":"system","content":"Answer concisely."},{"role":"user","content":"What is FastAPI?"},{"role":"assistant","content":"A Python web framework."},{"role":"user","content":"What is it used for?"}],"model":"deepseek-flash","temperature":0.7,"stream":false}
```

### Request fields

| Field | Rules |
|---|---|
| `prompt` | String, 1–1,048,576 characters, not whitespace only. Use instead of `messages`. Whole-body byte limit also applies. |
| `messages` | Nonempty array; schema maximum 10,000, with the configured `MAX_MESSAGES_PER_REQUEST` limit (default 100). Use instead of `prompt`. |
| `messages[].role` | Required: `system`, `user`, `assistant`, or `tool`. |
| `messages[].content` | Required nonblank string, 1–1,048,576 characters. |
| `messages[].name` | Optional, up to 64 characters, matching `[a-zA-Z0-9_-]+`. |
| `messages[].tool_call_id` | Required for `tool` role, maximum 128 characters; forbidden for other roles. Accepting this field does not implement tool execution or tool definitions. |
| `model` | Optional `deepseek-flash` or `deepseek-v4-pro`; omitted uses `DEEPSEEK_MODEL`. |
| `stream` | Boolean, default `false`. |
| `temperature` | Optional number from 0 to 2 inclusive. |
| `top_p` | Optional number greater than 0 and at most 1. |
| `max_tokens` | Optional integer 1–393216. Actual upstream limits may be lower. |
| `stop` | Optional nonempty string or array of 1–16 nonempty strings, each at most 512 UTF-8 bytes. |
| `stream_options` | Optional object `{"include_usage":true}`; allowed only when `stream` is true. `include_usage` defaults to false. |
| `thinking` | Optional object `{"type":"enabled"}` or `{"type":"disabled"}`. |
| `reasoning_effort` | Optional `none`, `low`, `high`, or `max`. |

Nested message and option objects also reject extra fields. The schema validates this subset; DeepSeek may reject a supported field/model combination or impose additional limits. Image input, tool definitions/execution and complete OpenAI API compatibility are not implemented.

### Responses and streaming

For a successful non-stream request, the original upstream JSON and HTTP status pass through. Illustrative **200** body (actual fields and content depend on DeepSeek):

```json
{"choices":[{"message":{"role":"assistant","content":"FastAPI is a Python web framework."}}]}
```

With `"stream":true`, a successful response is `text/event-stream`. The proxy forwards SSE events progressively. Illustrative events:

```text
data: {"choices":[{"delta":{"content":"Hello"}}]}

data: [DONE]
```

Read SSE by event boundaries, handle comments and multiline `data:` fields, parse JSON data and concatenate applicable `choices[].delta.content`. Other deltas, including reasoning, can appear. `[DONE]` marks completion; if a stream ends without it, treat the output as incomplete. Network chunks are not guaranteed to align with characters, lines or events. Once response headers have been sent, an interruption can close the stream without changing its original status or emitting an error event. There are no automatic upstream retries.

### Windows PowerShell 5.1: end-to-end curl.exe examples

These commands use UTF-8 JSON files and `--data-binary @file` to avoid Windows PowerShell 5.1 stripping embedded JSON quotes when calling native programs. They create temporary files in the system temporary directory. Use a fresh username/email, and enter a private password. The variable holding a password is plaintext for this terminal session; do not share it or the files. Clean them up afterwards. Commands are also suitable for PowerShell 7.

```powershell
$base = 'http://localhost:8000'
$registerFile = Join-Path $env:TEMP 'proxy-register-example.json'
$loginFile = Join-Path $env:TEMP 'proxy-login-example.json'
$chatFile = Join-Path $env:TEMP 'proxy-chat-example.json'
$utf8 = New-Object System.Text.UTF8Encoding($false)
$email = 'developer@example.com' # choose a new address
$password = Read-Host 'Choose the account password'
$registerJson = @{ username = 'developer1'; email = $email; password = $password } | ConvertTo-Json -Compress
[System.IO.File]::WriteAllText($registerFile, $registerJson, $utf8)
curl.exe -sS -X POST "$base/api/v1/auth/register" -H 'Content-Type: application/json' --data-binary "@$registerFile"

$loginJson = @{ email = $email; password = $password } | ConvertTo-Json -Compress
[System.IO.File]::WriteAllText($loginFile, $loginJson, $utf8)
$loginResponse = curl.exe -sS -X POST "$base/api/v1/auth/login" -H 'Content-Type: application/json' --data-binary "@$loginFile" | ConvertFrom-Json
if (-not $loginResponse.auth_key) { throw 'Login failed; inspect the response and credentials.' }
$env:PROXY_KEY = $loginResponse.auth_key
curl.exe -sS "$base/api/v1/users/me" -H "Authorization: Bearer $env:PROXY_KEY"

# Non-streaming chat; requires a configured company key and may incur charges.
[System.IO.File]::WriteAllText($chatFile, '{"prompt":"Explain FastAPI","stream":false}', $utf8)
curl.exe -sS -X POST "$base/api/v1/chat/completions" -H "Authorization: Bearer $env:PROXY_KEY" -H 'Content-Type: application/json' --data-binary "@$chatFile"

# Streaming chat: -N disables curl output buffering.
[System.IO.File]::WriteAllText($chatFile, '{"prompt":"Explain asynchronous Python","stream":true}', $utf8)
curl.exe -sS -N -X POST "$base/api/v1/chat/completions" -H "Authorization: Bearer $env:PROXY_KEY" -H 'Content-Type: application/json' --data-binary "@$chatFile"

# Clean up local password-bearing files and variables after use.
Remove-Item -LiteralPath $registerFile, $loginFile, $chatFile
Remove-Variable password, registerJson, loginJson, loginResponse -ErrorAction SilentlyContinue
Remove-Item Env:PROXY_KEY -ErrorAction SilentlyContinue
```

For a previously registered account, skip registration and enter its password. Registration and login share a rate limit, so retry after `Retry-After` if needed. Do not paste Bash-style `-d '{"prompt":...}'` directly into Windows PowerShell 5.1: the native command can receive invalid JSON. The dashboard generates a Bash curl example in `frontend/src/pages/Dashboard.jsx:72`, and the README labels its example Bash at `README.md:257`; these snippets are not Windows PowerShell 5.1 syntax. The request itself is valid according to `backend/app/schemas.py:202`.

### Python httpx

Install `httpx` in your Python environment. Set `PROXY_KEY` to your login key in the same terminal, without sharing it. The following are separate programs. Requests may incur charges.

Non-streaming:

```python
import os
import httpx
API_KEY = "YOUR API KEY"
response = httpx.post(
    "http://localhost:8000/api/v1/chat/completions",
    headers={"Authorization": f"Bearer {API_KEY}"},
    json={"prompt": "Explain FastAPI", "stream": False},
    timeout=120.0,
)
response.raise_for_status()
print(response.json())
```

Streaming; this prints raw SSE lines so all event types remain visible:

```python
import os
import httpx
API_KEY = "YOUR API KEY"
with httpx.stream(
    "POST",
    "http://localhost:8000/api/v1/chat/completions",
    headers={"Authorization": f"Bearer {API_KEY}"},
    json={"messages": [{"role": "user", "content": "Explain FastAPI"}], "stream": True},
    timeout=120.0,
) as response:
    response.raise_for_status()
    for line in response.iter_lines():
        print(line, flush=True)
```

## Errors and troubleshooting

Proxy-defined errors normally include `X-Response-Origin: proxy`, `X-Request-ID`, and a body such as:

```json
{"error":{"code":"INVALID_API_KEY","message":"The authentication key is invalid or expired.","request_id":"req_example"}}
```

| HTTP | Actual proxy code | Actual message |
|---|---|---|
| 401 | `INVALID_API_KEY` | The authentication key is invalid or expired. |
| 401 | `INVALID_CREDENTIALS` | Invalid email or password. |
| 409 | `ACCOUNT_EXISTS` | The username or email is already registered. |
| 413 | `REQUEST_TOO_LARGE` | The request body exceeds the configured limit. |
| 422 | `INVALID_REQUEST` | Request validation failed. Check the documented fields and limits. |
| 422 | `INVALID_REQUEST` | Too many conversation messages. |
| 429 | `RATE_LIMITED` | Too many requests. Try again later. |
| 429 | `RATE_LIMITED` | Rate limiter capacity reached. Try again later. |
| 429 | `CONCURRENCY_LIMIT` | Too many active generations. |
| 499 | `CLIENT_DISCONNECTED` | The client disconnected. |
| 500 | `INTERNAL_ERROR` | An internal error occurred. |
| 502 | `INVALID_UPSTREAM_STREAM` | DeepSeek returned an unexpected streaming format. |
| 502 | `UNSAFE_UPSTREAM_RESPONSE` | The upstream response was blocked for credential safety. |
| 502 | `UPSTREAM_UNAVAILABLE` | Could not connect to DeepSeek. |
| 502 | `UPSTREAM_UNAVAILABLE` | The DeepSeek connection was interrupted. |
| 503 | `DEEPSEEK_NOT_CONFIGURED` | Configure the backend DEEPSEEK_API_KEY to enable chat. |
| 504 | `UPSTREAM_TIMEOUT` | DeepSeek did not respond in time. |

401 authentication errors include `WWW-Authenticate: Bearer`; 429 responses include `Retry-After` seconds. A 499 may not reach the disconnected client. `EXPIRED_API_KEY`, `RATE_LIMIT_EXCEEDED`, `DEEPSEEK_TIMEOUT`, `DEEPSEEK_API_ERROR`, and `INTERNAL_SERVER_ERROR` are **not** implemented proxy codes: expiry uses `INVALID_API_KEY`, rate limits use `RATE_LIMITED`, timeouts use `UPSTREAM_TIMEOUT`, and internal failures use `INTERNAL_ERROR`.

Upstream non-success responses retain DeepSeek's own status and body and normally have `X-Response-Origin: deepseek`; their codes and messages are controlled by DeepSeek, not the proxy table. For example, an upstream 401 or 402 may indicate a company credential or balance issue, rather than invalidating the user's proxy key. Credential safety checks can instead block a response. `/health` has its separate status body above.

If registration/login returns `INTERNAL_ERROR`, check the database URL and run migrations: connectivity alone does not prove tables exist. The middleware deliberately omits exception details from `request_failed` logs to avoid leaking data. If chat returns `DEEPSEEK_NOT_CONFIGURED`, configure the company key in the backend and restart. If a stream displays only at the end, use `curl.exe -N` or Python instead of Swagger and check intermediaries for buffering.

## Frontend walkthrough

1. Open the frontend, register with a unique username/email and password, then sign in. Login obtains the proxy key.
2. **Overview** displays request counts, key prefix and expiry. Reveal/copy the key, or choose **Regenerate key** and confirm to replace it. Generated examples contain your actual key, so treat copied snippets as secrets.
3. Open **Playground**, enter a message and send it. Toggle streaming as desired; use **Stop generation** to interrupt or **Clear chat** to start over. Follow-ups include conversation history from the current browser session.
4. **Sign out** clears the browser session but does not revoke the proxy key. Browser key and conversation state live in memory; a page refresh requires login again.

## Suggested verification sequence

1. Start both services and apply migrations as shown above. Check `GET /health` and `/docs`.
2. Register a new account, login, and call `/api/v1/users/me`. These steps do not need a company DeepSeek credential.
3. Set the company key in `backend/.env`, restart the backend, then test non-stream and stream chat using the PowerShell or Python examples. Confirm the SSE stream ends in `[DONE]`; inspect upstream errors separately.
4. To test rotation, call `/api/v1/auth/regenerate-key` with the current bearer key and retain the returned replacement. The old key should then return 401; the new key should access the profile. Logout should leave the new key usable.
5. Check usage in the profile or dashboard. Avoid submitting real secrets, prompts or customer data in shared logs or documentation.

The project documents mock-based upstream tests; successful live DeepSeek access depends on valid server credentials, account availability, network access and upstream behavior.
# Token and spending limits

An approved user can call `GET /api/v1/users/me/limits` with their proxy bearer key to see their applicable limits, UTC reset times, provider-reported token consumption, retained token reservations, estimated USD spending and remaining amounts. A null remaining value means unlimited or unavailable; the accompanying unknown flag distinguishes missing records. Global USD spending caps apply across users as well as being inherited by individual users. Spending reservations require effective USD input, output, cache-hit and cache-miss pricing for the requested model and fail closed with HTTP 503 `PRICING_UNAVAILABLE` when it is unavailable. Unknown previous consumption can also produce HTTP 503 `QUOTA_UNAVAILABLE`.

Input reservations are an estimate: four times the UTF-8 byte length of the serialized messages plus 2,048 tokens. The output allowance is reserved using `max_tokens`; when omitted and a token or spending policy applies, the proxy sets it to the configured maximum or 4,096. The estimate is not a proven upper bound on provider tokenization, and estimated costs are not provider invoices. Complete provider usage replaces the reservation; incomplete or missing usage retains it until the UTC window resets. Expired leased slots can be recovered locally; older reservations without a lease remain fail-closed. Recovery does not establish whether DeepSeek finished or billed the request.
## Personal usage and model access

Use the proxy bearer key with `GET /api/v1/users/me/requests?page=1&page_size=20` for paginated personal request metadata, including provider usage when available. `GET /api/v1/users/me/models` returns the current model availability and per-model output cap for that user. These endpoints do not return other users' records. Administrator management is separate: `/api/v1/admin/administrators` requires an administrator session, and sensitive changes require password reauthentication.
