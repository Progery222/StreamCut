# Audio-Only Download + Footer on Results Page

## TL;DR

> **Quick Summary**: Two bugs/optimizations: (1) Posts-only mode downloads full 4GB video for Rumble instead of audio-only, (2) post_footer should be addable on results page after generation, not just in settings before.
>
> **Deliverables**:
> - `download_audio()` method in `VideoDownloader` for audio-only extraction
> - Worker uses audio-only download for posts mode (fallback to full download only when needed for video)
> - Frontend: footer input on results page with "Apply to all" button
> - Backend: `/posts-txt` endpoint accepts optional footer param
> - Frontend: footer from settings REMOVED (moved to results page)
>
> **Estimated Effort**: Short
> **Parallel Execution**: YES - 2 waves

---

## Context

### Original Request
User reported that when selecting "posts only" mode for a Rumble video, the system downloads the entire 4GB video. The subtitle extractor only works for YouTube, so Rumble falls through to full download + Whisper. User also wants post_footer functionality moved from pre-generation settings to the post-generation results page.

### Interview Summary
**Key Discussions**:
- Rumble doesn't support subtitle extraction via yt-dlp → full video download is fallback → but 4GB is excessive when only audio needed
- post_footer currently in settings panel, appears before generation. User wants it on RESULTS page so they can add/modify after seeing generated posts
- Footer should apply to all posts and be included in .txt download

### Research Findings
- `_pipeline_posts()` (worker.py:378) tries `subtitle_extractor.extract()` → returns None for Rumble → downloads full video
- `VideoDownloader` only has `download()` method which gets full video (format: `bestvideo+bestaudio`)
- yt-dlp `bestaudio/best` format + `FFmpegExtractAudio` postprocessor = audio-only download (~10-50MB vs ~4GB)
- `_pipeline_posts` doesn't need video at all — only needs audio for Whisper transcription
- Current `post_footer` input in `index.html:182-184` (settings panel), sent with job request
- Posts rendered in `_renderPosts()` (app.js:728), stored in `window._lastPosts`
- `/posts-txt` endpoint in main.py:259-296 generates text from Redis-stored posts

---

## Work Objectives

### Core Objective
1. Make posts-only mode download audio instead of full video (10-50MB vs 4GB)
2. Move footer input from settings to results page with real-time apply

### Concrete Deliverables
- `VideoDownloader.download_audio()` method (audio-only via yt-dlp)
- Worker `_pipeline_posts` uses `download_audio()` instead of `download()`
- Worker `_pipeline_shorts` and `_pipeline_both` still use `download()` (they need video)
- Frontend: footer input + "Apply" button on posts results page
- Frontend: remove footer input from settings panel
- Frontend: "Apply footer" updates displayed posts and `window._lastPosts`
- Backend: `/posts-txt` endpoint accepts `?footer=...` query param
- Frontend: download-posts-txt passes current footer text

### Definition of Done
- [ ] Rumble video in posts mode downloads ~10-50MB audio, not ~4GB video
- [ ] Footer input visible on results page, not in settings
- [ ] "Apply" button adds footer text to all posts shown
- [ ] Download .txt includes footer text
- [ ] Shorts mode still works (full video download unchanged)

### Must Have
- Audio-only download for posts mode
- Footer on results page with apply-to-all
- Footer included in .txt download

### Must NOT Have (Guardrails)
- Do NOT change shorts/both pipelines — they still need full video
- Do NOT remove footer from backend `generate_posts()` — keep backward compat
- Do NOT change the posts API response format
- Do NOT add new npm/pip dependencies
- Do NOT modify the subtitle extractor logic

---

## Verification Strategy

### Test Decision
- **Infrastructure exists**: NO (no test infra for this project)
- **Automated tests**: None — verify manually
- **Agent-Executed QA**: YES — curl for API, check file sizes for audio download

### QA Policy
- Verify audio download: check that downloaded file is .m4a and < 100MB (not 4GB)
- Verify footer on results page: visual check + .txt download includes footer
- Verify shorts mode still downloads full video

---

## Execution Strategy

### Parallel Execution Waves

```
Wave 1 (Start Immediately):
├── Task 1: Add download_audio() to VideoDownloader [quick]
└── Task 2: Move footer from settings to results page [visual-engineering]

Wave 2 (After Wave 1):
└── Task 3: Update _pipeline_posts to use audio-only + update /posts-txt endpoint [unspecified-high]

Wave FINAL (After ALL tasks):
├── Task F1: Deploy to server and E2E test [quick]
```

### Dependency Matrix
- **1**: None
- **2**: None
- **3**: 1
- **F1**: 1, 2, 3

### Agent Dispatch Summary
- **Wave 1**: T1 → `quick`, T2 → `visual-engineering` (parallel)
- **Wave 2**: T3 → `unspecified-high`
- **FINAL**: F1 → `quick`

---

## TODOs

- [x] 1. Add `download_audio()` method to VideoDownloader

  **What to do**:
  - Add `download_audio()` async method to `backend/services/downloader.py`
  - Format: `bestaudio/best`
  - Postprocessor: `FFmpegExtractAudio` with `preferredcodec: m4a`
  - Keep same cache/check logic as `download()` but for audio files (.m4a)
  - Skip MinIO/local video cache (audio cache is separate)
  - Progress callback same as download()
  - Return Path to audio file

  **Must NOT do**:
  - Do NOT modify existing `download()` method
  - Do NOT add new dependencies

  **Recommended Agent Profile**:
  - **Category**: `quick`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 1 (with Task 2)
  - **Blocks**: Task 3
  - **Blocked By**: None

  **References**:

  **Pattern References**:
  - `backend/services/downloader.py:46-126` — existing `download()` method pattern (cache checks, yt-dlp opts, progress callback)

  **API/Type References**:
  - `backend/services/downloader.py:28` — current format string for reference: `"bestvideo[ext=mp4][height<=1080]+bestaudio[ext=m4a]/best[ext=mp4]/best"`
  - `backend/services/transcriber.py` — expects a Path to audio/video file for transcription

  **Acceptance Criteria**:

  - [ ] `download_audio()` method exists in `VideoDownloader` class
  - [ ] Method returns `Path` to `.m4a` file
  - [ ] `python -m py_compile backend/services/downloader.py` passes
  - [ ] `python -m ruff check backend/services/downloader.py` passes

  **QA Scenarios**:

  ```
  Scenario: Audio download produces smaller file than video
    Tool: Bash (curl)
    Preconditions: A test URL for a Rumble or YouTube video
    Steps:
      1. Call download_audio() with a test URL
      2. Check the returned file extension is .m4a
      3. Check the file size is < 100MB (vs 4GB for video)
    Expected Result: Audio file exists, is .m4a, size significantly smaller than video
    Evidence: .sisyphus/evidence/task-1-audio-size.txt

  Scenario: Audio download falls back gracefully
    Tool: Bash
    Preconditions: Invalid or private video URL
    Steps:
      1. Call download_audio() with invalid URL
    Expected Result: Proper error message, no crash
    Evidence: .sisyphus/evidence/task-1-audio-error.txt
  ```

  **Commit**: YES
  - Message: `feat(downloader): add download_audio() method for audio-only extraction`
  - Files: `backend/services/downloader.py`

- [x] 2. Move footer input from settings to results page

  **What to do**:
  - In `frontend/index.html`: remove the `post-footer-item` div from settings panel
  - In `frontend/index.html`: add footer input AFTER the posts-grid section, visible when posts are shown
    - Text input with placeholder "Добавить подпись ко всем постам..."
    - Button "Применить" next to input
  - In `frontend/app.js`:
    - Remove `post_footer` from `collectSettings()` and `applySettings()`
    - Remove `postFooter` display toggle from `updateModeUI()`
    - Add `applyFooter()` function that:
      1. Reads footer input value
      2. Updates `window._lastPosts` — adds `\n\n{footer}` to each post's `content` (removing previous footer first if any)
      3. Re-renders posts via `_renderPosts(window._lastPosts)`
    - Update `downloadPostsTxt()` to pass footer as query param `?footer=...`

  **Must NOT do**:
  - Do NOT change backend `generate_posts()` signature or `post_footer` handling
  - Do NOT change the API response format for posts
  - Do NOT remove the `post_footer` field from schemas — keep backward compat

  **Recommended Agent Profile**:
  - **Category**: `visual-engineering`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 1 (with Task 1)
  - **Blocks**: None
  - **Blocked By**: None

  **References**:

  **Pattern References**:
  - `frontend/app.js:728-755` — `_renderPosts()` function for rendering posts grid
  - `frontend/app.js:771-783` — `downloadPostsTxt()` function for .txt download
  - `frontend/app.js:758-769` — `copyPostText()` function for single-post copy
  - `frontend/index.html:182-184` — current footer input location in settings panel
  - `frontend/app.js:877-881` — `updateModeUI()` that shows/hides footer field

  **API/Type References**:
  - `backend/main.py:259-296` — `/posts-txt` endpoint (needs `footer` query param added)

  **Acceptance Criteria**:

  - [ ] Settings panel no longer has "Подпись к постам" input
  - [ ] Results page has footer input with "Применить" button
  - [ ] Clicking "Применить" adds footer text to all displayed posts
  - [ ] `window._lastPosts` is updated with footer text
  - [ ] Download .txt includes footer text when provided

  **QA Scenarios**:

  ```
  Scenario: Footer applied to all posts on results page
    Tool: Playwright
    Preconditions: Posts are generated and visible on results page
    Steps:
      1. Type "Follow for more!" in the footer input
      2. Click "Применить"
      3. Read the first post card content
    Expected Result: Each post card shows original content + "\n\nFollow for more!"
    Failure Indicators: Posts don't update, footer not appended, only first post updated
    Evidence: .sisyphus/evidence/task-2-footer-apply.png

  Scenario: Footer included in .txt download
    Tool: Bash (curl)
    Preconditions: Posts generated, footer applied
    Steps:
      1. Call `GET /api/jobs/{job_id}/posts-txt?footer=Follow%20for%20more`
      2. Check response body contains footer text after each post content
    Expected Result: Each post in .txt file ends with "\n\nFollow for more!"
    Evidence: .sisyphus/evidence/task-2-footer-txt.txt
  ```

  **Commit**: YES
  - Message: `feat(frontend): move post footer from settings to results page`
  - Files: `frontend/index.html`, `frontend/app.js`

- [x] 3. Update worker pipeline + /posts-txt endpoint for audio-only and footer

  **What to do**:
  - In `backend/worker.py` `_pipeline_posts()` (line ~427-456):
    - When `segments is None` and need to download for Whisper:
      - Use `downloader.download_audio()` instead of `downloader.download()`
      - Update progress message to say "Скачивание аудио..." instead of "Подготовка видео для транскрипции..."
      - Change progress callback mapping (audio is ~10x smaller, so progress can map differently)
  - In `backend/main.py` `/posts-txt` endpoint (line ~259-296):
    - Add `footer: str = ""` query parameter
    - When footer is provided, append `\n\n{footer}` to each post's content in the text output
  - Keep `_pipeline_shorts()` and `_pipeline_both()` unchanged (they still use full video download)

  **Must NOT do**:
  - Do NOT change `_pipeline_shorts` or `_pipeline_both`
  - Do NOT remove `post_footer` from job creation (backward compat)
  - Do NOT modify `generate_posts()` signature

  **Recommended Agent Profile**:
  - **Category**: `unspecified-high`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: NO
  - **Blocks**: Task F1
  - **Blocked By**: Task 1

  **References**:

  **Pattern References**:
  - `backend/worker.py:378-556` — `_pipeline_posts()` function, specifically lines 414-456 where download happens
  - `backend/worker.py:159-376` — `_pipeline_shorts()` for comparison (uses full `download()`)

  **API/Type References**:
  - `backend/services/downloader.py` — new `download_audio()` method (Task 1 deliverable)
  - `backend/main.py:259-296` — `/posts-txt` endpoint to modify

  **Acceptance Criteria**:

  - [ ] `_pipeline_posts` calls `download_audio()` instead of `download()` when Whisper fallback needed
  - [ ] Progress message shows "Скачивание аудио..." for posts mode
  - [ ] `/posts-txt?footer=text` endpoint appends footer to each post in .txt output
  - [ ] `_pipeline_shorts` and `_pipeline_both` still use `download()` (unchanged)
  - [ ] `python -m ruff check backend/worker.py backend/main.py` passes

  **QA Scenarios**:

  ```
  Scenario: Posts mode downloads audio, not video
    Tool: Bash (server logs)
    Preconditions: Server running, submit a Rumble URL with output_mode=posts
    Steps:
      1. Check worker logs for "Audio downloaded:" message
      2. Verify no "Video downloaded:" message for the same job
      3. Check file size of downloaded file in storage/downloads/
    Expected Result: Downloaded file is .m4a and < 100MB, not .mp4 and 4GB
    Evidence: .sisyphus/evidence/task-3-audio-download.txt

  Scenario: /posts-txt with footer param includes footer
    Tool: Bash (curl)
    Preconditions: A completed job with posts exists
    Steps:
      1. curl http://localhost:8000/jobs/{job_id}/posts-txt?footer=TestFooter
      2. Check response contains "TestFooter" after each post content
    Expected Result: Each post in .txt ends with "\n\nTestFooter"
    Evidence: .sisyphus/evidence/task-3-footer-txt.txt

  Scenario: /posts-txt without footer param works as before
    Tool: Bash (curl)
    Preconditions: A completed job with posts exists
    Steps:
      1. curl http://localhost:8000/jobs/{job_id}/posts-txt
      2. Check response contains original posts without extra text
    Expected Result: Posts content unchanged, no extra footer text
    Evidence: .sisyphus/evidence/task-3-no-footer.txt
  ```

  **Commit**: YES
  - Message: `feat(worker): use audio-only download for posts mode, add footer to /posts-txt`
  - Files: `backend/worker.py`, `backend/main.py`

- [x] F1. Deploy to server and E2E test

  **What to do**:
  - Copy changed files to server: `downloader.py`, `worker.py`, `main.py`, `app.js`, `index.html`
  - Restart backend + worker Docker containers
  - Test: submit a Rumble video in posts-only mode, verify audio-only download
  - Test: verify footer appears on results page and in .txt download

  **Recommended Agent Profile**:
  - **Category**: `quick`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: NO
  - **Blocked By**: Tasks 1, 2, 3

  **Commit**: NO (deployment task)

---

## Commit Strategy

- **Task 1**: `feat(downloader): add download_audio() method for audio-only extraction`
- **Task 2**: `feat(frontend): move post footer from settings to results page`
- **Task 3**: `feat(worker): use audio-only download for posts mode, add footer to /posts-txt`

---

## Success Criteria

### Verification Commands
```bash
python -m py_compile backend/services/downloader.py  # Expected: no errors
python -m py_compile backend/worker.py               # Expected: no errors
python -m py_compile backend/main.py                 # Expected: no errors
python -m ruff check backend/                        # Expected: no errors
```

### Final Checklist
- [ ] Rumble video in posts mode downloads audio (~10-50MB), not full video (~4GB)
- [ ] Footer input on results page, not in settings
- [ ] "Apply" button works — adds footer to all posts
- [ ] .txt download includes footer text
- [ ] Shorts mode unchanged (still downloads full video)