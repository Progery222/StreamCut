<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-05-25 | Updated: 2026-05-25 -->

# utils

## Purpose
Tiny, pure-function helpers with no domain logic and no I/O against external services. Anything bigger belongs in `../services/`.

## Key Files

| File | Description |
|------|-------------|
| `helpers.py` | `safe_filename()` (sanitize for FS), `url_to_id()` (12-char md5 of URL — used as cache key everywhere), `cleanup_old_files()` / `cleanup_directory()` (storage GC) |
| `text_formatters.py` | `to_unicode_bold()` — maps ASCII letters/digits to Unicode mathematical bold codepoints (used for caption styling on platforms that strip CSS) |
| `__init__.py` | Empty package marker |

## For AI Agents

### Working In This Directory
- Keep helpers **pure**: no Redis, no settings import, no network. Side-effect helpers (`cleanup_*`) take an explicit `Path` so they're easy to test.
- `url_to_id()` is load-bearing — it's the cache key for `storage/downloads/*.mp4` and `storage/cache/*.json`. Changing the hash length or algorithm invalidates every cache.
- `safe_filename()` preserves Unicode (`\w` with `re.UNICODE`), which is why Russian titles survive. Don't switch to ASCII-only.
- `to_unicode_bold()` does NOT bold Cyrillic — only `A-Z`, `a-z`, `0-9`. Non-matching characters pass through unchanged.

### Testing Requirements
- `tests/test_helpers.py` covers `safe_filename` + `url_to_id`. Tests for `to_unicode_bold` live in `tests/test_text_formatters.py`. Add a case for every new branch.

### Common Patterns
- Imports inside the function body (`import time`, `import shutil`) for things only used by one helper — keeps top-level imports minimal.

## Dependencies

### Internal
- Consumed everywhere — `worker.py`, services, routers. No internal deps of its own.

### External
- Standard library only (`hashlib`, `re`, `pathlib`, `shutil`, `time`).

<!-- MANUAL: Add hand-written notes below this line; they survive regeneration. -->
