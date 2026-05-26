<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-05-25 | Updated: 2026-05-25 -->

# music

## Purpose
Bundled background-music tracks selectable via the `add_music` job option (`upbeat` | `calm` | `motivation` | `none`). Mixed into the rendered clip in `../services/cutter.py` (or `caption_renderer.py`) via FFmpeg.

## Key Files

| File | Description |
|------|-------------|
| `upbeat.mp3` | Track for `add_music="upbeat"` |
| `calm.mp3` | Track for `add_music="calm"` |
| `motivation.mp3` | Track for `add_music="motivation"` |

The filename stem **must** match the literal value accepted by the `add_music` field in `../models/schemas.py::CreateJobRequest`.

## For AI Agents

### Working In This Directory
- Adding a new music option is a four-step change: drop the `.mp3` here, extend the `add_music` choices comment in `schemas.py`, update the frontend `<select>`, and update the lookup in the cutter/renderer that maps the string to a file path.
- Keep tracks short (~60s) and seamless-loop-friendly — clips can be up to `max_duration=60` and the mixer loops/cuts to fit.
- Verify license for any new track. None of the existing files have an attribution requirement baked into metadata; if you add one that does, document it here.

### Testing Requirements
- No automated tests. Verify by running a job with each `add_music` value end-to-end and listening to the output.

## Dependencies

### Internal
- Consumed by `../services/cutter.py` / `../services/caption_renderer.py` (whichever owns the audio-mix step).

### External
- FFmpeg at runtime.

<!-- MANUAL: Add hand-written notes below this line; they survive regeneration. -->
