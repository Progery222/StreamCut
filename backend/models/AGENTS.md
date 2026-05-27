<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-05-25 | Updated: 2026-05-25 -->

# models

## Purpose
Pydantic schemas shared between the FastAPI HTTP layer, the Celery worker, and the frontend contract. Single source of truth for request/response shapes and for the `JobStatus` state machine.

## Key Files

| File | Description |
|------|-------------|
| `schemas.py` | All Pydantic models + the `JobStatus` enum + the `FootageLayout` / `CaptionPosition` / `OutputMode` literals |
| `__init__.py` | Empty package marker |

## What Lives In `schemas.py`

- **Enums / literals**: `JobStatus`, `FootageLayout`, `CaptionPosition`, `OutputMode`
- **Inbound**: `CreateJobRequest`, `CreateBatchRequest`, `PostSearchQuery`
- **Outbound**: `JobResponse`, `BatchResponse`, `StepInfo`, `PostItem`, `SavedPostCollection`, `PostCollectionSummary`
- **Internal pipeline types**: `VideoMoment` (analyzer output), `TranscriptSegment` + `WordTimestamp` (transcriber output)

## For AI Agents

### Working In This Directory
- **`max_shorts=0` is the "auto" sentinel** — the validator rejects negatives but accepts 0. Don't change this contract without also updating `services/analyzer.py::_calculate_auto_limit` and the frontend "Максимум" option.
- When adding a field to `CreateJobRequest`, also add it to `CreateBatchRequest` (they intentionally mirror each other) and propagate through `worker.py`'s `options` dict and the frontend `collectSettings()`/`applySettings()` — see the root AGENTS.md "When Modifying" checklist.
- Prefer `str | None = None` (py311 syntax) over `Optional[str]`. The codebase ignores ruff `B008`/`E501`.
- New literal types (e.g. another caption position) go next to the existing `Literal[...]` aliases at the top of the file so they stay greppable.

### Testing Requirements
- Schema validation tests live in `tests/test_schemas.py` and `tests/test_auto_mode.py`. Add a test for any new validator.

### Common Patterns
- `field_validator` for cross-field or sentinel logic (see `validate_max_shorts`).
- Defaults inline on the field; no separate `Config` class.
- Forward references (`list["JobResponse"]`) used where the response order requires it — no need to call `model_rebuild()` for the current set.

## Dependencies

### Internal
- Consumed by `../main.py`, `../worker.py`, `../routers/*.py`, and almost every service in `../services/`.

### External
- `pydantic` (v2)

<!-- MANUAL: Add hand-written notes below this line; they survive regeneration. -->
