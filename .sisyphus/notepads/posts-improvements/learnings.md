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


## 2025-05-04 � PostItem Model Update (Wave 1)

- Added hook: str | None = None and ody: str | None = None to PostItem in ackend/models/schemas.py`n- Modified _format_post() in ackend/services/post_generator.py to return dicts with content, hook, ody instead of plain strings
- Updated generate_posts() to pass hook and ody through to PostItem constructor
- _rate_posts_batch() unchanged � it reads p['content'] which still exists in the dicts
- Deduplication logic updated to use content string as the dedup key while preserving full dicts
- content field remains the combined display string (backward compatible)
- All 24 tests pass, ruff check clean on modified files
- PostItem usages found: worker.py (import + _write_posts_to_state), schemas.py (JobResponse field), post_generator.py (import + return type + constructor) � all compatible with new optional fields


## Task: Video Title Storage in Job State
- Modified JobResponse to include ideo_title: str | None = None for backward compatibility.
- Changed VideoDownloader.download() and download_audio() to return 	uple[Path, str | None] � title extracted from yt-dlp info_dict during fresh downloads; None for cache/local hits.
- Added _write_video_title_to_state() helper in worker.py (read-modify-write pattern on Redis job:{id}:state).
- Updated all JobResponse constructions in main.py to include ideo_title.
- All 24 tests pass; ruff formatting applied.

