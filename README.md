# StreamCUT

StreamCUT is a modular monolith for turning long videos into vertical shorts, social posts, and publish-ready assets. It downloads source videos, transcribes audio, finds strong moments with AI, cuts clips with FFmpeg, adds captions/music/B-roll, stores results, and optionally publishes to YouTube or TikTok.

The app is built as one deployable Docker Compose stack with clearly separated modules: FastAPI for HTTP, Celery for background processing, Redis for queue/state/cache, Nginx for frontend/API proxy, and a vanilla HTML/CSS/JS frontend.

## Features

- AI moment detection with OpenAI, Gemini, or Ollama.
- Transcription with OpenAI Whisper or Groq Whisper.
- Vertical reframing with YOLOv8 and MediaPipe.
- FFmpeg rendering with captions, music, watermark, and optional B-roll footage.
- Batch processing for many URLs.
- Saved post collections for Threads/X-style content.
- OAuth publishing flow for YouTube and TikTok.
- Redis-backed job state, transcript cache, presets, auth users, and B-roll deduplication.
- Dockerized local/production setup isolated from other host services.

## Architecture

```txt
Browser
  |
  v
Nginx :8092
  |-- static frontend
  |-- /api/* -> FastAPI :8000
  |-- /storage/* -> processed files

FastAPI
  |-- routes/auth/oauth/posts/presets/jobs
  |-- validates requests with Pydantic
  |-- enqueues process_video tasks
  v
Redis
  |-- Celery broker/result backend
  |-- job state, users, presets, caches

Celery Worker
  |-- yt-dlp download
  |-- Whisper/Groq transcription
  |-- LLM analysis/post generation
  |-- FFmpeg rendering
  |-- optional publishing
```

## Tech Stack

| Layer | Technology |
|---|---|
| Backend | Python 3.11, FastAPI, Pydantic |
| Queue | Celery |
| State/cache | Redis |
| AI | OpenAI, Groq, Gemini, Ollama |
| Video | FFmpeg, yt-dlp, OpenCV, YOLOv8, MediaPipe |
| Frontend | Vanilla HTML/CSS/JS |
| Proxy | Nginx |
| Runtime | Docker Compose |
| Storage | Local disk, MinIO/S3-compatible, Cloudflare R2-compatible |

## Quick Start

Full self-hosting guide (requirements, GPU server, exposing it safely, troubleshooting):
[docs/deploy/self-hosting.md](docs/deploy/self-hosting.md).

```bash
git clone https://github.com/Progery222/StreamCut.git
cd StreamCut
cp .env.example .env
# edit .env: set OPENAI_API_KEY and a generated JWT_SECRET
docker compose up -d --build
```

Open the app:

```txt
http://localhost:8092
```

Health checks:

```bash
curl http://127.0.0.1:18003/health
curl http://127.0.0.1:8092/api/health
```

Default Compose isolation:

| Service | Container | Host access |
|---|---|---|
| Frontend/API proxy | `streamcut-nginx` | `0.0.0.0:8092` |
| Backend | `streamcut-backend` | `127.0.0.1:18003` |
| Worker | `streamcut-worker` | internal only |
| Redis | `streamcut-redis` | internal only |
| Network | `streamcut_net` | isolated Docker network |

Useful Docker commands:

```bash
docker compose ps
docker compose logs -f backend worker nginx redis
docker compose restart backend worker nginx
docker compose down
```

GPU server (production mode, resource limits; set `TRANSCRIPTION_PROVIDER=local` in `.env`):

```bash
./scripts/deploy.sh
# or: docker compose -f docker-compose.yml -f docker-compose.gpu.yml -f docker-compose.prod.yml up -d --build
```

`docker-compose.coolify.yml` is the config of our own server (host paths, external network) — do not use it elsewhere.

## Swagger / OpenAPI

Interactive Swagger UI:

```txt
http://localhost:8092/api/docs
```

ReDoc:

```txt
http://localhost:8092/api/redoc
```

OpenAPI JSON through nginx:

```txt
http://localhost:8092/openapi.json
http://localhost:8092/api/openapi.json
```

The repository also contains a generated Swagger/OpenAPI spec:

```txt
docs/openapi.json
openapi.json
```

Regenerate it from the running backend:

```bash
mkdir -p docs
curl -fsS http://127.0.0.1:18003/openapi.json | python3 -m json.tool > docs/openapi.json
cp docs/openapi.json openapi.json
```

The public Swagger schema intentionally excludes internal or risky utility routes such as OAuth callback handlers and direct source-video download helpers. Those functions can exist in the app, but they are not part of the documented public API.

## API Overview

Auth and OAuth:

| Method | Path | Description |
|---|---|---|
| `POST` | `/auth/register` | Register a user |
| `POST` | `/auth/login` | Login and receive JWT token |
| `GET` | `/auth/me` | Current user |
| `GET` | `/auth/connections` | YouTube/TikTok connection state |
| `GET` | `/auth/youtube/connect` | Start YouTube OAuth |
| `GET` | `/auth/youtube/callback` | YouTube OAuth callback |
| `DELETE` | `/auth/youtube/disconnect` | Remove YouTube connection |
| `GET` | `/auth/tiktok/connect` | Start TikTok OAuth |
| `GET` | `/auth/tiktok/callback` | TikTok OAuth callback |
| `DELETE` | `/auth/tiktok/disconnect` | Remove TikTok connection |

Jobs and batch:

| Method | Path | Description |
|---|---|---|
| `POST` | `/jobs` | Create a video processing job |
| `GET` | `/jobs` | List current user's jobs |
| `GET` | `/jobs/active-count` | Public active job count |
| `GET` | `/jobs/{job_id}` | Get job state/progress/results |
| `DELETE` | `/jobs/{job_id}` | Delete job state and generated files |
| `GET` | `/jobs/{job_id}/zip` | Download generated clips as ZIP |
| `GET` | `/jobs/{job_id}/posts-txt` | Download generated posts as TXT |
| `POST` | `/batch` | Create multiple jobs |
| `GET` | `/batch/{batch_id}` | Get batch progress |

Posts and presets:

| Method | Path | Description |
|---|---|---|
| `GET` | `/posts` | List saved post collections |
| `GET` | `/posts/{collection_id}` | Get saved post collection |
| `DELETE` | `/posts/{collection_id}` | Delete saved post collection |
| `GET` | `/posts/{collection_id}/download` | Download collection as TXT |
| `GET` | `/presets` | List user presets |
| `POST` | `/presets` | Save user preset |
| `DELETE` | `/presets/{name}` | Delete user preset |

Core utilities:

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Backend and Redis health |
| `GET` | `/video-info?url=...` | Read remote video metadata |
| `GET` | `/download-video?url=...` | Download source video |
| `GET` | `/footage/categories` | List prepared B-roll categories |

Authentication uses a bearer token:

```http
Authorization: Bearer <access_token>
```

Example login:

```bash
curl -X POST http://127.0.0.1:8092/api/auth/login \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "username=demo&password=secret123"
```

Example job:

```bash
curl -X POST http://127.0.0.1:8092/api/jobs \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://youtube.com/watch?v=...",
    "language": "auto",
    "max_shorts": 5,
    "min_duration": 15,
    "max_duration": 60,
    "caption_style": "default",
    "output_mode": "shorts"
  }'
```

## Environment

Copy `.env.example` to `.env` — every variable is documented there. Never commit real `.env` files.

`docker-compose.yml` loads `.env.production` (a placeholder template kept in Git) first and `.env` second,
so `.env` wins. A key missing from `.env` falls back to the placeholder: keep unused keys in `.env` empty instead of deleting them.

Required for normal AI processing:

| Variable | Required | Description |
|---|---|---|
| `OPENAI_API_KEY` | Yes, unless you use Groq + `LLM_BASE_URL` | OpenAI key for Whisper/OpenAI analysis |
| `JWT_SECRET` | Yes | JWT signing secret; with `APP_ENV=production` the app refuses to start on the default |
| `REDIS_URL` | Yes | Redis connection string; Compose uses `redis://redis:6379/0` |
| `STORAGE_PATH` | Yes | Container path for storage, default `/app/storage` |

Common runtime settings:

| Variable | Default | Description |
|---|---|---|
| `APP_ENV` | `local` | `local`, `development`, `staging`, `production` |
| `APP_BASE_URL` | `http://localhost:8092` | Public URL used for OAuth callbacks |
| `CORS_ORIGINS` | `http://localhost:8092` | Comma-separated CORS origins |
| `LOG_LEVEL` | `INFO` | Python log level |
| `STREAMCUT_HTTP_PORT` | `8092` | Host port for Nginx |
| `STREAMCUT_BACKEND_HOST_PORT` | `18003` | Local-only backend debug port |
| `CELERY_CONCURRENCY` | `2` | Worker process count |
| `MAX_VIDEO_DURATION` | `3600` | Download guard in seconds |
| `MAX_SHORTS` | `7` | Default generation limit |
| `MIN_SHORT_DURATION` | `30` | Default min clip length |
| `MAX_SHORT_DURATION` | `90` | Default max clip length |
| `TRANSCRIPTION_PROVIDER` | `openai` | `openai`, `groq`, `local` (faster-whisper on GPU) |
| `ANALYZER_PROVIDER` | `openai` | `openai`, `gemini`, `ollama` |
| `FILE_MAX_AGE_HOURS` | `24` | Local files older than this are cleaned up |
| `JOB_STATE_TTL_SECONDS` | `86400` | Redis job state lifetime |
| `PRESET_TTL_SECONDS` | `7776000` | Redis preset lifetime |

Optional integrations:

| Variable | Description |
|---|---|
| `GROQ_API_KEY` | Groq transcription (`TRANSCRIPTION_PROVIDER=groq`) and fallback for `local` |
| `LLM_BASE_URL`, `LLM_API_KEY` | OpenAI-compatible chat endpoint (e.g. OpenRouter) for analysis and posts |
| `GEMINI_API_KEY` | Enables Gemini analysis when `ANALYZER_PROVIDER=gemini` |
| `OLLAMA_BASE_URL`, `OLLAMA_MODEL` | Local Ollama analysis settings |
| `OPENAI_PROXY` | Forward proxy for OpenAI traffic only (geo-blocked egress) |
| `FLARESOLVERR_URL` | FlareSolverr for Rumble Cloudflare 403s (not part of `docker-compose.yml`) |
| `MINIO_*` | MinIO/S3-compatible storage (not part of `docker-compose.yml`; empty = local disk) |
| `R2_*` | Cloudflare R2-compatible storage (legacy) |
| `YOUTUBE_*`, `TIKTOK_*`, `OAUTH_ENCRYPTION_KEY` | OAuth publishing — router not wired into `main.py` yet |

## Project Structure

```txt
backend/
  main.py                  FastAPI app and top-level routes
  worker.py                Celery video processing pipeline
  config.py                Pydantic settings from env
  auth.py                  JWT/password auth helpers
  models/schemas.py        Pydantic request/response schemas
  routers/                 Auth, OAuth, posts, presets
  services/                Application services and infrastructure adapters
    jobs.py                Job/batch use cases and Redis state access
    downloader.py          yt-dlp integration
    transcriber.py         Whisper/Groq transcription
    analyzer.py            LLM moment detection
    post_generator.py      Social post generation
    cutter.py              FFmpeg clipping/compositing
    caption_renderer.py    Subtitle/music/watermark rendering
    reframer.py            Smart vertical crop
    footage_library.py     Prepared B-roll selector
    publisher.py           YouTube/TikTok publishing
    storage.py             Local/S3-compatible storage
frontend/
  index.html
  app.js
  style.css
docs/adr/
  Architecture Decision Records
openapi.json
  Generated OpenAPI/Swagger spec
```

## Processing Flow

```txt
1. User submits URL or batch.
2. FastAPI validates input and stores pending job state in Redis.
3. Celery downloads source video with yt-dlp.
4. Audio is extracted and transcribed.
5. AI analyzes transcript and returns candidate moments or posts.
6. FFmpeg cuts clips and renders captions/music/B-roll/watermark.
7. Results are stored locally or in S3-compatible storage.
8. Optional publisher uploads clips to YouTube/TikTok.
9. Frontend polls job state until done/error.
```

## Footage Library

Prepared B-roll footage lives under `STORAGE_PATH/footage_library`.

Prepare footage:

```bash
cd backend
python -m scripts.prepare_footage --source-dir ../storage/adhd_cut
```

Expected source manifest example:

```json
{
  "minecraft.mp4": "gameplay",
  "paint_pour.mp4": "paint"
}
```

The script creates duration buckets and a `library.json` manifest. Runtime selection is session-aware and Redis-backed to avoid repeating the same chunks too often.

## Development

Install dev tools:

```bash
python3 -m pip install -r requirements-dev.txt
```

Run checks:

```bash
ruff check .
pytest -q
```

Run locally without Docker:

```bash
redis-server
cd backend && celery -A worker worker --loglevel=info
cd backend && uvicorn main:app --reload --port 8000
cd frontend && python3 -m http.server 3000
```

## Deployment Notes

- Keep `.env`, private keys, and cloud credentials out of Git (`.env.production` in Git is a placeholder template only — never put real values there).
- Use a strong `JWT_SECRET` in production.
- Registration is open to anyone who can reach the app: put access control (VPN, Cloudflare Access, proxy auth) in front of a public deployment.
- Set `APP_BASE_URL` to the externally reachable URL before enabling OAuth callbacks.
- Keep Redis internal unless you intentionally manage access controls.
- Use `docker compose logs -f backend worker` to debug processing failures.
- Generated media should live in mounted storage, not inside the image.
- The default stack is a modular monolith; split services only when scaling pressure is real.

## Current Verification

```bash
ruff check .
pytest -q
docker compose config
curl http://127.0.0.1:8092/api/health
```

Expected health response:

```json
{"status":"ok","version":"1.0.0"}
```

## Local folder mode

Run StreamCut over videos that already live on disk — no yt-dlp download.

Set in `.env`:

```bash
# Source folder (mounted read-only inside backend/worker)
LOCAL_VIDEO_DIR=/path/to/streams

# Where rendered clips are written (mounted read-write)
LOCAL_OUTPUT_DIR=/path/to/output
```

Then in the UI switch to the «Локальная папка» tab, pick a subfolder, select files, and press «Обработать папку». Each video is cut into a folder named after its source file (Unicode-safe — Cyrillic and other scripts are preserved). The clips are produced sequentially via a Redis lock (`local_batch:lock`) so URL jobs from `/jobs` keep running in parallel.

API:

- `GET /local-roots` — show mounted roots and writability
- `GET /local-folders?root=input|output&subpath=...` — list subfolders one level deep
- `GET /local-videos?subpath=...` — list video files (skips files modified within the last 5 seconds)
- `POST /jobs/local-batch` — create a batch (body: `CreateLocalBatchRequest`, returns `BatchResponse` like `/batch`)

> Footage library must be prepared before running with `footage_layout != "none"` — see «Footage preparation» above.

## License

MIT
