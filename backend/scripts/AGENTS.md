<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-05-25 | Updated: 2026-05-25 -->

# scripts

## Purpose
Operational CLI tools that run **outside the request/worker hot path** — usually invoked by an operator (or in a one-shot container) to prepare data the running services depend on.

## Key Files

| File | Description |
|------|-------------|
| `prepare_footage.py` | Chops raw long-form videos into a categorized library of short B-roll clips that `services/footage_library.py` later picks from |
| `__init__.py` | Empty package marker |

## `prepare_footage.py` — the only script that matters

Invocation:

```bash
# Process every video in a source directory
python -m scripts.prepare_footage --source-dir storage/adhd_cut

# Single file with explicit category
python -m scripts.prepare_footage --source storage/adhd_cut/foo.mp4 --category gameplay

# Plan only, no ffmpeg writes
python -m scripts.prepare_footage --source-dir storage/adhd_cut --dry-run
```

Output:

```
storage/footage_library/
  <category>/
    <source_id>_chunk_<idx>_d<dur>s.mp4   # source_id = md5[:4] of source filename
  library.json                             # v2 manifest, grouped by category/duration
```

Category resolution order:
1. `--category` CLI flag (applies to every file in the run)
2. `storage/adhd_cut/categories.json` per-file manifest
3. Hard fail with a clear message — there is no implicit "default" category

Chunk durations are sampled uniformly from `{15s, 20s, 30s, 45s, 60s}` (see `DEFAULT_DISTRIBUTION`).

The script inserts the backend package on `sys.path`, so it works both as `python -m scripts.prepare_footage` (from inside the container, where `/app` is the cwd) and as `python backend/scripts/prepare_footage.py` (from the repo root in local dev).

## For AI Agents

### Working In This Directory
- **This is not a runtime service.** Importing from here in `worker.py` or `services/` is a smell — if a helper is useful at request time, move it into `../services/footage_library.py` or `../utils/`.
- If you change the manifest schema, bump `LIBRARY_VERSION` and add a migration path in `services/footage_library.py` — it parses `library.json` at startup.
- Long-running ffmpeg subprocesses run synchronously here — that's fine because the CLI isn't latency-sensitive. Don't port it to async.

### Testing Requirements
- No dedicated tests today. If you touch the chunk-planning logic, add a unit test under `tests/` that mocks `subprocess.run` and asserts the planned `ChunkPlan` list.

### Common Patterns
- `argparse` for the CLI, `dataclass` for plans, `subprocess` for ffmpeg calls.
- Logger name is `prepare_footage`.

## Dependencies

### Internal
- Writes the manifest that `../services/footage_library.py` reads.

### External
- Standard library + `ffmpeg` (subprocess, must be on `PATH`).

<!-- MANUAL: Add hand-written notes below this line; they survive regeneration. -->
