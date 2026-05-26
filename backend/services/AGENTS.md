<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-05-25 | Updated: 2026-05-25 -->

# services

## Purpose
This directory holds the domain services that implement each step of the video → shorts pipeline (download, transcribe, analyze, cut, reframe, render, publish) plus auxiliary services for storage, encryption, subtitle extraction, and post generation.

## Key Files

| File | Description |
|------|-------------|
| `analyzer.py` | AI-powered moment detection (OpenAI/Ollama/Gemini) + music/hallucination filtering to find viral short-form clip timestamps. |
| `caption_renderer.py` | ASS subtitle format generator with multi-style support (default, highlight, karaoke, glow, bold) + layout-aware positioning. |
| `cutter.py` | FFmpeg-based video segmentation: extracts clip ranges and converts to 1080×1920 vertical format with black padding/cropping. |
| `downloader.py` | yt-dlp wrapper with URL caching, title extraction, and local fallback for file paths; rate-limit resilience. |
| `footage_library.py` | B-roll chunk selector from prepared library (v2 format, Redis-backed dedup) supporting category filtering and duration-based bucketing. |
| `post_generator.py` | Social media caption generator (Threads, X/Twitter, bites) via OpenAI/Ollama/Gemini + insight extraction from moments. |
| `publisher.py` | YouTube OAuth flow (auth URL builder, token exchange, async upload via Google API). |
| `reframer.py` | Smart video reframing: face/person detection (MediaPipe, YOLOv8) with EMA-smoothed crop keyframes or center fallback. |
| `storage.py` | S3-compatible abstraction layer (MinIO/R2 priority → local disk fallback) with upload/download/caching for processed/downloads/cache/footage_library. |
| `subtitle_extractor.py` | YouTube subtitle extraction via yt-dlp + VTT parsing; other platforms fallback to Whisper. |
| `token_encryption.py` | Fernet symmetric encryption/decryption for OAuth token dicts (decrypt_tokens, encrypt_tokens). |
| `transcriber.py` | Audio transcription via Groq Whisper API (default) or OpenAI Whisper + 10-min chunking for large files + Redis lock for serial processing. |

## For AI Agents

### Working In This Directory
- **Stateless services** (analyzer, cutter, transcriber, caption_renderer, reframer) process video/audio independently; storage.py is the single entry point for all file I/O.
- **AI calls** go through three possible providers configured in `config.py`: `analyzer_provider` (openai | ollama | gemini) for moment detection + post generation; `transcription_provider` (groq | openai) for audio.
- **FFmpeg invocations** live in cutter.py (cut_clip, convert_to_vertical), caption_renderer.py (render), reframer.py (apply_reframe). Do not invoke ffmpeg directly elsewhere.
- **Redis locks & caching**: transcriber.py uses TRANSCRIBE_LOCK_KEY to serialize Groq calls (single concurrent). footage_library.py maintains SESSION_KEY_PREFIX for per-session B-roll dedup.
- **Music/hallucination detection** in analyzer.py filters out ~30% of segments before AI analysis (patterns, repetitions, music blocks, song lyrics).
- **Chunked processing**: analyzer.py chunks long transcripts (>15min) into 900s chunks to avoid token limits; each chunk gets independent AI analysis, results merged by moment score.
- **Auto mode (`max_shorts=0`)** triggers unlimited moment search (USER_PROMPT_TEMPLATE_AUTO) vs. fixed count via USER_PROMPT_TEMPLATE.
- **Language detection** in analyzer.py (Cyrillic ratio) auto-selects Russian vs. English for all AI output (hook, title, description).

### Testing Requirements
- **Integration tests** (most services need real ffmpeg, AI stubs acceptable): transcriber.py (mock Whisper), analyzer.py (mock GPT), cutter.py (mock ffmpeg), reframer.py (mock YOLO).
- **Mock/patch patterns**: `unittest.mock.patch("subprocess.run")`, `patch("asyncio.create_subprocess_exec")`, `patch("openai.AsyncOpenAI")`.
- **Storage layer tests**: mock both MinIO (boto3) and local disk paths; verify fallback behavior.
- **Tests live in `/tests/`** with matching structure: `tests/services/test_analyzer.py`, etc.
- **No live API calls** during test runs (use VCR cassettes or mock).

### Common Patterns
- **Async everywhere**: all I/O (FFmpeg, API calls, file operations) wrapped in `asyncio.create_subprocess_exec()` or `AsyncOpenAI`.
- **Semaphores for concurrency**: cutter uses default 3 (configurable), transcriber uses 3, reframer uses optional pool.
- **Redis-backed caching**: transcriber caches `(url, language)` hash in `cache/` + MinIO; storage.py checks local → MinIO on download.
- **Error handling fallbacks**: transcriber has OpenAI fallback if Groq rate-limited; analyzer falls back OpenAI if Ollama fails.
- **JSON parsing resilience**: analyzer wraps GPT/Ollama responses; extracts JSON from markdown blocks, retry on parse fail.
- **Temp file cleanup**: all services use settings.temp_path; `worker.py` cleans up after job completion.

## Dependencies

### Internal
- `../models/schemas.py` — Pydantic types: TranscriptSegment, VideoMoment, PostItem, etc.
- `../config.py` — settings (env var reader via pydantic-settings)
- `../utils/` — text_formatters.py (to_unicode_bold), helpers.py

### External

**AI/LLM:**
- openai (AsyncOpenAI for GPT-4o-mini, Whisper API, Ollama bridge)
- google-genai (Gemini 2.0 Flash)

**Audio/Video:**
- yt-dlp (download, metadata, subtitle extraction)
- ffmpeg-python / asyncio subprocess (video cutting, transcoding, vertical conversion)
- librosa / scipy.io.wavfile (optional audio feature analysis)

**Computer Vision:**
- opencv-python (cv2, frame reads/writes, color space)
- ultralytics (YOLOv8 for person detection)
- mediapipe (face detection + landmarks)

**Storage:**
- boto3 (S3/MinIO client)
- redis (caching, locks, session state)
- cryptography (Fernet tokens)

**Utilities:**
- numpy (array ops, clipping, smoothing)
- asyncio, logging (async/concurrent ops)

<!-- MANUAL: Add hand-written notes below this line; they survive regeneration. -->

## Oddities & Gotchas

1. **AudioTranscriber global lock**: Only one Whisper job per Redis instance (TRANSCRIBE_LOCK_KEY, TTL 600s). If lock times out, next job may start prematurely. Ensure Groq/OpenAI quota is sufficient before concurrent uploads.

2. **FootageLibrary v2 format change**: If library.json is v1, raises RuntimeError. User must re-run `prepare_footage` script. No auto-migration.

3. **Reframer face detection state**: MediaPipe detector is reused across frames (self._face_detector singleton). Call `_load_face_detector(force_new=True)` to reset if quality degrades mid-job.

4. **Storage fallback silent**: If MinIO credentials are invalid but `enabled=True`, upload() succeeds but returns local path `/storage/{key}` instead of S3 URL. Check logs.

5. **Analyzer moment validation**: Moments outside `[0, total_duration+30]` are silently dropped. If AI hallucinates timestamps beyond video length, users see fewer clips than requested (score sort may mask this).

6. **Caption margin_v auto-tuning**: footage_layout affects subtitle Y position (margin_v ranges 500–1070). Verify visually on target layout before shipping.

7. **Post generator chunking**: Like analyzer, long transcripts chunk at 900s. Posts generated per chunk then merged; may have duplicate themes if AI repeats across chunks. No dedup step.

8. **Subtitle extractor yt-dlp**: Falls back to silence (returns None) if YouTube auto-subs unavailable or cookies missing. Always pair with fallback Whisper transcription.

9. **Publisher async wrapper**: YouTube upload runs in thread pool executor (blocking google-api-client). Long uploads may stall event loop briefly; consider dedicated thread for production.

10. **Downloader title extraction**: If yt-dlp fails to extract title, returns None. Frontend should handle gracefully.
