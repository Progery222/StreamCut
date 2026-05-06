#!/usr/bin/env python3
"""
YouTube Subtitles Downloader & Cleaner
=======================================
Скачивает автоматические субтитры (ASR) со всех видео YouTube-канала
(вкладка Streams/Трансляции) и сохраняет их в чистом формате с таймкодами.

Устраняет паттерн "скользящего окна" YouTube ASR, при котором каждая строка
субтитров содержит повтор конца предыдущей строки.

ТРЕБОВАНИЯ:
-----------
1. yt-dlp:
   pip install yt-dlp

2. Deno (для обхода JS-challenge YouTube, опционально):
   curl -fsSL https://deno.land/install.sh | sh

3. Cookies из браузера (обязательно — нужна авторизация YouTube):
   yt-dlp --cookies-from-browser chromium --cookies /home/ubuntu/yt_cookies.txt \
     "https://www.youtube.com/watch?v=dQw4w9WgXcQ" --skip-download

ИСПОЛЬЗОВАНИЕ:
--------------
1. Получить список видео канала:
   yt-dlp --cookies yt_cookies.txt --flat-playlist \
     --print "%(id)s %(title)s" \
     "https://www.youtube.com/@CHANNEL_NAME/streams" > video_list.txt

2. Запустить скрипт:
   python3 youtube_subtitles_downloader.py

3. Результат: папка subtitles_clean/ с .txt файлами, ZIP-архив.

НАСТРОЙКИ (измените под свой канал):
--------------------------------------
"""

import subprocess
import os
import re
import sys

# ============================================================
# НАСТРОЙКИ — измените под свой канал
# ============================================================
OUTPUT_DIR = "./subtitles_clean"  # Папка для результатов
COOKIES_FILE = "./yt_cookies.txt"  # Файл cookies из браузера
VIDEO_LIST_FILE = "./video_list.txt"  # Список видео (id + название)
YTDLP_PATH = "yt-dlp"  # Путь к yt-dlp
CREATE_ZIP = True  # Создать ZIP-архив в конце
ZIP_NAME = "subtitles_clean.zip"  # Имя ZIP-архива
# ============================================================

os.makedirs(OUTPUT_DIR, exist_ok=True)
os.environ["PATH"] = os.path.expanduser("~/.deno/bin") + ":" + os.environ.get("PATH", "")


def sanitize_filename(name):
    """Убрать запрещённые символы из имени файла."""
    name = re.sub(r'[\\/*?:"<>|]', "", name)
    return name.strip()[:200]


def vtt_to_clean_text(vtt_content):
    """
    Конвертировать VTT-субтитры YouTube в чистый текст с таймкодами.

    YouTube ASR записывает субтитры методом "скользящего окна":
    каждый блок VTT содержит:
      - строку 1: повтор конца предыдущего блока (carry-over)
      - строку 2: новый текст

    Алгоритм:
    1. Берём последнюю строку каждого VTT-блока (наиболее полная версия).
    2. Находим перекрытие с предыдущим блоком и убираем повтор.
    3. Объединяем короткие фрагменты в предложения (окно 4 сек, макс 300 символов).
    """
    lines = vtt_content.splitlines()

    # Парсим все VTT-блоки: (секунды, "ЧЧ:ММ:СС", [строки текста])
    cues = []
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        ts_match = re.match(r"^(\d{2}):(\d{2}):(\d{2})\.(\d+)\s+-->\s+", line)
        if ts_match:
            h, m, s = int(ts_match.group(1)), int(ts_match.group(2)), int(ts_match.group(3))
            ts_sec = h * 3600 + m * 60 + s
            ts_str = f"{h:02d}:{m:02d}:{s:02d}"
            i += 1
            text_lines = []
            while i < len(lines) and lines[i].strip() != "":
                tl = lines[i].strip()
                tl = re.sub(r"<[^>]+>", "", tl).strip()  # убрать inline-теги
                if tl:
                    text_lines.append(tl)
                i += 1
            if text_lines:
                cues.append((ts_sec, ts_str, text_lines))
            continue
        i += 1

    if not cues:
        return ""

    # Берём последнюю строку каждого блока и убираем перекрытие с предыдущим
    result = []
    prev_text = ""

    for ts_sec, ts_str, text_lines in cues:
        full_text = text_lines[-1] if text_lines else ""

        if not full_text or full_text == prev_text:
            continue

        overlap = _find_overlap(prev_text, full_text)

        if overlap > 0:
            new_part = full_text[overlap:].strip()
            if new_part:
                result.append((ts_str, new_part))
        else:
            result.append((ts_str, full_text))

        prev_text = full_text

    # Объединяем короткие фрагменты в предложения
    merged = _merge_fragments(result, window_seconds=4, max_chars=300)

    return "\n".join(f"[{ts}] {text}" for ts, text in merged)


def _find_overlap(text_a, text_b):
    """Найти длину наибольшего суффикса text_a, являющегося префиксом text_b."""
    a = text_a.lower()
    b = text_b.lower()
    max_len = min(len(a), len(b))
    for length in range(max_len, 2, -1):
        if a.endswith(b[:length]):
            return length
    return 0


def _ts_to_seconds(ts):
    h, m, s = ts.split(":")
    return int(h) * 3600 + int(m) * 60 + int(s)


def _merge_fragments(entries, window_seconds=4, max_chars=300):
    """Объединить короткие фрагменты в полные предложения."""
    if not entries:
        return []

    groups = []
    current_ts = entries[0][0]
    current_parts = [entries[0][1]]
    last_sec = _ts_to_seconds(entries[0][0])
    current_len = len(entries[0][1])

    for i in range(1, len(entries)):
        ts, text = entries[i]
        sec = _ts_to_seconds(ts)
        gap = sec - last_sec
        prev_text = current_parts[-1].rstrip() if current_parts else ""
        sentence_end = prev_text.endswith((".", "!", "?", '."', '!"', '?"'))

        if gap > window_seconds or (sentence_end and gap > 1) or current_len + len(text) > max_chars:
            groups.append((current_ts, " ".join(current_parts)))
            current_ts = ts
            current_parts = [text]
            current_len = len(text)
        else:
            current_parts.append(text)
            current_len += len(text) + 1

        last_sec = sec

    if current_parts:
        groups.append((current_ts, " ".join(current_parts)))

    return groups


def download_and_convert(video_id, video_title):
    """Скачать VTT-субтитры для одного видео и конвертировать в чистый .txt."""
    safe_title = sanitize_filename(video_title)
    txt_output = os.path.join(OUTPUT_DIR, safe_title + ".txt")

    if os.path.exists(txt_output):
        print(f"  [SKIP] {safe_title}.txt")
        return True

    url = f"https://www.youtube.com/watch?v={video_id}"
    vtt_template = os.path.join("/tmp", f"vtt_{video_id}")

    cmd = [
        YTDLP_PATH,
        "--cookies",
        COOKIES_FILE,
        "--write-auto-sub",
        "--sub-lang",
        "en",
        "--sub-format",
        "vtt",
        "--skip-download",
        "--no-warnings",
        "-o",
        vtt_template,
        url,
    ]

    try:
        subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        vtt_file = vtt_template + ".en.vtt"

        if not os.path.exists(vtt_file):
            print(f"  [NO SUBS] {safe_title}")
            return False

        with open(vtt_file, "r", encoding="utf-8", errors="replace") as f:
            vtt_content = f.read()

        os.remove(vtt_file)

        clean_text = vtt_to_clean_text(vtt_content)

        if clean_text.strip():
            with open(txt_output, "w", encoding="utf-8") as f:
                f.write(f"# {video_title}\n")
                f.write(f"# URL: {url}\n")
                f.write(f"# Video ID: {video_id}\n\n")
                f.write(clean_text)
                f.write("\n")
            line_count = len(clean_text.splitlines())
            print(f"  [OK] {safe_title}.txt ({line_count} lines)")
            return True
        else:
            print(f"  [EMPTY] {safe_title}")
            return False

    except subprocess.TimeoutExpired:
        print(f"  [TIMEOUT] {safe_title}")
        return False
    except Exception as e:
        print(f"  [ERROR] {safe_title}: {e}")
        return False


def main():
    if not os.path.exists(VIDEO_LIST_FILE):
        print(f"ERROR: {VIDEO_LIST_FILE} not found.")
        print("Generate it with:")
        print(f"  yt-dlp --cookies {COOKIES_FILE} --flat-playlist \\")
        print(f'    --print "%(id)s %(title)s" \\')
        print(f'    "https://www.youtube.com/@CHANNEL/streams" > {VIDEO_LIST_FILE}')
        sys.exit(1)

    with open(VIDEO_LIST_FILE, "r", encoding="utf-8") as f:
        lines = f.readlines()

    videos = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        parts = line.split(" ", 1)
        if len(parts) == 2:
            videos.append((parts[0], parts[1]))

    print(f"Total videos: {len(videos)}")
    print(f"Output dir: {OUTPUT_DIR}")
    print(f"Cookies: {COOKIES_FILE}")
    print()

    success = 0
    failed = 0

    for idx, (video_id, title) in enumerate(videos, 1):
        print(f"[{idx}/{len(videos)}] {title}")
        ok = download_and_convert(video_id, title)
        if ok:
            success += 1
        else:
            failed += 1
        sys.stdout.flush()

    print(f"\n=== DONE === Success: {success} | Failed: {failed}")

    # Create ZIP archive
    if CREATE_ZIP:
        import zipfile

        print(f"\nCreating {ZIP_NAME}...")
        with zipfile.ZipFile(ZIP_NAME, "w", zipfile.ZIP_DEFLATED) as zf:
            for fname in sorted(os.listdir(OUTPUT_DIR)):
                if fname.endswith(".txt"):
                    zf.write(os.path.join(OUTPUT_DIR, fname), fname)
        size_mb = os.path.getsize(ZIP_NAME) / 1024 / 1024
        print(f"ZIP created: {ZIP_NAME} ({size_mb:.1f} MB, {success} files)")


if __name__ == "__main__":
    main()
