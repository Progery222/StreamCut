## Fix: post_footer missing in frontend submit functions

**Date:** 2026-04-30
**Issue:** `post_footer` field was present in `collectSettings()` but missing from the manually-built request bodies in `startProcessing()` and `startBatchProcessing()`.
**Fix:** Added `post_footer: document.getElementById("post-footer").value || null` after `max_duration` in both functions.
**Lines changed:** `frontend/app.js` lines 332 and 511.
**Verification:** PowerShell `Select-String` confirms `post_footer` now appears in both functions.

## Add: _extract_theme() method to PostGenerator

**Date:** 2026-04-30
**Task:** Added `_extract_theme(self, segments: list[TranscriptSegment]) -> str | None` method to `PostGenerator` class.
**Location:** `backend/services/post_generator.py`, lines 269-292.
**Behavior:**
- Concatenates `segment.text` from all segments, truncates to first 3000 characters.
- Returns `None` immediately if total transcript text is < 50 characters (no LLM call).
- Makes exactly 1 LLM call via `self._call_llm()` using existing `settings.analyzer_openai_model`.
- System prompt in Russian asks for JSON with `theme` (2-3 words) and `angles` array.
- Parses JSON response with `self._parse_json_response()`, extracts and returns `theme` string.
- Wrapped in broad `try/except` — any exception logs a warning and returns `None` (non-blocking).
**Verification:** `python -m ruff check .` passed; `python -m ruff format .` applied.

## Add `_filter_speech()` to PostGenerator

**Date:** 2026-04-30
**Task:** Added `_filter_speech()` instance method to `PostGenerator` class in `backend/services/post_generator.py`.
**Logic:**
1. Keeps segments where `no_speech_prob is None or <= 0.6`
2. Keeps segments where `len(text.strip()) >= 3`
3. Logs warning if fewer than 10% of segments survive
4. Falls back to returning the original list if all segments are filtered out
**Placement:** Added immediately after `__init__`, before `generate_posts()`.
**Imports:** `TranscriptSegment` and `logger` were already available; no new imports needed.
**Verification:** `python -m py_compile backend/services/post_generator.py` passed.


## Add _extract_style() to PostGenerator

**Date:** 2026-04-30
**Task:** Added _extract_style() async method to PostGenerator class in ackend/services/post_generator.py.
**Logic:**
1. Concatenates all segment texts and checks total length >= 50 chars (returns None otherwise)
2. Truncates to first 2000 characters
3. Makes exactly 1 LLM call via self._call_llm() with Russian system prompt asking for JSON with tone, vocabulary, expressions, humor, style_summary
4. Parses JSON response and extracts style_summary field
5. Wrapped in try/except � returns None on any exception (non-blocking)
**Placement:** Added after _format_transcript() at end of class.
**Verification:** python -m ruff check backend/services/post_generator.py passed.

