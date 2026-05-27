<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-05-25 | Updated: 2026-05-25 -->

# routers

## Purpose
FastAPI routers split by domain: native auth (register/login/me), OAuth integration with publishing platforms (YouTube, TikTok), saved post collections, and per-user processing presets. Each router is mounted into `../main.py` with its own prefix.

## Key Files

| File | Description |
|------|-------------|
| `auth.py` | JWT register/login/me — mounted at `/auth` |
| `oauth.py` | YouTube + TikTok OAuth connect/callback/disconnect — also mounted at `/auth` (shared prefix) |
| `posts.py` | Saved post collections per user — mounted at `/posts` |
| `presets.py` | Per-user job presets, 90-day TTL — mounted at `/presets` |
| `__init__.py` | Empty package marker |

## Endpoints At A Glance

| Router | Method | Path | Auth | Purpose |
|--------|--------|------|------|---------|
| auth | `POST` | `/auth/register` | guest | Create user (username ≥3, password ≥6) |
| auth | `POST` | `/auth/login` | guest | OAuth2-form login → JWT |
| auth | `GET` | `/auth/me` | JWT | Current user profile |
| oauth | `GET` | `/auth/youtube/connect` | JWT | Redirect into Google OAuth |
| oauth | `GET` | `/auth/youtube/callback` | guest | Exchange code, store Fernet-encrypted tokens |
| oauth | `DELETE` | `/auth/youtube/disconnect` | JWT | Drop stored YouTube tokens |
| oauth | `GET` | `/auth/tiktok/connect` | JWT | Redirect into TikTok OAuth |
| oauth | `GET` | `/auth/tiktok/callback` | guest | Exchange code, store Fernet-encrypted tokens |
| oauth | `DELETE` | `/auth/tiktok/disconnect` | JWT | Drop stored TikTok tokens |
| oauth | `GET` | `/auth/connections` | JWT | `{youtube: bool, tiktok: bool}` |
| posts | `GET` | `/posts` | JWT | List collections (search + platform filter, paginated) |
| posts | `GET` | `/posts/{id}` | JWT | Full collection |
| posts | `GET` | `/posts/{id}/download` | JWT | Emoji-formatted `.txt` export |
| posts | `DELETE` | `/posts/{id}` | JWT | Delete from Redis |
| presets | `GET` | `/presets` | JWT | List presets |
| presets | `POST` | `/presets` | JWT | Save preset (name + config) |
| presets | `DELETE` | `/presets/{name}` | JWT | Remove preset |

## Redis Keys Owned Here

| Key | TTL | Owner | Purpose |
|-----|-----|-------|---------|
| `oauth_state:{uuid}` | 600s | oauth.py | Pending OAuth state → username |
| `oauth:{username}:youtube` | none | oauth.py | Fernet-encrypted YouTube tokens |
| `oauth:{username}:tiktok` | none | oauth.py | Fernet-encrypted TikTok tokens |
| `posts:{username}` | none | posts.py | Hash; field = collection_id, value = JSON SavedPostCollection |
| `presets:{username}` | 90d | presets.py | JSON blob `{preset_name: {field: value}}` |

`job:{id}:*` keys are NOT owned by routers — they belong to `../main.py` and `../worker.py`.

## For AI Agents

### Working In This Directory
- Adding a JWT-protected route: `username: str = Depends(get_current_user)` from `../auth.py`. For guest-allowed routes (only the OAuth callbacks), don't take that dependency.
- **Don't reuse the `/auth` prefix for non-auth routes** — `auth.py` and `oauth.py` already share it intentionally; adding a third would make ownership ambiguous.
- Mount changes require editing `../main.py`'s `include_router` calls — the prefix/tags live there, not in the router file.
- Always namespace Redis keys with the entity (`posts:{username}`, never `{username}:posts`). Run `KEYS posts:*` is a real ops query — keep the prefix stable.
- OAuth token encryption goes through `../services/token_encryption.py` (Fernet, key from `OAUTH_ENCRYPTION_KEY`). Never store raw tokens.
- Error shape: raise `HTTPException(status_code=…, detail="…")` — don't return `{"error": …}` dicts manually.

### Testing Requirements
- **There are no router tests today.** `tests/` only covers schemas, helpers, and the analyzer. If you touch a router, add a test using `fastapi.testclient.TestClient` with `fakeredis.FakeStrictRedis()` as the Redis backend.
- The auth flow is the natural smoke test entry point: register → login → use the token on a protected route.

### Common Patterns
- `router = APIRouter()` at module top, route decorators below, no nested routers.
- `_redis = redis.from_url(settings.redis_url)` initialized at module load — share one client per router file.
- Response models declared explicitly via `response_model=...` for list/detail GETs; ad-hoc dicts only for trivial `{"message": "ok"}` cases.
- `OAuth2PasswordRequestForm` for native login form parsing; Pydantic `BaseModel` for everything else.

## Dependencies

### Internal
- `../auth.py` — `get_current_user` dependency + JWT helpers
- `../services/token_encryption.py` — Fernet wrapper for OAuth token storage
- `../services/publisher.py` — `build_auth_url` / `exchange_code` for each platform
- `../models/schemas.py` — `SavedPostCollection`, `PostCollectionSummary`, etc.

### External
- FastAPI (`APIRouter`, `Depends`, `HTTPException`, `OAuth2PasswordRequestForm`)
- `redis` (sync client)
- `cryptography` (Fernet, transitive via `token_encryption.py`)
- `httpx` (for OAuth callback code-exchange HTTP calls, transitive via `publisher.py`)

<!-- MANUAL: Add hand-written notes below this line; they survive regeneration. -->
