import asyncio
import json
import logging
from pathlib import Path
from services.caption_renderer import CaptionRenderer
from services.cutter import VideoCutter
from services.reframer import SmartReframer
from services.transcriber import TranscriptSegment
from config import settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("REGEN")


async def regenerate_all():
    # 1. Config
    job_id = "063d09ea-0be1-4803-9da8-40f4e7792a4d"
    raw_video = "/app/storage/downloads/047549ff1fe7.mp4"
    transcript_path = "/app/storage/cache/6b2490a325fa3f9ae2b6147356bce304.json"
    shorts_list_path = "/app/storage/shorts_list.json"
    output_dir = Path("/app/storage/processed/shorts-dc0be4d8-REGENERATED")
    output_dir.mkdir(parents=True, exist_ok=True)

    # 2. Services
    cutter = VideoCutter(settings.temp_path, settings.processed_path)
    renderer = CaptionRenderer()
    # Manual reframer logic (same as worker.py default)
    reframer = None  # center mode by default if not specified

    # 3. Load Data
    with open(shorts_list_path, "r") as f:
        shorts = json.load(f)

    with open(transcript_path, "r") as f:
        raw_segments = json.load(f)
        segments = [TranscriptSegment(**s) for s in raw_segments]

    logger.info(f"Starting regeneration of {len(shorts)} shorts...")

    # 4. Process Loop
    for i, short in enumerate(shorts):
        idx = short["index"]
        start = short["start"]
        end = short["end"]
        title = short["title"]
        filename = short["filename"]

        logger.info(f"[{idx}/50] Processing: {title} ({start:.1f}s - {end:.1f}s)")

        # Temp paths
        clip_path = settings.temp_path / f"regen_clip_{idx}.mp4"
        vertical_path = settings.temp_path / f"regen_vertical_{idx}.mp4"
        final_path = output_dir / filename

        try:
            # Cut
            await cutter.cut_clip(raw_video, start, end, clip_path)

            # Reframe (Center)
            await cutter.convert_to_vertical(clip_path, vertical_path)

            # Filter segments for this clip
            clip_segments = [s for s in segments if s.end > start - 0.1 and s.start < end + 0.1]

            # Render
            await renderer.render_captions(
                video_path=vertical_path,
                segments=clip_segments,
                output_path=final_path,
                style="default",
                video_start=start,
                add_music="none",
                hook_text="",
                footage_layout="none",
                caption_position="auto",
            )

            logger.info(f"[{idx}/50] SUCCESS: {filename}")
        except Exception as e:
            logger.error(f"[{idx}/50] FAILED: {title}. Error: {e}")
        finally:
            clip_path.unlink(missing_ok=True)
            vertical_path.unlink(missing_ok=True)


if __name__ == "__main__":
    asyncio.run(regenerate_all())
