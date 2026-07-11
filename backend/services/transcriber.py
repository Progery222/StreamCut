import asyncio
import logging
import math
import threading
from pathlib import Path

import httpx
import redis as redis_lib
from config import settings
from models.schemas import TranscriptSegment, WordTimestamp
from openai import APIConnectionError, APITimeoutError, AsyncOpenAI
from utils.helpers import communicate_with_timeout as _communicate

from services.gpu_gate import gpu_slot
from services.openai_http import openai_http_client

_HTTP_TIMEOUT = httpx.Timeout(300.0, connect=30.0)
_TRANSIENT_ERRORS = (APITimeoutError, APIConnectionError, httpx.TimeoutException, httpx.ConnectError)

logger = logging.getLogger(__name__)

# Глобальный lock — только одна транскрипция за раз (Groq rate limit).
# Применяется ТОЛЬКО к API-пути; локальный GPU-путь не имеет rate limit.
_redis = redis_lib.from_url(settings.redis_url)
TRANSCRIBE_LOCK_KEY = "lock:transcribe"
TRANSCRIBE_LOCK_TTL = settings.transcription_lock_ttl_seconds

# Локальная faster-whisper модель: один экземпляр на процесс (Celery prefork форкает N процессов),
# грузится лениво один раз. Кросс-процессная сериализация GPU-инференса — через
# services.gpu_gate.gpu_slot (Redis), т.к. asyncio.Semaphore не координирует prefork-процессы.
_model_lock = threading.Lock()
_whisper_model = None
_whisper_failed = False


def _resolve_device() -> tuple[str, str]:
    """Возвращает (device, compute_type). device='auto' -> CUDA если доступна, иначе CPU/int8."""
    device = settings.whisper_device
    compute_type = settings.whisper_compute_type
    if device == "auto":
        try:
            import ctranslate2

            if ctranslate2.get_cuda_device_count() > 0:
                return "cuda", compute_type
        except Exception:
            pass
        return "cpu", "int8"
    if device == "cpu" and compute_type not in {"int8", "int8_float32", "float32"}:
        compute_type = "int8"
    return device, compute_type


def _get_local_model():
    """Ленивый синглтон faster-whisper модели на процесс. None если загрузка не удалась."""
    global _whisper_model, _whisper_failed
    if _whisper_model is not None or _whisper_failed:
        return _whisper_model
    with _model_lock:
        if _whisper_model is None and not _whisper_failed:
            try:
                from faster_whisper import WhisperModel

                device, compute_type = _resolve_device()
                logger.info(f"Загрузка faster-whisper: {settings.whisper_model} ({device}/{compute_type})")
                _whisper_model = WhisperModel(settings.whisper_model, device=device, compute_type=compute_type)
                logger.info("faster-whisper модель загружена")
            except Exception as e:
                logger.error(f"Не удалось загрузить faster-whisper, fallback на API: {e}")
                _whisper_failed = True
    return _whisper_model


# OpenAI Whisper API: макс 25 МБ на файл
# Нарезаем аудио на 10-минутные чанки (~5-8 МБ каждый)
CHUNK_DURATION_SEC = settings.transcription_chunk_duration_seconds


class AudioTranscriber:
    def __init__(self, model_size: str = "medium"):
        self._use_local = settings.transcription_provider in {"local", "faster_whisper"}
        # API-провайдер для пути API (или fallback, когда локальная модель недоступна).
        self.provider = settings.transcription_fallback_provider if self._use_local else settings.transcription_provider
        if self.provider == "groq" and settings.groq_api_key:
            self.client = AsyncOpenAI(
                api_key=settings.groq_api_key,
                base_url=settings.groq_base_url,
                timeout=_HTTP_TIMEOUT,
                max_retries=3,
            )
            self.model_name = settings.groq_whisper_model
            logger.info("Транскрипция: Groq Whisper large-v3")
        else:
            self.client = AsyncOpenAI(
                api_key=settings.openai_api_key,
                timeout=_HTTP_TIMEOUT,
                max_retries=3,
                http_client=openai_http_client(_HTTP_TIMEOUT),
            )
            self.model_name = settings.openai_whisper_model
            logger.info("Транскрипция: OpenAI Whisper")

        # Optional secondary fallback to OpenAI when Groq is exhausted. OFF by default: OpenAI Whisper
        # is paid, and silently spending on it when Groq is down is exactly what we must avoid.
        self._has_openai_fallback = (
            settings.transcription_allow_openai_fallback and self.provider == "groq" and bool(settings.openai_api_key)
        )
        if self._has_openai_fallback:
            self._fallback_client = AsyncOpenAI(
                api_key=settings.openai_api_key,
                timeout=_HTTP_TIMEOUT,
                max_retries=3,
                http_client=openai_http_client(_HTTP_TIMEOUT),
            )
            self._fallback_model = settings.openai_whisper_model

        self._transcribe_semaphore = asyncio.Semaphore(settings.transcription_concurrency)

    async def _get_duration(self, path: Path) -> float:
        proc = await asyncio.create_subprocess_exec(
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "csv=p=0",
            str(path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await _communicate(proc, "ffprobe")
        return float(stdout.decode().strip())

    async def _extract_audio_chunk(
        self,
        video_path: Path,
        output_path: Path,
        start: float,
        duration: float,
    ) -> Path:
        cmd = [
            "ffmpeg",
            "-y",
            "-ss",
            str(start),
            "-i",
            str(video_path),
            "-t",
            str(duration),
            "-vn",
            "-ar",
            "16000",
            "-ac",
            "1",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "64k",
            str(output_path),
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await _communicate(proc, "ffmpeg")
        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg ошибка: {stderr.decode()}")
        return output_path

    async def _call_whisper(self, chunk_path: Path, lang: str = None):
        """Вызов Whisper API с retry на rate limit И сетевые таймауты, fallback на OpenAI."""
        last_exc: Exception | None = None
        for attempt in range(3):
            with open(chunk_path, "rb") as f:
                kwargs = {
                    "model": self.model_name,
                    "file": f,
                    "response_format": "verbose_json",
                    "timestamp_granularities": ["segment", "word"],
                }
                if lang:
                    kwargs["language"] = lang
                try:
                    return await self.client.audio.transcriptions.create(**kwargs)
                except _TRANSIENT_ERRORS as e:
                    last_exc = e
                    wait = 10 * (attempt + 1)
                    logger.warning(
                        f"Сетевая ошибка ({self.provider}): {type(e).__name__}, retry {attempt + 1}/3 через {wait}с"
                    )
                    await asyncio.sleep(wait)
                except Exception as e:
                    last_exc = e
                    if "429" in str(e) or "rate" in str(e).lower():
                        wait = 15 * (attempt + 1)
                        logger.warning(f"Rate limit ({self.provider}), retry {attempt + 1}/3 через {wait}с")
                        await asyncio.sleep(wait)
                    else:
                        raise

        # Fallback на OpenAI (rate limit или повторные таймауты Groq)
        if self._has_openai_fallback:
            logger.warning(
                f"Groq исчерпал попытки ({type(last_exc).__name__ if last_exc else 'unknown'}), "
                f"fallback на OpenAI Whisper"
            )
            for attempt in range(3):
                with open(chunk_path, "rb") as f:
                    kwargs = {
                        "model": self._fallback_model,
                        "file": f,
                        "response_format": "verbose_json",
                        "timestamp_granularities": ["segment", "word"],
                    }
                    if lang:
                        kwargs["language"] = lang
                    try:
                        return await self._fallback_client.audio.transcriptions.create(**kwargs)
                    except _TRANSIENT_ERRORS as e:
                        last_exc = e
                        wait = 10 * (attempt + 1)
                        logger.warning(f"OpenAI Whisper таймаут, retry {attempt + 1}/3 через {wait}с")
                        await asyncio.sleep(wait)

        raise RuntimeError(f"Whisper API недоступен после всех попыток: {last_exc}")

    async def _acquire_lock(self, job_id: str = ""):
        """Ждём пока другая транскрипция не закончится."""
        while True:
            acquired = _redis.set(TRANSCRIBE_LOCK_KEY, job_id, nx=True, ex=TRANSCRIBE_LOCK_TTL)
            if acquired:
                logger.info(f"Transcribe lock acquired: {job_id}")
                return
            logger.info(f"Transcribe lock busy, waiting... ({job_id})")
            await asyncio.sleep(5)

    def _release_lock(self):
        _redis.delete(TRANSCRIBE_LOCK_KEY)
        logger.info("Transcribe lock released")

    async def transcribe(
        self,
        video_path: Path,
        language: str = "auto",
        job_id: str = "",
    ) -> list[TranscriptSegment]:
        if self._use_local:
            model = _get_local_model()
            if model is not None:
                return await self._transcribe_local(model, video_path, language, job_id)
            logger.warning("Локальная whisper-модель недоступна, fallback на API-транскрипцию")

        # API-путь: глобальный lock актуален из-за rate limit Groq/OpenAI.
        await self._acquire_lock(str(video_path.stem))
        try:
            return await self._transcribe_inner(video_path, language)
        finally:
            self._release_lock()

    async def _transcribe_local(
        self,
        model,
        video_path: Path,
        language: str = "auto",
        job_id: str = "",
    ) -> list[TranscriptSegment]:
        """Локальная транскрипция на GPU. CT2 блокирующий (C++), гоняем в thread executor.

        Кросс-процессный GPU-гейт (Redis) сериализует инференс между всеми prefork-воркерами.
        """
        lang = None if language == "auto" else language
        loop = asyncio.get_event_loop()
        async with gpu_slot(job_id or video_path.stem):
            return await loop.run_in_executor(None, self._run_local_sync, model, video_path, lang)

    def _run_local_sync(
        self,
        model,
        video_path: Path,
        lang: str | None,
    ) -> list[TranscriptSegment]:
        # faster-whisper сам декодирует медиа (ffmpeg/av -> 16кГц моно), чанкинг не нужен.
        seg_iter, info = model.transcribe(
            str(video_path),
            language=lang,
            word_timestamps=True,
            vad_filter=settings.whisper_vad_filter,
            beam_size=settings.whisper_beam_size,
        )
        logger.info(f"Локальная транскрипция: язык={info.language}, длительность={info.duration:.0f}с")

        segments: list[TranscriptSegment] = []
        for seg in seg_iter:
            words = [
                WordTimestamp(word=w.word.strip(), start=round(w.start, 2), end=round(w.end, 2))
                for w in (seg.words or [])
            ] or None
            segments.append(
                TranscriptSegment(
                    start=round(seg.start, 2),
                    end=round(seg.end, 2),
                    text=seg.text.strip(),
                    words=words,
                    no_speech_prob=seg.no_speech_prob,
                )
            )
        logger.info(f"Локальная транскрипция завершена: {len(segments)} сегментов")
        return segments

    async def _transcribe_chunk(
        self,
        chunk_path: Path,
        chunk_index: int,
        chunk_start: float,
        num_chunks: int,
        lang: str | None,
    ) -> tuple[list[TranscriptSegment], str | None]:
        """Транскрибирует один чанк и возвращает сегменты + определённый язык (если lang=None)."""
        async with self._transcribe_semaphore:
            logger.info(f"Чанк {chunk_index + 1}/{num_chunks} отправлен (параллельно)")
            response = await self._call_whisper(chunk_path, lang)
            logger.info(f"Чанк {chunk_index + 1}/{num_chunks} завершён")

        detected_lang = None
        if lang is None and hasattr(response, "language"):
            detected = response.language
            # Whisper возвращает полное название, API требует ISO-639-1
            lang_map = {
                "english": "en",
                "russian": "ru",
                "spanish": "es",
                "french": "fr",
                "german": "de",
                "italian": "it",
                "portuguese": "pt",
                "chinese": "zh",
                "japanese": "ja",
                "korean": "ko",
                "arabic": "ar",
                "hindi": "hi",
                "turkish": "tr",
                "polish": "pl",
                "ukrainian": "uk",
            }
            detected_lang = lang_map.get(detected, detected if len(detected) <= 3 else None)
            logger.info(f"Определён язык: {detected} -> {detected_lang}")

        def _get(obj, key):
            return obj[key] if isinstance(obj, dict) else getattr(obj, key, None)

        raw_words = []
        if hasattr(response, "words") and response.words:
            for w in response.words:
                raw_words.append(
                    WordTimestamp(
                        word=_get(w, "word").strip(),
                        start=round(_get(w, "start") + chunk_start, 2),
                        end=round(_get(w, "end") + chunk_start, 2),
                    )
                )

        segments: list[TranscriptSegment] = []
        for seg in response.segments:
            seg_start = round(_get(seg, "start") + chunk_start, 2)
            seg_end = round(_get(seg, "end") + chunk_start, 2)
            seg_words = [w for w in raw_words if w.start >= seg_start - 0.05 and w.end <= seg_end + 0.05] or None
            seg_text = _get(seg, "text") or ""
            seg_nsp = _get(seg, "no_speech_prob")
            segments.append(
                TranscriptSegment(
                    start=seg_start,
                    end=seg_end,
                    text=seg_text.strip(),
                    words=seg_words,
                    no_speech_prob=seg_nsp,
                )
            )

        return segments, detected_lang

    async def _transcribe_inner(
        self,
        video_path: Path,
        language: str = "auto",
    ) -> list[TranscriptSegment]:
        total_duration = await self._get_duration(video_path)
        num_chunks = math.ceil(total_duration / CHUNK_DURATION_SEC)

        if num_chunks == 0:
            return []

        logger.info(f"Транскрипция через OpenAI API: {total_duration:.0f}с, {num_chunks} чанков")

        all_segments: list[TranscriptSegment] = []
        lang = None if language == "auto" else language
        chunk_paths: list[tuple[Path, float, float]] = []

        try:
            # Phase 1 — Extract all chunks
            for i in range(num_chunks):
                chunk_start = i * CHUNK_DURATION_SEC
                chunk_dur = min(CHUNK_DURATION_SEC, total_duration - chunk_start)
                chunk_path = settings.temp_path / f"{video_path.stem}_chunk_{i}.mp3"
                await self._extract_audio_chunk(video_path, chunk_path, chunk_start, chunk_dur)
                chunk_paths.append((chunk_path, chunk_start, chunk_dur))
                logger.info(f"Чанк {i + 1}/{num_chunks} извлечён: {chunk_start:.0f}s-{chunk_start + chunk_dur:.0f}s")

            # Phase 2 — Detect language if needed
            start_idx = 0
            if lang is None:
                logger.info("Определение языка по первому чанку...")
                first_segments, detected_lang = await self._transcribe_chunk(
                    chunk_paths[0][0], 0, chunk_paths[0][1], num_chunks, lang
                )
                lang = detected_lang
                all_segments.extend(first_segments)
                start_idx = 1

            # Phase 3 — Transcribe remaining chunks in parallel
            if start_idx < num_chunks:
                tasks = []
                for i in range(start_idx, num_chunks):
                    chunk_path, chunk_start, _ = chunk_paths[i]
                    tasks.append(self._transcribe_chunk(chunk_path, i, chunk_start, num_chunks, lang))

                results = await asyncio.gather(*tasks, return_exceptions=True)

                for result in results:
                    if isinstance(result, Exception):
                        logger.warning(f"Ошибка транскрипции чанка: {result}")
                    else:
                        segments, _ = result
                        all_segments.extend(segments)

            # Phase 4 — Sort segments by start time
            all_segments.sort(key=lambda s: s.start)

        finally:
            for chunk_path, _, _ in chunk_paths:
                chunk_path.unlink(missing_ok=True)

        logger.info(f"Транскрипция завершена: {len(all_segments)} сегментов")
        return all_segments

    def segments_to_text(self, segments: list[TranscriptSegment]) -> str:
        return " ".join(s.text for s in segments)

    def segments_to_srt(self, segments: list[TranscriptSegment], output_path: Path) -> Path:
        def format_time(seconds: float) -> str:
            h = int(seconds // 3600)
            m = int((seconds % 3600) // 60)
            s = int(seconds % 60)
            ms = int((seconds % 1) * 1000)
            return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

        with open(output_path, "w", encoding="utf-8") as f:
            for i, seg in enumerate(segments, 1):
                f.write(f"{i}\n")
                f.write(f"{format_time(seg.start)} --> {format_time(seg.end)}\n")
                f.write(f"{seg.text}\n\n")

        return output_path
