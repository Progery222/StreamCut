# Pipeline Parallel Optimization + Post Generation

## TL;DR

> **Quick Summary**: Refactor StreamCut's sequential video processing pipeline into a mode-aware parallel architecture that supports three output modes (Video/Posts/Both). Add subtitle extraction as lightweight transcription path, GPT-based social media post generation, and frontend UI for mode selection + result tabs.
> 
> **Deliverables**:
> - Mode-aware worker pipeline with 3 execution paths (shorts/posts/both)
> - `subtitle_extractor.py` — lightweight YouTube/Rumble subtitle extraction (no video download)
> - `post_generator.py` — GPT-based social media post generation (3 types)
> - Updated schemas with `output_mode`, `PostItem`, `JobResponse.posts`
> - Frontend mode selector + result tabs (Видео | Посты) + post download
> - Posts delivered mid-processing in "both" mode (before video rendering finishes)
> 
> **Estimated Effort**: Large
> **Parallel Execution**: YES — 4 waves
> **Critical Path**: T1 (schemas) → T4 (worker refactor) → T6/T7 (frontend)

---

## Context

### Original Request
Refactor the video processing pipeline to support parallel execution and add a new "text posts" generation mode alongside the existing "shorts" mode. Posts are independent from shorts, have 3 types (meaningful, trigger, bite-sized), and should be deliverable before video rendering completes.

### Interview Summary
**Key Discussions**:
- Posts are INDEPENDENT from shorts — separate pipeline, separate analysis
- Three post types: смысловые (meaningful), триггерные (trigger/engagement), байтные (bite-sized) for Threads/X
- Posts: one-time display + download-as-file, NOT auto-posting
- Rumble 403: try existing embedJS API first, Whisper fallback on failure
- No subtitles: Whisper fallback after video download
- Test strategy: No automated tests, agent-executed QA only

**Research Findings**:
- Worker is fully sequential: download → transcribe → analyze → cut → reframe → render → publish
- Global Redis lock `lock:transcribe` only allows one Whisper transcription at a time
- Subtitle scripts output VTT (yt-dlp downloads VTT files, scripts convert to .txt)
- Downloaded subtitles have sentence-level timing only — no word-level timestamps (no karaoke captions)
- Frontend only shows results on `status === "done"` — needs partial results for "both" mode
- Rumble embedJS API may return 403 from server IPs — no automated browser bypass exists

### Metis Review
**Identified Gaps** (all addressed):
- Posts storage contradiction: Plan said "not in Redis" but frontend polls Redis → **Store posts in Redis `job:{id}:state` alongside shorts**
- Partial results: Frontend only shows on `status === "done"` → **Add posts field mid-processing; frontend checks for `posts` field existence**
- No word-level timestamps from subtitles → **Accept sentence-level only; karaoke captions unavailable with subtitle extraction**
- Rumble has no automated 403 bypass → **Phase 1: YouTube subtitles only; Rumble falls back to Whisper**
- Language hardcoded to English → **Phase 1: English only; add language support later**
- Post count/prompts undefined → **1 post per type per video (3 total); prompts reference specific video moments**

---

## Work Objectives

### Core Objective
Transform the sequential video pipeline into a mode-aware parallel architecture that supports shorts-only, posts-only, and combined output modes — enabling faster delivery and a new text content generation capability.

### Concrete Deliverables
- `backend/models/schemas.py` — updated with `output_mode`, `PostItem`, `JobResponse.posts`
- `backend/services/subtitle_extractor.py` — new service for YouTube/Rumble subtitle extraction
- `backend/services/post_generator.py` — new service for GPT-based social media post generation
- `backend/worker.py` — refactored with mode branching, parallel execution, subtitle integration
- `backend/main.py` — updated endpoints for `output_mode`, posts download
- `frontend/index.html` — mode selector, result tabs, post cards
- `frontend/app.js` — collectSettings update, result tab switching, post rendering, post download

### Definition of Done
- [ ] `output_mode="shorts"` produces identical output to current system
- [ ] `output_mode="posts"` generates 3 text posts without requiring video download (when subtitles available)
- [ ] `output_mode="both"` delivers posts before video rendering completes
- [ ] Frontend has working mode selector, result tabs, and post download
- [ ] `uv run ruff check .` + `uv run ruff format .` pass
- [ ] `uv run pytest tests/ -v` — all existing tests pass

### Must Have
- Mode-aware pipeline: 3 execution paths (shorts/posts/both)
- Subtitle extraction as primary transcription method (YouTube)
- Whisper fallback when subtitles unavailable
- Post generation via GPT for 3 post types
- Posts stored in Redis `job:{id}:state` alongside shorts
- Posts delivered mid-processing in "both" mode
- Frontend mode selector (radio: Видео / Посты / Оба)
- Frontend result tabs (Видео | Посты)
- Post download as .txt file
- Existing shorts pipeline behavior preserved exactly

### Must NOT Have (Guardrails)
- NO Playwright/browser automation for Rumble subtitle extraction
- NO synthetic word-level timestamp generation from sentence-level subtitles
- NO separate Celery task type — use mode branching in existing `process_video`
- NO changes to global transcription lock in Phase 1
- NO changes to existing Redis key patterns (`job:{id}:state`, `job:{id}:owner`, etc.)
- NO post publishing to Threads/X (only display + download)
- NO changes to frontend polling interval or mechanism
- NO karaoke caption support when using subtitle-extracted transcripts
- NO multi-language subtitle support (English only in Phase 1)
- AI slop: NO excessive comments on existing code, NO over-abstraction, NO unnecessary type annotations

---

## Verification Strategy (MANDATORY)

> **ZERO HUMAN INTERVENTION** — ALL verification is agent-executed. No exceptions.

### Test Decision
- **Infrastructure exists**: YES (pytest + tests/)
- **Automated tests**: None for new code (existing tests must still pass)
- **Framework**: pytest (existing only)
- **New code**: Agent-executed QA scenarios only

### QA Policy
Every task MUST include agent-executed QA scenarios.
Evidence saved to `.sisyphus/evidence/task-{N}-{scenario-slug}.{ext}`.

- **Backend/API**: Use Bash (curl) — Send requests, assert status + response fields
- **Frontend/UI**: Use Playwright (playwright skill) — Navigate, interact, assert DOM, screenshot
- **Services**: Use Bash (python REPL) — Import, call functions, compare output

---

## Execution Strategy

### Parallel Execution Waves

```
Wave 1 (Start Immediately — foundation, 3 parallel):
├── T1: Schema updates (output_mode, PostItem, JobResponse.posts) [quick]
├── T2: Subtitle extractor service [unspecified-high]
└── T3: Post generator service [unspecified-high]

Wave 2 (After Wave 1 — backend integration, 2 parallel):
├── T4: Worker refactor — mode branching + parallel pipeline + integration [deep]
└── T5: main.py API endpoints — output_mode + posts download [quick]

Wave 3 (After Wave 2 — frontend, 2 parallel):
├── T6: Frontend mode selector + collectSettings update [visual-engineering]
└── T7: Frontend result tabs + post cards + download/copy [visual-engineering]

Wave FINAL (After ALL tasks — 4 parallel reviews):
├── F1: Plan compliance audit [oracle]
├── F2: Code quality review [unspecified-high]
├── F3: Real manual QA [unspecified-high]
└── F4: Scope fidelity check [deep]
→ Present results → Get explicit user okay

Critical Path: T1 → T4 → T6/T7 → F1-F4 → user okay
Parallel Speedup: ~50% faster than sequential
Max Concurrent: 3 (Wave 1)
```

### Dependency Matrix

| Task | Depends On | Blocks | Wave |
|------|-----------|--------|------|
| T1   | -         | T4, T5 | 1    |
| T2   | -         | T4     | 1    |
| T3   | -         | T4     | 1    |
| T4   | T1, T2, T3 | T6, T7 | 2  |
| T5   | T1        | T6, T7 | 2    |
| T6   | T4, T5    | -      | 3    |
| T7   | T4, T5    | -      | 3    |
| F1-F4| T1-T7     | -      | FINAL|

### Agent Dispatch Summary

- **Wave 1**: 3 tasks — T1 → `quick`, T2 → `unspecified-high`, T3 → `unspecified-high`
- **Wave 2**: 2 tasks — T4 → `deep`, T5 → `quick`
- **Wave 3**: 2 tasks — T6 → `visual-engineering`, T7 → `visual-engineering`
- **FINAL**: 4 tasks — F1 → `oracle`, F2 → `unspecified-high`, F3 → `unspecified-high`, F4 → `deep`

---

## TODOs

- [x] 1. Schema Updates — Add output_mode, PostItem, JobResponse.posts

  **What to do**:
  - Add `output_mode: Literal["shorts", "posts", "both"] = "shorts"` to `CreateJobRequest` in `backend/models/schemas.py`
  - Add `PostItem` model: `type: Literal["meaningful", "trigger", "bite"]`, `content: str`, `char_count: int`, `platform: str` (e.g. "threads", "x"), `moment_title: str | None`
  - Add `posts: list[PostItem] | None = None` to `JobResponse`
  - Add `output_mode` to `CreateBatchRequest` as well
  - Verify existing tests still pass: `uv run pytest tests/ -v`
  - Verify ruff: `uv run ruff check backend/models/schemas.py`

  **Must NOT do**:
  - Do NOT modify existing fields or models (VideoMoment, TranscriptSegment, etc.)
  - Do NOT change JobStatus enum
  - Do NOT add word-level timestamp fields to PostItem

  **Recommended Agent Profile**:
  - **Category**: `quick`
    - Reason: Single file change, well-defined schema additions
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 1 (with T2, T3)
  - **Blocks**: T4, T5
  - **Blocked By**: None

  **References**:

  **Pattern References** (existing code to follow):
  - `backend/models/schemas.py:1-99` — Full file. Follow existing Pydantic model patterns, field naming conventions, Literal type usage, default values. Note how `CreateJobRequest` uses `str | None` syntax (py311 style), not `Optional[str]`.

  **API/Type References** (contracts to implement against):
  - `backend/models/schemas.py:CreateJobRequest` — Add `output_mode` field here, follow existing field pattern (type annotation + default)
  - `backend/models/schemas.py:JobResponse` — Add `posts` field here
  - `backend/models/schemas.py:VideoMoment` — Reference for model structure pattern (simple Pydantic BaseModel with typed fields)

  **WHY Each Reference Matters**:
  - `schemas.py` full file: Must follow exact same patterns (str | None, Literal, field defaults) to maintain consistency. Any deviation will be caught by ruff or look out of place.

  **Acceptance Criteria**:

  **QA Scenarios (MANDATORY):**

  ```
  Scenario: Schema import and field validation
    Tool: Bash (python)
    Preconditions: Backend dependencies installed (uv sync)
    Steps:
      1. Run: `cd backend && python -c "from models.schemas import CreateJobRequest, PostItem, JobResponse; req = CreateJobRequest(url='https://youtube.com/watch?v=test'); print(req.output_mode); assert req.output_mode == 'shorts'; p = PostItem(type='meaningful', content='Test post', char_count=9, platform='threads', moment_title=None); print(p.model_dump()); resp = JobResponse(job_id='test', status='pending', message='', progress=0); print(resp.posts); assert resp.posts is None"`
      2. Assert: output defaults to "shorts", PostItem creates correctly, posts defaults to None
    Expected Result: Script exits with code 0, prints "shorts", valid PostItem dict, "None"
    Failure Indicators: ImportError, ValidationError, AssertionError, non-zero exit code
    Evidence: .sisyphus/evidence/task-1-schema-validation.txt

  Scenario: Ruff lint on schemas
    Tool: Bash
    Preconditions: ruff installed
    Steps:
      1. Run: `uv run ruff check backend/models/schemas.py`
      2. Assert: no errors reported
    Expected Result: Clean lint output, exit code 0
    Failure Indicators: Any error or warning output
    Evidence: .sisyphus/evidence/task-1-ruff-check.txt
  ```

  **Commit**: YES
  - Message: `feat(schemas): add output_mode, PostItem model, posts to JobResponse`
  - Files: `backend/models/schemas.py`
  - Pre-commit: `uv run ruff check backend/models/schemas.py && uv run pytest tests/ -v`

- [x] 2. Subtitle Extractor Service — YouTube + Rumble subtitle extraction

  **What to do**:
  - Create `backend/services/subtitle_extractor.py`
  - Implement `SubtitleExtractor` class with async `extract(url: str, language: str = "en") -> list[TranscriptSegment] | None`
  - YouTube: use `yt-dlp --write-auto-sub --sub-lang {language} --sub-format vtt --skip-download -o "{temp_dir}/sub"` to download VTT without video
  - Rumble: use embedJS API approach from `rumble_subtitles_downloader.py` (fetch page → extract video_id → call embedJS → get VTT URL → download VTT)
  - Implement `_parse_vtt(vtt_content: str) -> list[TranscriptSegment]` — parse VTT into TranscriptSegment format
  - For each VTT cue: extract start/end timestamps, text content; set `words=[]` (no word-level timing), `no_speech_prob=0.0`
  - Handle YouTube cookies: check for `yt_cookies.txt` in project root, pass `--cookies` flag to yt-dlp if exists
  - Handle errors gracefully: return `None` on failure (403, no subtitles, network error) — worker will fall back to Whisper
  - Clean up temp files after extraction
  - Merge YouTube's sliding-window ASR subtitle pattern (overlapping cues) into clean segments — reference `youtube_subtitles_downloader.py:vtt_to_clean_text()` for the overlap pattern

  **Must NOT do**:
  - Do NOT implement Playwright/browser automation for Rumble
  - Do NOT generate synthetic word-level timestamps from sentence-level subtitles
  - Do NOT add multi-language support beyond English in Phase 1
  - Do NOT modify existing transcriber.py or its global Redis lock

  **Recommended Agent Profile**:
  - **Category**: `unspecified-high`
    - Reason: New service with yt-dlp integration, VTT parsing, URL-based platform detection, error handling for 403s. Medium complexity.
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 1 (with T1, T3)
  - **Blocks**: T4
  - **Blocked By**: None

  **References**:

  **Pattern References** (existing code to follow):
  - `backend/services/transcriber.py:1-241` — Follow this service pattern: class-based, async methods, Redis usage, error handling with try/except and logging. Note how `AudioTranscriber.__init__` takes config, how it uses module-level `_redis` for Redis access.
  - `backend/services/storage.py:1-50` — Follow storage pattern for temp file management and cleanup.

  **API/Type References** (contracts to implement against):
  - `backend/models/schemas.py:TranscriptSegment` — Output type. Must produce `start: float`, `end: float`, `text: str`, `words: list` (empty), `no_speech_prob: float` (0.0)
  - `backend/config.py` — Check for storage paths, temp dir config

  **External References**:
  - `youtube_subtitles_downloader.py:1-299` — YouTube extraction pattern. Key function: `download_and_convert()` shows yt-dlp flags and cookie handling. `vtt_to_clean_text()` shows how to handle YouTube's sliding-window ASR overlap pattern where consecutive cues overlap by ~1-2 seconds.
  - `rumble_subtitles_downloader.py:1-325` — Rumble extraction pattern. Key function: `get_video_info_via_requests()` shows the embedJS API flow. `parse_rumble_vtt()` shows simpler VTT parsing (no sliding window). Note: `--from-vtt` mode for pre-downloaded VTTs.

  **WHY Each Reference Matters**:
  - `transcriber.py`: The subtitle extractor must follow the same service conventions (class-based, async, same error handling patterns) so it integrates cleanly into the worker.
  - `TranscriptSegment`: This is the contract — the extractor's output must match this type exactly for the analyzer to work.
  - `youtube_subtitles_downloader.py`: Contains the critical YouTube ASR overlap handling logic. Without merging overlapping cues, you get duplicate/nonsensical text.
  - `rumble_subtitles_downloader.py`: Contains the embedJS API URL pattern and VTT download approach for Rumble.

  **Acceptance Criteria**:

  **QA Scenarios (MANDATORY):**

  ```
  Scenario: YouTube subtitle extraction returns TranscriptSegments
    Tool: Bash (python)
    Preconditions: yt-dlp installed, internet access
    Steps:
      1. Run: `cd backend && python -c "import asyncio; from services.subtitle_extractor import SubtitleExtractor; e = SubtitleExtractor(); result = asyncio.run(e.extract('https://www.youtube.com/watch?v=dQw4w9WgXcQ')); print(type(result)); print(len(result) if result else 'None'); print(result[0].text[:50] if result else 'N/A')"`
      2. Assert: result is list with len > 0, first element has .text with content
    Expected Result: List of TranscriptSegment objects, len > 0, text contains recognizable content
    Failure Indicators: Returns None, empty list, ImportError, network error
    Evidence: .sisyphus/evidence/task-2-youtube-extraction.txt

  Scenario: Non-existent URL returns None gracefully
    Tool: Bash (python)
    Preconditions: yt-dlp installed
    Steps:
      1. Run: `cd backend && python -c "import asyncio; from services.subtitle_extractor import SubtitleExtractor; e = SubtitleExtractor(); result = asyncio.run(e.extract('https://www.youtube.com/watch?v=INVALID123')); print(result)"`
      2. Assert: result is None (no crash, no exception)
    Expected Result: None printed, exit code 0
    Failure Indicators: Exception raised, non-zero exit code
    Evidence: .sisyphus/evidence/task-2-invalid-url.txt
  ```

  **Commit**: YES
  - Message: `feat(services): add subtitle extraction service`
  - Files: `backend/services/subtitle_extractor.py`
  - Pre-commit: `uv run ruff check backend/services/subtitle_extractor.py`

- [x] 3. Post Generator Service — GPT-based social media post generation

  **What to do**:
  - Create `backend/services/post_generator.py`
  - Implement `PostGenerator` class with async `generate_posts(transcript: list[TranscriptSegment], moments: list[VideoMoment] | None = None) -> list[PostItem]`
  - Three post types with dedicated GPT prompts:
    1. **Смысловой (meaningful)**: Deep analysis of video content, 2-4 paragraphs, captures key ideas and insights. For Threads (500 char limit). System prompt instructs GPT to extract the core message and present it as a thoughtful thread.
    2. **Триггерный (trigger/engagement)**: Provocative hook + bold take, 1-2 sentences, designed to spark discussion. For X/Twitter (280 char limit). System prompt instructs GPT to find the most controversial/surprising angle.
    3. **Байтный (bite-sized)**: Single punchy fact or quote from the video, 1 sentence. For X/Twitter (280 char limit). System prompt instructs GPT to extract the most shareable single insight.
  - Each prompt receives: transcript text (concatenated segments) + top moments (if available) for context
  - Use the same LLM configuration pattern as `analyzer.py` (model from config, temperature, max_tokens)
  - Validate output: char_count must match len(content), type must be valid literal
  - If moments are provided, reference the most viral moment in each post
  - Handle long transcripts: chunk to fit GPT context window (same approach as analyzer.py chunks)
  - Use `asyncio.gather()` to generate all 3 posts in parallel (3 independent GPT calls)

  **Must NOT do**:
  - Do NOT add post scheduling or auto-publishing
  - Do NOT add post editing UI or revision workflow
  - Do NOT use different LLM than what's configured in config.py
  - Do NOT over-abstract with a base class or strategy pattern — keep it simple

  **Recommended Agent Profile**:
  - **Category**: `unspecified-high`
    - Reason: New service with GPT prompt engineering, async parallel calls, output validation. Requires understanding of existing analyzer.py patterns.
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 1 (with T1, T2)
  - **Blocks**: T4
  - **Blocked By**: None

  **References**:

  **Pattern References** (existing code to follow):
  - `backend/services/analyzer.py:1-485` — CRITICAL reference. Follow the GPT call pattern: how it builds system/user prompts, how it handles chunking of long transcripts, how it parses JSON responses, how it uses config for model selection. Note `MomentAnalyzer._analyze_chunk()` pattern for LLM calls.
  - `backend/services/analyzer.py:140-200` — System prompt construction pattern
  - `backend/services/analyzer.py:200-280` — LLM API call pattern with error handling

  **API/Type References**:
  - `backend/models/schemas.py:PostItem` — Output type (will be created in T1, but schema defined in plan)
  - `backend/models/schemas.py:TranscriptSegment` — Input type for transcript
  - `backend/models/schemas.py:VideoMoment` — Input type for moments (optional)
  - `backend/config.py` — LLM configuration (model name, API key, etc.)

  **WHY Each Reference Matters**:
  - `analyzer.py`: Contains the exact GPT call pattern used in this project — same error handling, same JSON parsing, same config usage. Following this pattern ensures consistency and avoids reinventing.
  - `PostItem`: The output contract. Each generated post must match this type exactly.
  - `config.py`: Must use the same LLM configuration as analyzer.py (same model, same API key pattern).

  **Acceptance Criteria**:

  **QA Scenarios (MANDATORY):**

  ```
  Scenario: Post generation produces 3 PostItems
    Tool: Bash (python)
    Preconditions: OPENAI_API_KEY set in env, backend dependencies installed
    Steps:
      1. Run: `cd backend && python -c "import asyncio; from services.post_generator import PostGenerator; from models.schemas import TranscriptSegment; segments = [TranscriptSegment(start=0, end=5, text='AI is transforming how we work and create content', words=[], no_speech_prob=0), TranscriptSegment(start=5, end=10, text='The key insight is that automation frees us for creative tasks', words=[], no_speech_prob=0)]; g = PostGenerator(); posts = asyncio.run(g.generate_posts(segments)); print(len(posts)); [print(f'{p.type}: {p.content[:50]}... ({p.char_count} chars)') for p in posts]"`
      2. Assert: 3 posts returned, one of each type, char_count matches len(content), platform is set
    Expected Result: 3 PostItem objects with types "meaningful", "trigger", "bite"; non-empty content; correct char_count
    Failure Indicators: Not 3 posts, missing type, char_count mismatch, empty content, API error
    Evidence: .sisyphus/evidence/task-3-post-generation.txt

  Scenario: Empty transcript returns empty list (no crash)
    Tool: Bash (python)
    Preconditions: Backend dependencies installed
    Steps:
      1. Run: `cd backend && python -c "import asyncio; from services.post_generator import PostGenerator; g = PostGenerator(); posts = asyncio.run(g.generate_posts([])); print(posts); print(len(posts))"`
      2. Assert: Returns empty list or handles gracefully, no exception
    Expected Result: Empty list or 0-length result, exit code 0
    Failure Indicators: Exception raised, non-zero exit code
    Evidence: .sisyphus/evidence/task-3-empty-transcript.txt
  ```

  **Commit**: YES
  - Message: `feat(services): add social media post generator`
  - Files: `backend/services/post_generator.py`
  - Pre-commit: `uv run ruff check backend/services/post_generator.py`

- [x] 4. Worker Refactor — Mode branching + parallel pipeline + integration

  **What to do**:
  - Refactor `backend/worker.py` `_process_video_async()` to support 3 execution paths based on `options.get("output_mode", "shorts")`
  - Create 3 pipeline builder methods:
    - `_pipeline_shorts()` — current flow with subtitle extraction as primary transcription attempt
    - `_pipeline_posts()` — subtitle extraction → GPT post generation → done (no video download if subtitles available)
    - `_pipeline_both()` — parallel: download video + extract subtitles → fork into shorts + posts paths
  - Refactor `_build_steps()` to accept a step list parameter instead of hardcoded sequential steps. Each mode defines its own step list.
  - **Pipeline: shorts mode** (enhanced from current):
    1. Try subtitle extraction → if success, use transcript for analysis
    2. If subtitles fail → download video → Whisper transcription → use transcript for analysis
    3. If subtitles succeeded but video not downloaded yet → download video (needed for cutting)
    4. Analyze → cut → reframe → render → publish (same as current)
    5. Key difference: analysis can start before download finishes when subtitles are available
  - **Pipeline: posts mode**:
    1. Try subtitle extraction → if success → convert to TranscriptSegments → generate posts → done!
    2. If subtitles fail → download video → Whisper → generate posts → done
    3. NO cutting, reframing, rendering, or publishing steps
  - **Pipeline: both mode** (parallel):
    1. Start parallel with `asyncio.gather()`: (A) download video, (B) extract subtitles
    2. If (B) succeeds → use subtitle transcript for both analysis and posts
    3. If (B) fails → use Whisper on downloaded video for transcript
    4. Fork with `asyncio.gather()`: (A) analyze → cut → reframe → render, (B) generate posts
    5. Write posts to Redis job state mid-processing (so frontend can show them before video finishes)
    6. When shorts rendering done → update final status
  - Add `_write_posts_to_state(job_id, posts)` helper that updates `job:{id}:state` Redis key with posts field
  - Keep global transcription lock `lock:transcribe` unchanged — it only affects Whisper fallback, not subtitle extraction
  - Update progress reporting: each mode reports its own step progression

  **Must NOT do**:
  - Do NOT modify the global `lock:transcribe` Redis lock
  - Do NOT change the Redis key structure for existing keys (`job:{id}:state`, `job:{id}:owner`)
  - Do NOT create a separate Celery task — use mode branching in existing `process_video`
  - Do NOT break existing shorts behavior — `output_mode="shorts"` MUST produce identical output
  - Do NOT add Playwright for Rumble
  - Do NOT change how `options` dict is passed from main.py

  **Recommended Agent Profile**:
  - **Category**: `deep`
    - Reason: Major refactor of the core pipeline. 540-line monolithic function needs careful decomposition into mode-aware paths while preserving existing behavior. High risk of regression.
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: NO
  - **Parallel Group**: Wave 2 (with T5, but T4 and T5 independent)
  - **Blocks**: T6, T7
  - **Blocked By**: T1, T2, T3

  **References**:

  **Pattern References** (existing code to follow):
  - `backend/worker.py:116-534` — Full `_process_video_async()` implementation. CRITICAL: understand every step, every Redis update, every progress report. This is the function being refactored.
  - `backend/worker.py:438-445` — Semaphore pattern for parallel clip rendering. Follow this pattern for parallel execution (download + subtitle extraction).
  - `backend/worker.py:60-80` — `_build_steps()` and `done_steps` tracking. Must refactor to accept custom step lists per mode.
  - `backend/worker.py:30-55` — Job state management helpers (`_update_state`, `_update_progress`). Continue using these.

  **API/Type References**:
  - `backend/models/schemas.py:CreateJobRequest` — `output_mode` field added in T1
  - `backend/models/schemas.py:PostItem` — New model added in T1
  - `backend/services/subtitle_extractor.py:SubtitleExtractor` — Created in T2. Call `extract(url, language)` → `list[TranscriptSegment] | None`
  - `backend/services/post_generator.py:PostGenerator` — Created in T3. Call `generate_posts(transcript, moments)` → `list[PostItem]`
  - `backend/services/transcriber.py:AudioTranscriber` — Existing. Call `transcribe(video_path, language)` → `list[TranscriptSegment]`. Requires video file.
  - `backend/services/analyzer.py:MomentAnalyzer` — Existing. Call `analyze(transcript, options)` → `list[VideoMoment]`

  **WHY Each Reference Matters**:
  - `worker.py` full function: Must understand EVERY line before refactoring. Missing a Redis update or progress report will break the frontend.
  - Semaphore pattern: Shows how parallel execution is already done in this codebase — follow the same approach.
  - `_build_steps()`: Must refactor this to be mode-aware, otherwise `done_steps` tracking breaks.
  - New services (T2, T3): These are the integration points — know their exact API contracts.

  **Acceptance Criteria**:

  **QA Scenarios (MANDATORY):**

  ```
  Scenario: Shorts mode produces identical output to current behavior
    Tool: Bash (curl)
    Preconditions: Backend + worker + redis running, valid JWT token
    Steps:
      1. Submit job with output_mode="shorts": `curl -s -X POST http://localhost:8000/api/jobs -H "Content-Type: application/json" -H "Authorization: Bearer $TOKEN" -d '{"url":"https://www.youtube.com/watch?v=dQw4w9WgXcQ","output_mode":"shorts","max_shorts":1}' | python -m json.tool`
      2. Poll until done: `curl -s http://localhost:8000/api/jobs/{id} | python -m json.tool`
      3. Verify: status="done", shorts array has items, posts is null
    Expected Result: Job completes with shorts, no posts field (or posts: null)
    Failure Indicators: Different shorts output than before, posts field populated, status error
    Evidence: .sisyphus/evidence/task-4-shorts-mode.json

  Scenario: Posts mode generates posts without video download (when subtitles available)
    Tool: Bash (curl)
    Preconditions: Backend + worker + redis running, valid JWT token, YouTube video with subtitles
    Steps:
      1. Submit job with output_mode="posts": `curl -s -X POST http://localhost:8000/api/jobs -H "Content-Type: application/json" -H "Authorization: Bearer $TOKEN" -d '{"url":"https://www.youtube.com/watch?v=dQw4w9WgXcQ","output_mode":"posts"}' | python -m json.tool`
      2. Poll until done: `curl -s http://localhost:8000/api/jobs/{id} | python -m json.tool`
      3. Verify: status="done", posts array has 3 items with types "meaningful"/"trigger"/"bite", shorts is empty or null
    Expected Result: 3 PostItems generated, no shorts produced, faster completion than shorts mode
    Failure Indicators: No posts, error status, still downloading video when subtitles available
    Evidence: .sisyphus/evidence/task-4-posts-mode.json

  Scenario: Both mode delivers posts before video rendering completes
    Tool: Bash (curl)
    Preconditions: Backend + worker + redis running, valid JWT token
    Steps:
      1. Submit job with output_mode="both": `curl -s -X POST http://localhost:8000/api/jobs -H "Content-Type: application/json" -H "Authorization: Bearer $TOKEN" -d '{"url":"https://www.youtube.com/watch?v=dQw4w9WgXcQ","output_mode":"both","max_shorts":1}' | python -m json.tool`
      2. Poll repeatedly every 2 seconds while status is processing: `curl -s http://localhost:8000/api/jobs/{id}`
      3. Look for: posts field appearing in response while status !== "done"
      4. Continue polling until status="done"
      5. Verify final: both posts and shorts populated
    Expected Result: Posts appear in job state before status reaches "done"; final state has both posts and shorts
    Failure Indicators: Posts only appear after status="done", missing posts or shorts in final state
    Evidence: .sisyphus/evidence/task-4-both-mode.json
  ```

  **Commit**: YES
  - Message: `refactor(worker): mode-aware parallel pipeline`
  - Files: `backend/worker.py`
  - Pre-commit: `uv run ruff check backend/worker.py && uv run pytest tests/ -v`

- [x] 5. Main.py API Endpoints — output_mode + posts download

  **What to do**:
  - Update `POST /jobs` and `POST /batch` in `backend/main.py` to include `output_mode` in the options dict passed to Celery worker
  - Add `GET /jobs/{id}/posts-txt` endpoint that returns posts as a downloadable .txt file with format:
    ```
    === Смысловой пост (Threads) ===
    [content]

    === Триггерный пост (X) ===
    [content]

    === Байтный пост (X) ===
    [content]
    ```
  - The posts-txt endpoint reads from Redis `job:{id}:state` → extracts `posts` field → formats as text
  - Add proper Content-Disposition header for file download: `attachment; filename="posts-{job_id}.txt"`
  - Ensure `GET /jobs/{id}` response now includes `posts` field from Redis state (if present)
  - Verify existing endpoints still work unchanged when `output_mode` not provided (defaults to "shorts")

  **Must NOT do**:
  - Do NOT change the ZIP download endpoint or its behavior
  - Do NOT add new Redis key patterns — read posts from existing `job:{id}:state`
  - Do NOT modify auth middleware or JWT handling
  - Do NOT change how options dict is constructed or passed

  **Recommended Agent Profile**:
  - **Category**: `quick`
    - Reason: Small additions to existing endpoints, straightforward FastAPI patterns
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 2 (with T4)
  - **Blocks**: T6, T7
  - **Blocked By**: T1

  **References**:

  **Pattern References** (existing code to follow):
  - `backend/main.py:1-366` — Full file. Follow existing endpoint patterns: Depends for auth, HTTPException for errors, Redis reads.
  - `backend/main.py:100-130` — POST /jobs pattern. Note how options dict is built and passed to Celery.
  - `backend/main.py:180-210` — GET /jobs/{id} pattern. Note how Redis state is read and returned.
  - `backend/main.py:230-260` — ZIP download endpoint. Follow similar pattern for posts download (Content-Disposition header, streaming response).

  **API/Type References**:
  - `backend/models/schemas.py:CreateJobRequest` — `output_mode` field added in T1
  - `backend/models/schemas.py:PostItem` — Post model for type reference

  **WHY Each Reference Matters**:
  - `main.py` endpoints: Must follow exact same patterns for consistency. Any deviation in auth handling or error responses will break the frontend.
  - ZIP download: Template for the new download endpoint — same headers, same Redis read pattern.

  **Acceptance Criteria**:

  **QA Scenarios (MANDATORY):**

  ```
  Scenario: POST /jobs includes output_mode in options
    Tool: Bash (curl)
    Preconditions: Backend running, valid JWT token
    Steps:
      1. `curl -s -X POST http://localhost:8000/api/jobs -H "Content-Type: application/json" -H "Authorization: Bearer $TOKEN" -d '{"url":"https://youtube.com/watch?v=test","output_mode":"posts"}' | python -m json.tool`
      2. Assert: job_id returned, status "pending"
    Expected Result: Job created successfully with output_mode in options
    Failure Indicators: 422 validation error, missing output_mode in response
    Evidence: .sisyphus/evidence/task-5-post-job.json

  Scenario: GET /jobs/{id}/posts-txt returns formatted text file
    Tool: Bash (curl)
    Preconditions: Completed job with posts in Redis
    Steps:
      1. `curl -s -o /dev/null -w "%{http_code}" http://localhost:8000/api/jobs/{id}/posts-txt`
      2. Assert: 200 status code
      3. `curl -s http://localhost:8000/api/jobs/{id}/posts-txt | head -5`
      4. Assert: Contains "=== Смысловой пост" header
    Expected Result: 200 status, text file with formatted posts and section headers
    Failure Indicators: 404, 500, empty response, missing section headers
    Evidence: .sisyphus/evidence/task-5-posts-download.txt

  Scenario: Default output_mode is shorts (backward compatible)
    Tool: Bash (curl)
    Preconditions: Backend running, valid JWT token
    Steps:
      1. `curl -s -X POST http://localhost:8000/api/jobs -H "Content-Type: application/json" -H "Authorization: Bearer $TOKEN" -d '{"url":"https://youtube.com/watch?v=test"}' | python -m json.tool`
      2. Assert: job created, no validation error for missing output_mode
    Expected Result: Job created as before, output_mode defaults to "shorts"
    Failure Indicators: 422 validation error for missing output_mode
    Evidence: .sisyphus/evidence/task-5-default-mode.json
  ```

  **Commit**: YES
  - Message: `feat(api): output_mode endpoint + posts download`
  - Files: `backend/main.py`
  - Pre-commit: `uv run ruff check backend/main.py`

- [x] 6. Frontend Mode Selector + collectSettings Update

  **What to do**:
  - Add mode selector to `frontend/index.html` in the `.settings-grid` section, after the `caption-position` row
  - Three radio buttons: "Только видео" (shorts) / "Только посты" (posts) / "Видео + Посты" (both)
  - Default selection: "Только видео" (backward compatible)
  - Style consistently with existing settings (follow `.settings-grid` row pattern — label + select/input in a grid item)
  - Update `frontend/app.js` `collectSettings()` function (at line ~717) to include `output_mode` field based on radio selection
  - Map: "Только видео" → "shorts", "Только посты" → "posts", "Видео + Посты" → "both"
  - Update `applySettings()` to restore the correct radio button when settings are applied from a preset
  - Update preset save/load to include `output_mode`
  - When mode is "Только посты" (posts), optionally hide video-specific settings (max_shorts, min/max_duration, caption_style, reframe_mode, footage_layout, caption_position, add_watermark) — add a CSS class toggle
  - When mode is "Только видео" (shorts), optionally hide post-irrelevant settings (none currently)
  - All UI strings in Russian

  **Must NOT do**:
  - Do NOT add a JavaScript framework
  - Do NOT change the existing settings grid layout or CSS
  - Do NOT modify the job submission endpoint URL or request format
  - Do NOT add post type configuration UI (number of posts, specific types) — Phase 1 always generates all 3
  - Do NOT add language selector for subtitle extraction — English only in Phase 1

  **Recommended Agent Profile**:
  - **Category**: `visual-engineering`
    - Reason: Frontend UI work — adding HTML form elements, CSS styling, JS event handling
  - **Skills**: [`frontend-ui-ux`]
    - `frontend-ui-ux`: For consistent UI patterns and styling in vanilla JS

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 3 (with T7)
  - **Blocks**: None
  - **Blocked By**: T4, T5 (backend must accept output_mode)

  **References**:

  **Pattern References** (existing code to follow):
  - `frontend/index.html` — Settings grid section. Find `caption-position` row and add after it. Follow exact same HTML structure: `<div class="settings-item"><label>...</label><select/input>...</div>`.
  - `frontend/app.js:717-729` — `collectSettings()` function. Add `output_mode` field alongside existing fields. Follow same pattern: read from DOM element, add to settings object.
  - `frontend/app.js:applySettings()` — Settings restoration. Add radio button restoration logic.
  - `frontend/app.js:preset management` — Save/load functions. Ensure `output_mode` is included in presets.

  **API/Type References**:
  - `backend/models/schemas.py:CreateJobRequest` — `output_mode` field with Literal["shorts", "posts", "both"], default "shorts"

  **WHY Each Reference Matters**:
  - `index.html` settings grid: Must match existing DOM structure and CSS classes exactly — any deviation breaks the grid layout.
  - `collectSettings()`: This is where the API request body is built — missing output_mode means the backend won't know the mode.
  - `applySettings()`: If presets don't restore output_mode, the UI shows wrong selection after loading a preset.

  **Acceptance Criteria**:

  **QA Scenarios (MANDATORY):**

  ```
  Scenario: Mode selector visible and functional
    Tool: Playwright
    Preconditions: Frontend served (python -m http.server 3000 or nginx)
    Steps:
      1. Navigate to http://localhost:3000
      2. Find mode selector radio buttons in settings area
      3. Verify 3 options present: "Только видео", "Только посты", "Видео + Посты"
      4. Click "Только посты"
      5. Verify it's selected (checked attribute)
      6. Click "Видео + Посты"
      7. Verify it's selected
    Expected Result: 3 radio buttons visible, clickable, properly toggling
    Failure Indicators: Radio buttons not found, wrong text, selection doesn't toggle
    Evidence: .sisyphus/evidence/task-6-mode-selector.png

  Scenario: collectSettings includes output_mode
    Tool: Playwright
    Preconditions: Frontend served
    Steps:
      1. Navigate to http://localhost:3000
      2. Select "Только посты" mode
      3. Open browser console
      4. Execute: `JSON.stringify(collectSettings())`
      5. Verify: response contains `"output_mode":"posts"`
    Expected Result: collectSettings() returns object with output_mode field matching selection
    Failure Indicators: No output_mode field, wrong value, function undefined
    Evidence: .sisyphus/evidence/task-6-collect-settings.txt
  ```

  **Commit**: YES
  - Message: `feat(frontend): output mode selector in settings`
  - Files: `frontend/index.html`, `frontend/app.js`
  - Pre-commit: None (vanilla JS, no linter configured)

- [x] 7. Frontend Result Tabs + Post Cards + Download/Copy

  **What to do**:
  - Add result tabs to `frontend/index.html` inside `#results-section`, before `#shorts-grid`
  - Two tabs: "Видео" and "Посты" — styled as simple tab bar (follow existing project styling)
  - Tab content areas: `#shorts-grid` (existing, wrapped as Video tab content) and new `#posts-grid` (Posts tab content)
  - When "Видео" tab is active → show `#shorts-grid`, hide `#posts-grid`
  - When "Посты" tab is active → show `#posts-grid`, hide `#shorts-grid`
  - In `frontend/app.js`:
  - Modify `showResults()` (app.js:599-649) to handle posts rendering alongside shorts
  - Add `_renderPosts(posts)` function that creates post cards in `#posts-grid`
  - Post card layout: type label (смысловой/триггерный/байтный) + content text + char count + platform badge + copy button + download button
  - Copy button: copies post content to clipboard using `navigator.clipboard.writeText()`
  - Download button: downloads all posts as .txt via `GET /api/jobs/{id}/posts-txt` endpoint
  - **Partial results handling**: In the polling loop (`pollJobStatus` or equivalent), check if `job.posts` exists in the response even when `status !== "done"`. If posts exist and posts tab is empty, call `_renderPosts(job.posts)` immediately — this enables "both" mode posts delivery before video finishes.
  - When `output_mode="shorts"` → hide "Посты" tab, show only shorts grid
  - When `output_mode="posts"` → hide "Видео" tab, show only posts grid
  - When `output_mode="both"` → show both tabs, default to "Посты" tab if posts are already available
  - Add a notification badge or indicator on the "Посты" tab when new posts arrive mid-processing (e.g., a small dot or "(new)" text)
  - All UI strings in Russian

  **Must NOT do**:
  - Do NOT modify the existing `.short-card` rendering logic
  - Do NOT add a JavaScript framework or component library
  - Do NOT change the polling interval or mechanism
  - Do NOT add post editing or revision UI
  - Do NOT auto-post to Threads/X
  - Do NOT store posts in localStorage — always fetch from API

  **Recommended Agent Profile**:
  - **Category**: `visual-engineering`
    - Reason: Frontend UI work — tabs, cards, buttons, CSS, DOM manipulation
  - **Skills**: [`frontend-ui-ux`, `webapp-testing`]
    - `frontend-ui-ux`: For consistent, polished UI patterns
    - `webapp-testing`: For Playwright-based QA verification

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 3 (with T6)
  - **Blocks**: None
  - **Blocked By**: T4, T5 (backend must deliver posts in API response)

  **References**:

  **Pattern References** (existing code to follow):
  - `frontend/index.html:#results-section` — Where tabs go. Insert tab bar before `#shorts-grid`. Follow existing section structure.
  - `frontend/app.js:599-649` — `showResults()` function. Must modify to handle both shorts and posts rendering. Follow existing card creation pattern (createElement, className, innerHTML, appendChild).
  - `frontend/app.js:polling logic` — Job polling function (search for `setInterval` or `pollJobStatus`). Must add posts detection in the polling callback.
  - `frontend/app.js:short card pattern` — How existing shorts are rendered as cards. Follow similar pattern for post cards (same structure but with text content instead of video).

  **API/Type References**:
  - `GET /api/jobs/{id}` — Job response now includes `posts: list[PostItem] | None`
  - `GET /api/jobs/{id}/posts-txt` — New endpoint for downloading posts as .txt file (added in T5)
  - `backend/models/schemas.py:PostItem` — Post structure: type (meaningful/trigger/bite), content (str), char_count (int), platform (str), moment_title (str|None)

  **WHY Each Reference Matters**:
  - `showResults()`: This is the primary rendering function — all result display flows through here. Must extend, not replace.
  - Polling logic: The key to "both" mode posts-first delivery — must detect posts in mid-processing state.
  - PostItem: Defines the data shape the frontend must render — type determines card styling, content is the main text, char_count and platform are metadata badges.

  **Acceptance Criteria**:

  **QA Scenarios (MANDATORY):**

  ```
  Scenario: Result tabs visible after job completion with both mode
    Tool: Playwright
    Preconditions: Frontend + backend running, completed "both" mode job
    Steps:
      1. Navigate to http://localhost:3000
      2. Submit a job with "Видео + Посты" mode
      3. Wait for results to appear
      4. Verify: "Видео" and "Посты" tabs both visible
      5. Click "Посты" tab
      6. Verify: 3 post cards visible with different type labels
      7. Click "Видео" tab
      8. Verify: shorts grid visible again
    Expected Result: Tab switching works, posts render correctly, shorts still work
    Failure Indicators: Tabs not visible, posts don't render, switching breaks layout
    Evidence: .sisyphus/evidence/task-7-result-tabs.png

  Scenario: Copy post content to clipboard
    Tool: Playwright
    Preconditions: Completed "posts" mode job, posts displayed
    Steps:
      1. Navigate to results page with posts visible
      2. Click copy button on first post card
      3. Read clipboard content via `navigator.clipboard.readText()`
      4. Assert: clipboard text matches post content
    Expected Result: Post content copied to clipboard
    Failure Indicators: Copy button not found, clipboard content doesn't match
    Evidence: .sisyphus/evidence/task-7-copy-post.txt

  Scenario: Download posts as .txt file
    Tool: Playwright
    Preconditions: Completed job with posts
    Steps:
      1. Navigate to results page with posts visible
      2. Click download button
      3. Wait for download to complete
      4. Verify: file downloaded with correct name pattern "posts-{id}.txt"
      5. Read file content, assert it contains section headers and post text
    Expected Result: .txt file downloaded with formatted posts
    Failure Indicators: No download triggered, wrong file format, missing content
    Evidence: .sisyphus/evidence/task-7-download-posts.txt

  Scenario: Posts appear before video rendering completes (both mode)
    Tool: Playwright
    Preconditions: Frontend + backend running, submit a new "both" mode job
    Steps:
      1. Navigate to http://localhost:3000
      2. Submit a "Видео + Посты" job
      3. While job is processing, watch for "Посты" tab to become active/indicated
      4. Click "Посты" tab before video finishes
      5. Verify: post cards are displayed while status is still processing
    Expected Result: Posts visible in UI before overall job completion
    Failure Indicators: Posts only appear after status="done", no partial delivery
    Evidence: .sisyphus/evidence/task-7-partial-posts.png
  ```

  **Commit**: YES
  - Message: `feat(frontend): result tabs + post cards + download/copy`
  - Files: `frontend/index.html`, `frontend/app.js`
  - Pre-commit: None

---

## Final Verification Wave (MANDATORY — after ALL implementation tasks)

> 4 review agents run in PARALLEL. ALL must APPROVE.

- [x] F1. **Plan Compliance Audit** — `oracle`
  Read the plan end-to-end. For each "Must Have": verify implementation exists (read file, curl endpoint, run command). For each "Must NOT Have": search codebase for forbidden patterns — reject with file:line if found. Check evidence files exist in .sisyphus/evidence/. Compare deliverables against plan.
  Output: `Must Have [N/N] | Must NOT Have [N/N] | Tasks [N/N] | VERDICT: APPROVE/REJECT`

- [x] F2. **Code Quality Review** — `unspecified-high`
  Run `uv run ruff check .` + `uv run ruff format .` + `uv run pytest tests/ -v`. Review all changed files for: `as any`/type ignores, empty catches, console.log in prod, commented-out code, unused imports. Check AI slop: excessive comments, over-abstraction, generic names. Verify no modifications to existing shorts pipeline behavior.
  Output: `Lint [PASS/FAIL] | Tests [N pass/N fail] | Files [N clean/N issues] | VERDICT`

- [x] F3. **Real Manual QA** — `unspecified-high` (+ `playwright` skill)
  Start from clean state (docker compose up). Execute EVERY QA scenario from EVERY task. Test cross-mode: shorts mode still works identically, posts mode generates text, both mode delivers posts first. Edge cases: no subtitles → Whisper fallback, Rumble URL → Whisper fallback. Save to `.sisyphus/evidence/final-qa/`.
  Output: `Scenarios [N/N pass] | Integration [N/N] | Edge Cases [N tested] | VERDICT`

- [x] F4. **Scope Fidelity Check** — `deep`
  For each task: read "What to do", read actual diff. Verify 1:1 — everything in spec was built (no missing), nothing beyond spec was built (no creep). Check "Must NOT do" compliance. Detect cross-task contamination. Flag unaccounted changes. Verify global transcription lock was NOT modified.
  Output: `Tasks [N/N compliant] | Contamination [CLEAN/N issues] | Unaccounted [CLEAN/N files] | VERDICT`

---

## Commit Strategy

- **T1**: `feat(schemas): add output_mode, PostItem model, posts to JobResponse` - backend/models/schemas.py
- **T2**: `feat(services): add subtitle extraction service` - backend/services/subtitle_extractor.py
- **T3**: `feat(services): add social media post generator` - backend/services/post_generator.py
- **T4**: `refactor(worker): mode-aware parallel pipeline` - backend/worker.py
- **T5**: `feat(api): output_mode endpoint + posts download` - backend/main.py
- **T6**: `feat(frontend): output mode selector in settings` - frontend/index.html, frontend/app.js
- **T7**: `feat(frontend): result tabs + post cards + download` - frontend/index.html, frontend/app.js

---

## Success Criteria

### Verification Commands
```bash
# Existing pipeline unchanged
curl -X POST http://localhost:8000/jobs -H "Content-Type: application/json" -H "Authorization: Bearer $TOKEN" -d '{"url":"https://youtube.com/watch?v=dQw4w9WgXcQ","output_mode":"shorts"}'
# Expected: job created, shorts produced identically to current behavior

# Posts mode
curl -X POST http://localhost:8000/jobs -H "Content-Type: application/json" -H "Authorization: Bearer $TOKEN" -d '{"url":"https://youtube.com/watch?v=dQw4w9WgXcQ","output_mode":"posts"}'
# Expected: job created, posts field populated with 3 PostItems

# Both mode — posts appear before video done
curl http://localhost:8000/jobs/{id}
# Expected: posts field appears in response while status still processing

# Lint + format
uv run ruff check .  # Expected: no errors
uv run ruff format .  # Expected: no changes needed

# Existing tests
uv run pytest tests/ -v  # Expected: all pass
```

### Final Checklist
- [ ] All "Must Have" present
- [ ] All "Must NOT Have" absent
- [ ] All existing tests pass
- [ ] `output_mode="shorts"` identical to current behavior
- [ ] Posts generated for all 3 types
- [ ] Posts delivered mid-processing in "both" mode
- [ ] Frontend mode selector, tabs, download all functional
