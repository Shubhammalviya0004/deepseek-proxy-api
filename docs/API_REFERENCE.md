# API reference

Base URL: `http://localhost:8000`. Interactive schemas/examples: `/docs`, `/redoc`, `/openapi.json`.

| Method | Path | Body / result |
|---|---|---|
| POST | `/api/v1/auth/register` | `{username,email,password}` → 201 `{message,user}` |
| POST | `/api/v1/auth/login` | `{email,password}` → `{auth_key,token_type,expires_at,user,message}` |
| POST | `/api/v1/auth/regenerate-key` | Bearer current key → new key response |
| POST | `/api/v1/auth/logout` | Bearer key → sign-out message; key remains valid |
| GET | `/api/v1/users/me` | Bearer key → profile, prefix, expiry and usage counts |
| POST | `/api/v1/chat/completions` | Bearer key → original DeepSeek JSON or SSE |
| GET | `/health` | Database connectivity only; 200/503 |

Authentication header: `Authorization: Bearer YOUR_PROXY_KEY`. Use Swagger Authorize after login. Login returns the same active, unexpired key and original expiry with `Cache-Control: no-store`. First login or an expired/revoked/unrecoverable legacy key requires a new key; explicit regeneration replaces the current key. Authentication uses hashes; a separately encrypted copy enables retrieval. Logout clears browser state and leaves the integration key valid. Protected-route failures return 401, `WWW-Authenticate: Bearer`, and `INVALID_API_KEY`. Login credentials failures use `INVALID_CREDENTIALS`.

```json
{"prompt":"Explain FastAPI","stream":false}
```

```json
{"messages":[{"role":"user","content":"What is async Python?"},{"role":"assistant","content":"It supports concurrent I/O."},{"role":"user","content":"Show an example."}],"stream":true}
```

Exactly one of prompt/messages is required. Empty/blank content is rejected. Optional controls: `model` (verified allowlist), `temperature` 0–2, `top_p` >0–1, `max_tokens` 1–393216, `stop` (1–16 nonempty sequences, ≤512 UTF-8 bytes each), `thinking: {type: enabled|disabled}`, `reasoning_effort: none|low|high|max`, `stream_options: {include_usage: boolean}` with streaming only. Some sampling controls have no effect in thinking mode; see the current official docs linked in ARCHITECTURE.md. The actual upstream model/context limits still apply.

Messages support textual system/user/assistant/tool roles, optional name and required tool_call_id for tool messages. Media, arbitrary URLs/headers, tools definitions and unverified model names are rejected. Use text-only user/assistant history from the frontend. Default request limit is 1 MiB, 100 messages, 30 chat requests/minute/user, 3 active generations/user. Limits are configurable.

Proxy errors:

```json
{"error":{"code":"INVALID_API_KEY","message":"The authentication key is invalid or expired.","request_id":"req_example"}}
```

Proxy validation errors do not echo input values. Statuses: 401 authentication, 409 duplicate, 413 body limit, 422 validation, 429 rate/concurrency with Retry-After, 500 internal, 502 upstream connection/protocol/credential guard, 503 missing DeepSeek configuration, 504 timeout. Upstream errors retain their original status and bytes, including upstream 401/402/429/5xx. `X-Response-Origin` distinguishes proxy and upstream; do not clear browser auth for upstream 401. `X-Request-ID` correlates sanitized usage metadata.

SSE is `text/event-stream` with `Cache-Control: no-cache, no-transform` and `X-Accel-Buffering: no`. Parse complete SSE events, not individual network chunks. Reasoning and answer deltas are separate. Require `[DONE]`; missing completion means interrupted. Once headers begin, the status is fixed and failures close the stream. Requests authenticated before key rotation may finish; revocation applies to later authentication. Swagger can buffer SSE: use the frontend, `curl -N` or streaming Python to observe progressive delivery.
