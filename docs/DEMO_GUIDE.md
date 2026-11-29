# Local demonstration

Start backend and frontend using README.md. Use `http://localhost:5173` so the default CORS origin matches. The example database and environment settings are local only. Keep prompts short when deliberately testing a real paid account.

## Without DeepSeek credentials

1. Open `/register`; test username/email/password confirmation, then register a fresh account.
2. Log in. The dashboard shows the new personal proxy key, expiry and actual request statistics.
3. Show/hide and copy the key. Treat the generated curl/Python examples as credentials. Switch language and streaming mode; confirm the URL and key match your session.
4. Open `http://localhost:8000/docs`, copy the **proxy** key into Authorize, and call `/api/v1/users/me`. Use Health without authorizing; it never calls DeepSeek.
5. Open the playground. Send a prompt: without backend credentials, expect `DEEPSEEK_NOT_CONFIGURED`, never a fake answer. Return to Overview and refresh usage; this attempt counts as failed.
6. Regenerate the key using the confirmation dialog. Verify the displayed expiry/examples update. The old key must get 401 from `/users/me`; the new one gets 200. Swagger must be reauthorized.
7. Sign out and verify the same proxy key still gets 200 on the profile endpoint. Log in again and confirm the displayed key and expiry are unchanged. Refreshing also loses the in-memory browser session; login retrieves the same active key. Use Regenerate key to invalidate a copied key.

Run `python scripts/local_smoke.py` against port 8000 for a non-billable real HTTP lifecycle check. It creates a local smoke account. For UI-to-HTTP-to-database automation, use the separate credential-free test server on port 8001 and `npm run test:integration` as documented in README.md.

## With manually configured live credentials

1. Put the company's key in backend/.env only; select a verified model and restart the backend.
2. Log in, authorize Swagger with your proxy key, and send `{ "prompt": "Explain FastAPI in one sentence", "stream": false }`. The response must have the original DeepSeek JSON body and upstream status; inspect `X-Response-Origin: deepseek`.
3. Open Playground with streaming enabled; send a brief question and watch incremental text. Reasoning, if present, stays in a separate disclosure section.
4. Ask a contextual follow-up. Prior user and completed assistant messages are included; reasoning is omitted for this text-only flow.
5. Request a longer answer, then Stop Generation. Partial output must remain with a stopped label. Clear Chat must abort an active request before removing messages.
6. Disable streaming and verify a normal response. Test Markdown, fenced Python/JavaScript/JSON code, Copy code, and safe links. HTML/script content must not execute; remote Markdown images are suppressed.
7. Revisit Overview and refresh activity. Completed 2xx responses count successful; interrupted/cancelled ones count failed. Usage remains after key rotation.

Live verification was not performed during implementation because no company credential was supplied. It remains a manual check; do not label it passed based on mock tests.

## Isolated failure scenarios

Run `python -m pytest -v` for expired/revoked/inactive keys, concurrent duplicate registration, atomic rotation/rollback, rate limits, body limits, upstream errors, connection failures, timeouts, streaming interruptions, disconnect cleanup and secret reflection. These use temporary databases and mocked upstream transports; no paid credentials are needed.

For Postman rate checks, run a dedicated local backend with no company key and RATE_LIMIT_PER_MINUTE=1. Login with a fresh account, set `isolated_rate_limit_test=true`, and run only the two rate-folder requests within 60 seconds. Expect 503 (missing configuration) then 429 with Retry-After. Never run a paid request loop to demonstrate limiting. Default Postman chat requests are skipped unless explicitly enabled.

## Manual browser checks still required

No browser automation/visual inspection is available in the provided tool environment. DOM tests do not prove layout or browser policy behavior. Verify these on a real browser:

- Desktop at 1440px and mobile at 390px/320px; no page overflow, usable navigation, readable forms/cards, scrolling conversation and visible composer.
- Keyboard focus, form errors, key confirmation dialog, links, show/hide and copy controls.
- Clipboard permissions; copy key/code correctly, and handle denied permission clearly.
- Actual browser CORS and CSP, including Vite hot reload. Check localhost vs 127.0.0.1 origin configuration.
- Navigation away from an active generation, Clear Chat while generating, disconnects and partial response labels.
- Browser dev tools: outgoing chat headers use your proxy key; no company credential occurs in frontend assets, responses or storage. No raw key in URLs, console logs, localStorage or sessionStorage.
- Real DeepSeek JSON/SSE and account-specific model availability after the developer supplies credentials.

Deployment status: **Out of current scope — deployment will be performed manually by the developer later.**
