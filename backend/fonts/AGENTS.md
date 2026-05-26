<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-05-25 | Updated: 2026-05-25 -->

# fonts

## Purpose
Static font assets used by `../services/caption_renderer.py` when burning captions onto rendered short videos. Bundled with the backend container so the renderer doesn't have to fetch fonts at runtime.

## Key Files

| File | Description |
|------|-------------|
| `Montserrat-ExtraBold.ttf` | Caption font (Google Fonts — Montserrat, weight 800) |

## For AI Agents

### Working In This Directory
- Reference fonts via `Path(__file__).parent / "fonts" / "<file>.ttf"` from `caption_renderer.py`, not via absolute container paths — both local dev and Docker need to work.
- Add new fonts by their canonical filename so an operator can identify the family from `ls`. Don't rename to e.g. `bold.ttf`.
- If you add a font, verify its license permits redistribution inside a closed-source Docker image. Montserrat is SIL OFL — safe.

### Testing Requirements
- `../test_bold_font.py` is an ad-hoc visual check, not a pytest test. There is no automated coverage for caption rendering — visual QA only.

## Dependencies

### Internal
- Consumed by `../services/caption_renderer.py`.

### External
- None at runtime. The `.ttf` is loaded directly by FFmpeg's `drawtext` filter / PIL.

<!-- MANUAL: Add hand-written notes below this line; they survive regeneration. -->
