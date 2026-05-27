<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-05-25 | Updated: 2026-05-25 -->

# tests

## Purpose
Pytest suite. `pyproject.toml` sets `pythonpath = ["backend"]`, so tests import from the backend as bare modules (`from models.schemas import ...`, not `from backend.models.schemas import ...`).

## Key Files

| File | Description |
|------|-------------|
| `__init__.py` | Marker so pytest collects the package |
| `test_schemas.py` | Pydantic validation of `CreateJobRequest`, `CreateBatchRequest`, etc. |
| `test_auto_mode.py` | Covers the `max_shorts=0` auto-mode sentinel through to `MomentAnalyzer._calculate_auto_limit` and `_get_user_prompt` |
| `test_helpers.py` | `safe_filename` and `url_to_id` from `backend/utils/helpers.py` |
| `test_text_formatters.py` | `to_unicode_bold` from `backend/utils/text_formatters.py` |

## Run

```bash
uv run pytest tests/ -v
```

## For AI Agents

### Working In This Directory
- **Import as if you were inside `backend/`.** `from services.analyzer import MomentAnalyzer` works; `from backend.services...` does NOT and will break on CI.
- These tests are **unit-level**: no Redis, no Celery, no real OpenAI calls, no ffmpeg, no network. If you need any of those, mock them — there's no integration-test layer yet, and adding one needs explicit discussion.
- Schema changes in `../backend/models/schemas.py` should land in the same commit as their test updates here.
- The codebase intentionally does **not** test routers, the worker entrypoint, or any service that shells out to ffmpeg. If you add coverage there, put it in a new file named after the unit (`test_<unit>.py`) so collection stays predictable.
- No fixtures live in `conftest.py` yet — there isn't one. Add one if you start needing shared setup; don't sprinkle setup helpers across files.

### Common Patterns
- Plain `def test_*` functions — no classes.
- `pytest.raises(ValidationError)` for Pydantic negative cases.
- Imports at top of file (no in-test imports), then one assertion per test where practical.

## Dependencies

### Internal
- Tests every `backend/` import path that's pythonpath-rooted at `backend/`.

### External
- `pytest` (configured in `../pyproject.toml`).
- `pydantic` (transitive via the backend imports).

<!-- MANUAL: Add hand-written notes below this line; they survive regeneration. -->
