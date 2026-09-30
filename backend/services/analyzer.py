import asyncio
import json
import logging
import math
import re
from pathlib import Path

from config import settings
from models.schemas import TranscriptSegment, VideoMoment
from openai import AsyncOpenAI

logger = logging.getLogger(__name__)

# Паттерны музыки/шума, которые Whisper часто выдаёт
_MUSIC_PATTERNS = re.compile(
    r"^\s*[\[(\{]?\s*("
    r"music|музыка|музыкальн|applause|аплодисменты|laughter|смех"
    r"|silence|тишина|noise|шум|instrumental|intro|outro"
    r")\s*[\])\}]?\s*$",
    re.IGNORECASE,
)
_MUSIC_SYMBOLS = re.compile(r"^[\s♪♫🎵🎶🎤\.\,\!\?\-–—…\*#]+$")

# A moment is rejected only if it contains a silence stretch longer than this, OR its
# overall speech density falls below this floor. Replaces a flat 0.7 density cutoff that
# dropped normal two-person dialogue (Whisper segments exclude inter-phrase pauses, so
# ordinary back-and-forth commonly measures 60-69% "speech" even with no dead air).
MAX_SILENCE_GAP_SECONDS = 3.0
MIN_SPEECH_DENSITY = 0.45

# Whisper галлюцинирует на музыке — повторяет одну фразу или выдаёт бред
_HALLUCINATION_PHRASES = {
    "thank you",
    "thanks for watching",
    "subscribe",
    "подпишись",
    "спасибо за просмотр",
    "ставьте лайки",
    "до свидания",
    "thank you for watching",
    "please subscribe",
    "like and subscribe",
    "благодарю за внимание",
    "продолжение следует",
}


SYSTEM_PROMPT = """Ты — опытный видеоредактор и специалист по вирусному контенту. Ты работаешь с подкастами, стримами и длинными видео.
Задача — найти самые ЯРКИЕ и ЦЕПЛЯЮЩИЕ моменты для коротких вертикальных видео (шортсов/reels).

Критерии ХОРОШЕГО шортса (должны совпадать минимум 2-3):
- Спорное мнение, неожиданный факт или провокационная мысль
- Эмоциональная история, смешной момент или драма
- Законченная мысль, понятная БЕЗ контекста основного видео
- Практический совет или инсайт, который хочется сохранить
- Яркая цитата, которой хочется поделиться

ОБЯЗАТЕЛЬНО ПРОПУСКАЙ — ЭТО НЕ ШОРТСЫ:
- Музыкальные вставки, заставки, интро/аутро, джинглы
- Тишину, фоновую музыку, шум, паузы
- Настройку оборудования, ожидание, тех. проблемы
- "Привет всем", "подписывайтесь", "ставьте лайки" — скучно
- Болтовню ни о чём, переходы между темами
- Первые 2-3 минуты стрима (обычно заставка + приветствие)

Если момент не заставляет остановить скролл — НЕ БЕРИ ЕГО.

КРИТИЧЕСКИ ВАЖНО:
- Анализируй ТЕКСТ ТРАНСКРИПТА — это твой главный источник.
- Имей в виду, что пользователь часто просит сгенерировать МНОГО клипов (например 50). Ты должен найти как можно больше моментов, не останавливайся после первых 5!
- Верни ТОЛЬКО валидный JSON объект {"moments": [...]}. Никакого текста до или после JSON."""

USER_PROMPT_TEMPLATE = """Вот транскрипт видео с временными метками (формат: [секунды] текст).
ВАЖНО: язык транскрипта — {detected_lang}. Все поля (title, hook, description) пиши СТРОГО на {detected_lang}.

{transcript}

Выбери МАКСИМАЛЬНО ВОЗМОЖНОЕ количество лучших моментов для шортсов (стремись сгенерировать не меньше {max_moments} моментов, если длина транскрипта это позволяет!). Каждый момент должен быть от {min_dur} до {max_dur} секунд. Бери реально интересные, вирусные, цепляющие моменты. Не ленись и пройди по всему транскрипту от начала до конца, чтобы найти заявленное количество — {max_moments}. ОБЯЗАТЕЛЬНО делай шортсы РАЗНОЙ длины, подстраивайся под смысл разговора (например, один на 25 секунд, другой на 50). Не делай все клипы короткими!

Верни JSON объект с ключом "moments" — массив объектов:
[
  {{
    "start": <число секунд>,
    "end": <число секунд>,
    "title": "<короткий цепляющий заголовок>",
    "description": "<описание что происходит в клипе, 1-2 предложения>",
    "score": <оценка виральности от 1 до 10>,
    "hook": "<цепляющая фраза для первых 3 сек, максимум 8 слов — крючок>",
    "mood": "<настроение клипа: upbeat, calm или motivation>"
  }}
]

Требования:
1. start и end — точные числа секунд из транскрипта. Начинай с НАЧАЛА фразы, не с тишины
2. Клипы не должны перекрываться
3. Выбирай только завершённые мысли, не обрезай на полуслове
4. Сортируй по score (сначала лучшие). Ставь score 7+ только действительно цепляющим моментам
5. ЯЗЫК: title, hook и description пиши НА ТОМ ЖЕ ЯЗЫКЕ что и текст транскрипта. Если транскрипт на английском — ВСЁ на английском (title, hook, description — ALL IN ENGLISH). Если на русском — ВСЁ на русском. НЕ ПЕРЕВОДИ. Определи язык по первым строкам транскрипта
6. В клипе должна быть ПЛОТНАЯ речь — никаких длинных пауз или тишины внутри клипа

CRITICAL: The language of title, hook, description MUST match the transcript language. If transcript is in English — respond in English. If in Russian — respond in Russian."""

USER_PROMPT_TEMPLATE_AUTO = """Вот транскрипт видео с временными метками (формат: [секунды] текст).
ВАЖНО: язык транскрипта — {detected_lang}. Все поля (title, hook, description) пиши СТРОГО на {detected_lang}.

{transcript}

Найди ВСЕ качественные моменты для шортсов. Не ограничивайся определённым количеством — ищи столько, сколько видео позволяет, не останавливайся после первых находок. Каждый момент должен быть от {min_dur} до {max_dur} секунд. Бери реально интересные, вирусные, цепляющие моменты. Не ленись и пройди по всему транскрипту от начала до конца, чтобы найти все качественные моменты. ОБЯЗАТЕЛЬНО делай шортсы РАЗНОЙ длины, подстраивайся под смысл разговора (например, один на 25 секунд, другой на 50). Не делай все клипы короткими!

Верни JSON объект с ключом "moments" — массив объектов:
[
  {{
    "start": <число секунд>,
    "end": <число секунд>,
    "title": "<короткий цепляющий заголовок>",
    "description": "<описание что происходит в клипе, 1-2 предложения>",
    "score": <оценка виральности от 1 до 10>,
    "hook": "<цепляющая фраза для первых 3 сек, максимум 8 слов — крючок>",
    "mood": "<настроение клипа: upbeat, calm или motivation>"
  }}
]

Требования:
1. start и end — точные числа секунд из транскрипта. Начинай с НАЧАЛА фразы, не с тишины
2. Клипы не должны перекрываться
3. Выбирай только завершённые мысли, не обрезай на полуслове
4. Сортируй по score (сначала лучшие). Ставь score 7+ только действительно цепляющим моментам
5. ЯЗЫК: title, hook и description пиши НА ТОМ ЖЕ ЯЗЫКЕ что и текст транскрипта. Если транскрипт на английском — ВСЁ на английском (title, hook, description — ALL IN ENGLISH). Если на русском — ВСЁ на русском. НЕ ПЕРЕВОДИ. Определи язык по первым строкам транскрипта
6. В клипе должна быть ПЛОТНАЯ речь — никаких длинных пауз или тишины внутри клипа

CRITICAL: The language of title, hook, description MUST match the transcript language. If transcript is in English — respond in English. If in Russian — respond in Russian."""

TOP_UP_PROMPT_TEMPLATE = """Вот фрагмент транскрипта видео с временными метками (формат: [секунды] текст).
ВАЖНО: язык транскрипта — {detected_lang}. Все поля (title, hook, description) пиши СТРОГО на {detected_lang}.

{transcript}

Из этого фрагмента уже выбраны моменты со следующими диапазонами (в секундах): {existing_ranges}. Найди ЕЩЁ {needed} новых момент(ов) для шортсов — ОБЯЗАТЕЛЬНО из ДРУГИХ участков фрагмента, не пересекающихся с уже выбранными диапазонами. Каждый момент должен быть от {min_dur} до {max_dur} секунд. Бери реально интересные, вирусные, цепляющие моменты.

Верни JSON объект с ключом "moments" — массив объектов:
[
  {{
    "start": <число секунд>,
    "end": <число секунд>,
    "title": "<короткий цепляющий заголовок>",
    "description": "<описание что происходит в клипе, 1-2 предложения>",
    "score": <оценка виральности от 1 до 10>,
    "hook": "<цепляющая фраза для первых 3 сек, максимум 8 слов — крючок>",
    "mood": "<настроение клипа: upbeat, calm или motivation>"
  }}
]

Требования:
1. start и end — точные числа секунд из транскрипта. Начинай с НАЧАЛА фразы, не с тишины
2. НЕ пересекайся с уже выбранными диапазонами: {existing_ranges}
3. Выбирай только завершённые мысли, не обрезай на полуслове
4. ЯЗЫК: title, hook и description пиши НА ТОМ ЖЕ ЯЗЫКЕ что и текст транскрипта

CRITICAL: The language of title, hook, description MUST match the transcript language."""


class MomentAnalyzer:
    # Chunk/window size shared by _analyze_chunked's per-chunk prompting and the top-up
    # pass's per-window bookkeeping, so both slice the transcript identically.
    _CHUNK_DURATION_SECONDS = 900  # 15 минут

    def __init__(self):
        self.provider = settings.analyzer_provider
        if self.provider == "ollama":
            import httpx

            self.client = AsyncOpenAI(
                base_url=settings.ollama_base_url,
                api_key="ollama",
                timeout=httpx.Timeout(300.0, connect=30.0),
            )
            self.ollama_model = settings.ollama_model
            logger.info(f"Анализатор: Ollama ({self.ollama_model})")
        elif self.provider == "gemini" and settings.gemini_api_key:
            self.client = None  # Gemini uses its own SDK
            logger.info("Анализатор: Gemini 2.0 Flash")
        else:
            import httpx

            from services.openai_http import chat_client_credentials, openai_http_client

            timeout = httpx.Timeout(300.0, connect=30.0)
            api_key, base_url = chat_client_credentials()
            self.client = AsyncOpenAI(
                api_key=api_key,
                base_url=base_url,
                timeout=timeout,
                max_retries=3,
                http_client=openai_http_client(timeout),
            )
            logger.info(f"Анализатор: OpenAI ({settings.analyzer_openai_model})")

    @staticmethod
    def _is_music_segment(seg: TranscriptSegment) -> bool:
        if seg.no_speech_prob is not None and seg.no_speech_prob > 0.5:
            return True
        text = seg.text.strip()
        if _MUSIC_PATTERNS.match(text):
            return True
        if _MUSIC_SYMBOLS.match(text):
            return True
        if len(text) < 3:
            return True
        if text.lower() in _HALLUCINATION_PHRASES:
            return True
        return False

    @staticmethod
    def _is_song_lyrics(seg: TranscriptSegment) -> bool:
        """Детектит слова песен — короткие ритмичные фразы с императивами."""
        text = seg.text.strip().lower()
        # Типичные паттерны песен: команды, повторы, ритм
        song_markers = [
            "slide to the",
            "take it down",
            "bring it up",
            "put it on",
            "lean back",
            "criss-cross",
            "spin out",
            "hoedown",
            "boogie",
            "get into it",
            "have fun",
            "get real loose",
            "throw down",
            "dip with it",
            "clap your",
            "hands up",
            "move your",
            "shake your",
            "let me see",
            "come on",
            "let's go",
            "everybody",
            "one more time",
            "right now",
        ]
        for marker in song_markers:
            if marker in text:
                return True
        # Очень короткие сегменты (< 4 сек) с низким содержанием — часто песня
        duration = seg.end - seg.start
        if duration < 4 and len(text.split()) <= 8:
            return True
        return False

    @staticmethod
    def _detect_repetitions(segments: list[TranscriptSegment]) -> set:
        """Находит индексы сегментов с повторяющимся текстом — признак галлюцинаций/песен."""
        bad_indices = set()
        if len(segments) < 3:
            return bad_indices

        for i in range(len(segments) - 2):
            texts = [segments[i + j].text.strip().lower() for j in range(3)]
            if texts[0] == texts[1] == texts[2] and len(texts[0]) > 0:
                bad_indices.update({i, i + 1, i + 2})
            if texts[0] == texts[1] and len(texts[0]) > 0:
                bad_indices.update({i, i + 1})

        from collections import Counter

        text_counts = Counter(s.text.strip().lower() for s in segments if len(s.text.strip()) > 5)
        # Фраза 3+ раз — подозрительно (песня/галлюцинация)
        frequent = {text for text, count in text_counts.items() if count >= 3}
        if frequent:
            for i, s in enumerate(segments):
                if s.text.strip().lower() in frequent:
                    bad_indices.add(i)
            logger.info(f"Частые повторы (галлюцинации): {frequent}")

        return bad_indices

    @staticmethod
    def _detect_music_blocks(segments: list[TranscriptSegment]) -> set:
        """Находит блоки музыки — кластеры коротких сегментов с высоким no_speech_prob."""
        bad_indices = set()
        window = 5  # проверяем окнами по 5 сегментов
        for i in range(len(segments) - window + 1):
            block = segments[i : i + window]
            avg_nsp = sum(s.no_speech_prob or 0 for s in block) / window
            avg_dur = sum(s.end - s.start for s in block) / window
            # Блок коротких сегментов с повышенным no_speech_prob = музыка
            if avg_nsp > 0.3 and avg_dur < 5:
                bad_indices.update(range(i, i + window))
        if bad_indices:
            logger.info(f"Музыкальные блоки: {len(bad_indices)} сегментов")
        return bad_indices

    def _filter_speech_segments(self, segments: list[TranscriptSegment]) -> list[TranscriptSegment]:
        repetition_indices = self._detect_repetitions(segments)
        music_block_indices = self._detect_music_blocks(segments)

        filtered = []
        for i, s in enumerate(segments):
            if i in repetition_indices:
                continue
            if i in music_block_indices:
                continue
            if self._is_music_segment(s):
                continue
            if self._is_song_lyrics(s):
                continue
            filtered.append(s)

        removed = len(segments) - len(filtered)
        if removed:
            logger.info(f"Отфильтровано {removed} сегментов (музыка/тишина/галлюцинации)")
        return filtered

    async def _call_openai(self, user_prompt: str) -> str:
        response = await self.client.chat.completions.create(
            model=settings.analyzer_openai_model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.3,
            max_tokens=16000,
            response_format={"type": "json_object"},
        )
        if not response.choices:
            # OpenRouter can return HTTP 200 with an empty choices list on an upstream error.
            logger.warning("OpenAI вернул пустой choices")
            return ""
        choice = response.choices[0]
        content = choice.message.content
        if not content:
            # Reasoning models can return empty/None content when the reasoning budget runs
            # out, or the provider can refuse. No prompt text logged here on purpose.
            logger.warning(
                f"Пустой content от OpenAI: finish_reason={choice.finish_reason!r} "
                f"refusal={getattr(choice.message, 'refusal', None)!r}"
            )
            return ""
        return content

    async def _call_ollama(self, user_prompt: str) -> str:
        response = await self.client.chat.completions.create(
            model=self.ollama_model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.3,
            response_format={"type": "json_object"},
        )
        return response.choices[0].message.content

    async def _call_gemini(self, user_prompt: str) -> str:
        from google import genai

        loop = asyncio.get_event_loop()

        def _sync_call():
            client = genai.Client(api_key=settings.gemini_api_key)
            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=f"{SYSTEM_PROMPT}\n\n{user_prompt}",
                config=genai.types.GenerateContentConfig(
                    temperature=0.3,
                    response_mime_type="application/json",
                ),
            )
            return response.text

        return await loop.run_in_executor(None, _sync_call)

    @staticmethod
    def _get_user_prompt(
        max_moments: int,
        min_dur: int,
        max_dur: int,
        transcript: str,
        detected_lang: str,
    ) -> str:
        if max_moments == 0:
            return USER_PROMPT_TEMPLATE_AUTO.format(
                transcript=transcript,
                min_dur=min_dur,
                max_dur=max_dur,
                detected_lang=detected_lang,
            )
        return USER_PROMPT_TEMPLATE.format(
            transcript=transcript,
            max_moments=max_moments,
            min_dur=min_dur,
            max_dur=max_dur,
            detected_lang=detected_lang,
        )

    @staticmethod
    def _calculate_auto_limit(segments: list[TranscriptSegment], min_duration: int) -> int:
        if not segments:
            return 0
        return min(100, int(segments[-1].end / min_duration))

    async def _call_provider(self, prompt: str) -> str:
        """Dispatch a single prompt to the configured provider. Shared by _analyze_chunked's
        per-chunk loop and the top-up pass, which both need identical provider/fallback
        behaviour."""
        if self.provider == "gemini" and settings.gemini_api_key:
            return await self._call_gemini(prompt)
        elif self.provider == "ollama":
            try:
                return await self._call_ollama(prompt)
            except Exception:
                pass
        return await self._call_openai(prompt)

    async def _analyze_chunked(
        self,
        segments: list[TranscriptSegment],
        max_moments: int,
        min_duration: int,
        max_duration: int,
        detected_lang: str,
        auto_target: int | None = None,
    ) -> str:
        """Разбивает длинный транскрипт на чанки по ~15 мин и анализирует каждый."""
        CHUNK_DURATION = self._CHUNK_DURATION_SECONDS
        total_dur = segments[-1].end if segments else 0

        if total_dur <= CHUNK_DURATION * 1.5:
            transcript = self._format_transcript(segments)
            user_prompt = self._get_user_prompt(
                max_moments,
                min_duration,
                max_duration,
                transcript,
                detected_lang,
            )
            raw = await self._call_provider(user_prompt)
            try:
                self._parse_json_response(raw)
            except (ValueError, json.JSONDecodeError):
                logger.warning("Одиночный запрос: не-JSON/пустой ответ, retry...")
                raw = await self._call_provider(user_prompt)
            return raw

        all_moments = []
        failed_chunks = 0
        chunk_start = 0
        chunk_idx = 0
        num_chunks = max(1, int(total_dur / CHUNK_DURATION))
        if max_moments == 0:
            # Auto mode still needs a concrete per-chunk number — an unbounded "find as many
            # as you like" prompt repeated per chunk led to inconsistent, often conservative,
            # per-chunk counts. Share of the same auto target used for the final [:max_moments]
            # cut, floored at 5 so a short last chunk isn't asked for a fraction of a moment.
            if auto_target is None:
                auto_target = self._compute_auto_target(segments, min_duration, max_duration)
            moments_per_chunk = max(5, round(auto_target / num_chunks))
        else:
            moments_per_chunk = max(3, (max_moments * 2) // num_chunks)

        while chunk_start < total_dur:
            chunk_end = chunk_start + CHUNK_DURATION
            chunk_segs = [s for s in segments if s.end > chunk_start and s.start < chunk_end]

            if not chunk_segs:
                chunk_start = chunk_end
                chunk_idx += 1
                continue

            transcript = self._format_transcript(chunk_segs)
            logger.info(f"Чанк {chunk_idx}: {chunk_start:.0f}s-{chunk_end:.0f}s ({len(chunk_segs)} сегментов)")

            user_prompt = self._get_user_prompt(
                moments_per_chunk,
                min_duration,
                max_duration,
                transcript,
                detected_lang,
            )

            try:
                raw = await self._call_provider(user_prompt)
                try:
                    data = self._parse_json_response(raw)
                except (ValueError, json.JSONDecodeError):
                    logger.warning(f"Чанк {chunk_idx}: не-JSON, retry...")
                    raw = await self._call_provider(user_prompt)
                    try:
                        data = self._parse_json_response(raw)
                    except (ValueError, json.JSONDecodeError):
                        logger.warning(f"Чанк {chunk_idx}: пропуск (нет JSON после retry)")
                        failed_chunks += 1
                        chunk_start = chunk_end
                        chunk_idx += 1
                        continue

                if isinstance(data, list):
                    chunk_moments = data
                else:
                    chunk_moments = data.get("moments", data.get("clips", data.get("shorts", [])))
                logger.info(f"Чанк {chunk_idx}: найдено {len(chunk_moments)} моментов")
                all_moments.extend(chunk_moments)
            except Exception as e:
                logger.warning(f"Чанк {chunk_idx} ошибка провайдера: {e}")
                failed_chunks += 1

            chunk_start = chunk_end
            chunk_idx += 1

        logger.info(f"Анализ: {len(all_moments)} моментов из чанков ({failed_chunks} чанков с ошибкой)")
        # Don't disguise a transient AI overload as "no interesting moments" — that would burn the
        # already-spent transcription/GPU time on a permanent failure. Surface a retryable message.
        if not all_moments and failed_chunks > 0:
            raise RuntimeError("AI-анализ временно недоступен (перегрузка/таймаут). Запустите задачу ещё раз.")
        return json.dumps({"moments": all_moments})

    @staticmethod
    def _parse_json_response(raw: str) -> dict:
        """Извлекает JSON из ответа AI (может быть обёрнут в markdown или текст)."""
        raw_stripped = raw.strip()
        if "```json" in raw_stripped:
            raw_stripped = raw_stripped.split("```json", 1)[1].split("```", 1)[0].strip()
        elif "```" in raw_stripped:
            raw_stripped = raw_stripped.split("```", 1)[1].split("```", 1)[0].strip()

        for i, ch in enumerate(raw_stripped):
            if ch in ("{", "["):
                raw_stripped = raw_stripped[i:]
                break

        try:
            return json.loads(raw_stripped)
        except json.JSONDecodeError as exc:
            match = re.search(r"(\{[\s\S]*\}|\[[\s\S]*\])", raw)
            if match:
                return json.loads(match.group(1))
            raise ValueError(f"AI вернул не-JSON: {raw[:300]}") from exc

    def _format_transcript(self, segments: list[TranscriptSegment]) -> str:
        lines = []
        for seg in segments:
            lines.append(f"[{seg.start:.1f}] {seg.text}")
        return "\n".join(lines)

    @staticmethod
    def _max_silence_gap(segments: list[TranscriptSegment], start: float, end: float) -> float:
        """Longest silent stretch inside [start, end], including the lead-in gap (start to
        the first speech) and the trail-out gap (last speech to end). Uses word-level
        timestamps when a segment has them (tighter — catches pauses inside a sentence, not
        just between segments); falls back to the segment's own [start, end] otherwise."""
        in_range = [s for s in segments if s.end > start and s.start < end]
        if not in_range:
            return end - start

        intervals: list[tuple[float, float]] = []
        for seg in in_range:
            if seg.words:
                for w in seg.words:
                    w_start, w_end = max(w.start, start), min(w.end, end)
                    if w_end > w_start:
                        intervals.append((w_start, w_end))
            else:
                s_start, s_end = max(seg.start, start), min(seg.end, end)
                if s_end > s_start:
                    intervals.append((s_start, s_end))

        if not intervals:
            return end - start

        intervals.sort()
        merged = [intervals[0]]
        for s, e in intervals[1:]:
            last_start, last_end = merged[-1]
            if s <= last_end:
                merged[-1] = (last_start, max(last_end, e))
            else:
                merged.append((s, e))

        max_gap = merged[0][0] - start
        for i in range(len(merged) - 1):
            max_gap = max(max_gap, merged[i + 1][0] - merged[i][1])
        return max(max_gap, end - merged[-1][1])

    @staticmethod
    def _overlap_ratio(a: VideoMoment, b: VideoMoment) -> float:
        """Overlap duration as a fraction of the SHORTER of the two moments' durations."""
        overlap = min(a.end, b.end) - max(a.start, b.start)
        if overlap <= 0:
            return 0.0
        shorter = min(a.end - a.start, b.end - b.start)
        return overlap / shorter if shorter > 0 else 0.0

    @classmethod
    def _dedupe(cls, candidates: list[VideoMoment]) -> list[VideoMoment]:
        """Drop a candidate overlapping an already-kept moment by more than half of the
        shorter one's duration. Candidates are processed score-first, so whichever moment of
        an overlapping pair is kept is always the higher-scoring one."""
        kept: list[VideoMoment] = []
        for cand in sorted(candidates, key=lambda m: m.score, reverse=True):
            if any(cls._overlap_ratio(cand, k) > 0.5 for k in kept):
                continue
            kept.append(cand)
        return kept

    @staticmethod
    def _compute_auto_target(segments: list[TranscriptSegment], min_duration: int, max_duration: int) -> int:
        """Target moment count for max_moments=0 ("Максимум"): scales with how much filtered
        speech there actually is, roughly one moment per 1.5 average-length clips of speech."""
        speech_seconds = sum(s.end - s.start for s in segments)
        avg_duration = (min_duration + max_duration) / 2
        if avg_duration <= 0:
            return 3
        return max(3, min(100, round(speech_seconds / (1.5 * avg_duration))))

    def _chunk_windows(self, total_duration: float) -> list[tuple[float, float]]:
        """Same 900s windows _analyze_chunked slices the transcript into — a single window
        covering the whole video when it's short enough for the single-call path."""
        chunk = self._CHUNK_DURATION_SECONDS
        if total_duration <= chunk * 1.5:
            return [(0.0, total_duration)]
        windows = []
        start = 0.0
        while start < total_duration:
            windows.append((start, start + chunk))
            start += chunk
        return windows

    def _validate_moment(
        self,
        m: dict,
        segments: list[TranscriptSegment],
        all_segments: list[TranscriptSegment],
        total_duration: float,
        min_duration: int,
        max_duration: int,
        fallback_index: int,
    ) -> VideoMoment | None:
        """Validate and normalize one raw AI moment dict, logging why it was dropped.
        segments = filtered speech segments (for snapping); all_segments = the original
        unfiltered transcript (silence/density minus music segments, and the music check)."""
        if not isinstance(m, dict):
            logger.warning(f"Момент не является объектом, пропущен: {m}")
            return None

        try:
            start = float(m.get("start", 0))
            end = float(m.get("end", 0))
        except (ValueError, TypeError):
            logger.warning(f"Момент с некорректными start/end пропущен: {m}")
            return None

        logger.info(f"Момент: {start:.1f}-{end:.1f} '{m.get('title', '?')}'")

        if start >= end or (start == 0 and end == 0):
            logger.info("  -> пропуск: невалидные таймкоды")
            return None
        if end > total_duration + 30:
            logger.info(f"  -> пропуск: end ({end:.1f}) > total_duration ({total_duration:.1f})")
            return None

        # Привязка границ к реальным сегментам речи (убираем тишину)
        start, end = self._snap_to_speech(segments, start, end)
        if start >= end:
            logger.info("  -> пропуск: snap_to_speech обнулил диапазон")
            return None

        duration = end - start
        if duration < min_duration:
            gap = min_duration - duration
            start = max(0, start - gap / 2)
            end = min(total_duration, end + gap / 2)
            duration = end - start
        # Слишком длинные — всегда обрезаем до заданного лимита
        if duration > max_duration:
            end = start + max_duration
            duration = max_duration
            logger.info(f"  -> обрезан до {duration:.0f}s")

        # Тишина: длинная пауза внутри клипа ИЛИ низкая общая плотность речи. Меряем по полному
        # транскрипту без музыки: фильтр промпта выкидывает короткие реплики («Ну да»), и по нему
        # обычный диалог выглядел как паузы 4–16 с (прод: 242 сегмента → 89, все моменты отбракованы).
        timing = [s for s in all_segments if s.end > start and s.start < end and not self._is_music_segment(s)]
        max_gap = self._max_silence_gap(timing, start, end)
        speech_ratio = self._speech_density(timing, start, end)
        if max_gap > MAX_SILENCE_GAP_SECONDS or speech_ratio < MIN_SPEECH_DENSITY:
            logger.info(f"Пропуск момента {start:.1f}-{end:.1f}: пауза {max_gap:.1f}s, речь {speech_ratio:.0%}")
            return None

        # Проверка: нет ли музыки в оригинале в этом диапазоне
        orig_in_range = [s for s in all_segments if s.end > start and s.start < end]
        music_count = sum(1 for s in orig_in_range if self._is_music_segment(s))
        if orig_in_range and music_count / len(orig_in_range) > 0.3:
            logger.info(f"Пропуск момента {start:.1f}-{end:.1f}: {music_count}/{len(orig_in_range)} музыка в оригинале")
            return None

        try:
            score = int(float(m.get("score") or 5))
        except (ValueError, TypeError):
            logger.warning(f"Момент с некорректным score пропущен: {m}")
            return None

        return VideoMoment(
            start=round(start, 2),
            end=round(end, 2),
            title=m.get("title", f"Момент {fallback_index}"),
            description=m.get("description", ""),
            score=score,
            hook=m.get("hook"),
            mood=m.get("mood", "upbeat"),
        )

    async def _top_up_moments(
        self,
        kept: list[VideoMoment],
        target: int,
        segments: list[TranscriptSegment],
        all_segments: list[TranscriptSegment],
        total_duration: float,
        min_duration: int,
        max_duration: int,
        detected_lang: str,
    ) -> list[VideoMoment]:
        """If validation left us short of the target, ask for more — up to 2 rounds, one
        request per under-filled 900s window, listing already-chosen ranges so the model
        doesn't just re-propose the same moments."""
        if len(kept) >= target or not segments:
            return kept

        windows = self._chunk_windows(total_duration)
        # Квота окна пропорциональна речи в нём (без музыки): при равных долях пустые окна
        # (заставка стрима) съедали квоту, а добор шёл туда, где говорить не о чем.
        speech = [s for s in all_segments if not self._is_music_segment(s)]

        def _window_speech(w_start: float, w_end: float) -> float:
            return sum(max(0.0, min(s.end, w_end) - max(s.start, w_start)) for s in speech)

        window_speech = [_window_speech(w_start, w_end) for w_start, w_end in windows]
        total_speech = sum(window_speech) or 1.0
        shares = [math.ceil(target * ws / total_speech) for ws in window_speech]

        for round_idx in range(1, 3):
            if len(kept) >= target:
                break
            before_round = len(kept)
            requested_total = 0
            received_total = 0

            for (w_start, w_end), share in zip(windows, shares, strict=True):
                if len(kept) >= target:
                    break
                window_segments = [s for s in segments if s.end > w_start and s.start < w_end]
                if not window_segments:
                    continue
                window_kept = [m for m in kept if m.end > w_start and m.start < w_end]
                needed = min(target - len(kept), share - len(window_kept))
                if needed <= 0:
                    continue
                requested_total += needed

                transcript = self._format_transcript(window_segments)
                existing_ranges = ", ".join(f"[{m.start:.0f}-{m.end:.0f}]" for m in window_kept) or "нет"
                prompt = TOP_UP_PROMPT_TEMPLATE.format(
                    transcript=transcript,
                    needed=needed,
                    min_dur=min_duration,
                    max_dur=max_duration,
                    detected_lang=detected_lang,
                    existing_ranges=existing_ranges,
                )

                try:
                    raw = await self._call_provider(prompt)
                    try:
                        data = self._parse_json_response(raw)
                    except (ValueError, json.JSONDecodeError):
                        logger.warning(f"Топ-ап раунд {round_idx}: не-JSON, retry...")
                        raw = await self._call_provider(prompt)
                        data = self._parse_json_response(raw)
                except Exception as e:
                    # A single window's provider call failing must not fail the whole job —
                    # skip this window, keep whatever we already have.
                    logger.warning(f"Топ-ап раунд {round_idx} ({w_start:.0f}-{w_end:.0f}): ошибка провайдера: {e}")
                    continue

                if isinstance(data, list):
                    raw_moments = data
                elif isinstance(data, dict):
                    raw_moments = data.get("moments", data.get("clips", data.get("shorts", [])))
                else:
                    raw_moments = []
                if not isinstance(raw_moments, list):
                    raw_moments = []
                received_total += len(raw_moments)

                new_candidates = []
                for i, m in enumerate(raw_moments):
                    validated = self._validate_moment(
                        m,
                        segments,
                        all_segments,
                        total_duration,
                        min_duration,
                        max_duration,
                        fallback_index=len(kept) + i + 1,
                    )
                    if validated:
                        new_candidates.append(validated)

                kept = self._dedupe(kept + new_candidates)

            gained = len(kept) - before_round
            logger.info(
                f"Топ-ап раунд {round_idx}: запрошено {requested_total}, получено {received_total}, "
                f"добавлено {gained}, всего {len(kept)}/{target}"
            )
            if gained == 0:
                break  # this round found nothing new anywhere — another round won't either

        return kept

    async def analyze(
        self,
        segments: list[TranscriptSegment],
        max_moments: int = 5,
        min_duration: int = 30,
        max_duration: int = 90,
        video_path: Path | None = None,
    ) -> list[VideoMoment]:
        all_segments = segments  # оригинал для проверки
        segments = self._filter_speech_segments(segments)

        if not segments:
            logger.warning("После фильтрации не осталось сегментов с речью")
            return []

        # Определяем язык транскрипта по первым сегментам
        sample_text = " ".join(s.text for s in segments[:20])
        russian_chars = sum(1 for c in sample_text if "\u0400" <= c <= "\u04ff")
        is_russian = russian_chars > len(sample_text) * 0.3
        detected_lang = "русском" if is_russian else "English (английском)"
        logger.info(f"Язык транскрипта: {detected_lang}")

        # Используем чанкирование всегда, чтобы обойти потери контекста и лимиты токенов
        # «Максимум»: цель по всей речи без музыки — фильтр промпта теряет короткие реплики
        # (на q-day ~40% речи), и цель по нему занижалась.
        speech_segments = [s for s in all_segments if not self._is_music_segment(s)]
        auto_target = self._compute_auto_target(speech_segments, min_duration, max_duration)
        raw = await self._analyze_chunked(
            segments,
            max_moments,
            min_duration,
            max_duration,
            detected_lang,
            auto_target=auto_target,
        )

        logger.info(f"Ответ от AI: {raw[:200]}...")

        data = self._parse_json_response(raw)

        if isinstance(data, list):
            moments_data = data
        else:
            moments_data = data.get("moments", data.get("clips", data.get("shorts", [])))

        total_duration = all_segments[-1].end if all_segments else (segments[-1].end if segments else 0)

        logger.info(f"AI вернул {len(moments_data)} моментов, total_duration={total_duration:.1f}s")

        candidates: list[VideoMoment] = []
        for i, m in enumerate(moments_data):
            validated = self._validate_moment(
                m, segments, all_segments, total_duration, min_duration, max_duration, fallback_index=i + 1
            )
            if validated:
                candidates.append(validated)

        moments = self._dedupe(candidates)
        logger.info(f"После валидации и дедупликации: {len(moments)} моментов")

        target = max_moments if max_moments > 0 else auto_target
        if len(moments) < target:
            moments = await self._top_up_moments(
                moments, target, segments, all_segments, total_duration, min_duration, max_duration, detected_lang
            )

        moments.sort(key=lambda x: x.score, reverse=True)
        logger.info(f"Выбрано {len(moments)} моментов")
        return moments if max_moments == 0 else moments[:max_moments]

    @staticmethod
    def _snap_to_speech(segments: list[TranscriptSegment], start: float, end: float) -> tuple:
        """Сдвигает start/end к границам ближайших сегментов речи внутри диапазона."""
        in_range = [s for s in segments if s.end > start and s.start < end]
        if not in_range:
            return start, end
        return max(start, in_range[0].start - 0.3), min(end, in_range[-1].end + 0.3)

    @staticmethod
    def _speech_density(segments: list[TranscriptSegment], start: float, end: float) -> float:
        """Доля времени с речью в интервале [start, end]."""
        duration = end - start
        if duration <= 0:
            return 0
        speech_time = sum(min(s.end, end) - max(s.start, start) for s in segments if s.end > start and s.start < end)
        return speech_time / duration
