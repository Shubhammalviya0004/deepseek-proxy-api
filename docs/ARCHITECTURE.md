# Architecture

This local application is a FastAPI backend and a separately served React/Vite console. External applications and the browser use the same bearer authentication and chat endpoint. The backend alone owns the DeepSeek credential.

Implementation plan followed: inspect and research; configure async database and migrations; implement account/key lifecycle; add transparent JSON/SSE proxying; enforce limits and usage accounting; verify backend; implement React; verify frontend and local integration; document results.

```mermaid
flowchart LR
  Web[React console] --> API[FastAPI]
  External[curl / Python / Postman] --> API
  API --> Auth[Opaque key validation]
  Auth --> Limit[User rate and concurrency limits]
  Limit --> Proxy[Shared async HTTPX client]
  Proxy --> DS[Official DeepSeek API]
  Auth --> DB[(SQLite)]
  API --> Usage[Metadata-only usage]
  Usage --> DB
```

Responsibilities:

- `core`: secret-safe settings, hashing, process-local rate limiter, error types and structured logging.
- `database`, `models`, `alembic`: async session factory, UTC model types and explicit versioned schema.
- `repositories`: account/key transactions and indexed request aggregates.
- `services`: authentication orchestration and upstream connection/credential guards.
- `dependencies`: shared HTTPBearer authentication and authentication abuse protection.
- `routers`: seven asynchronous API endpoints.
- `middleware`: bounded request bodies, request IDs, sanitized failures and one usage record per authenticated chat attempt.
- `frontend`: memory-only authentication and conversation state, dashboard, safe Markdown and incremental SSE rendering.

## Database and transactions

SQLite uses foreign keys, WAL and a 10-second busy timeout. Relative database paths resolve against `backend/` independent of the command's working directory. No implicit table creation happens during application startup: run Alembic first.

Keys have a nullable `active_slot`. A unique `(user_id, active_slot)` pair permits historical NULL slots and at most one slot with value 1. Login and regeneration first acquire a database lock by updating the user row. Login reuses an active, unexpired key's encrypted copy; first login or expiry/revocation creates a replacement. Regeneration validates and revokes the current key before insertion. A failed insert rolls back revocation. Concurrent regeneration with one old key succeeds at most once; concurrent logins share the same active key. Logout only clears browser state, preserving integrations. No process-local lock is relied on for key correctness. Fernet encryption uses a separate persistent secret; only hashes authenticate requests.

Authentication closes its transaction before generation. Usage starts in a short transaction, and rate admission happens before body parsing, including malformed requests. Usage finalizes in another transaction after the response/stream ends. Long-running generations never retain a database session or transaction. Users and key records are detached metadata while the stream runs.

## Request and streaming behavior

Normal bodies are forwarded as bytes with their original status. Successful streams forward original decoded SSE bytes in order, including comments, whitespace and `[DONE]`. HTTP compression and transfer encoding can differ; the SSE event bytes do not. Only content type and Retry-After are allowlisted upstream headers. Proxy responses have `X-Response-Origin: proxy`; upstream responses have `X-Response-Origin: deepseek`. The frontend uses that distinction to avoid logging out on upstream 401 errors.

Before streaming begins, upstream HTTP errors preserve their status/body. After headers begin, failures end the stream; the status cannot be changed. The browser treats a missing `[DONE]` or a non-stop finish reason as incomplete and preserves partial output. Stop/clear/navigation abort active Fetch requests; the backend closes HTTPX responses and releases concurrency slots on cancellation. A disconnect watcher also cancels upstream work while waiting for headers or buffering a normal response; pre-response disconnects are recorded with status 499 and cancelled state. There are no automatic retries.

A bounded credential guard retains only a possible prefix of protected credentials. Normal safe bytes flow immediately. If upstream exceptionally reflects the company or current user key, the proxy blocks the normal response with 502, or terminates an already-started stream. Security takes precedence over response transparency. This guard is defense in depth for literal/common encoded reflections, not arbitrary transformations of a credential by an untrusted upstream.

## Process and resource limits

Run **one backend worker**. Sliding rate windows and generation concurrency slots are atomic within that process. Identities expire after inactivity; the rate limiter rejects new identities when full rather than evicting active windows. A shared limiter would be needed for multiple processes. Window state resets on restart. SQL constraints remain authoritative for key rotation across processes.

Request bodies are bounded before JSON parsing, including chunked uploads. Message count, password length, prompt length and generation parameters are bounded. HTTPX connection pooling and phase-specific timeouts are configured at lifespan startup and closed on shutdown. Non-streaming responses must be buffered for faithful pass-through; upstream response size and maximum generation duration beyond read-idle timeout are not currently independently capped.

## Official API research

Reviewed 2026-11-28:

- [First API call](https://api-docs.deepseek.com/): HTTPS base URL, bearer authentication and current model names.
- [Create chat completion](https://api-docs.deepseek.com/api/create-chat-completion): POST `/chat/completions`, request controls, text roles and SSE framing.
- [Thinking mode](https://api-docs.deepseek.com/guides/thinking_mode/): separate `reasoning_content`; text-only follow-up conversations omit prior reasoning.
- [Error codes](https://api-docs.deepseek.com/quick_start/error_codes/): upstream HTTP errors are preserved.

Verified allowlist: `deepseek-flash`, `deepseek-v4-pro`. The proxy deliberately exposes a text chat subset. Tools execution, uploads, image inputs, beta prefix completion, other API families and full OpenAI compatibility are outside this implementation. Tool-role text with a call ID is schema-valid, but tool definitions and assistant tool calls are not exposed; upstream may reject orphan tool messages. Unknown request fields are rejected. Model availability still depends on the company's upstream account.
