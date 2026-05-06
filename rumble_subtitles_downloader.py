#!/usr/bin/env python3
"""
Rumble Subtitles Downloader & Cleaner
======================================
Скачивает автоматические субтитры (ASR) с видео Rumble и сохраняет
в чистом формате с таймкодами.

Rumble VTT имеет ЧИСТЫЙ формат (без sliding window YouTube),
поэтому нужна только группировка коротких фрагментов в предложения.

ВАЖНО: Rumble блокирует прямые HTTP-запросы с серверных IP (403 Forbidden).
Поэтому скрипт работает в двух режимах:

РЕЖИМ 1 — Через браузер (рекомендуется):
  Используется когда VTT файл уже скачан через браузер.
  1. Открой видео в браузере
  2. Выполни в консоли браузера (F12 → Console):

     const resp = await fetch('https://rumble.com/embedJS/u3/?request=video&ver=2&v=VIDEO_ID');
     const data = await resp.json();
     const vttUrl = data.cc['en-auto'].path;
     const vtt = await fetch(vttUrl).then(r => r.text());
     const blob = new Blob([vtt], {type:'text/vtt'});
     const a = document.createElement('a'); a.href = URL.createObjectURL(blob);
     a.download = 'subtitle.vtt'; a.click();

     (VIDEO_ID берётся из URL страницы: rumble.com/vXXXXXX-title.html → первая часть после /v)

  3. Запусти скрипт:
     python3 rumble_subtitles_downloader.py --from-vtt subtitle.vtt "Название видео" [output_dir]

РЕЖИМ 2 — Автоматический (если IP не заблокирован):
  python3 rumble_subtitles_downloader.py <URL> [output_dir]

КАК НАЙТИ VIDEO_ID:
  Из URL страницы: https://rumble.com/v78ne4y-arteki-studio-update.html
  VIDEO_ID = v76gq4q (берётся из Rumble("play", {"video": "v76gq4q", ...}) в HTML)
  Или используй: python3 rumble_subtitles_downloader.py --get-id <URL>
"""

import sys
import os
import re
import json

OUTPUT_DIR = "./rumble_subtitles"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36"


def sanitize_filename(name):
    """Убрать запрещённые символы из имени файла."""
    name = re.sub(r'[\\/*?:"<>|]', "", name)
    name = name.replace("**", "").replace("—", "-").strip()
    return name[:200]


def ts_to_seconds(ts):
    h, m, s = ts.split(":")
    return int(h) * 3600 + int(m) * 60 + int(s)


def merge_fragments(entries, window_seconds=5, max_chars=300):
    """Объединить короткие фрагменты в полные предложения."""
    if not entries:
        return []
    groups = []
    current_ts = entries[0][0]
    current_parts = [entries[0][1]]
    last_sec = ts_to_seconds(entries[0][0])
    current_len = len(entries[0][1])

    for i in range(1, len(entries)):
        ts, text = entries[i]
        sec = ts_to_seconds(ts)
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


def parse_rumble_vtt(vtt_content):
    """
    Конвертировать Rumble VTT субтитры в чистый текст с таймкодами.

    Rumble VTT имеет чистый формат (без sliding window YouTube):
      00:00:12.180 --> 00:00:13.980
      This next part is my favorite part

    Алгоритм: парсим блоки, объединяем короткие фрагменты в предложения.
    """
    lines = vtt_content.splitlines()
    cues = []
    i = 0

    while i < len(lines):
        line = lines[i].strip()
        ts_match = re.match(r"^(\d{2}):(\d{2}):(\d{2})\.(\d+)\s+-->\s+", line)
        if ts_match:
            h, m, s = int(ts_match.group(1)), int(ts_match.group(2)), int(ts_match.group(3))
            ts_str = f"{h:02d}:{m:02d}:{s:02d}"
            i += 1
            text_parts = []
            while i < len(lines) and lines[i].strip() != "":
                tl = re.sub(r"<[^>]+>", "", lines[i].strip()).strip()
                if tl:
                    text_parts.append(tl)
                i += 1
            text = " ".join(text_parts).strip()
            if text:
                cues.append((ts_str, text))
            continue
        i += 1

    if not cues:
        return ""

    merged = merge_fragments(cues)
    return "\n".join(f"[{ts}] {text}" for ts, text in merged)


def process_vtt_file(vtt_path, title, page_url="", author="", video_id="", output_dir=OUTPUT_DIR):
    """Конвертировать VTT файл в чистый текст и сохранить."""
    os.makedirs(output_dir, exist_ok=True)

    with open(vtt_path, "r", encoding="utf-8", errors="replace") as f:
        vtt_content = f.read()

    clean_text = parse_rumble_vtt(vtt_content)
    if not clean_text.strip():
        print("ERROR: Empty subtitles after processing")
        return False

    safe_title = sanitize_filename(title)
    output_path = os.path.join(output_dir, safe_title + ".txt")

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(f"# {title}\n")
        if page_url:
            f.write(f"# URL: {page_url}\n")
        if author:
            f.write(f"# Author: {author}\n")
        if video_id:
            f.write(f"# Video ID: {video_id}\n")
        f.write("\n")
        f.write(clean_text)
        f.write("\n")

    line_count = len(clean_text.splitlines())
    print(f"Saved: {output_path} ({line_count} lines)")
    return output_path


def get_video_info_via_requests(page_url):
    """Попытаться получить данные видео через requests (может не работать из-за 403)."""
    try:
        import requests

        headers = {"User-Agent": USER_AGENT}
        resp = requests.get(page_url, headers=headers, timeout=30)
        resp.raise_for_status()
        html = resp.text

        m = re.search(r'Rumble\("play",\s*\{[^}]*"video"\s*:\s*"([^"]+)"', html)
        if not m:
            return None
        video_id = m.group(1)

        api_url = f"https://rumble.com/embedJS/u3/?request=video&ver=2&v={video_id}"
        resp2 = requests.get(api_url, headers=headers, timeout=30)
        resp2.raise_for_status()
        data = resp2.json()

        cc = data.get("cc", {})
        vtt_url = None
        lang = None
        for lang_key in ["en-auto", "en"]:
            if lang_key in cc:
                vtt_url = cc[lang_key]["path"]
                lang = cc[lang_key].get("language", lang_key)
                break
        if not vtt_url and cc:
            first = list(cc.values())[0]
            vtt_url = first["path"]
            lang = first.get("language", "unknown")

        return {
            "video_id": video_id,
            "title": data.get("title", video_id),
            "author": data.get("author", {}).get("name", ""),
            "duration": data.get("duration", 0),
            "vtt_url": vtt_url,
            "lang": lang,
        }
    except Exception as e:
        print(f"  requests failed: {e}")
        return None


def download_vtt_via_requests(vtt_url):
    """Скачать VTT файл через requests."""
    import requests

    headers = {"User-Agent": USER_AGENT}
    resp = requests.get(vtt_url, headers=headers, timeout=30)
    resp.raise_for_status()
    return resp.text


def process_single_video(page_url, output_dir=OUTPUT_DIR):
    """Обработать одно видео Rumble (автоматический режим)."""
    os.makedirs(output_dir, exist_ok=True)
    print(f"URL: {page_url}")

    print("  Getting video info...")
    info = get_video_info_via_requests(page_url)

    if not info:
        print("\n  BLOCKED by Rumble (403). Use browser method instead:")
        print("  1. Open the video in browser")
        print("  2. Run in browser console (F12):")
        print()
        print("     const resp = await fetch('https://rumble.com/embedJS/u3/?request=video&ver=2&v=VIDEO_ID');")
        print("     const data = await resp.json();")
        print("     const vttUrl = data.cc['en-auto'].path;")
        print("     const vtt = await fetch(vttUrl).then(r => r.text());")
        print("     const blob = new Blob([vtt], {type:'text/vtt'});")
        print("     const a = document.createElement('a'); a.href = URL.createObjectURL(blob);")
        print("     a.download = 'subtitle.vtt'; a.click();")
        print()
        print("  3. Then run:")
        print("     python3 rumble_subtitles_downloader.py --from-vtt subtitle.vtt 'Video Title'")
        return False

    print(f"  Title: {info['title']}")
    print(f"  Author: {info['author']}")
    print(f"  Duration: {info['duration'] // 60}:{info['duration'] % 60:02d}")

    if not info.get("vtt_url"):
        print("  NO SUBTITLES available")
        return False

    print(f"  Subtitles: {info['lang']}")
    print("  Downloading VTT...")

    vtt_content = download_vtt_via_requests(info["vtt_url"])
    clean_text = parse_rumble_vtt(vtt_content)

    if not clean_text.strip():
        print("  EMPTY subtitles")
        return False

    safe_title = sanitize_filename(info["title"])
    output_path = os.path.join(output_dir, safe_title + ".txt")

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(f"# {info['title']}\n")
        f.write(f"# URL: {page_url}\n")
        f.write(f"# Author: {info['author']}\n")
        f.write(f"# Video ID: {info['video_id']}\n\n")
        f.write(clean_text)
        f.write("\n")

    line_count = len(clean_text.splitlines())
    print(f"  SAVED: {output_path} ({line_count} lines)")
    return output_path


def main():
    args = sys.argv[1:]

    if not args or "--help" in args or "-h" in args:
        print(__doc__)
        sys.exit(0)

    output_dir = OUTPUT_DIR

    # Mode: convert already-downloaded VTT file
    if "--from-vtt" in args:
        idx = args.index("--from-vtt")
        vtt_path = args[idx + 1]
        title = args[idx + 2] if len(args) > idx + 2 else os.path.splitext(os.path.basename(vtt_path))[0]
        if len(args) > idx + 3:
            output_dir = args[idx + 3]
        result = process_vtt_file(vtt_path, title, output_dir=output_dir)
        if result:
            print(f"\nDone! File: {result}")
        return

    # Mode: get video ID only
    if "--get-id" in args:
        idx = args.index("--get-id")
        page_url = args[idx + 1]
        info = get_video_info_via_requests(page_url)
        if info:
            print(f"Video ID: {info['video_id']}")
            print(f"Title: {info['title']}")
        else:
            print("Could not get video ID (blocked by Rumble)")
        return

    # Default: process single video URL
    if len(args) >= 2 and not args[1].startswith("--"):
        output_dir = args[1]

    page_url = args[0]
    result = process_single_video(page_url, output_dir)
    if result:
        print(f"\nDone! File saved: {result}")
    else:
        sys.exit(1)


if __name__ == "__main__":
    main()
