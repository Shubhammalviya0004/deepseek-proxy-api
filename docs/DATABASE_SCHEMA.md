# Database schema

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

Usernames are trimmed/lowercased ASCII letters, digits and underscores, 3–32 characters. Emails are normalized to trimmed lowercase using EmailStr. Unique indexes enforce both under races. Passwords use Argon2id, never fast hashes. Opaque keys use 256 bits of randomness and SHA-256 hashes. `key_prefix` exposes only the configured prefix and four random characters.

`uq_one_active_key(user_id, active_slot)` enforces one active key; a check limits the slot to 1 or NULL. Login reuses the active unexpired key, including after logout. Its encrypted copy is recovered with the separately persisted Fernet secret, never from the hash. Migration `0002` adds nullable `key_ciphertext` without rewriting existing records. Presenting a legacy key backfills its encrypted copy; login otherwise replaces an unrecoverable legacy key once. Expired keys can retain slot 1 but never authenticate; login revokes them while creating a replacement. Revocation during replacement clears the old encrypted copy. Foreign keys preserve account/key/request ownership. Request usage has an index on `(user_id, completion_status, status_code)`.

The custom UTC datetime type binds naive UTC for database portability and restores timezone-aware UTC values on reads. API timestamps serialize with UTC offsets. The initial migration is explicit and immutable; new changes require new revisions.

Usage counts are derived from request logs, never duplicate counters:

- Total: every authenticated POST to the chat endpoint, including malformed/oversized inputs and rate rejections.
- Successful: completed requests with status 2xx; streams also require the original `[DONE]` marker.
- Failed: failed/upstream error/rate-limited/cancelled/interrupted attempts, including interrupted HTTP 200 streams.
- Pending: records still in `started`; `total = successful + failed + pending`.

An abrupt process kill can leave `started` records pending. This implementation does not infer that a crashed generation completed. Operational reconciliation and retention policies are future work. Duration measures authentication/validation/generation/forwarding through finalization. Disconnections use completion state to distinguish an incomplete stream from a successful HTTP header.

No prompts, messages, response content, raw credentials or authorization headers are stored. History remains through rotation and logout. SQLAlchemy repositories use portable expressions; PostgreSQL/MySQL migration still requires installing a compatible async driver and reviewing dialect-specific migration behavior. Those engines have not been tested here.
