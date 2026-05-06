## Task 4: Analyzer auto-mode logic (dynamic chunking + skip truncation)

**Completion**: 2026-05-04

### Changes Made
- **File**: `backend/services/analyzer.py`
- **Lines modified**: `_get_user_prompt` area, `_analyze_chunked()`, `analyze()` return

### Details

1. Added `_calculate_auto_limit()` static method (line 333-337):
   - Returns `min(100, int(segments[-1].end / min_duration))`
   - Guards against empty segments with early return 0
   - Formula derived from total video duration divided by minimum clip duration, capped at 100

2. Fixed `_analyze_chunked()` to use `_get_user_prompt()` instead of direct template formatting:
   - **First call** (non-chunked path, ~line 363): `self._get_user_prompt(max_moments, min_duration, max_duration, transcript, detected_lang)`
   - **Second call** (chunk loop, ~line 393-400): uses `chunk_max_moments = 0 if max_moments == 0 else moments_per_chunk`, then calls `self._get_user_prompt(chunk_max_moments, ...)`
   - This ensures `USER_PROMPT_TEMPLATE_AUTO` is selected when `max_moments == 0` even for long videos processed in chunks

3. Modified `moments_per_chunk` calculation (~line 376-379):
   - When `max_moments == 0`: `moments_per_chunk = max(5, int(CHUNK_DURATION / 30))` → evaluates to 30 for standard 15-min chunks
   - When `max_moments > 0`: keeps existing formula `max(3, (max_moments * 2) // num_chunks)`
   - Note: `moments_per_chunk` is only passed to `_get_user_prompt()` in fixed mode; in auto mode `0` is passed instead

4. Modified `analyze()` return statement (~line 565):
   - Changed `return moments[:max_moments]` to `return moments if max_moments == 0 else moments[:max_moments]`
   - Prevents `moments[:0]` from returning an empty list in auto mode

### Verification
- `python -m py_compile backend/services/analyzer.py` — passes
- `python -m ruff check backend/services/analyzer.py` — 18 errors, ALL pre-existing (UP006 List→list, F401 base64 unused, I001 import sort, B904, UP045, F541). Zero new errors introduced.

### Key Insight
The critical bug was that `_analyze_chunked()` called `USER_PROMPT_TEMPLATE.format(...)` directly at two locations, completely bypassing `_get_user_prompt()` which handles the `max_moments == 0` → auto template selection. For chunked long videos, auto mode was silently falling back to the fixed-count prompt. The fix routes ALL prompt construction through `_get_user_prompt()`.

---

## Task 5: Worker auto-mode pass-through + "Найдено: N" state update

**Completion**: 2026-05-04

### Changes Made
- **File**: `backend/worker.py`
- **Lines modified**: `_pipeline_shorts()` and `_pipeline_both()`

### Details

1. `max_shorts=0` pass-through was ALREADY working correctly:
   - `options.get("max_shorts", settings.max_shorts)` correctly returns `0` when `max_shorts=0` is present in options dict (Python `dict.get()` returns the actual value, even if falsy)
   - No changes needed to the `analyzer.analyze()` call arguments

2. Added `found_count = len(moments)` + `update_job_state(...)` immediately after `analyzer.analyze()` returns in both pipelines:
   - `_pipeline_shorts()`: added inside the `else` (non-SRT) branch, after `analyzer.analyze()` and before `done_steps.append("analyze")`
   - `_pipeline_both()`: same pattern
   - Progress set to 55, detail = `f"Найдено: {found_count}"`, message = `f"Найдено: {found_count} моментов"`
   - The count reflects ACTUAL deliverable clips because `analyzer.analyze()` already applies all post-processing internally (speech_density >= 70%, music filter, snap_to_speech)

3. SRT timecodes path was NOT modified — it already updates state with the SRT count at the same progress level (55)

4. Batch mode automatically covered because batch jobs call `_pipeline_shorts()` / `_pipeline_both()` per URL

### Verification
- `python -m py_compile backend/worker.py` — passes
- `python -m ruff check backend/worker.py` — all checks passed (no new errors)

### Call Sites Confirmed
Only 2 calls to `analyzer.analyze()` in `worker.py`:
- `_pipeline_shorts()` ~line 380
- `_pipeline_both()` ~line 810

No calls in `_pipeline_posts()` (posts-only mode doesn't analyze moments).

---

## Task 6: Frontend progress display "Найдено: N"

**Completion**: 2026-05-04

### Changes Made
- **File**: `frontend/app.js`
- **Variable added**: `currentMaxShorts` (line 11)

### Details

1. Added `let currentMaxShorts = null;` to track the max_shorts value at job start time.

2. Set `currentMaxShorts` in `startProcessing()` (line 478) from `document.getElementById("max-shorts").value`.

3. Reset `currentMaxShorts = null` in `resetUI()` (line 1126).

4. Modified `renderSteps()` (lines 606-613) to conditionally handle the "analyze" step detail:
   - When `step.id === "analyze"` and `step.detail` starts with `"Найдено:"`:
     - If `currentMaxShorts === 0` (auto mode): format detail as `detail + " моментов"` (e.g., `"Найдено: 12 моментов"`)
     - If `currentMaxShorts !== 0` (fixed mode): set `detail = null` so the count is NOT displayed (user already knows the fixed count)
   - All other steps show detail normally without modification.

### Behavior
- Auto mode (`max_shorts = 0`): user sees "AI-анализ моментов" step with sub-detail "Найдено: N моментов" as the analysis completes.
- Fixed mode (`max_shorts > 0`): the "Найдено:" detail is suppressed even if the backend sends it.

### Verification
- Manual read of `frontend/app.js` confirms all 4 edit points are correct and consistent.
- No HTML structure changes were needed — the existing `.step-detail` element rendering already supports this.
- No new API polling endpoints added.

