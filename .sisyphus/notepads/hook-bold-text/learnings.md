## [2026-04-30] Task 2: Verify PostItem construction uniqueness
- PostItem construction sites: 1 found at backend/services/post_generator.py:152
- PostItem.content mutations: NONE found
- char_count always len(content): YES

## [2026-04-30T18:26:00] Task 1: Create text_formatters.py + test_text_formatters.py
- Unicode bold offsets confirmed: A-Z: +120211, a-z: +120205, 0-9: +120764 (Mathematical Sans-Serif Bold)
- All 12 tests pass
- Evidence files created:
  - .sisyphus/evidence/task-1-test-results.txt
  - .sisyphus/evidence/task-1-uppercase-latin.txt
  - .sisyphus/evidence/task-1-mixed-content.txt
  - .sisyphus/evidence/task-1-accented-cyrillic.txt
  - .sisyphus/evidence/task-1-emoji.txt

## [2026-04-30T18:45:00] Task 3: Modify prompts + parsing + formatting in post_generator.py
- Imported `to_unicode_bold` from `utils.text_formatters`
- Updated all 3 `_SYSTEM_PROMPTS` entries to request `hook` + `body` JSON fields
- Added hook instruction to each prompt: "Начни каждый пост с короткого цепляющего крючка (hook)..."
- Modified `_generate_posts_from_chunk` to parse `hook`/`body`, apply bold formatting, combine with `\n\n`
- Added graceful fallback for old `content`-only format
- Added try/except around `to_unicode_bold` calls with `logger.warning("Ошибка форматирования хука: %s", e)`
- ruff check: clean
- pytest: 24 passed
