# Social Posts Generation for StreamCut

## TL;DR

> **Quick Summary**: Add toggleable social media post generation (X/Twitter + Threads) to the StreamCut video pipeline. Posts are generated from the full video transcription + analysis, max 3 per video, stored in job state, displayed in frontend with copy functionality and client-side suffix appending.
>
> **Deliverables**:
> - `backend/services/social_post_generator.py` — AI-powered post generation service
> - Updated `backend/worker.py` — new "social" step in pipeline
> - Updated `backend/models/schemas.py` — SocialPost model + request fields
> - Updated `backend/main.py` — pass new options to worker
> - Updated `backend/config.py` — default setting for feature toggle
> - Updated `frontend/app.js` + `frontend/index.html` — toggle, suffix input, posts display
>
> **Estimated Effort**: Medium
> **Parallel Execution**: YES - 3 waves
> **Critical Path**: T1 (schemas+config) → T3 (service) → T4 (worker) → T5 (frontend)

---

## Context

### Original Request
Добавить генерацию текстовых постов для соцсетей X (Twitter) и Threads на основе транскрипции и анализа видео. Посты — отдельный функционал, включается/выключается в настройках, не привязан к конкретным шортсам. Максимум 3 триггерных поста. Суффикс (ссылка/текст) добавляется клиентом при копировании.

### Interview Summary
**Key Discussions**:
- Платформы: X (≤280 символов, хук+описание+хештеги) и Threads (более развёрнутые, контекстные посты)
- Посты генерируются на ОСНОВЕ ВСЕГО ВИДЕО, не привязаны к шортсам
- Максимум 3 поста (любая комбинация платформ)
- Суффикс: клиентская подстановка — при копировании текста добавляется суффикс, хранится в браузере/настройках
- Функционал включается/выключается через настройки джобы
- Провайдер AI: тот же что и для анализа (OpenAI/Gemini/Ollama)
- Редактирование: не нужен PUT endpoint — посты отображаются, можно скопировать

**Research Findings**:
- `analyzer.py`: мощный паттерн с мульти-провайдером (OpenAI/Gemini/Ollama), retry-on-parse-failure, chunking
- `worker.py`: последовательный пайплайн с STEPS array, update_job_state(), done_steps tracking
- `config.py`: pydantic-settings с .env — добавить generate_social_posts bool
- `schemas.py`: CreateJobRequest — добавить 2 поля, создать SocialPost модель
- Фронтенд: vanilla JS с collectSettings()/applySettings() паттерном

### Metis Review
**Identified Gaps** (addressed):
- Нет PUT endpoint — решено: клиентская подстановка, backend только генерирует
- Сбой генерации — решено: non-blocking, джоб завершается с шортсами даже если посты не сгенерировались
- Batch jobs — решено: опция передаётся через options dict, работает для batch
- Язык постов — решено: автоопределение из транскрипции (как в analyzer)
- Переполнение X ≤280 — решено: усечение текста поста если с суффиксом >280
- TTL 24ч — решено: посты хранятся в job state, исчезают вместе с джобой (приемлемо)

---

## Work Objectives

### Core Objective
Добавить генерацию текстовых постов для X и Threads на основе полной транскрипции видео в существующий пайплайн StreamCut, с переключателем и отображением на фронтенде.

### Concrete Deliverables
- `backend/services/social_post_generator.py` — сервис генерации постов
- `backend/models/schemas.py` — SocialPost модель + новые поля в CreateJobRequest/CreateBatchRequest
- `backend/worker.py` — шаг "Генерация постов" в STEPS + вызов генератора
- `backend/main.py` — прокидывание новых опций в worker
- `backend/config.py` — дефолт для generate_social_posts
- `frontend/index.html` — чекбокс + поле суффикса в настройках
- `frontend/app.js` — collectSettings/applySettings + отображение постов + копирование с суффиксом

### Definition of Done
- [ ] `POST /jobs` с `generate_social_posts: true` создаёт джобу, которая генерирует посты
- [ ] `POST /jobs` БЕЗ `generate_social_posts` (или `false`) работает как раньше — без постов
- [ ] `GET /jobs/{id}` возвращает `social_posts` массив в состоянии `done`
- [ ] Batch (`POST /batch`) поддерживает `generate_social_posts`
- [ ] Фронтенд: чекбокс "Генерировать посты" в настройках
- [ ] Фронтенд: поле "Суффикс для постов" в настройках
- [ ] Фронтенд: секция с постами в результатах, кнопка копирования с подстановкой суффикса
- [ ] При ошибке генерации постов — джоба завершается успешно с шортсами

### Must Have
- SocialPost модель с полями: platform (x/threads), text, hashtags (list[str])
- Post generation non-blocking: failure logs warning, job still succeeds
- Suffix applied client-side at copy time
- Same AI provider as analyzer (reuse settings.analyzer_provider)
- Posts embedded in job state JSON (not separate Redis key)
- Max 3 posts per video
- Auto-detect language from transcription (same logic as analyzer)

### Must NOT Have (Guardrails)
- NO PUT/PATCH endpoints for post editing — client-side suffix only
- NO post publishing/scheduling to platforms — text generation only
- NO separate AI provider config for social posts — reuse analyzer_provider
- NO post templates, presets, or analytics
- NO image generation for posts
- NO separate Redis key for posts — embed in job state
- NO batch-specific post logic — same options dict works for both single and batch

---

## Verification Strategy

### Test Decision
- **Infrastructure exists**: YES (pytest in pyproject.toml)
- **Automated tests**: YES (tests-after — add tests after implementation)
- **Framework**: pytest (already configured)
- **Agent-Executed QA**: ALWAYS (mandatory for all tasks)

### QA Policy
Every task MUST include agent-executed QA scenarios.
Evidence saved to `.sisyphus/evidence/task-{N}-{scenario-slug}.{ext}`.

- **Backend API**: Use Bash (curl) — send requests, assert status + response fields
- **Frontend**: Use Playwright — navigate, interact, assert DOM, screenshot
- **Worker**: Use Bash — create job, poll status, verify social_posts in result

---

## Execution Strategy

### Parallel Execution Waves

```
Wave 1 (Foundation — no dependencies between them):
├── T1: Schema + Config changes [quick]
├── T2: SocialPostGenerator service [deep]

Wave 2 (After Wave 1 — core integration):
├── T3: Worker pipeline integration (depends: T1, T2) [deep]
├── T4: API — pass options to worker (depends: T1) [quick]

Wave 3 (After Wave 2 — UI):
├── T5: Frontend — toggle + suffix input (depends: T4) [visual-engineering]
├── T6: Frontend — posts display + copy with suffix (depends: T4) [visual-engineering]

Wave FINAL (After ALL — verification):
├── F1: Plan compliance audit (oracle)
├── F2: Code quality review (unspecified-high)
├── F3: Real manual QA (unspecified-high)
└── F4: Scope fidelity check (deep)
```

### Dependency Matrix

| Task | Depends On | Blocks |
|------|-----------|--------|
| T1   | —         | T3, T4 |
| T2   | —         | T3     |
| T3   | T1, T2    | T5, T6 |
| T4   | T1        | T5, T6 |
| T5   | T4        | F1-F4  |
| T6   | T4        | F1-F4  |

### Agent Dispatch Summary

- **Wave 1**: T1 → `quick`, T2 → `deep`
- **Wave 2**: T3 → `deep`, T4 → `quick`
- **Wave 3**: T5 → `visual-engineering`, T6 → `visual-engineering`
- **Wave FINAL**: F1 → `oracle`, F2 → `unspecified-high`, F3 → `unspecified-high`, F4 → `deep`

---

## TODOs

- [ ] 1. Schema + Config Changes

  **What to do**:
  - Add `SocialPost` model to `backend/models/schemas.py` with fields: `platform: str` (literal "x" or "threads"), `text: str`, `hashtags: list[str]`
  - Add `generate_social_posts: bool = False` field to `CreateJobRequest`
  - Add `social_post_suffix: str = ""` field to `CreateJobRequest`
  - Add same two fields to `CreateBatchRequest`
  - Add `social_posts: list[dict] | None = None` field to `JobResponse`
  - Add `generate_social_posts: bool = False` default to `backend/config.py` Settings class
  - Add `"social"` step to the `STEPS` list in `backend/worker.py` between "render" and "publish": `{"id": "social", "label": "Генерация постов"}`

  **Must NOT do**:
  - Do NOT create a separate Redis key for posts
  - Do NOT add PUT/PATCH endpoints
  - Do NOT add a separate AI provider config

  **Recommended Agent Profile**:
  - **Category**: `quick`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES (with T2)
  - **Parallel Group**: Wave 1 (with T2)
  - **Blocks**: T3, T4
  - **Blocked By**: None

  **References**:

  **Pattern References**:
  - `backend/models/schemas.py:22-36` — CreateJobRequest with optional fields pattern (same structure for new fields)
  - `backend/models/schemas.py:39-52` — CreateBatchRequest mirrors CreateJobRequest pattern
  - `backend/models/schemas.py:68-76` — JobResponse with optional lists (shorts, steps pattern for social_posts)
  - `backend/config.py:1-43` — Settings class with default values and env loading pattern

  **API/Type References**:
  - `backend/models/schemas.py:6-7` — Literal types for constrained strings (use same pattern for platform)

  **WHY Each Reference Matters**:
  - schemas.py patterns show exactly how to add optional fields with defaults and how batch mirrors single job
  - config.py shows the pydantic-settings pattern for new toggle defaults

  **Acceptance Criteria**:

  **QA Scenarios (MANDATORY)**:

  ```
  Scenario: Schema model imports correctly
    Tool: Bash (python -c)
    Preconditions: Backend virtual environment activated
    Steps:
      1. Run: `cd backend && python -c "from models.schemas import SocialPost, CreateJobRequest; print('OK')"`
      2. Assert: exit code 0 and output "OK"
    Expected Result: Module imports successfully with new SocialPost model
    Failure Indicators: ImportError, missing field, TypeError
    Evidence: .sisyphus/evidence/task-1-schema-import.txt

  Scenario: CreateJobRequest accepts new fields
    Tool: Bash (python -c)
    Preconditions: Schema model defined
    Steps:
      1. Run: `cd backend && python -c "from models.schemas import CreateJobRequest; r = CreateJobRequest(url='http://test', generate_social_posts=True, social_post_suffix='#mybrand'); print(r.generate_social_posts, r.social_post_suffix)"`
      2. Assert: output "True #mybrand"
    Expected Result: New fields accepted with correct defaults and values
    Failure Indicators: ValidationError, AttributeError
    Evidence: .sisyphus/evidence/task-1-request-fields.txt

  Scenario: Default values work (posts OFF by default)
    Tool: Bash (python -c)
    Preconditions: Schema model defined
    Steps:
      1. Run: `cd backend && python -c "from models.schemas import CreateJobRequest; r = CreateJobRequest(url='http://test'); print(r.generate_social_posts, repr(r.social_post_suffix))"`
      2. Assert: output "False ''"
    Expected Result: generate_social_posts defaults to False, suffix defaults to empty string
    Failure Indicators: Any other default values
    Evidence: .sisyphus/evidence/task-1-defaults.txt
  ```

  **Commit**: YES (groups with T4)
  - Message: `feat(schemas): add SocialPost model and generate_social_posts option`
  - Files: `backend/models/schemas.py`, `backend/config.py`, `backend/worker.py` (STEPS only)
  - Pre-commit: `cd backend && python -c "from models.schemas import SocialPost; print('OK')"`

- [ ] 2. SocialPostGenerator Service

  **What to do**:
  - Create `backend/services/social_post_generator.py`
  - Implement `SocialPostGenerator` class following `MomentAnalyzer` pattern:
    - Constructor: read `settings.analyzer_provider`, init appropriate client (OpenAI/Gemini/Ollama)
    - Method `generate_posts(segments, moments, max_posts=3) -> list[SocialPost]`
    - System prompt: expert social media copywriter for X and Threads, generates trigger/byte posts, max 3 per video, X format (≤280 chars, hook + description + hashtags), Threads format (longer, contextual, conversational)
    - User prompt: full transcript + detected language + video moments summary
    - JSON response parsing via `_parse_json_response` pattern from analyzer
    - Retry-once on parse failure
    - Language auto-detection: same Russian_chars ratio logic as analyzer
    - Non-blocking: catch all exceptions, log warning, return empty list
  - Important: prompts should generate posts IN THE SAME LANGUAGE as the transcript (auto-detect)
  - X post specific: hook phrase (first sentence) + key insight + 3-5 relevant hashtags, max 280 chars
  - Threads post specific: conversational tone, more context, 2-3 paragraphs, relevant hashtags at end
  - Distribution: ideally 2 X posts + 1 Threads post, but adaptable based on content

  **Must NOT do**:
  - Do NOT create separate provider config — reuse `settings.analyzer_provider`
  - Do NOT add publishing/scheduling logic
  - Do NOT make generation blocking — wrap in try/except, return [] on failure
  - Do NOT add image generation or templates

  **Recommended Agent Profile**:
  - **Category**: `deep`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES (with T1)
  - **Parallel Group**: Wave 1 (with T1)
  - **Blocks**: T3
  - **Blocked By**: None

  **References**:

  **Pattern References**:
  - `backend/services/analyzer.py:89-107` — MomentAnalyzer.__init__ with provider dispatch (follow exactly for SocialPostGenerator)
  - `backend/services/analyzer.py:210-221` — _call_openai method pattern (AsyncOpenAI client, same structure)
  - `backend/services/analyzer.py:223-233` — _call_ollama method pattern
  - `backend/services/analyzer.py:235-251` — _call_gemini method pattern (uses google.genai)
  - `backend/services/analyzer.py:334-353` — _parse_json_response with markdown stripping and regex fallback
  - `backend/services/analyzer.py:377-381` — Language auto-detection logic (russian_chars ratio > 0.3)

  **API/Type References**:
  - `backend/models/schemas.py` — SocialPost model (from T1): platform, text, hashtags
  - `backend/models/schemas.py:78-85` — VideoMoment model (moments data available for post context)

  **WHY Each Reference Matters**:
  - analyzer.py is the canonical pattern for multi-provider LLM calls in this codebase — follow it exactly
  - Language detection logic must match to ensure posts are in the video's language
  - _parse_json_response is battle-tested for handling malformed AI responses

  **Acceptance Criteria**:

  **QA Scenarios (MANDATORY)**:

  ```
  Scenario: Generator imports and initializes
    Tool: Bash (python -c)
    Preconditions: Service file created
    Steps:
      1. Run: `cd backend && python -c "from services.social_post_generator import SocialPostGenerator; g = SocialPostGenerator(); print(g.provider)"`
      2. Assert: output shows provider name (openai/gemini/ollama)
    Expected Result: SocialPostGenerator initializes with correct provider
    Failure Indicators: ImportError, ConfigError
    Evidence: .sisyphus/evidence/task-2-generator-init.txt

  Scenario: Generate posts from transcript (integration test with mock)
    Tool: Bash (pytest)
    Preconditions: Service file created, test file created
    Steps:
      1. Create `tests/test_social_post_generator.py` with mock test
      2. Run: `uv run pytest tests/test_social_post_generator.py -v`
      3. Assert: all tests pass
    Expected Result: Generator produces SocialPost objects with platform, text, hashtags
    Failure Indicators: Test failures, import errors
    Evidence: .sisyphus/evidence/task-2-generator-test.txt

  Scenario: Generator handles AI failure gracefully
    Tool: Bash (pytest)
    Preconditions: Service file created
    Steps:
      1. Test with mock that raises Exception
      2. Assert: returns empty list `[]`, no exception raised
    Expected Result: Empty list returned, warning logged
    Failure Indicators: Exception propagated to caller
    Evidence: .sisyphus/evidence/task-2-generator-failure.txt
  ```

  **Commit**: YES
  - Message: `feat(services): add SocialPostGenerator with multi-provider support`
  - Files: `backend/services/social_post_generator.py`, `tests/test_social_post_generator.py`
  - Pre-commit: `uv run pytest tests/test_social_post_generator.py -v`

- [ ] 3. Worker Pipeline Integration

  **What to do**:
  - In `backend/worker.py`, add social posts generation step between "render" and "publish" in `_process_video_async()`
  - After `shorts` are generated and before `publish` section:
    - Check `options.get("generate_social_posts", False)` — if False, skip
    - If True: create `SocialPostGenerator()` instance
    - Call `await generator.generate_posts(segments=segments, moments=moments, max_posts=3)`
    - Update job state with progress: `update_job_state(job_id, "social", 94, "Генерация постов...", social_posts=posts)`
    - Append `"social"` to `done_steps`
  - Wrap generation in try/except: on failure, log warning, set `social_posts=[]` in state, continue pipeline
  - Add `social_posts` to the final `done` state `update_job_state()` call
  - Add `social_post_suffix` from options to the final state so frontend can access it

  **Must NOT do**:
  - Do NOT block pipeline on failure — empty list on error, job completes with shorts
  - Do NOT add suffix to posts in backend — suffix is client-side
  - Do NOT create separate Redis key for posts — embed in job state

  **Recommended Agent Profile**:
  - **Category**: `deep`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: NO
  - **Parallel Group**: Wave 2 (sequential after T1, T2)
  - **Blocks**: T5, T6
  - **Blocked By**: T1 (schemas), T2 (generator service)

  **References**:

  **Pattern References**:
  - `backend/worker.py:71-79` — STEPS array (add new step between render and publish)
  - `backend/worker.py:463-510` — Publish section pattern: check option, iterate, update state (follow similar pattern for social posts)
  - `backend/worker.py:95-102` — update_job_state function with **kwargs (use social_posts= kwarg)
  - `backend/worker.py:449-461` — Auto-delete feature: conditional logic based on options (follow this "check option, do thing, else skip" pattern)

  **API/Type References**:
  - `backend/worker.py:116-123` — Service initialization at top of _process_video_async (add SocialPostGenerator here)
  - `backend/models/schemas.py` — VideoMoment model (moments passed to generator)

  **WHY Each Reference Matters**:
  - worker.py STEPS array determines the progress UI — must add step in correct position
  - Publish section is the closest analog: conditional feature, update state with results
  - update_job_state with kwargs is how data gets to the frontend — social_posts needs same pattern

  **Acceptance Criteria**:

  **QA Scenarios (MANDATORY)**:

  ```
  Scenario: Job with generate_social_posts=True produces social_posts in result
    Tool: Bash (curl)
    Preconditions: Backend running, worker running, valid OPENAI_API_KEY
    Steps:
      1. Create job: `curl -s -X POST http://localhost:8000/api/jobs -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"url":"https://www.youtube.com/watch?v=dQw4w9WgXcQ","generate_social_posts":true}'`
      2. Poll: `curl -s http://localhost:8000/api/jobs/{job_id} -H "Authorization: Bearer $TOKEN"`
      3. Repeat polling until status="done"
      4. Assert: response contains "social_posts" array with platform+"x"/"threads", text, hashtags
    Expected Result: Job completes with social_posts containing 1-3 posts
    Failure Indicators: social_posts absent, null, or empty when enabled
    Evidence: .sisyphus/evidence/task-3-job-with-posts.json

  Scenario: Job without generate_social_posts has no social_posts
    Tool: Bash (curl)
    Preconditions: Backend running, worker running
    Steps:
      1. Create job: `curl -s -X POST http://localhost:8000/api/jobs -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"url":"https://www.youtube.com/watch?v=dQw4w9WgXcQ"}'`
      2. Poll until status="done"
      3. Assert: social_posts is null/absent or empty []
    Expected Result: No social_posts in response when feature toggled off
    Failure Indicators: social_posts populated when not requested
    Evidence: .sisyphus/evidence/task-3-job-without-posts.json

  Scenario: Generator failure doesn't block pipeline
    Tool: Bash (curl + check logs)
    Preconditions: Invalid API key or mock failure
    Steps:
      1. Create job with generate_social_posts=true but broken AI config
      2. Poll until status="done"
      3. Assert: shorts array populated, social_posts is empty []
    Expected Result: Job completes with shorts but empty social_posts
    Failure Indicators: Job status="error" due to post generation failure
    Evidence: .sisyphus/evidence/task-3-failure-robust.json
  ```

  **Commit**: YES
  - Message: `feat(worker): add social posts generation step to pipeline`
  - Files: `backend/worker.py`
  - Pre-commit: `cd backend && python -c "from worker import celery_app; print('OK')"`

- [ ] 4. API — Pass Options to Worker

  **What to do**:
  - In `backend/main.py`, update `create_job()` to pass `generate_social_posts` and `social_post_suffix` in the `options` dict sent to Celery
  - Same for `create_batch()` in the `options` dict
  - Search for `CreateJobRequest` usages and ensure both new fields are forwarded

  **Must NOT do**:
  - Do NOT add new API endpoints — existing POST /jobs and POST /batch are enough
  - Do NOT add PUT/PATCH endpoints for post editing
  - Do NOT modify the job polling response structure (social_posts comes from Redis state automatically)

  **Recommended Agent Profile**:
  - **Category**: `quick`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES (with T3, but both need T1)
  - **Parallel Group**: Wave 2 (with T3)
  - **Blocks**: T5, T6
  - **Blocked By**: T1 (schemas)

  **References**:

  **Pattern References**:
  - `backend/main.py:81-104` — create_job options dict pattern (add generate_social_posts and social_post_suffix)
  - `backend/main.py:124-138` — create_batch options dict pattern (mirror the same additions)

  **WHY Each Reference Matters**:
  - The options dict is how data flows from API request to Celery worker — must include new fields

  **Acceptance Criteria**:

  **QA Scenarios (MANDATORY)**:

  ```
  Scenario: API accepts generate_social_posts parameter
    Tool: Bash (curl)
    Preconditions: Backend running
    Steps:
      1. `curl -s -X POST http://localhost:8000/api/jobs -H "Content-Type: application/json" -H "Authorization: Bearer $TOKEN" -d '{"url":"https://test.com","generate_social_posts":true,"social_post_suffix":"#test"}'`
      2. Assert: 200 response with job_id
    Expected Result: API accepts new parameters without 422 error
    Failure Indicators: 422 Validation Error
    Evidence: .sisyphus/evidence/task-4-api-accepts-params.txt

  Scenario: Batch endpoint accepts generate_social_posts
    Tool: Bash (curl)
    Preconditions: Backend running
    Steps:
      1. `curl -s -X POST http://localhost:8000/api/batch -H "Content-Type: application/json" -H "Authorization: Bearer $TOKEN" -d '{"urls":["https://test.com"],"generate_social_posts":true}'`
      2. Assert: 200 response with batch_id and jobs array
    Expected Result: Batch API accepts new parameters
    Failure Indicators: 422 Validation Error
    Evidence: .sisyphus/evidence/task-4-batch-accepts-params.txt
  ```

  **Commit**: YES (groups with T1)
  - Message: `feat(api): pass social posts options to worker`
  - Files: `backend/main.py`
  - Pre-commit: `cd backend && python -c "from main import app; print('OK')"`

- [ ] 5. Frontend — Toggle + Suffix Input

  **What to do**:
  - In `frontend/index.html`, add to the settings panel:
    - Checkbox: "Генерировать посты для соцсетей" (id="generate-social-posts"), default unchecked
    - Text input: "Суффикс для постов" (id="social-post-suffix"), placeholder="Например: #MyBrand или ссылка", shown only when checkbox is checked
  - In `frontend/app.js`:
    - Add `generate_social_posts` and `social_post_suffix` to `collectSettings()` function
    - Add `generate_social_posts` and `social_post_suffix` to `applySettings()` function
    - Add show/hide logic for suffix input when checkbox changes
  - Style consistently with existing settings checkboxes and inputs (use existing CSS classes)

  **Must NOT do**:
  - Do NOT add a new settings page or modal — use existing settings panel
  - Do NOT add post editing UI — only toggle and suffix input
  - Do NOT create separate CSS file — use existing style.css patterns

  **Recommended Agent Profile**:
  - **Category**: `visual-engineering`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES (with T6, both depend on T4)
  - **Parallel Group**: Wave 3 (with T6)
  - **Blocks**: F1-F4
  - **Blocked By**: T4 (API must accept the params)

  **References**:

  **Pattern References**:
  - `frontend/index.html` — Existing settings section with `.settings-checks` for checkboxes (follow same pattern)
  - `frontend/app.js` — `collectSettings()` function (add generate_social_posts and social_post_suffix)
  - `frontend/app.js` — `applySettings()` function (read and apply saved settings)

  **WHY Each Reference Matters**:
  - Must match existing HTML/CSS patterns for consistency
  - collectSettings/applySettings are the data flow for job options — must include new fields

  **Acceptance Criteria**:

  **QA Scenarios (MANDATORY)**:

  ```
  Scenario: Toggle checkbox exists in settings
    Tool: Playwright
    Preconditions: Frontend served on localhost:3000
    Steps:
      1. Navigate to http://localhost:3000
      2. Assert: element `#generate-social-posts` exists and is a checkbox
      3. Assert: checkbox is unchecked by default
    Expected Result: Checkbox present and unchecked by default
    Failure Indicators: Element not found, wrong type
    Evidence: .sisyphus/evidence/task-5-toggle-exists.png

  Scenario: Suffix input appears when checkbox checked
    Tool: Playwright
    Preconditions: Frontend served
    Steps:
      1. Navigate to http://localhost:3000
      2. Click `#generate-social-posts` checkbox
      3. Assert: `#social-post-suffix` input is visible
      4. Type "#MyBrand" in suffix input
      5. Assert: input value is "#MyBrand"
    Expected Result: Suffix input visible when toggle ON, hidden when OFF
    Failure Indicators: Input always visible or always hidden
    Evidence: .sisyphus/evidence/task-5-suffix-toggle.png

  Scenario: collectSettings includes new fields
    Tool: Playwright
    Preconditions: Frontend served, user logged in
    Steps:
      1. Enable generate_social_posts checkbox
      2. Enter "#TestSuffix" in suffix input
      3. Open browser console, run: `collectSettings()`
      4. Assert: result includes generate_social_posts=true and social_post_suffix="#TestSuffix"
    Expected Result: collectSettings returns new fields
    Failure Indicators: Fields missing from returned object
    Evidence: .sisyphus/evidence/task-5-collect-settings.txt
  ```

  **Commit**: YES (groups with T6)
  - Message: `feat(frontend): add social posts toggle and suffix input`
  - Files: `frontend/index.html`, `frontend/app.js`
  - Pre-commit: none (frontend has no build step)

- [ ] 6. Frontend — Posts Display + Copy with Suffix

  **What to do**:
  - In `frontend/app.js`, update `showResults()` function to render social_posts section when posts exist in job state
  - Create a new section after shorts grid that displays posts as cards:
    - Each card shows: platform icon (X/Twitter or Threads), post text, hashtags
    - Copy button on each card that copies post text + suffix to clipboard
    - Suffix is read from the saved job settings (stored when job was created)
  - If suffix is set and combined text exceeds 280 chars for X posts: show warning badge "Превышает лимит X"
  - Style: cards with platform-colored borders, monospace for hashtags, copy button with ✓ feedback
  - Russian UI strings: "Посты для соцсетей", "Скопировать", "Пост для X", "Пост для Threads", "Текст скопирован!"

  **Must NOT do**:
  - Do NOT add editing functionality — display + copy only
  - Do NOT add auto-publishing buttons
  - Do NOT add post regeneration UI
  - Do NOT create separate page — posts appear in existing results view

  **Recommended Agent Profile**:
  - **Category**: `visual-engineering`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES (with T5)
  - **Parallel Group**: Wave 3 (with T5)
  - **Blocks**: F1-F4
  - **Blocked By**: T4 (API returns social_posts in response)

  **References**:

  **Pattern References**:
  - `frontend/app.js` — `showResults()` function (render shorts grid — add social_posts section after it)
  - `frontend/app.js` — polling `getJobStatus()` response handling (social_posts comes from job state)
  - `frontend/style.css` — existing card styling patterns for shorts results

  **WHY Each Reference Matters**:
  - showResults() is where job results get rendered — must add social_posts rendering here
  - Must match existing visual style for consistent UX

  **Acceptance Criteria**:

  **QA Scenarios (MANDATORY)**:

  ```
  Scenario: Posts section appears in results when social_posts exist
    Tool: Playwright
    Preconditions: Completed job with generate_social_posts=true, social_posts in response
    Steps:
      1. Navigate to job results page
      2. Wait for job completion
      3. Assert: element `#social-posts-section` is visible
      4. Assert: contains at least 1 `.post-card` element
    Expected Result: Social posts section visible with post cards
    Failure Indicators: Section hidden or absent
    Evidence: .sisyphus/evidence/task-6-posts-display.png

  Scenario: Copy button copies text with suffix
    Tool: Playwright
    Preconditions: Completed job with posts and suffix "#MyBrand"
    Steps:
      1. Click copy button on a post card
      2. Read clipboard content via `page.evaluate(() => navigator.clipboard.readText())`
      3. Assert: clipboard text ends with "#MyBrand"
    Expected Result: Clipboard contains post text + suffix
    Failure Indicators: Only post text without suffix, or empty clipboard
    Evidence: .sisyphus/evidence/task-6-copy-with-suffix.txt

  Scenario: No posts section when generate_social_posts=false or absent
    Tool: Playwright
    Preconditions: Completed job WITHOUT social posts
    Steps:
      1. Navigate to job results of a job without social posts
      2. Assert: element `#social-posts-section` does NOT exist or is hidden
    Expected Result: No social posts section displayed
    Failure Indicators: Empty posts section showing, layout broken
    Evidence: .sisyphus/evidence/task-6-no-posts.png
  ```

  **Commit**: YES (groups with T5)
  - Message: `feat(frontend): add social posts display and copy with suffix`
  - Files: `frontend/app.js`, `frontend/index.html` (if any HTML additions), `frontend/style.css`
  - Pre-commit: none (MANDATORY — after ALL implementation tasks)

> 4 review agents run in PARALLEL. ALL must APPROVE. Present consolidated results to user and get explicit "okay" before completing.

- [ ] F1. **Plan Compliance Audit** — `oracle`
  Read the plan end-to-end. For each "Must Have": verify implementation exists (read file, curl endpoint). For each "Must NOT Have": search codebase for forbidden patterns — reject with file:line if found. Check evidence files exist in `.sisyphus/evidence/`. Compare deliverables against plan.
  Output: `Must Have [N/N] | Must NOT Have [N/N] | Tasks [N/N] | VERDICT: APPROVE/REJECT`

- [ ] F2. **Code Quality Review** — `unspecified-high`
  Run `uv run ruff check .` + `uv run ruff format . --check`. Review all changed files for: `as any`/type ignores, empty catches, console.log in prod, commented-out code, unused imports. Check AI slop: excessive comments, over-abstraction, generic names.
  Output: `Lint [PASS/FAIL] | Format [PASS/FAIL] | Files [N clean/N issues] | VERDICT`

- [ ] F3. **Real Manual QA** — `unspecified-high`
  Start from clean state. Execute EVERY QA scenario from EVERY task. Test cross-task integration. Test edge cases: empty transcription, AI failure fallback, suffix overflow. Save screenshots to `.sisyphus/evidence/final-qa/`.
  Output: `Scenarios [N/N pass] | Integration [N/N] | Edge Cases [N tested] | VERDICT`

- [ ] F4. **Scope Fidelity Check** — `deep`
  For each task: read "What to do", read actual diff. Verify 1:1 — everything in spec was built, nothing beyond spec. Check "Must NOT do" list. Detect cross-task contamination.
  Output: `Tasks [N/N compliant] | Contamination [CLEAN/N issues] | VERDICT`

---

## Commit Strategy

- **T1+T4**: `feat(schemas): add SocialPost model and generate_social_posts option`
- **T2**: `feat(services): add SocialPostGenerator with multi-provider support`
- **T3**: `feat(worker): add social posts generation step to pipeline`
- **T5+T6**: `feat(frontend): add social posts toggle, display and copy with suffix`
- **Final**: `feat(social-posts): complete social posts feature`

---

## Success Criteria

### Verification Commands
```bash
# Backend lint
uv run ruff check . && uv run ruff format . --check
# Expected: PASS

# Tests
uv run pytest tests/ -v
# Expected: All tests pass

# Create job with social posts enabled
curl -s -X POST http://localhost:8000/api/jobs \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"url":"https://www.youtube.com/watch?v=dQw4w9WgXcQ","generate_social_posts":true}'
# Expected: job_id returned, job completes with social_posts in state

# Create job without social posts (default)
curl -s -X POST http://localhost:8000/api/jobs \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"url":"https://www.youtube.com/watch?v=dQw4w9WgXcQ"}'
# Expected: job_id returned, job completes WITHOUT social_posts (null or absent)
```

### Final Checklist
- [ ] All "Must Have" present
- [ ] All "Must NOT Have" absent
- [ ] All tests pass
- [ ] Lint passes
- [ ] Frontend toggle works
- [ ] Posts display after job completion
- [ ] Copy with suffix works client-side