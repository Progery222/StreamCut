# Pipeline Parallel — Learnings & Conventions

## Conventions
- Python 3.11: use `str | None` not `Optional[str]`
- ruff line-length 120, target py311
- Service pattern: class-based, async methods, Redis state updates
- Worker: monolithic `_process_video_async()`, sequential STEPS list
- Frontend: vanilla JS, no framework, Russian UI strings
- Auth: JWT Bearer token, `localStorage`
- API base: `/api` (nginx rewrites to backend)

## Decisions
- Posts stored in Redis `job:{id}:state` alongside shorts (not separate delivery)
- Subtitle extraction: sentence-level timing only, no word-level (karaoke unavailable)
- Phase 1: YouTube subtitles only, Rumble falls back to Whisper
- Phase 1: English only, no multi-language subtitle support
- 1 post per type (3 total): meaningful, trigger, bite
- Partial results: frontend checks `posts` field existence, not just `status === "done"`

## Gotchas
- Global Redis lock `lock:transcribe` — do NOT modify in Phase 1
- Subtitle scripts output `.txt` with `[HH:MM:SS]`, NOT VTT directly
- Build context is `./backend`, not repo root
- `done_steps` tracking assumes fixed pipeline order — must refactor for mode-aware

## Files Created/Modified (track here)

## 2026-04-29 — Task T2 Complete
- Created backend/services/subtitle_extractor.py
- SubtitleExtractor class with async extract(url, language) -> list[TranscriptSegment] | None
- YouTube-only (Phase 1), Rumble falls back to Whisper via None return
- Uses yt-dlp: --write-auto-sub --sub-lang {lang} --sub-format vtt --skip-download
- Parses VTT manually (webvtt-py not in requirements.txt)
- Removes YouTube ASR sliding-window overlap via suffix/prefix matching
- Merges short fragments into sentence-level segments (4s window, 300 char max)
- Checks for yt_cookies.txt in project root
- Returns None on any failure; cleans up temp files in finally block
- ruff passes; import verified; invalid URL returns None

## 2026-04-29 — Task T3 Complete (main.py updates)
- Added `output_mode` to Celery options dict in both `POST /jobs` and `POST /batch`
- Added `GET /jobs/{id}/posts-txt` endpoint returning formatted .txt with section headers:
  - `=== Смысловой пост (Threads) ===`
  - `=== Триггерный пост (X) ===`
  - `=== Байтный пост (X) ===`
- Ensured `GET /jobs/{id}` includes `posts` field from Redis state when present
- Fixed two pre-existing B904 ruff errors (`raise ... from None`) to pass checks
- Verified: `python -m ruff check backend/main.py` passes, `python -m ruff format backend/main.py` applied

## 2026-04-29 — Task T4 Complete (worker.py refactor)

### Changes Made
- Refactored `_build_steps()` to accept optional `steps` parameter (defaults to global STEPS)
- Added `_write_posts_to_state(job_id, posts)` helper: reads current Redis state, injects posts, writes back
- Created `_render_shorts()` helper encapsulating cut/reframe/render/publish logic to avoid duplication between shorts and both modes
- Created `_pipeline_shorts()`: identical to original flow, but tries `SubtitleExtractor.extract()` BEFORE cache/Whisper in transcription step
- Created `_pipeline_posts()`: tries subtitle extraction first; if succeed -> skips download -> generates posts; if fail -> download -> Whisper -> posts. Uses POSTS_STEPS (download, transcribe, generate_posts)
- Created `_pipeline_both()`: `asyncio.gather(download, subtitle_extraction)` in parallel; if subtitles fail -> cache/Whisper; analyze moments; then `asyncio.gather(shorts_rendering, post_generation)` with posts written mid-processing via `_write_posts_to_state`; uses BOTH_STEPS
- Refactored `_process_video_async()` into a dispatcher: reads `options.get("output_mode", "shorts")` and routes to appropriate pipeline

### Step Lists per Mode
- `SHORTS_STEPS`: download -> transcribe -> analyze -> cut -> reframe -> render -> publish
- `POSTS_STEPS`: download -> transcribe -> generate_posts
- `BOTH_STEPS`: download -> transcribe -> analyze -> generate_posts -> cut -> reframe -> render -> publish

### Key Design Decisions
- `shorts` mode keeps download BEFORE subtitle attempt to preserve identical behavior to original system; subtitle extraction is the PRIMARY transcription attempt within the transcribe step
- `posts` mode marks download as done with "Subtitles available" when subtitles succeed and download is skipped
- `both` mode runs `_generate_posts_task()` concurrently with `_render_shorts()`; posts are delivered mid-processing via `_write_posts_to_state` which does a read-modify-write on Redis `job:{id}:state`
- `_render_shorts` mutates `done_steps` by reference (list append), which is safe in a single event loop
- Global `lock:transcribe` is untouched; Whisper fallback in all pipelines still goes through `AudioTranscriber.transcribe()` which acquires the lock internally

### Verification
- `python -m ruff check backend/worker.py`: All checks passed
- `python -m pytest tests/ -v`: 12 passed

## 2026-04-29 — Task T6 Complete (frontend mode selector)

### Changes Made
- `frontend/index.html`:
  - Added `video-only` class to video-specific setting items: max-shorts, caption-style, reframe-mode, add-music, footage-layout, footage-category, caption-position, add-watermark
  - Inserted mode selector radio group after caption-position inside `.settings-grid`:
    - `shorts` (default): "Только видео"
    - `posts`: "Только посты"
    - `both`: "Видео + Посты"
- `frontend/style.css`:
  - Added `.mode-selector`, `.mode-option` styles (flex layout, radio styling)
  - Added `.posts-mode .video-only { display: none !important; }` to hide video-specific settings in posts-only mode
- `frontend/app.js`:
  - `collectSettings()`: added `output_mode` field reading checked radio value (defaults to `"shorts"`)
  - `applySettings()`: restores radio button selection from `s.output_mode`, then calls `updateModeUI()`
  - `startProcessing()`: includes `output_mode` in POST `/jobs` body
  - Added `updateModeUI()` helper: toggles `posts-mode` class on `#settings-panel` based on selected mode
  - Added event listeners on mode radios inside `DOMContentLoaded` to trigger `updateModeUI` on change
  - Preset save/load automatically includes `output_mode` since `savePresetDialog()` uses `collectSettings()` and `loadPreset()` uses `applySettings()`

### Verification
- No Python files modified; frontend-only change
- JS syntax verified manually (no linter for frontend)
- DOM structure verified: radio group present, `video-only` classes applied correctly, CSS rules loaded

## 2026-04-29 — Task T7 Complete (frontend result tabs + posts cards)

### Changes Made
- `frontend/index.html`:
  - Added `.result-tabs` div with two buttons: "Видео" and "Посты" inside `#results-section`
  - Wrapped `#shorts-grid` in `#tab-video` tab content container
  - Added `#posts-grid` inside `#tab-posts` tab content container
  - Added `.tab-badge` spans on both tab buttons for notification counts
- `frontend/style.css`:
  - Added `.result-tabs`, `.tab-btn`, `.tab-btn.active`, `.tab-btn.hidden`
  - Added `.tab-badge` for notification count on tab buttons
  - Added `.posts-grid`, `.post-card`, `.post-type`, `.post-content`, `.post-meta`, `.post-platform`, `.post-chars`, `.post-actions`
  - All styles follow existing glass-card aesthetic with consistent spacing and colors
- `frontend/app.js`:
  - Added `currentOutputMode` and `postsRendered` global variables
  - Added `_renderPosts(posts)`: renders post cards with type label, content, platform badge, char count, copy button
  - Added `copyPostText(index)`: uses `navigator.clipboard.writeText()` with temporary "Скопировано" feedback
  - Added `downloadPostsTxt(jobId)`: fetches `/api/jobs/{id}/posts-txt` and triggers download
  - Added `switchResultTab(tab)`: toggles `.active` class and shows/hides tab content containers
  - Modified `showResults(data)`: accepts full job object; handles `output_mode` visibility:
    - `shorts`: hide Посты tab
    - `posts`: hide Видео tab, title shows post count
    - `both`: show both tabs, default to Посты if posts already available
  - Modified `startPolling`: detects partial posts via `postsRendered` flag, calls `showResults(job)` immediately, shows badge on Посты tab
  - Modified `resetUI`: clears posts grid, resets tab state and badges
  - Updated `showBatchResults`: hides posts tab, switches to video tab (batch doesn't support posts mode yet)

### Key Behaviors
- Partial results: posts appear as soon as backend delivers them, before video processing completes
- `postsRendered` flag prevents duplicate rendering during continued polling
- Badge count on Посты tab notifies user of available posts while job is still running
- Download actions adapt to available content: ZIP button only if shorts exist, TXT button only if posts exist

### Verification
- JS syntax verified with `node --check frontend/app.js`: passed
- No Python files modified; frontend-only change
