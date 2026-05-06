# Max Shorts Auto Mode

## TL;DR

> **Quick Summary**: Add "Максимум" (auto) mode to the clip count selector. When selected (`max_shorts=0`), the AI determines the optimal number of clips based on video content and transcription, instead of a fixed number.
>
> **Deliverables**:
> - Frontend: "Максимум" option in `<select id="max-shorts">`
> - Backend: `max_shorts=0` sentinel handling in schema, worker, and analyzer
> - Analyzer: Separate LLM prompt variant + dynamic chunking + skip truncation for auto mode
> - Progress UI: "Найдено: N" display after analysis
> - Tests: pytest coverage for auto mode logic
> - Bug fix: `app.js` preset restore `||5` → `??5` for `max_shorts=0`
>
> **Estimated Effort**: Medium
> **Parallel Execution**: YES - 4 waves
> **Critical Path**: Task 1 → Task 4 → Task 5 → Task 6 → Task 7

---

## Context

### Original Request
Добавить опцию "Максимум" к существующим вариантам нарезки (1,3,5,7,10,20,30,50). В этом режиме ИИ сам определяет количество роликов на основе видео и транскрибации.

### Interview Summary
**Key Discussions**:
- API значение: `max_shorts=0` = авточим
- Верхний лимит: динамический `min(100, video_duration / min_clip_duration)`
- UI: обычный прогресс + "Найдено: N" после анализа
- Один запрос к ИИ с изменённым промптом (не двухфазный)
- Batch: каждый URL обрабатывается независимо

**Research Findings**:
- Поток: UI dropdown → app.js → POST /jobs → Pydantic → worker → `analyzer.analyze(max_moments=N)` → LLM prompt → `moments[:max_moments]` → render
- Промпт: "стремись сгенерировать ровно {max_moments} моментов"
- Чанкинг: `moments_per_chunk = max(3, (max_moments * 2) // num_chunks)`
- Пост-фильтрация: snap_to_speech, speech_density >= 70%, score sorting
- Рендер: Semaphore(3) параллелизм

### Metis Review
**Identified Gaps** (addressed):
- `moments[:0]` returns empty list — CRITICAL bug, must skip slice for auto mode
- Chunking formula breaks with `max_moments=0` — need separate auto path
- `app.js:1207` uses `||5` which treats `0` as falsy — bug in preset restore
- "Found: N" must show post-filter count, not raw LLM output
- Dynamic upper limit needs hard cap at 100
- LLM prompt needs separate variant, not number substitution

---

## Work Objectives

### Core Objective
Add "Максимум" mode to StreamCut that lets the AI determine optimal clip count from video content, with proper sentinel handling throughout the pipeline.

### Concrete Deliverables
- `frontend/index.html`: New `<option value="0">Максимум</option>` in max-shorts dropdown
- `frontend/app.js`: Handle `max_shorts=0` in `collectSettings()`, `applySettings()`, progress display
- `backend/models/schemas.py`: Validate `max_shorts=0` as auto mode
- `backend/services/analyzer.py`: Auto-mode prompt, dynamic chunking, skip truncation
- `backend/worker.py`: Pass auto mode to analyzer, display "Найдено: N" in state
- `tests/test_auto_mode.py`: pytest coverage

### Definition of Done
- [ ] `POST /jobs {"url": "...", "max_shorts": 0}` returns job with non-empty `shorts[]` after processing
- [ ] `GET /jobs/{id}` shows "Найдено: N" in step detail after analysis
- [ ] Preset save/restore with "Максимум" selected persists correctly
- [ ] `analyzer.analyze(segments, max_moments=0)` returns non-empty list for speech content
- [ ] Auto mode produces more clips than `max_shorts=5` on a 30-min video

### Must Have
- "Максимум" option in UI dropdown with value 0
- Separate LLM prompt for auto mode: "find all quality moments"
- `moments[:max_moments]` slicing skipped when `max_moments=0`
- Dynamic upper limit `min(100, video_duration / min_clip_duration)` for auto mode
- `moments_per_chunk` separate calculation for auto mode
- "Найдено: N" shown after post-processing (not raw LLM count)
- Preset restore fix: `s.max_shorts ?? 5` instead of `s.max_shorts || 5`

### Must NOT Have (Guardrails)
- NO changes to rendering pipeline (Semaphore(3) stays)
- NO re-ask logic or minimum-count guarantees
- NO relaxation of post-processing filters for auto mode
- NO non-numeric dropdown values (keep `value="0"`, not `"auto"`)
- NO real-time "Found: N" during LLM inference (single update after analysis)
- NO batch-level aggregation (each URL independent, as now)

---

## Verification Strategy (MANDATORY)

> **ZERO HUMAN INTERVENTION** - ALL verification is agent-executed. No exceptions.

### Test Decision
- **Infrastructure exists**: YES (pytest in `tests/`)
- **Automated tests**: YES (tests-after implementation)
- **Framework**: pytest (via `uv run pytest tests/ -v`)

### QA Policy
Every task MUST include agent-executed QA scenarios.
Evidence saved to `.sisyphus/evidence/task-{N}-{scenario-slug}.{ext}`.

- **Frontend/UI**: Use Playwright - navigate, select "Максимум", assert DOM, screenshot
- **API/Backend**: Use Bash (curl) - send requests, assert status + response fields
- **Analyzer/Worker**: Use Bash (pytest) - run tests, assert pass/fail

---

## Execution Strategy

### Parallel Execution Waves

```
Wave 1 (Start Immediately - foundation):
├── Task 1: Backend schema + auto-mode sentinel handling [quick]
├── Task 2: Analyzer auto-mode prompt variant [quick]
└── Task 3: Frontend "Максимум" dropdown + preset fix [quick]

Wave 2 (After Wave 1 - core logic):
├── Task 4: Analyzer auto-mode logic (chunking + skip truncation) [deep]
├── Task 5: Worker auto-mode pass-through + "Найдено: N" state [unspecified-high]
└── Task 6: Frontend progress display "Найдено: N" [quick]

Wave 3 (After Wave 2 - integration + tests):
├── Task 7: End-to-end integration test [deep]
└── Task 8: Unit tests for analyzer auto-mode [unspecified-high]

Wave FINAL (After ALL tasks — 4 parallel reviews):
├── Task F1: Plan compliance audit (oracle)
├── Task F2: Code quality review (unspecified-high)
├── Task F3: Real manual QA (unspecified-high)
└── Task F4: Scope fidelity check (deep)
```

### Dependency Matrix

| Task | Depends On | Blocks | Wave |
|------|-----------|--------|------|
| 1 | - | 4, 5, 7 | 1 |
| 2 | - | 4 | 1 |
| 3 | - | 6 | 1 |
| 4 | 1, 2 | 7 | 2 |
| 5 | 1 | 7 | 2 |
| 6 | 3 | 7 | 2 |
| 7 | 4, 5, 6 | 8 | 3 |
| 8 | 7 | F1-F4 | 3 |

### Agent Dispatch Summary

- **Wave 1**: 3 tasks — T1 `quick`, T2 `quick`, T3 `quick`
- **Wave 2**: 3 tasks — T4 `deep`, T5 `unspecified-high`, T6 `quick`
- **Wave 3**: 2 tasks — T7 `deep`, T8 `unspecified-high`
- **FINAL**: 4 tasks — F1 `oracle`, F2 `unspecified-high`, F3 `unspecified-high`, F4 `deep`

---

## TODOs

- [x] 1. Backend schema + auto-mode sentinel validation

  **What to do**:
  - In `backend/models/schemas.py`, update `CreateJobRequest` and `CreateBatchRequest`: change `max_shorts: int | None = 5` field validation to accept `0` as auto mode sentinel
  - Add validator that: `max_shorts=0` → auto mode (valid), `max_shorts=None` → use default 5, `max_shorts < 0` → reject with 422, `max_shorts > 0` → normal mode
  - In `backend/config.py`, add constant `MAX_SHORTS_AUTO = 0` for clarity (optional, if it helps readability)
  - In `backend/main.py`, verify that `max_shorts=0` passes through to Celery without being replaced by default

  **Must NOT do**:
  - Don't change the field type (keep `int | None`)
  - Don't add new fields like `auto_clips: bool`
  - Don't modify batch processing flow

  **Recommended Agent Profile**:
  - **Category**: `quick`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 1 (with Tasks 2, 3)
  - **Blocks**: Tasks 4, 5, 7
  - **Blocked By**: None

  **References**:
  - `backend/models/schemas.py:26` — Current `max_shorts: int | None = 5` field definition
  - `backend/config.py:13` — Current `max_shorts: int = 7` default config
  - `backend/main.py` — API endpoints that pass `max_shorts` to Celery task
  - Pydantic v2 docs on field validators: `@field_validator` pattern

  **Acceptance Criteria**:
  - [ ] `POST /api/jobs {"url": "...", "max_shorts": 0}` returns 202 (accepted), no 422 error
  - [ ] `POST /api/jobs {"url": "...", "max_shorts": -1}` returns 422 (validation error)
  - [ ] `POST /api/jobs {"url": "...", "max_shorts": 5}` still works as before

  **QA Scenarios**:

  ```
  Scenario: Auto mode accepted by API
    Tool: Bash (curl)
    Preconditions: Backend server running on port 8000
    Steps:
      1. `curl -s -X POST http://localhost:8000/jobs -H "Content-Type: application/json" -d '{"url":"https://youtube.com/watch?v=dQw4w9WgXcQ","max_shorts":0}'`
      2. Assert response status 202
      3. Assert response JSON contains `"max_shorts": 0` or job id
    Expected Result: API accepts max_shorts=0 without error
    Failure Indicators: 422 validation error, 500 server error
    Evidence: .sisyphus/evidence/task-1-auto-accepted.txt

  Scenario: Negative max_shorts rejected
    Tool: Bash (curl)
    Preconditions: Backend server running
    Steps:
      1. `curl -s -X POST http://localhost:8000/jobs -H "Content-Type: application/json" -d '{"url":"https://youtube.com/watch?v=dQw4w9WgXcQ","max_shorts":-1}'`
      2. Assert response status 422
    Expected Result: API rejects negative values
    Failure Indicators: 202 accepted (validator not working)
    Evidence: .sisyphus/evidence/task-1-negative-rejected.txt
  ```

  **Commit**: YES (group with Task 1)
  - Message: `feat(schema): add max_shorts=0 auto mode sentinel validation`
  - Files: `backend/models/schemas.py`
  - Pre-commit: `uv run ruff check backend/models/schemas.py`

- [x] 2. Analyzer auto-mode LLM prompt variant

  **What to do**:
  - In `backend/services/analyzer.py`, add a `USER_PROMPT_TEMPLATE_AUTO` constant that modifies the prompt for auto mode
  - The auto prompt should say: "Найди ВСЕ качественные моменты для шортсов. Не ограничивайся определённым количеством — ищи столько, сколько видео позволяет. Качество важнее количества, но не останавливайся после первых находок."
  - Keep the same JSON response format and all other requirements (duration, language, no overlap)
  - Remove the fixed count instruction "стремись сгенерировать ровно {max_moments} моментов"
  - Add a `_get_user_prompt(max_moments, min_dur, max_dur, transcript, detected_lang)` helper method that selects between PROMPT_TEMPLATE and PROMPT_TEMPLATE_AUTO based on `max_moments == 0`

  **Must NOT do**:
  - Don't modify the existing USER_PROMPT_TEMPLATE (it still works for fixed mode)
  - Don't change the SYSTEM_PROMPT (it already says "не останавливайся после первых 5")
  - Don't change the response format

  **Recommended Agent Profile**:
  - **Category**: `quick`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 1 (with Tasks 1, 3)
  - **Blocks**: Task 4
  - **Blocked By**: None

  **References**:
  - `backend/services/analyzer.py:41-64` — SYSTEM_PROMPT (read for context, do NOT modify)
  - `backend/services/analyzer.py:66-94` — USER_PROMPT_TEMPLATE with `{max_moments}` placeholder
  - `backend/services/analyzer.py:237-246` — Where the prompt is constructed and sent to GPT-4o-mini

  **Acceptance Criteria**:
  - [ ] `USER_PROMPT_TEMPLATE_AUTO` constant exists in `analyzer.py`
  - [ ] `_get_user_prompt()` method returns auto prompt when `max_moments == 0`
  - [ ] Original USER_PROMPT_TEMPLATE is unchanged
  - [ ] Auto prompt removes fixed-count instruction

  **QA Scenarios**:

  ```
  Scenario: Auto prompt selected for max_moments=0
    Tool: Bash (pytest)
    Preconditions: Test exists for analyzer prompt selection
    Steps:
      1. Call `_get_user_prompt(max_moments=0, ...)` — assert it returns PROMPT_TEMPLATE_AUTO
      2. Call `_get_user_prompt(max_moments=5, ...)` — assert it returns PROMPT_TEMPLATE (original)
    Expected Result: Correct prompt selected based on max_moments value
    Failure Indicators: Returns wrong prompt template, or template is empty
    Evidence: .sisyphus/evidence/task-2-prompt-selection.txt

  Scenario: Auto prompt contains key instructions
    Tool: Bash (pytest)
    Preconditions: None
    Steps:
      1. Assert PROMPT_TEMPLATE_AUTO contains "ВСЕ качественные моменты"
      2. Assert PROMPT_TEMPLATE_AUTO does NOT contain "ровно {max_moments}"
      3. Assert PROMPT_TEMPLATE_AUTO still contains duration constraints
    Expected Result: Auto prompt has auto-specific instructions and retains format requirements
    Failure Indicators: Missing key phrases, still references fixed count
    Evidence: .sisyphus/evidence/task-2-auto-prompt-content.txt
  ```

  **Commit**: YES (group with Task 2)
  - Message: `feat(analyzer): add auto-mode LLM prompt for maximum clips detection`
  - Files: `backend/services/analyzer.py`

- [x] 3. Frontend "Максимум" dropdown option + preset restore fix

  **What to do**:
  - In `frontend/index.html`, add `<option value="0">Максимум</option>` as the LAST option in `<select id="max-shorts">` (after 50, before closing tag)
  - In `frontend/app.js`:
    - Fix preset restore bug at line ~1207: change `s.max_shorts || 5` to `s.max_shorts != null ? s.max_shorts : 5` (handles `0` correctly)
    - Verify `parseInt(document.getElementById("max-shorts").value)` works for `value="0"` (it does — `parseInt("0")` returns `0`)
    - Verify `collectSettings()` sends `max_shorts: 0` correctly (it will — `parseInt("0")` is `0`)
  - Verify `<option value="0">` works with the existing form reset logic

  **Must NOT do**:
  - Don't use `value="auto"` or `value="max"` — must be `value="0"` so `parseInt` works
  - Don't change `collectSettings()` or `applySettings()` logic beyond the `||5` → `??5` fix
  - Don't reorder existing dropdown options

  **Recommended Agent Profile**:
  - **Category**: `quick`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 1 (with Tasks 1, 2)
  - **Blocks**: Task 6
  - **Blocked By**: None

  **References**:
  - `frontend/index.html:103-113` — Current `<select id="max-shorts">` dropdown
  - `frontend/app.js:1193-1220` — `collectSettings()` and `applySettings()` functions
  - `frontend/app.js:502` — Single job API call with `max_shorts: parseInt(...)`
  - `frontend/app.js:325` — Batch job API call with `max_shorts: parseInt(...)`

  **Acceptance Criteria**:
  - [ ] "Максимум" option visible in dropdown with value 0
  - [ ] Saving preset with "Максимум" selected stores `max_shorts: 0`
  - [ ] Loading preset with `max_shorts: 0` selects "Максимум" (not defaulting to 5)
  - [ ] `parseInt(document.getElementById("max-shorts").value)` returns `0` for "Максимум"

  **QA Scenarios**:

  ```
  Scenario: Dropdown has Максимум option
    Tool: Playwright
    Preconditions: Frontend served on port 3000
    Steps:
      1. Navigate to http://localhost:3000
      2. Find select#max-shorts
      3. Assert option with value="0" has text "Максимум"
      4. Select the "Максимум" option
      5. Assert `document.getElementById("max-shorts").value === "0"`
    Expected Result: "Максимум" option exists and selects correctly
    Failure Indicators: Option not found, wrong value, cannot select
    Evidence: .sisyphus/evidence/task-3-dropdown-screenshot.png

  Scenario: Preset save/restore with Максимум
    Tool: Playwright
    Preconditions: Frontend served, backend running
    Steps:
      1. Select "Максимум" in dropdown
      2. Save as preset named "auto-test"
      3. Reload page
      4. Load preset "auto-test"
      5. Assert dropdown still shows "Максимум" (value="0")
    Expected Result: Preset correctly saves and restores max_shorts=0
    Failure Indicators: Dropdown resets to "5" (the ||5 bug)
    Evidence: .sisyphus/evidence/task-3-preset-restore.png
  ```

  **Commit**: YES (group with Task 3)
  - Message: `feat(frontend): add Максимум option to clip count selector + fix preset restore`
  - Files: `frontend/index.html`, `frontend/app.js`

- [x] 4. Analyzer auto-mode logic (dynamic chunking + skip truncation)

  **What to do**:
  - In `backend/services/analyzer.py`, modify the `analyze()` method to handle `max_moments=0`:
    1. **Dynamic upper limit**: Calculate `effective_max = min(100, video_duration / min_duration)` when `max_moments == 0`. Use total duration from segments (`segments[-1].end`)
    2. **Skip truncation**: Replace `moments[:max_moments]` at line ~502 with: `return moments if max_moments == 0 else moments[:max_moments]`
    3. **Use auto prompt**: Call `_get_user_prompt()` (from Task 2) instead of hardcoded template
  - In `_analyze_chunked()` method, modify `moments_per_chunk` calculation for auto mode:
    1. When `max_moments == 0`: calculate `moments_per_chunk = max(5, int(chunk_duration / 30))` (roughly 1 moment per 30 seconds of speech per chunk, minimum 5)
    2. When `max_moments > 0`: keep current formula `max(3, (max_moments * 2) // num_chunks)`
  - Add a `_calculate_auto_limit(segments, min_duration)` helper method that computes `min(100, total_duration / min_duration)`

  **Must NOT do**:
  - Don't modify the `_filter_speech_segments()` or `_snap_to_speech()` methods
  - Don't relax post-processing quality filters (speech_density, music filter)
  - Don't add re-ask logic or minimum-count guarantees

  **Recommended Agent Profile**:
  - **Category**: `deep`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: NO
  - **Parallel Group**: Wave 2 (depends on Tasks 1, 2)
  - **Blocks**: Task 7
  - **Blocked By**: Tasks 1, 2

  **References**:
  - `backend/services/analyzer.py:502` — `moments[:max_moments]` — the CRITICAL line that returns empty list with `max_moments=0`
  - `backend/services/analyzer.py:316-317` — Chunked analysis `moments_per_chunk` calculation
  - `backend/services/analyzer.py:280-367` — Full `_analyze_chunked()` method
  - `backend/services/analyzer.py:397-502` — Full `analyze()` method
  - `backend/config.py:13-14` — `max_short_duration` and `min_short_duration` config values

  **Acceptance Criteria**:
  - [ ] `analyzer.analyze(segments, max_moments=0, ...)` returns a non-empty list for video with speech
  - [ ] Dynamic upper limit calculated as `min(100, total_duration / min_duration)`
  - [ ] `moments[:max_moments]` never executes when `max_moments=0` (no truncation)
  - [ ] Chunked analysis uses `max(5, chunk_duration / 30)` for auto mode
  - [ ] Fixed mode (`max_moments > 0`) works exactly as before

  **QA Scenarios**:

  ```
  Scenario: Auto mode returns non-empty results
    Tool: Bash (pytest)
    Preconditions: Test exists with mock segments containing speech
    Steps:
      1. Create mock TranscriptSegment list with 60s of speech content
      2. Call `analyzer.analyze(segments, max_moments=0, min_duration=15, max_duration=90)`
      3. Assert result is a non-empty list
      4. Assert each moment has start, end, title, score fields
    Expected Result: Auto mode produces at least 1 moment from 60s of speech
    Failure Indicators: Empty list returned, moments[:0] truncation bug
    Evidence: .sisyphus/evidence/task-4-auto-nonempty.txt

  Scenario: Dynamic upper limit capped at 100
    Tool: Bash (pytest)
    Preconditions: None
    Steps:
      1. Call `_calculate_auto_limit(segments_with_7200s_total, min_duration=15)`
      2. Assert result is `min(100, 7200/15)` = `min(100, 480)` = `100`
      3. Call `_calculate_auto_limit(segments_with_300s_total, min_duration=15)`
      4. Assert result is `min(100, 300/15)` = `min(100, 20)` = `20`
    Expected Result: Upper limit never exceeds 100
    Failure Indicators: Returns value > 100, or fails on short videos
    Evidence: .sisyphus/evidence/task-4-dynamic-limit.txt
  ```

  **Commit**: YES (group with Task 5)
  - Message: `feat(analyzer): auto mode logic with dynamic limit and skip truncation`
  - Files: `backend/services/analyzer.py`

- [x] 5. Worker auto-mode pass-through + "Найдено: N" state update

  **What to do**:
  - In `backend/worker.py`, modify `_pipeline_shorts()` and `_pipeline_both()`:
    1. Pass `max_moments=0` (or auto value) to analyzer when `max_shorts=0`
    2. After `analyzer.analyze()` returns, count the moments: `found_count = len(moments)`
    3. Update job state with found count: `update_job_state(job_id, step="analyze", detail=f"Найдено: {found_count}", progress=...)`
  - Follow the existing `update_job_state` pattern with `**kwargs` for `detail` field
  - Verify that `options.get("max_shorts", settings.max_shorts)` correctly passes `0` (it does — `dict.get()` returns the value even if `0`)

  **Must NOT do**:
  - Don't add a separate "analysis count" API endpoint
  - Don't change the rendering pipeline (Semaphore(3) stays)
  - Don't modify batch processing flow structure

  **Recommended Agent Profile**:
  - **Category**: `unspecified-high`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: NO
  - **Parallel Group**: Wave 2 (depends on Task 1)
  - **Blocks**: Task 7
  - **Blocked By**: Task 1

  **References**:
  - `backend/worker.py:382` — `analyzer.analyze(max_moments=options.get("max_shorts", settings.max_shorts), ...)` call
  - `backend/worker.py:812` — Same call in `_pipeline_both()`
  - `backend/worker.py:120-133` — `update_job_state()` pattern with `**kwargs`
  - `backend/worker.py:578-616` (or similar) — Where step details are rendered

  **Acceptance Criteria**:
  - [ ] `max_shorts=0` is passed to `analyzer.analyze()` as `max_moments=0`
  - [ ] After analysis, state updates with `detail="Найдено: {N}"` where N = actual moment count
  - [ ] Fixed mode (`max_shorts > 0`) still passes `max_moments` correctly
  - [ ] Both `_pipeline_shorts()` and `_pipeline_both()` handle auto mode

  **QA Scenarios**:

  ```
  Scenario: Worker passes auto mode to analyzer
    Tool: Bash (pytest)
    Preconditions: Mock analyzer that returns moments
    Steps:
      1. Submit job with `max_shorts=0`
      2. Assert `analyzer.analyze()` is called with `max_moments=0`
      3. Submit job with `max_shorts=5`
      4. Assert `analyzer.analyze()` is called with `max_moments=5`
    Expected Result: Correct max_moments value passed in each case
    Failure Indicators: max_moments=5 sent for auto mode, or max_moments=0 causes crash
    Evidence: .sisyphus/evidence/task-5-worker-pass-through.txt

  Scenario: Найдено count appears in job state
    Tool: Bash (curl)
    Preconditions: Backend + worker running
    Steps:
      1. `POST /jobs {"url": "...", "max_shorts": 0}`
      2. Poll `GET /jobs/{id}` until analysis step completes
      3. Assert state contains `detail` field starting with "Найдено:"
    Expected Result: "Найдено: N" visible in job state after analysis
    Failure Indicators: No detail field, or detail doesn't contain "Найдено"
    Evidence: .sisyphus/evidence/task-5-found-count.txt
  ```

  **Commit**: YES (group with Task 4)
  - Message: `feat(worker): auto mode pass-through and Найдено N state update`
  - Files: `backend/worker.py`

- [x] 6. Frontend progress display "Найдено: N"

  **What to do**:
  - In `frontend/app.js`, modify the progress/polling display logic:
    1. When polling job state and `step === "analyze"` and `detail` starts with "Найдено:", extract the count
    2. Show the count in the progress display next to the analysis step
    3. Format: "Анализ — Найдено: 12 моментов" (or similar, matching existing Russian UI)
  - Only show "Найдено" count when `max_shorts === 0` (auto mode) — in fixed mode the count is already known
  - Follow existing step display pattern in `renderSteps()` function

  **Must NOT do**:
  - Don't change the step rendering logic for fixed mode
  - Don't add real-time streaming of the count (single update after analysis)
  - Don't add new API polling endpoints

  **Recommended Agent Profile**:
  - **Category**: `quick`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: NO
  - **Parallel Group**: Wave 2 (depends on Task 5 for state format, Task 3 for frontend context)
  - **Blocks**: Task 7
  - **Blocked By**: Tasks 3, 5

  **References**:
  - `frontend/app.js` — `renderSteps()` function or progress display logic
  - `backend/worker.py:120-133` — `update_job_state()` pattern (to match the detail format)

  **Acceptance Criteria**:
  - [ ] When auto mode job is polling and analysis completes, step detail shows "Найдено: N"
  - [ ] When fixed mode job is polling, step detail does NOT show "Найдено" (just normal progress)
  - [ ] Count matches actual number of shorts returned

  **QA Scenarios**:

  ```
  Scenario: Auto mode shows Найдено count
    Tool: Playwright
    Preconditions: Backend + worker + frontend running
    Steps:
      1. Navigate to http://localhost:3000
      2. Select "Максимум" in max-shorts dropdown
      3. Enter a video URL and submit
      4. Wait for analysis step to complete
      5. Assert progress area contains "Найдено:" text
    Expected Result: "Найдено: N моментов" visible during/after analysis
    Failure Indicators: No "Найдено" text, or count shows raw LLM output count
    Evidence: .sisyphus/evidence/task-6-found-display.png

  Scenario: Fixed mode does NOT show Найдено
    Tool: Playwright
    Preconditions: Backend + worker + frontend running
    Steps:
      1. Select "5" in max-shorts dropdown
      2. Enter a video URL and submit
      3. Wait for analysis step
      4. Assert progress area does NOT contain "Найдено:"
    Expected Result: Normal progress display without "Найдено" text
    Failure Indicators: "Найдено" shown in fixed mode
    Evidence: .sisyphus/evidence/task-6-fixed-mode-no-found.png
  ```

  **Commit**: YES
  - Message: `feat(frontend): display Найдено N after analysis in auto mode`
  - Files: `frontend/app.js`

- [x] 7. End-to-end integration test

  **What to do**:
  - Create `tests/test_auto_mode.py` with integration tests:
    1. Test: `POST /jobs` with `max_shorts=0` → verify job created, processing completes, `shorts[]` is non-empty
    2. Test: Preset save with `max_shorts=0` → load preset → verify `max_shorts` is `0` (not `5`)
    3. Test: `_calculate_auto_limit()` with various durations → verify `min(100, duration/min_duration)`
    4. Test: `_get_user_prompt()` returns correct template for `max_moments=0` vs `max_moments=5`
    5. Test: Mock analyzer call with `max_moments=0` → verify no `moments[:0]` truncation
  - Use mocking for external dependencies (Whisper, GPT-4o, FFmpeg)
  - Test edge cases: very short video (30s), no speech content, long video (90min)

  **Must NOT do**:
  - Don't test with real YouTube URLs (use mocks)
  - Don't modify production code for testability (use standard mocking)

  **Recommended Agent Profile**:
  - **Category**: `deep`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: NO
  - **Parallel Group**: Wave 3 (depends on Tasks 4, 5, 6)
  - **Blocks**: Task 8
  - **Blocked By**: Tasks 4, 5, 6

  **References**:
  - `tests/` — Existing test directory and patterns
  - `backend/services/analyzer.py` — Functions to test: `analyze()`, `_calculate_auto_limit()`, `_get_user_prompt()`
  - `backend/worker.py` — Worker pipeline to test: `_pipeline_shorts()` with `max_shorts=0`
  - `backend/models/schemas.py` — Schema validation for `max_shorts=0`

  **Acceptance Criteria**:
  - [ ] All integration tests pass: `uv run pytest tests/test_auto_mode.py -v`
  - [ ] Auto mode API test verifies non-empty response
  - [ ] Auto limit calculation test covers edge cases
  - [ ] Prompt selection test verifies correct template
  - [ ] Truncation guard test verifies `moments[:0]` never happens

  **QA Scenarios**:

  ```
  Scenario: Full integration test suite passes
    Tool: Bash (pytest)
    Preconditions: All implementation tasks completed
    Steps:
      1. Run `uv run pytest tests/test_auto_mode.py -v`
      2. Assert all tests pass (0 failures)
      3. Assert no skipped tests
    Expected Result: All tests pass, coverage includes auto mode logic
    Failure Indicators: Any test failure or skip
    Evidence: .sisyphus/evidence/task-7-integration-tests.txt

  Scenario: Edge case — very short video
    Tool: Bash (pytest)
    Preconditions: Mock segments with 30s total duration
    Steps:
      1. Call `_calculate_auto_limit(30s_segments, min_duration=15)`
      2. Assert result is `min(100, 30/15)` = 2
      3. Assert analyzer handles this gracefully
    Expected Result: Auto mode works on short videos, producing 1-2 moments
    Failure Indicators: Zero moments returned, or crashes
    Evidence: .sisyphus/evidence/task-7-short-video.txt
  ```

  **Commit**: YES (group with Task 8)
  - Message: `test(auto-mode): integration and unit tests for maximum clips feature`
  - Files: `tests/test_auto_mode.py`

- [x] 8. Unit tests for analyzer auto-mode logic

  **What to do**:
  - Add focused unit tests to `tests/test_auto_mode.py`:
    1. `test_auto_limit_short_video` — 60s video, min 15s → limit = min(100, 4) = 4
    2. `test_auto_limit_long_video` — 7200s video, min 15s → limit = min(100, 480) = 100
    3. `test_auto_limit_capped_at_100` — verify never exceeds 100
    4. `test_moments_not_truncated_in_auto_mode` — verify `moments[:0]` guard
    5. `test_chunked_auto_mode_moments_per_chunk` — verify `max(5, chunk_duration / 30)` formula
    6. `test_prompt_selection_auto_vs_fixed` — verify prompt template selection
    7. `test_schema_accepts_zero` — verify Pydantic schema accepts `max_shorts=0`
    8. `test_schema_rejects_negative` — verify Pydantic schema rejects `max_shorts=-1`

  **Must NOT do**:
  - Don't add tests for rendering or FFmpeg (out of scope)
  - Don't create new conftest.py fixtures unless absolutely necessary (use existing)

  **Recommended Agent Profile**:
  - **Category**: `unspecified-high`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: NO
  - **Parallel Group**: Wave 3 (depends on Task 7)
  - **Blocks**: Final verification
  - **Blocked By**: Tasks 4, 5, 6, 7

  **References**:
  - `tests/` — Existing test patterns and conftest.py
  - `backend/services/analyzer.py` — All functions to test
  - `backend/models/schemas.py` — Schema validation

  **Acceptance Criteria**:
  - [ ] All 8 unit tests pass
  - [ ] Each test has clear arrange/act/assert structure
  - [ ] Tests use mocking for external services (no real API calls)
  - [ ] Test coverage for the auto-mode code path is ≥ 80%

  **QA Scenarios**:

  ```
  Scenario: Unit test suite passes
    Tool: Bash (pytest)
    Preconditions: All implementation completed
    Steps:
      1. Run `uv run pytest tests/test_auto_mode.py -v`
      2. Assert all 8 tests pass
    Expected Result: 8 passed, 0 failed, 0 skipped
    Failure Indicators: Any test failure
    Evidence: .sisyphus/evidence/task-8-unit-tests.txt

  Scenario: No moments[:0] truncation
    Tool: Bash (pytest)
    Preconditions: None
    Steps:
      1. Run `test_moments_not_truncated_in_auto_mode`
      2. Create 5 mock moments, pass max_moments=0 to analyzer return logic
      3. Assert all 5 moments are returned (none truncated)
    Expected Result: len(result) == 5
    Failure Indicators: len(result) == 0 (moments[:0] bug)
    Evidence: .sisyphus/evidence/task-8-truncation-guard.txt
  ```

  **Commit**: YES (group with Task 7)
  - Message: `test(auto-mode): unit tests for analyzer auto mode logic`
  - Files: `tests/test_auto_mode.py` (MANDATORY — after ALL implementation tasks)

> 4 review agents run in PARALLEL. ALL must APPROVE.

- [x] F1. **Plan Compliance Audit** — `oracle`
  Read the plan end-to-end. For each "Must Have": verify implementation exists (read file, curl endpoint). For each "Must NOT Have": search codebase for forbidden patterns — reject with file:line if found. Check evidence files exist in .sisyphus/evidence/. Compare deliverables against plan.
  Output: `Must Have [N/N] | Must NOT Have [N/N] | Tasks [N/N] | VERDICT: APPROVE/REJECT`

- [x] F2. **Code Quality Review** — `unspecified-high`
  Run `uv run ruff check .` + `uv run ruff format --check .` + `uv run pytest tests/ -v`. Review all changed files for: `as any`/`# type: ignore`, empty catches, console.log in prod, commented-out code, unused imports. Check AI slop: excessive comments, over-abstraction, generic names.
  Output: `Lint [PASS/FAIL] | Format [PASS/FAIL] | Tests [N pass/N fail] | Files [N clean/N issues] | VERDICT`

- [x] F3. **Real Manual QA** — `unspecified-high` (+ `playwright` skill for UI)
  Start from clean state. Execute EVERY QA scenario from EVERY task — follow exact steps, capture evidence. Test cross-task integration (frontend selector → API call → analyzer → render). Test edge cases: very short video, no-speech video, batch with auto mode. Save to `.sisyphus/evidence/final-qa/`.
  Output: `Scenarios [N/N pass] | Integration [N/N] | Edge Cases [N tested] | VERDICT`

- [x] F4. **Scope Fidelity Check** — `deep`
  For each task: read "What to do", read actual diff. Verify 1:1 — everything in spec was built (no missing), nothing beyond spec was built (no creep). Check "Must NOT Have" compliance. Flag unaccounted changes.
  Output: `Tasks [N/N compliant] | Contamination [CLEAN/N issues] | Unaccounted [CLEAN/N files] | VERDICT`

---

## Commit Strategy

- **1**: `feat(schema): add max_shorts=0 auto mode sentinel validation` — backend/models/schemas.py
- **2**: `feat(analyzer): add auto-mode LLM prompt for maximum clips detection` — backend/services/analyzer.py (prompt only)
- **3**: `feat(frontend): add Максимум option to clip count selector + fix preset restore` — frontend/index.html, frontend/app.js
- **4+5**: `feat(worker-analyzer): auto mode logic with dynamic limit and skip truncation` — backend/services/analyzer.py, backend/worker.py
- **6**: `feat(frontend): display Найдено N after analysis in auto mode` — frontend/app.js
- **7+8**: `test(auto-mode): integration and unit tests for maximum clips feature` — tests/test_auto_mode.py

---

## Success Criteria

### Verification Commands
```bash
uv run pytest tests/test_auto_mode.py -v    # Expected: all tests pass
uv run ruff check .                           # Expected: no errors
uv run ruff format --check .                  # Expected: all formatted
```

### Final Checklist
- [x] All "Must Have" present
- [x] All "Must NOT Have" absent
- [x] All tests pass
- [x] `max_shorts=0` produces non-empty results on speech content
- [x] "Найдено: N" shown in progress after analysis
- [x] Preset save/restore with "Максимум" works correctly