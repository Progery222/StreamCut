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
- Added explicit hook/body JSON field instruction: "Return hook and body as separate fields in the JSON response: {"hook": "...", "body": "..."}"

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
- Added imports: from datetime import UTC, datetime and from uuid import uuid4
- Added SavedPostCollection to imports from models.schemas
- Added _save_posts_collection() helper in backend/worker.py:
  - Reads video_title from existing job state
  - Creates SavedPostCollection with UUID id, username, video_title, posts, ISO timestamp, job_id
  - Stores in Redis: _redis.hset(f'posts:{username}', collection_id, json.dumps(...)) with NO TTL
  - Returns collection_id
- Modified _pipeline_posts():
  - After post_generator.generate_posts(), calls _save_posts_collection()
  - Adds post_collection_id=collection_id to final update_job_state()
- Modified _pipeline_both():
  - Updated _generate_posts_task() to call _save_posts_collection() and return (posts, collection_id)
  - Updated asyncio.gather() unpack to (posts, collection_id), shorts
  - Adds post_collection_id=collection_id to final update_job_state()

### Backward Compatibility
- Existing posts field preserved in job state for current UI
- _write_posts_to_state() signature unchanged
- No TTL added to persistent post keys

### Verification
- python -m ruff check backend/worker.py — clean
- python -m ruff format backend/worker.py — no changes needed
- python -m pytest tests/ -v — all 24 tests pass


## Task: Posts UI Tile Grid with Platform Sections (2026-05-04)

### Changes Made
- `frontend/style.css`:
  - Changed `.posts-grid` to flex column layout with `gap: 2rem` for section separation
  - Added `.posts-section` flex container with gap
  - Added `.posts-section-title` styling: `font-size: 1.1rem`, `font-weight: 700`, with count badge
  - Added `.posts-section-count` badge: accent background, white text, rounded pill
  - Added `.posts-tile-grid`: `grid-template-columns: repeat(auto-fill, minmax(300px, 1fr))`
  - Enhanced `.post-card`: added `box-shadow`, `border-radius: var(--radius-xs)` (8px), hover lift with shadow deepening, `display: flex; flex-direction: column`
  - Added `.post-hook`: `font-weight: 700`, `font-size: 1rem` for bold hooks
  - Added `.post-body`: `font-size: 0.9rem`, `color: var(--text-dim)` for body text
  - Added responsive media queries: 260px min on tablet, 1fr on mobile
  - Preserved glassmorphism design language (backdrop-filter, rgba backgrounds)

- `frontend/app.js`:
  - Rewrote `_renderPosts()` to split posts by platform: `threads`, `x`, `other`
  - Created `orderedPosts = [...threads, ...xPosts, ...other]` to maintain index alignment with `window._lastPosts`
  - Added `createSection()` helper that renders a section with title, optional icon, and tile grid
  - Threads section renders first with title "Threads" and 🧵 emoji + count badge
  - X section renders second with title "X (Twitter)" + count badge
  - Other platforms fall into "Другие" section
  - Post cards display `post.hook` in bold if available, with `post.body` below in dimmer text
  - Fallback to `post.content` if no hook field
  - Copy button uses `globalIndex` mapped to `orderedPosts` array — `copyPostText()` works correctly
  - Preserved `applyFooter()` functionality (operates on `window._lastPosts` which is now ordered)
  - Preserved `#posts-footer-bar` HTML structure

### Verification
- Playwright screenshot confirms:
  - Threads section appears first with 4 posts in 2-column tile grid
  - X (Twitter) section appears second with 4 posts in 2-column tile grid
  - Section titles have count badges (purple accent background)
  - Post cards have glassmorphism styling with hover lift effect
  - Hooks displayed in bold, body in dimmer text
  - Copy buttons visible on all cards
  - `.app` max-width of 800px constrains to ~2 columns; wider containers would show 3-4
- Video tab layout untouched (verified by not modifying `.shorts-grid` or related styles)
- No dark mode or theme changes introduced

### Key Notes
- `window._lastPosts` is now reordered to match display order (threads → x → other) so that `copyPostText(index)` indices align correctly
- `applyFooter()` calls `_renderPosts(window._lastPosts)` which uses the ordered array, maintaining consistency
- Responsive: `@media (max-width: 600px)` collapses to single column
- Test file `test-posts.html` was created for Playwright verification and then cleaned up


## Task: Per-Section Text Append UI (2026-05-04)

### Changes Made
- `frontend/index.html`:
  - Removed global `#posts-footer-bar` from `#tab-posts`

- `frontend/app.js`:
  - Rewrote `_renderPosts()` to group posts by `platform` field dynamically
  - Each platform gets its own `.posts-section` with header, section bar, and post grid
  - Section header shows platform name (capitalized) and post count with proper Russian pluralization
  - Section bar contains: `<input placeholder="Додати текст до всіх постів секції...">` + `<button>Додати</button>` + `<span class="section-feedback">`
  - Replaced `applyFooter()` with `applySectionText(platform, text)`:
    - Reads input from the specific section if `text` not provided
    - Resets posts in target section to `_originalContent` before appending new text
    - Updates DOM inline (textContent + char count) without full re-render
  - Added `showSectionFeedback(platform)` — shows "Додано!" badge with 2s fade-out
  - Updated `copyPostText(index)` to find button via `.post-card[data-index]` instead of global NodeList index
  - Updated `resetUI()` to remove `.posts-section` elements
  - Updated `downloadPostsTxt()` to remove dependency on removed `#result-footer` input

- `frontend/style.css`:
  - Added `.posts-section` with `margin-bottom: 2rem`
  - Added `.posts-section-header` flex layout with title + count
  - Added `.posts-section-bar` with exact task-specified glassmorphism:
    - `backdrop-filter: blur(10px)`
    - `background: rgba(255, 255, 255, 0.8)`
    - `border-radius: 12px`
  - Input uses dark text `#0f0f23` for contrast on light bar
  - Button inside bar uses solid `var(--accent)` background for visibility
  - Added `.section-feedback` with `color: var(--success)`, opacity transition

### Verification
- Playwright interaction test:
  - Injected 4 test posts (2 threads, 2 x) via `_renderPosts()`
  - Confirmed 2 sections created with correct post counts
  - Typed "Follow me!" into threads section input, clicked "Додати"
  - Verified threads posts appended with `\n\nFollow me!`
  - Verified x posts remained unchanged
  - Verified badge "Додано!" appeared with `opacity: 1`
  - Verified char counters updated (18 → 30, 21 → 33 for threads; 12, 15 unchanged for x)

### Key Notes
- Per-section scope: text appending affects only posts within the same platform section
- `_originalContent` is preserved per-post; `applySectionText` resets to original before appending
- `data-index` attribute on post cards ensures `copyPostText()` works correctly across sections
- Ukrainian UI strings used per task requirements ("Додати", "Додано!", "Додати текст до всіх постів секції...")
- Light section bar (`rgba(255,255,255,0.8)`) creates intentional contrast against dark theme


## Code Quality Fixes (2026-05-04)

### Issues Fixed
1. **frontend/app.js** — applySectionText() now falls back from .post-content to .post-body for hook-based posts
2. **backend/routers/posts.py** — _PLATFORM_LABELS keys changed to lowercase (threads, x) to match actual post.platform values
3. **backend/main.py** — Same _PLATFORM_LABELS key fix
4. **frontend/style.css** — Removed duplicate first CSS block for .post-card, .post-type, .post-content, .post-hook, .post-body, .post-meta, .post-platform, .post-chars, .post-actions (kept second block with correct values)
5. **backend/services/post_generator.py** — _generate_posts_from_chunk() return type changed from list[str] to list[dict]
6. **backend/routers/posts.py** — Added limit = min(limit, 100) upper bound in list_posts()

### Verification
- python -m pytest tests/ -v — 24/24 passed
- python -m ruff check . — no new errors introduced in modified files


## F2 Re-Review Fixes (2026-05-04)

### Issue 1: frontend/app.js — applySectionText hook+body logic
- **Problem**: For posts with both `hook` and `body`, `applySectionText` updated `post.content` with `_originalContent + text`, then set `.post-body textContent = post.content`. This caused the hook to appear twice (once in `.post-hook`, once in `.post-body`).
- **Fix**: 
  - Store `_originalBody` alongside `_originalContent` during `_renderPosts()` initialization.
  - In `applySectionText()`: when `post.hook && post.body !== undefined`, only update `post.body = _originalBody + "\n\n" + text` and `post.content = post.hook + "\n\n" + post.body`.
  - Update DOM: only `.post-body` gets updated; `.post-hook` remains unchanged.

### Issue 2: backend/main.py — post_collection_id in all JobResponse constructors
- **Problem**: `post_collection_id` was missing from `JobResponse` constructors in endpoints reading from Redis state (`get_batch`, `list_jobs`, `get_job`). Newly created jobs (`create_job`, `create_batch`) also lacked the field.
- **Fix**: Added `post_collection_id` to all 5 `JobResponse(...)` calls:
  - `create_job`: `post_collection_id=None`
  - `create_batch`: `post_collection_id=None`
  - `get_batch`: `post_collection_id=data.get("post_collection_id")`
  - `list_jobs`: `post_collection_id=data.get("post_collection_id")`
  - `get_job`: `post_collection_id=data.get("post_collection_id")`

### Verification
- `python -m pytest tests/ -v` — 24/24 passed
