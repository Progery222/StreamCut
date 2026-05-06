## CRITICAL ISSUE: _analyze_chunked() bypasses _get_user_prompt()

**Task**: 4 (Wave 2)
**File**: `backend/services/analyzer.py`
**Lines**: ~357, 384

Task 2 added `_get_user_prompt()` and `USER_PROMPT_TEMPLATE_AUTO`, but `_analyze_chunked()` still calls `USER_PROMPT_TEMPLATE.format(...)` directly instead of using `_get_user_prompt()`. This means the auto-mode prompt is NOT active yet.

**Fix**: In Task 4, replace direct `USER_PROMPT_TEMPLATE.format(...)` calls in `_analyze_chunked()` with `self._get_user_prompt(...)`.

**Context**:
- `_analyze_chunked()` constructs prompt twice (one for initial analysis, one for retry)
- Both must use `_get_user_prompt()` to respect `max_moments == 0`

## PRESET RESTORE BUG

**Task**: 3 (Wave 1)
**File**: `frontend/app.js`
**Line**: ~1207

Original code: `s.max_shorts || 5` — treats `0` as falsy and defaults to 5.
Fixed to: `s.max_shorts != null ? s.max_shorts : 5`

**Verification**: Confirmed in diff.

## RUFF NOISE

Task 2 subagent ran ruff/black on analyzer.py causing quote changes and line break formatting noise in the diff. No functional changes from formatting. All ruff errors are pre-existing.

## WAVE 1 STATUS
- Task 1: DONE — schema validator accepts 0, None, rejects <0
- Task 2: DONE — auto prompt added, but NOT YET WIRED IN _analyze_chunked()
- Task 3: DONE — dropdown + preset fix
