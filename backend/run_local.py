import asyncio
import sys
import uuid
from pathlib import Path

# Add backend to path
sys.path.insert(0, str(Path(__file__).parent))

from worker import _process_video_async, update_job_state, _build_steps
from config import settings


def run_local(
    video_path: str,
    max_shorts: int = 50,
    footage_layout: str = "bottom",
    add_watermark: bool = False,
    footage_category: str | None = None,
    caption_style: str = "default",
    reframe_mode: str = "center",
    add_music: str = "none",
    language: str = "auto",
    min_duration: int = 15,
    max_duration: int = 60,
):
    job_id = str(uuid.uuid4())
    video_path = Path(video_path).resolve()

    if not video_path.exists():
        raise FileNotFoundError(f"Видео не найдено: {video_path}")

    print(f"[{job_id}] Запуск обработки: {video_path}")
    print(f"  Шортсов: {max_shorts}")
    print(f"  Футаж: {footage_layout}")
    print(f"  Водяной знак: {add_watermark}")

    update_job_state(
        job_id,
        "pending",
        0,
        "Задача создана, ожидает обработки",
        steps=_build_steps("download", None, []),
    )

    options = {
        "language": language,
        "max_shorts": max_shorts,
        "min_duration": min_duration,
        "max_duration": max_duration,
        "caption_style": caption_style,
        "reframe_mode": reframe_mode,
        "add_music": add_music,
        "footage_layout": footage_layout,
        "footage_category": footage_category,
        "caption_position": "auto",
        "add_watermark": add_watermark,
        "srt_timecodes": None,
        "publish_targets": [],
        "username": "local",
        "skip_download": True,
        "video_path": str(video_path),
    }

    async def _run():
        try:
            result = await _process_video_async(job_id, str(video_path), options)
            print(f"\n[{job_id}] Готово! Создано {len(result['shorts'])} шортсов")
            for s in result["shorts"]:
                print(f"  {s['filename']} ({s['duration']}с)")
            return result
        except Exception as e:
            print(f"\n[{job_id}] Ошибка: {e}")
            raise

    return asyncio.run(_run())


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python run_local.py <video_path> [max_shorts] [footage_layout] [add_watermark]")
        print("Example: python run_local.py storage/downloads/f353083b1f9d.mp4 50 bottom false")
        sys.exit(1)

    video_path = sys.argv[1]
    max_shorts = int(sys.argv[2]) if len(sys.argv) > 2 else 50
    footage_layout = sys.argv[3] if len(sys.argv) > 3 else "bottom"
    add_watermark = sys.argv[4].lower() in ("true", "1", "yes") if len(sys.argv) > 4 else False

    run_local(
        video_path=video_path,
        max_shorts=max_shorts,
        footage_layout=footage_layout,
        add_watermark=add_watermark,
    )
