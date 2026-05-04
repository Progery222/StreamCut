# StreamCut Posts Improvements — Learnings & Conventions

## Project Conventions
- Backend: Python 3.11, FastAPI, Pydantic Settings
- Frontend: Vanilla HTML/CSS/JS, no framework
- Redis for all persistence (user chose this explicitly)
- Docker Compose: build context is `./backend`
- Russian UI strings in frontend, backend logs in Russian
- Code comments can be Russian
- Prefer `str | None` over `Optional[str]`
- Line length 120 (ruff), target py311, ignores B008, E501

## Key Decisions
- Hook/body separation: Add `hook` and `body` fields to `PostItem`, keep `content` as combined string
- Bold styling: Use CSS `font-weight: 700` NOT `to_unicode_bold()` (doesn't work for Cyrillic)
- Emojis: Added via LLM prompt (context-appropriate), NOT Python post-processing
- Add row: Per-section (Threads section input, X section input), NOT per-post
- Redis persistence: No TTL on post keys
- Post storage: `posts:{username}` hash, field=collection_id, value=JSON
- Video title: Extract from yt-dlp metadata during download
- History tab: New "История" tab in frontend
- Docker Redis: Add `redis_data:/data` volume + `appendonly yes`

## Critical Warnings
- `to_unicode_bold()` only handles ASCII A-Z, a-z, 0-9 — DO NOT extend it
- `PostItem.content` is a single merged string — hook/body separation is LOST after `_format_post()`
- Docker Redis has NO volume mount currently — all data lost on restart
- No searchable video title stored in job state currently
- Do NOT create SQLite/file-based storage
- Do NOT build full inline post editor
- Do NOT modify video shorts pipeline, analyzer, or caption renderer

## File Paths
- Plan: `.sisyphus/plans/posts-improvements.md`
- Notepad: `.sisyphus/notepads/posts-improvements/`
- Evidence: `.sisyphus/evidence/`

## 2026-05-04: Emoji Hooks Prompt Modification

### Changes Made
- Modified all 3 prompts in `_SYSTEM_PROMPTS` dict in `backend/services/post_generator.py`:
  - `meaningful` (Threads)
  - `trigger` (X/Twitter)
  - `bite` (X/Twitter)

### Prompt Additions
- Added emoji instruction: "Start the hook with an emoji that matches the topic/mood (e.g., 🔥 for exciting, 💡 for insights, 🎯 for targeted). The emoji should be the first character of the hook field."
- Added explicit hook/body JSON field instruction: "Return hook and body as separate fields in the JSON response: {\"hook\": \"...\", \"body\": \"...\"}"

### Verification
- `_generate_posts_from_chunk()` already correctly parses `hook` and `body` from LLM response via `_format_post()` helper
- `_rate_posts_batch()` scoring logic unchanged — operates on `p['content']` which is the combined hook+body string
- `python -m ruff check backend/services/post_generator.py` passes cleanly
- `python -m ruff format backend/services/post_generator.py` leaves file unchanged (already formatted)
- Python verification script confirms all 3 prompts format correctly and contain emoji/hook/body instructions

### Key Notes
- Prompts use `{{` / `}}` brace escaping for `.format()` compatibility — must be careful when editing
- Emojis come from LLM, NOT Python post-processing (per project conventions)
- `_format_post()` combines hook+body into `content` string with bold hook via `to_unicode_bold()`

## Redis Persistence Setup (2026-05-04)

### Changes Made
- `docker-compose.yml`: Added `redis_data:/data` volume mount + `command: redis-server --appendonly yes` + top-level `volumes: redis_data:`
- `docker-compose.prod.yml`: Added `command: redis-server --appendonly yes` (volume already existed as `redis-data`)

### Validation
- `docker compose config` passed without errors
- Persistence test: SET testkey → restart redis → GET testkey returned "persisted_value" ✓
- Cleanup: DEL testkey executed

### Notes
- AOF chosen over RDB for durability as per project conventions
- Volume name differs between base (`redis_data`) and prod (`redis-data`) to avoid breaking existing prod setup
- Redis data now survives container restarts — critical for job state, users, OAuth tokens, presets


## 2025-05-04: PostItem Model Update (Wave 1)

- Added hook: str | None = None and body: str | None = None to PostItem in backend/models/schemas.py
- Modified _format_post() in backend/services/post_generator.py to return dicts with content, hook, body instead of plain strings
- Updated generate_posts() to pass hook and body through to PostItem constructor
- _rate_posts_batch() unchanged — it reads p['content'] which still exists in the dicts
- Deduplication logic updated to use content string as the dedup key while preserving full dicts
- content field remains the combined display string (backward compatible)
- All 24 tests pass, ruff check clean on modified files
- PostItem usages found: worker.py (import + _write_posts_to_state), schemas.py (JobResponse field), post_generator.py (import + return type + constructor) — all compatible with new optional fields


## Task: Video Title Storage in Job State
- Modified JobResponse to include video_title: str | None = None for backward compatibility.
- Changed VideoDownloader.download() and download_audio() to return tuple[Path, str | None] — title extracted from yt-dlp info_dict during fresh downloads; None for cache/local hits.
- Added _write_video_title_to_state() helper in worker.py (read-modify-write pattern on Redis job:{id}:state).
- Updated all JobResponse constructions in main.py to include video_title.
- All 24 tests pass; ruff formatting applied.



## Task: Posts Router CRUD Endpoints (2026-05-04)

### Changes Made
- Created backend/routers/posts.py with 4 endpoints:
  - GET /posts — list collections with search, platform, limit, offset filtering
  - GET /posts/{id} — return full SavedPostCollection
  - DELETE /posts/{id} — delete collection from Redis hash
  - GET /posts/{id}/download — return formatted .txt with hook/body separation, platform labels, emojis
- Registered router in backend/main.py: app.include_router(posts_router, prefix='/posts', tags=['posts'])

### Redis Pattern
- Key: posts:{username} (Redis hash)
- Field: collection_id
- Value: JSON string of SavedPostCollection
- No TTL (per project conventions)
- Uses hgetall, hget, hdel, hlen, delete operations

### Auth
- All endpoints use Depends(get_current_user)
- Guest users get 'guest' as username (fallback from auth module)

### Verification
- python -m ruff check backend/routers/posts.py backend/main.py — clean
- python -m ruff format backend/routers/posts.py backend/main.py — formatted
- python -m pytest tests/ -v — all 24 tests pass

### Download Format
- Header with video title emoji (📹)
- Per-post sections with type emoji (🧵 meaningful, 🔥 trigger, 💥 bite)
- Platform label (Threads, X / Twitter)
- Explicit 🔥 HOOK: and 📝 BODY: labels when fields present
- Fallback to content field if hook/body missing
- Safe filename from video title (alphanumeric + spaces/dashes only)


## Task: Update GET /jobs/{job_id}/posts-txt Endpoint (2026-05-04)

### Changes Made
- Updated `download_posts_txt` endpoint in `backend/main.py` (lines 278-332)
- Added `_TYPE_EMOJIS` and `_PLATFORM_LABELS` constants at module level (same mapping as `routers/posts.py`)
- Replaced old hardcoded Russian headers (`=== Смысловой пост (Threads) ===`) with formatted per-post sections

### New Format
- `{emoji} Пост #{i} — {platform_label}` header per post
- `---` separator line under header (`"-" * 30`)
- If `hook` exists: `🔥 HOOK:` label + hook text
- If `body` exists: `📝 BODY:` label + body text
- Fallback: if both `hook` and `body` are null, uses legacy `content` field (backward compatible)
- Footer appended per-post if provided (query param)
- Blank line separator between posts

### Verification
- `python -m ruff check backend/main.py` — no new errors introduced
- `python -m pytest tests/ -v` — all 24 tests pass
- URL path unchanged: `/jobs/{job_id}/posts-txt`
- Auth and error handling preserved exactly

### Key Notes
- Endpoint now mirrors the formatting pattern from `GET /posts/{id}/download` in `routers/posts.py`
- `content` field remains the combined display string for backward compatibility with older jobs
- Emojis come from `_TYPE_EMOJIS` based on `post_type`, NOT extracted from hook text (LLM already puts emoji at start of hook per prompt conventions)


## Task: Persistent Post Storage in Worker (2026-05-04)

### Changes Made
- Added imports: rom datetime import UTC, datetime and rom uuid import uuid4`n- Added SavedPostCollection to imports from models.schemas`n- Added _save_posts_collection() helper in ackend/worker.py:
  - Reads ideo_title from existing job state
  - Creates SavedPostCollection with UUID id, username, video_title, posts, ISO timestamp, job_id
  - Stores in Redis: _redis.hset(f'posts:{username}', collection_id, json.dumps(...)) with NO TTL
  - Returns collection_id
- Modified _pipeline_posts():
  - After post_generator.generate_posts(), calls _save_posts_collection()`n  - Adds post_collection_id=collection_id to final update_job_state()`n- Modified _pipeline_both():
  - Updated _generate_posts_task() to call _save_posts_collection() and return (posts, collection_id)`n  - Updated syncio.gather() unpack to (posts, collection_id), shorts`n  - Adds post_collection_id=collection_id to final update_job_state()`n
### Backward Compatibility
- Existing posts field preserved in job state for current UI
- _write_posts_to_state() signature unchanged
- No TTL added to persistent post keys

### Verification
- python -m ruff check backend/worker.py � clean
- python -m ruff format backend/worker.py � no changes needed
- python -m pytest tests/ -v � all 24 tests pass

