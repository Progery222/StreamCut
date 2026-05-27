<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-05-25 | Updated: 2026-05-25 -->

# backend

## Purpose
The Python server side of StreamCUT. Two entrypoints share the same package: `main.py` runs the HTTP API under uvicorn, `worker.py` runs the Celery worker that owns the long-running video pipeline. Both share `config.py` (env-driven settings), `auth.py` (JWT), the routers, the schemas, and the services. The heavy domain logic lives in `services/`; everything in this directory is glue.

## Key Files

| File | Description |
|------|-------------|
| `main.py` | FastAPI app — CORS + mounts the four routers, defines `/jobs`, `/jobs/{id}`, `/video-info`, `/health`, batch endpoints, footage-library introspection |
| `worker.py` | Celery app + `process_video` task. Orchestrates download → transcribe → analyze → cut → reframe → render → publish. Also owns the periodic `cleanup_files` beat task |
| `config.py` | `pydantic-settings` singleton (`settings`) — reads `.env`, exposes storage paths, Redis URL, OpenAI key, OAuth keys. Imported as `from config import settings` |
| `auth.py` | JWT encode/decode + `get_current_user` FastAPI dependency. Users stored in Redis (`user:{username}`); guest mode returns `"guest"` |
| `run_local.py` | CLI runner that imports `_process_video_async` from `worker.py` and runs it inline (no Redis broker, no Celery) — handy for debugging the pipeline locally on a downloaded MP4 |
| `requirements.txt` | Pinned Python deps (CPU defaults) |
| `Dockerfile` | Backend container — `python:3.11-slim` + ffmpeg, runs `uvicorn main:app` on port 8000 |
| `Dockerfile.worker` | Worker container — same base, runs `celery -A worker worker --beat` instead of uvicorn, no `EXPOSE` |
| `Dockerfile.gpu` | CUDA 12.1 variant — installs torch+torchvision from the PyTorch CUDA wheel index, otherwise mirrors the worker (`celery … --beat --concurrency=2`). Used for boxes with NVIDIA GPUs to accelerate YOLOv8 / MediaPipe |
| `yolov8n.pt` | YOLOv8-nano weights, downloaded at build time, used by `services/reframer.py` for face/person detection |

## Subdirectories

| Directory | Purpose |
|-----------|---------|
| `services/` | Pipeline services + storage + encryption (see `services/AGENTS.md`) |
| `routers/` | FastAPI routers split by domain (see `routers/AGENTS.md`) |
| `models/` | Pydantic schemas + `JobStatus` enum (see `models/AGENTS.md`) |
| `utils/` | Pure helpers — filenames, hashing, cleanup (see `utils/AGENTS.md`) |
| `scripts/` | Operational CLI — currently just `prepare_footage` (see `scripts/AGENTS.md`) |
| `fonts/` | Caption fonts bundled with the container (see `fonts/AGENTS.md`) |
| `music/` | Background-music tracks for the `add_music` option (see `music/AGENTS.md`) |

## Ad-Hoc / Operational Scripts (NOT part of runtime)

These live next to runtime modules but are not imported by `main.py` or `worker.py`. They are one-shot operator tools — feel free to edit or delete them, but don't add new ones here; prefer `scripts/` for anything reusable.

- `batch_watermark_final.py` — bulk-watermark a directory of clips
- `regenerate_batch.py` — re-run rendering for an existing batch
- `trigger_manual.py` — enqueue a hand-built job into Celery
- `test_bold_font.py` — visual smoke for the bold caption font (not pytest)
- `test_ffmpeg.py` — visual smoke for the ffmpeg pipeline (not pytest)
- `celerybeat-schedule` — Celery beat's persistence file. **Binary, never edit, gitignored in practice.**

## For AI Agents

### Working In This Directory
- **`config.py` is read-once at import.** Changing it requires restarting both backend and worker. There is no live-reload of settings.
- **Long-running work belongs in Celery, never in a request handler.** `POST /jobs` returns immediately after enqueueing; the worker drives the pipeline. If you're tempted to call ffmpeg from `main.py`, you're on the wrong path.
- **Add a setting?** `.env.example` + `config.py` together. Then thread it through `worker.py`'s `options` dict and any service that needs it. See the root AGENTS.md "When Modifying" checklist for the full chain (schemas + frontend).
- **Don't fatten `main.py`.** If you need a new endpoint family, add a router under `routers/` and `include_router` it. The only things that belong in `main.py` are the core job lifecycle, the video-info passthrough, and the health check.
- **Three Dockerfiles, one source tree.** Any new system package (`apt-get install`) or pip dep that the worker needs must land in `Dockerfile.worker` AND `Dockerfile.gpu`. Only the backend-only deps go in just `Dockerfile`. Build context is `./backend`.
- **GPU image installs CUDA wheels first**, then the regular requirements — order matters because pip will otherwise pull the CPU-only torch and overwrite the CUDA install.
- **YOLO weights download at build time** (`RUN python -c "from ultralytics import YOLO; YOLO('yolov8n.pt')"`). If you change the model, update both the Dockerfile and `services/reframer.py`.

### Testing Requirements
- The pytest suite lives at the repo root in `../tests/`, NOT in this directory. Tests import as `from services.x import …` because `pythonpath = ["backend"]` is set in `pyproject.toml`.
- `test_bold_font.py` and `test_ffmpeg.py` here are scratch scripts, NOT pytest tests, and won't be collected.
- Run: `uv run pytest tests/ -v` from the repo root.

### Common Patterns
- `from config import settings` — never re-instantiate `Settings()`.
- Celery tasks: `celery_app.send_task("process_video", kwargs={"job_id": …, "url": …, "options": {…}})`. The `options` dict is the worker's stable contract with the API.
- Job state: written to Redis under `job:{id}:state` with a 24h TTL; read by `GET /jobs/{id}` polling.
- JWT auth: `Depends(get_current_user)` returns the username string (or `"guest"`).
- Parallelism inside a job: `asyncio.Semaphore(3)` for clip rendering — don't raise this without checking ffmpeg/CPU headroom.
- Beat schedule: only `cleanup_files` runs periodically (every `CLEANUP_INTERVAL_HOURS`). Add new periodic tasks via the `beat_schedule` dict in `worker.py`.

## Dependencies

### External (high level)
- **HTTP**: FastAPI, uvicorn, starlette
- **Jobs/state**: Celery, redis-py
- **Config**: pydantic-settings
- **Auth**: python-jose (JWT), passlib + bcrypt
- **OAuth/publishing**: google-api-python-client, google-auth-oauthlib, httpx
- **Crypto**: cryptography (Fernet, used in `services/token_encryption.py`)
- **AI/ML/Video**: see `services/AGENTS.md` for the full list — faster-whisper, openai, ultralytics (YOLO), mediapipe, opencv-python, yt-dlp, ffmpeg (system binary)
- **Storage**: boto3 / minio (when `MINIO_URL` is set)

<!-- MANUAL: Add hand-written notes below this line; they survive regeneration. -->
